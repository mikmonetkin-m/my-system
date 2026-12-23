"""Prepare v4 media inserts from sidecar items and inline scene generators.

Tasks use type (or engine), target_file (or output_file), and scene_id in a
sidecar. A yt_clip uses url or a package-local source_file, start/end in seconds,
and optional zoom_crop, sepia, overlay and author. A motion_card uses
top_text/bottom_text and optional arrow_delay_ms/bottom_delay_ms.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from map_prerender import GeneratorError, heavy_render_lock
from studio_bridge import write_json

HERE = Path(__file__).resolve().parent
YOUTUBE = HERE.parent
ASSETS = YOUTUBE / "assets"
CACHE = Path("/tmp/yt_work/gen_cache")
MANIFEST = "generator.json"
DONE = "generator.done.json"
RAW = "storyboard.raw.json"
ENGINES = {"yt_clip", "motion_card"}
FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
    Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
)
OVERLAYS = {"none": (0, 0), "light_grain": (.12, 5), "archive": (.18, 8), "wear": (.22, 11)}
YT_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SAFE_MP4 = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,123}\.mp4", re.I)
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
CARD_TEMPLATE = HERE / "motion_card.html"
CARD_BROWSER = HERE / "render_card_browser.mjs"
LOG = logging.getLogger("asset-generator")


def generator_manifest(project_dir: Path) -> Path:
    path = project_dir / MANIFEST
    return path if path.is_file() else project_dir / DONE


def pending_inserts(project_dir: Path, storyboard: dict) -> bool:
    scenes = storyboard.get("scenes")
    return (project_dir / MANIFEST).is_file() or (
        isinstance(scenes, list) and any(isinstance(scene, dict) and "generator" in scene for scene in scenes)
    )


def _load(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError(f"{path.name}: символическая ссылка недопустима.")
    with path.open("rb") as source:
        data = source.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError(f"{path.name}: JSON превышает 2 МиБ.")
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError(f"{path.name}: ожидается JSON-объект.")
    return value


def _scene_id(value) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", value) else "—"


def _engine(task: dict):
    engine, kind = task.get("engine"), task.get("type")
    if engine and kind and engine != kind:
        raise ValueError("Поля engine и type должны совпадать.")
    return engine or kind


def _tasks(project: Path, storyboard: dict, *, refresh: bool) -> list[tuple[str, dict]]:
    manifest = generator_manifest(project)
    tasks = []
    if manifest.is_file():
        data = _load(manifest)
        items, defaults = data.get("items"), data.get("defaults", {})
        if data.get("version", "1.0") != "1.0" or not isinstance(items, list) or not isinstance(defaults, dict):
            raise ValueError("generator.json: ожидаются version 1.0, defaults и items.")
        for task in items:
            if not isinstance(task, dict):
                raise ValueError("generator.json: каждый элемент items должен быть объектом.")
            scene_id = _scene_id(task.get("scene_id"))
            try:
                engine = _engine(task)
                if engine == "remotion_maps":
                    continue
                if engine not in ("yt_clip", "motion_card"):
                    raise ValueError("Поддерживаемые вставки: yt_clip и motion_card.")
                tasks.append((scene_id, {**defaults, **task, "engine": engine}))
            except ValueError as exc:
                raise GeneratorError(scene_id, str(exc)) from exc
    raw = project / RAW
    inline_source = _load(raw) if refresh and raw.is_file() else storyboard
    for scene in inline_source.get("scenes") or ():
        if not isinstance(scene, dict) or "generator" not in scene:
            continue
        scene_id = _scene_id(scene.get("id"))
        task = scene["generator"]
        if not isinstance(task, dict):
            raise GeneratorError(scene_id, "В сцене generator должен быть объектом.")
        if task.get("scene_id", scene_id) != scene_id:
            raise GeneratorError(scene_id, "scene_id генератора должен совпадать с id сцены.")
        tasks.append((scene_id, task))
    return tasks


def _number(value, field, minimum, maximum) -> float:
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{field}: число от {minimum} до {maximum}.")
    return float(value)


def _filename(value, field, *, target=False) -> str:
    if (not isinstance(value, str) or Path(value).name != value or not value or value in {".", ".."}
            or "\\" in value or any(ord(char) < 32 for char in value)):
        raise ValueError(f"{field}: требуется имя файла в корне пакета.")
    if target and (not SAFE_MP4.fullmatch(value) or value.lower() == "rendered.mp4"):
        raise ValueError(f"{field}: требуется имя MP4, доступное для ассета.")
    return value


def _source_url(task: dict) -> str:
    value = task.get("url", task.get("video_id"))
    if not isinstance(value, str):
        raise ValueError("Для yt_clip укажи URL YouTube или video_id.")
    if YT_ID.fullmatch(value):
        video_id = value
    else:
        url = urlsplit(value)
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443):
            raise ValueError("Для yt_clip требуется ссылка HTTPS на видео YouTube.")
        if url.hostname == "youtu.be":
            video_id = url.path[1:]
        elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"} and url.path == "/watch":
            video_id = parse_qs(url.query).get("v", [""])[0]
        elif url.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com"} and url.path.startswith(("/shorts/", "/live/")):
            video_id = url.path.rsplit("/", 1)[-1]
        else:
            raise ValueError("Для yt_clip требуется ссылка на конкретное видео YouTube.")
    if not YT_ID.fullmatch(video_id):
        raise ValueError("Некорректный ID видео YouTube.")
    return f"https://www.youtube.com/watch?v={video_id}"


def _font() -> Path:
    for path in FONT_CANDIDATES:
        if path.is_file():
            return path
    raise ValueError("Не найден системный TTF-шрифт с кириллицей.")


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path:
        return path
    if name == "yt-dlp":
        installed = YOUTUBE / "downloader-bot/.venv/bin/yt-dlp"
        if os.access(installed, os.X_OK):
            return str(installed)
    raise ValueError(f"Не установлен {name}.")


def _hyperframes() -> str | None:
    command = shutil.which("hyperframes")
    if command:
        return command
    shared = Path("/root/Claude/shared-skills/motion-director/node_modules/.bin/hyperframes")
    candidates = [shared, *Path.home().glob(".npm/_npx/*/node_modules/.bin/hyperframes")]
    return next((str(path) for path in candidates if os.access(path, os.X_OK)), None)


def _chromium() -> str | None:
    browser_cache = YOUTUBE / "generators/remotion_maps/node_modules/.remotion"
    installed = sorted(browser_cache.glob("chrome-headless-shell/*/*/*/chrome-headless-shell"), reverse=True)
    paths = [str(path) for path in installed] + [shutil.which("chromium"), shutil.which("google-chrome")]
    return next((path for path in paths if path and os.access(path, os.X_OK)), None)


def _overlay(name: str) -> Path | None:
    if name == "none":
        return None
    for folder in (ASSETS / "overlays", ASSETS / "film_overlays", ASSETS):
        for ext in sorted(VIDEO_EXTS):
            path = folder / (name + ext)
            if path.is_file() and path.resolve().is_relative_to(ASSETS.resolve()):
                return path
    LOG.warning("Плёночный оверлей %s отсутствует в %s. Использую процедурное зерно.", name, ASSETS)
    return None


def _run(args: list[str], folder: Path, *, timeout=240, env=None) -> str:
    with tempfile.TemporaryFile(dir=folder) as output:
        with subprocess.Popen(args, cwd=folder, stdout=output, stderr=subprocess.STDOUT,
                              start_new_session=True, env=env) as process:
            try:
                status = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise ValueError(f"{Path(args[0]).name}: превышено время операции ({timeout} с).") from None
        output.seek(max(0, output.tell() - 16384))
        text = output.read().decode("utf-8", errors="replace")
    if status:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        detail = re.sub(r"https?://[^\s'\"]+", "[адрес источника]", " ".join(lines[-3:]))
        raise ValueError(f"{Path(args[0]).name}: " + (detail[-650:] or f"код {status}"))
    return text


def _config(task: dict, scene: dict, project: Path) -> tuple[dict, Path | None, Path | None]:
    start, end = scene.get("start_ms"), scene.get("end_ms")
    if type(start) is not int or type(end) is not int or not 0 <= start < end or end - start > 180000:
        raise ValueError("Для вставки нужны start_ms и end_ms с длительностью до 180 секунд.")
    frames = max(1, math.floor((end - start) * .03 + .5))
    engine = _engine(task)
    config = {"engine": engine, "frames": frames, "duration_ms": end - start}
    source = overlay = None
    if engine == "yt_clip":
        initial = _number(task.get("start", task.get("start_sec", 0)), "start", 0, 24 * 3600)
        final = _number(task.get("end", task.get("end_sec")), "end", initial, min(initial + 180, 24 * 3600))
        if final - initial < 1 / 30:
            raise ValueError("Фрагмент yt_clip должен длиться хотя бы один кадр.")
        preset = task.get("film_preset", task.get("overlay", "none"))
        author, sepia = task.get("author", ""), task.get("sepia", False)
        if not isinstance(preset, str) or preset not in OVERLAYS:
            raise ValueError("overlay: none, light_grain, archive или wear.")
        if not isinstance(author, str) or len(author) > 160 or type(sepia) is not bool:
            raise ValueError("author: текст до 160 символов. sepia: true/false.")
        if "source_file" in task:
            source = project / _filename(task["source_file"], "source_file")
            if source.is_symlink() or not source.is_file() or source.suffix.lower() not in VIDEO_EXTS:
                raise ValueError("source_file должен быть обычным видеофайлом в корне пакета.")
            digest = _file_hash(source)
            locator = {"source_sha256": digest}
        else:
            locator = {"url": _source_url(task)}
        overlay = _overlay(preset)
        config.update(locator, start=initial, end=final, overlay=preset,
                      zoom_crop=_number(task.get("zoom_crop", 1.15), "zoom_crop", 1, 3),
                      author=" ".join(author.split()), sepia=sepia)
    elif engine == "motion_card":
        if task.get("template", "text_arrow_text") != "text_arrow_text":
            raise ValueError("Для motion_card поддерживается шаблон text_arrow_text.")
        top, bottom = task.get("top_text"), task.get("bottom_text")
        if any(not isinstance(value, str) or not value.strip() or len(value) > 180 for value in (top, bottom)):
            raise ValueError("top_text и bottom_text должны содержать от 1 до 180 символов.")
        ms = frames * 1000 / 30
        arrow = _number(task.get("arrow_delay_ms", min(650, ms * .26)), "arrow_delay_ms", 0, ms)
        bottom_delay = _number(task.get("bottom_delay_ms", max(arrow, min(1400, ms * .6))),
                               "bottom_delay_ms", arrow, ms)
        preset = task.get("film_preset", task.get("overlay", "light_grain"))
        if preset not in ("none", "light_grain", "archive", "wear"):
            raise ValueError("film_preset: none, light_grain, archive или wear.")
        config.update(top_text=top.strip(), bottom_text=bottom.strip(),
                      arrow_delay_ms=arrow, bottom_delay_ms=bottom_delay, film_preset=preset)
    else:
        raise ValueError("Поддерживаемые вставки: yt_clip и motion_card.")
    return config, source, overlay


def _file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _cache_key(config: dict, overlay: Path | None) -> str:
    data = {"task": config, "renderer": _file_hash(Path(__file__))}
    if overlay:
        stat = overlay.stat()
        data["overlay"] = [str(overlay), stat.st_mtime_ns, stat.st_size]
    if config["engine"] == "motion_card":
        data.update(template=_file_hash(CARD_TEMPLATE), browser=_file_hash(CARD_BROWSER), font=_file_hash(_font()))
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


def _download(config: dict, work: Path, ffmpeg: str) -> Path:
    _run([
        _tool("yt-dlp"), "--ignore-config", "--no-playlist", "--no-progress", "--check-formats", "--socket-timeout", "12",
        "--retries", "1", "--fragment-retries", "1", "--extractor-retries", "1", "--js-runtimes", "node",
        "--ffmpeg-location", ffmpeg, "--downloader-args", "ffmpeg_i:-threads 3",
        "--downloader-args", "ffmpeg_o:-threads 3",
        "--download-sections", f"*{config['start']:.6f}-{config['end']:.6f}", "--force-keyframes-at-cuts",
        "-f", "bv[height<=1080]/b[height<=1080]", "-o", "source.%(ext)s", config["url"],
    ], work, timeout=220)
    outputs = [path for path in work.glob("source.*") if path.suffix.lower() in VIDEO_EXTS]
    if len(outputs) != 1 or not outputs[0].stat().st_size:
        raise ValueError("yt-dlp не вернул один видеофайл для указанного отрезка.")
    return outputs[0]


def _encode(ffmpeg: str, source: Path, result: Path, config: dict, work: Path,
            *, section=None, overlay=None) -> None:
    args = [ffmpeg, "-nostdin", "-y", "-v", "error", "-filter_threads", "3",
            "-filter_complex_threads", "3", "-threads", "3", "-i", str(source)]
    duration = config["frames"] / 30
    filters = []
    if section:
        start, end = section
        filters.append(f"trim=start={start:.6f}:duration={min(end - start, duration):.6f}")
    filters.extend(["setpts=PTS-STARTPTS", "fps=30"])
    zoom = config.get("zoom_crop", 1)
    width, height = (2 * math.ceil(size * zoom / 2) for size in (1920, 1080))
    filters += [f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
                "crop=1920:1080", "setsar=1", f"tpad=stop_mode=clone:stop_duration={duration:.6f}",
                f"trim=end_frame={config['frames']}"]
    if config.get("sepia"):
        filters.extend(["format=rgb24", "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131"])
    filters.extend(["scale=out_range=tv", "format=yuv420p"])
    ending = []
    preset = config.get("overlay", "none")
    opacity, grain = OVERLAYS[preset]
    if overlay:
        args.extend(["-stream_loop", "-1", "-threads", "3", "-i", str(overlay)])
    elif grain:
        ending.append(f"noise=alls={grain}:allf=t+u")
    author = config.get("author")
    if author:
        (work / "author.txt").write_text(author, encoding="utf-8")
        shutil.copyfile(_font(), work / "credit.ttf")
        size = max(16, min(31, 1500 // max(1, len(author))))
        ending.append("drawtext=fontfile=credit.ttf:textfile=author.txt:expansion=none:"
                      f"fontcolor=0xF9F4E9:fontsize={size}:shadowcolor=black@0.65:shadowx=2:shadowy=2:"
                      "x=w-tw-72:y=h-th-52")
    if overlay:
        layers = "[1:v]setpts=PTS-STARTPTS,fps=30,scale=1920:1080:out_range=tv,setsar=1,format=yuv420p[grain]"
        blend = f"[base][grain]blend=all_mode=screen:all_opacity={opacity}:shortest=1"
        graph = "[0:v]" + ",".join(filters) + "[base];" + layers + ";" + ",".join([blend, *ending]) + "[out]"
        args.extend(["-filter_complex", graph, "-map", "[out]"])
    else:
        args.extend(["-map", "0:v:0", "-vf", ",".join(filters + ending)])
    args.extend(["-an", "-sn", "-dn", "-frames:v", str(config["frames"]), "-c:v", "libx264",
                 "-preset", "veryfast", "-crf", "18", "-threads", "3", "-pix_fmt", "yuv420p", "-color_range", "tv",
                 "-movflags", "+faststart", str(result)])
    _run(args, work)


def _card_page(config: dict, work: Path) -> Path:
    shutil.copyfile(_font(), work / "card.ttf")
    duration = config["frames"] / 30
    arrow, bottom = config["arrow_delay_ms"], config["bottom_delay_ms"]
    replacements = {
        "TOP_TEXT": html.escape(config["top_text"]), "BOTTOM_TEXT": html.escape(config["bottom_text"]),
        "TOP_SIZE": max(50, min(96, 5300 // len(config["top_text"]))),
        "BOTTOM_SIZE": max(50, min(96, 5300 // len(config["bottom_text"]))),
        "GRAIN_OPACITY": {"none": 0, "light_grain": .085, "archive": .15, "wear": .22}[config["film_preset"]],
        "DURATION": f"{duration:.9f}", "TOP_FADE": min(440, max(1, arrow)),
        "ARROW_DELAY": arrow, "ARROW_DURATION": min(620, max(1, bottom - arrow)),
        "BOTTOM_DELAY": bottom, "BOTTOM_FADE": min(440, max(1, duration * 1000 - bottom)),
    }
    page = work / "index.html"
    page.write_text(re.sub(r"@@([A-Z_]+)@@", lambda match: str(replacements[match[1]]),
                           CARD_TEMPLATE.read_text(encoding="utf-8")), encoding="utf-8")
    return page


def _hyperframes_env(ffmpeg: str, work: Path) -> dict:
    # The producer's internal FFmpeg processes use the same decoder/encoder cap.
    shim = work / "ffmpeg"
    shim.write_text("""#!/usr/bin/python3
import os
import sys
args = sys.argv[1:]
if "-i" in args:
    original = args
    args = ["-filter_threads", "3", "-filter_complex_threads", "3"]
    for arg in original:
        if arg == "-i":
            args.extend(["-threads", "3"])
        args.append(arg)
    if len(original) > 2 and original[-2] != "-i":
        args[-1:-1] = ["-threads", "3"]
binary = os.environ["FACTORY_FFMPEG_BINARY"]
os.execv(binary, [binary, *args])
""", encoding="utf-8")
    shim.chmod(0o700)
    env = {key: value for key, value in os.environ.items() if key not in {"GEMINI_API_KEY", "HEYGEN_API_KEY"}}
    env.update(HYPERFRAMES_NO_TELEMETRY="1", DO_NOT_TRACK="1", HYPERFRAMES_SKIP_SKILLS="1",
               FFMPEG_PATH=str(shim), FACTORY_FFMPEG_BINARY=ffmpeg, PATH=str(work) + os.pathsep + os.environ.get("PATH", ""),
               TMPDIR=str(work))
    return env


def _card(config: dict, result: Path, work: Path, ffmpeg: str) -> None:
    page = _card_page(config, work)
    hyperframes = _hyperframes()
    if hyperframes:
        intermediate = work / "hyperframes.mp4"
        try:
            _run([hyperframes, "render", ".", "--output", str(intermediate), "--fps", "30", "--workers", "1"],
                 work, timeout=360, env=_hyperframes_env(ffmpeg, work))
            _encode(ffmpeg, intermediate, result, config, work)
            LOG.info("Карточка motion_card отрендерена в HyperFrames.")
            return
        except ValueError as exc:
            LOG.warning("HyperFrames не собрал карточку: %s. Пробую локальный Chromium.", exc)
    browser = _chromium()
    if not browser:
        raise ValueError("Для motion_card нужен установленный HyperFrames или Chromium из Remotion.")
    LOG.info("Карточка motion_card рендерится через Chromium из Remotion.")
    _run([_tool("node"), str(CARD_BROWSER), browser, str(page), str(result),
          str(config["frames"]), ffmpeg], work, timeout=360)


def _check_output(path: Path, frames: int, work: Path) -> None:
    probe = _run([_tool("ffprobe"), "-v", "error", "-show_streams", "-of", "json", str(path)], work)
    streams = json.loads(probe)["streams"]
    fields = ("codec_name", "width", "height", "pix_fmt", "r_frame_rate", "nb_frames")
    if len(streams) != 1 or tuple(streams[0].get(key) for key in fields) != (
            "h264", 1920, 1080, "yuv420p", "30/1", str(frames)):
        raise ValueError("Готовая вставка не соответствует 1920×1080, H.264, yuv420p, 30 fps и заданной длине.")


def _cached(config: dict, source: Path | None, overlay: Path | None) -> Path:
    key = _cache_key(config, overlay)
    CACHE.mkdir(parents=True, exist_ok=True)
    output = CACHE / f"{key}.mp4"
    if output.is_file() and output.stat().st_size:
        return output
    with heavy_render_lock():
        if output.is_file() and output.stat().st_size:
            return output
        with tempfile.TemporaryDirectory(prefix=".insert-", dir=CACHE) as folder:
            work = Path(folder)
            result = work / "insert.mp4"
            ffmpeg = _tool("ffmpeg")
            if config["engine"] == "motion_card":
                _card(config, result, work, ffmpeg)
            else:
                media = source or _download(config, work, ffmpeg)
                offset = config["start"] if source else 0
                _encode(ffmpeg, media, result, config, work,
                        section=(offset, offset + config["end"] - config["start"]), overlay=overlay)
            _check_output(result, config["frames"], work)
            result.replace(output)
    return output


PREVIEW_FIELDS = {
    "yt_clip": {"url", "start", "end", "zoom_crop", "sepia", "film_preset", "author", "duration_ms"},
    "motion_card": {"template", "top_text", "bottom_text", "arrow_delay_ms", "bottom_delay_ms",
                    "film_preset", "duration_ms"},
}


def preview_config(engine: str, raw: dict) -> tuple[dict, Path | None]:
    if engine not in PREVIEW_FIELDS or not isinstance(raw, dict) or set(raw) - PREVIEW_FIELDS[engine]:
        raise ValueError("Некорректные параметры вставки.")
    config, _, overlay = _config({**raw, "engine": engine}, {"start_ms": 0, "end_ms": raw.get("duration_ms")}, HERE)
    return config, overlay


def preview_cache_key(config: dict, overlay: Path | None) -> str:
    return _cache_key(config, overlay)


def cached_preview(key: str) -> Path | None:
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        return None
    path = CACHE / f"{key}.mp4"
    return path if not path.is_symlink() and path.is_file() and path.stat().st_size else None


def render_preview(config: dict, overlay: Path | None) -> Path:
    return _cached(config, None, overlay)


def _copy_atomic(source: Path, target: Path) -> None:
    with tempfile.NamedTemporaryFile(prefix=".insert-", dir=target.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        shutil.copyfile(source, temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def prerender_assets(project_dir: Path, *, refresh=False, supplied_assets: Path | None = None) -> bool:
    """Materialize media, save the original storyboard, then write a strict v4 plan."""
    project_dir = project_dir.resolve(strict=True)
    plan = project_dir / "storyboard.json"
    if not plan.is_file():
        return False
    try:
        storyboard = _load(plan)
        tasks = _tasks(project_dir, storyboard, refresh=refresh)
    except GeneratorError:
        raise
    except (ValueError, OSError) as exc:
        if not generator_manifest(project_dir).is_file() and not refresh:
            return False  # The strict compiler reports malformed regular storyboards.
        raise GeneratorError("—", str(exc)) from exc
    if not tasks:
        return False
    scenes = storyboard.get("scenes")
    if not isinstance(scenes, list):
        raise GeneratorError("—", "В storyboard.json отсутствует массив scenes.")
    assigned, targets = set(), set()
    changed = False
    for scene_id, task in tasks:
        try:
            matching = [scene for scene in scenes if isinstance(scene, dict) and scene.get("id") == scene_id]
            if len(matching) != 1 or scene_id in assigned or scene_id == "—":
                raise ValueError("Вставка должна однозначно указывать на одну сцену.")
            scene = matching[0]
            filename = _filename(task.get("target_file", task.get("output_file", scene.get("file"))),
                                 "target_file", target=True)
            if filename.lower() in targets or any(
                other is not scene and isinstance(other, dict) and str(other.get("file", "")).lower() == filename.lower()
                for other in scenes
            ):
                raise ValueError("target_file уже занят другой сценой.")
            target = project_dir / filename
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError("target_file должен быть обычным файлом внутри пакета.")
            if _engine(task) not in ("yt_clip", "motion_card"):
                raise ValueError("Поддерживаемые вставки: yt_clip и motion_card.")
            if task.get("source_file") == filename:
                raise ValueError("source_file и target_file должны быть разными файлами.")
            supplied = supplied_assets is None or (supplied_assets / filename).is_file()
            if not (target.is_file() and target.stat().st_size and (not refresh or supplied)):
                config, source, overlay = _config(task, scene, project_dir)
                _copy_atomic(_cached(config, source, overlay), target)
            assigned.add(scene_id)
            targets.add(filename.lower())
            changed |= scene.get("file") != filename or "generator" in scene
            scene["file"] = filename
            scene.pop("generator", None)
        except (OSError, ValueError, TypeError) as exc:
            raise GeneratorError(scene_id, str(exc)) from exc
    if changed:
        raw = project_dir / RAW
        if not raw.exists():
            _copy_atomic(plan, raw)
        write_json(plan, storyboard)
    return True


def finalize_generator_manifest(project_dir: Path) -> None:
    """Archive the sidecar after all of its engines prepared their media."""
    manifest = project_dir / MANIFEST
    if manifest.is_file():
        manifest.replace(project_dir / DONE)

