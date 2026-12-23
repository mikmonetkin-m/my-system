"""Validate Studio map manifests and share a serial, content-addressed render cache."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "generators"
TEMPLATE = ROOT / "remotion_maps"
CACHE = ROOT / "cache"
MANIFEST = "generator.json"
MAX_ITEMS = 120
KEY_PATTERN = r"[a-f0-9]{32}"
COLORS = {"bg_hex": "#0F172A", "accent_hex": "#FFC36D", "text_hex": "#F9F4E9"}
CONFIG_FIELDS = set(COLORS) | {"mode", "points", "duration_ms", "line_style", "zoom_level", "radius_km"}


class GeneratorError(ValueError):
    def __init__(self, scene_id: str, reason: str):
        super().__init__(reason)
        self.scene_id = scene_id


def _bounded(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def normalize_config(raw: dict) -> dict:
    if not isinstance(raw, dict) or set(raw) - CONFIG_FIELDS:
        raise ValueError("Неизвестные параметры карты.")
    mode = raw.get("mode")
    points = raw.get("points")
    duration = raw.get("duration_ms")
    if mode not in ("focus", "route"):
        raise ValueError("mode должен быть route или focus.")
    if type(duration) is not int or not 33 <= duration <= 120000:
        raise ValueError("duration_ms должен быть целым числом от 33 до 120000.")
    if not isinstance(points, list) or not (len(points) == 1 if mode == "focus" else 2 <= len(points) <= 24):
        raise ValueError("Для focus нужна одна точка, для route — от двух до 24.")
    clean_points = []
    for point in points:
        if not isinstance(point, dict) or set(point) - {"label", "lat", "lon"}:
            raise ValueError("Точка должна содержать label, lat и lon.")
        label, lat, lon = point.get("label", ""), point.get("lat"), point.get("lon")
        if not isinstance(label, str) or len(label) > 80 or not _bounded(lat, -90, 90) or not _bounded(lon, -180, 180):
            raise ValueError("Укажи подпись до 80 символов и допустимые lat/lon.")
        clean_points.append({"label": label.strip(), "lat": float(lat), "lon": float(lon)})
    config = {"mode": mode, "duration_ms": duration, "points": clean_points}
    for name, default in COLORS.items():
        value = raw.get(name, default)
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"{name}: ожидается цвет в формате #RRGGBB.")
        config[name] = value.upper()
    if mode == "focus":
        for name, default, bound in (("zoom_level", 5, 10), ("radius_km", 100, 3000)):
            value = raw.get(name, default)
            if not _bounded(value, 1, bound):
                raise ValueError(f"{name}: допустимый диапазон от 1 до {bound}.")
            config[name] = float(value)
    else:
        style = raw.get("line_style", "solid")
        if style not in ("solid", "hypothesis_dashed"):
            raise ValueError("line_style должен быть solid или hypothesis_dashed.")
        config["line_style"] = style
    return config


def _read_object(path: Path, limit: int) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"{path.name}: файл слишком большой.")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: ожидается JSON-объект.")
    return data


def project_maps(project_dir: Path):
    manifest = project_dir / MANIFEST
    if not manifest.is_file():
        manifest = project_dir / "generator.done.json"
    if not manifest.is_file():
        return []
    try:
        document = _read_object(manifest, 1024 * 1024)
        storyboard = _read_object(project_dir / "storyboard.json", 2 * 1024 * 1024)
        source_path = project_dir / "storyboard.source.json"
        source = _read_object(source_path, 2 * 1024 * 1024) if source_path.is_file() else storyboard
        defaults = document.get("defaults", {})
        items = document.get("items")
        scenes = storyboard.get("scenes")
        transition_ms = storyboard.get("transition_ms", 400)
        if not isinstance(items, list):
            raise ValueError("Ожидается generator.json со списком items.")
        inserts = ("yt_clip", "motion_card")
        mixed = any(isinstance(item, dict) and item.get("engine", item.get("type")) in inserts for item in items)
        items = [item for item in items
                 if not isinstance(item, dict) or item.get("engine", item.get("type")) not in inserts]
        if not items:
            return []
        if document.get("version") != "1.0" or len(items) > MAX_ITEMS:
            raise ValueError("Ожидается generator.json версии 1.0 со списком items.")
        if not isinstance(defaults, dict) or (not mixed and set(defaults) - CONFIG_FIELDS):
            raise ValueError("defaults содержит неизвестные параметры.")
        defaults = {key: value for key, value in defaults.items() if key in CONFIG_FIELDS}
        source_scenes = source.get("scenes")
        if (not isinstance(scenes, list) or not isinstance(source_scenes, list)
                or type(transition_ms) is not int or transition_ms not in (400, 500)):
            raise ValueError("Проверь scenes и transition_ms в storyboard.json.")
    except (ValueError, OSError) as exc:
        raise GeneratorError("—", str(exc)) from exc

    by_id = {scene["id"]: (index, scene) for index, scene in enumerate(scenes)
             if isinstance(scene, dict) and isinstance(scene.get("id"), str)}
    source_by_id = {scene["id"]: scene for scene in source_scenes
                    if isinstance(scene, dict) and isinstance(scene.get("id"), str)}
    seen = set()
    maps = []
    for item in items:
        raw_id = item.get("scene_id") if isinstance(item, dict) else None
        scene_id = raw_id if isinstance(raw_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,96}", raw_id) else "—"
        try:
            if not isinstance(item, dict) or item.get("engine") != "remotion_maps":
                raise ValueError("Ожидается engine remotion_maps.")
            if scene_id not in by_id or scene_id in seen:
                raise ValueError("scene_id должен однозначно указывать на сцену.")
            seen.add(scene_id)
            index, scene = by_id[scene_id]
            filename = item.get("output_file")
            if (not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}\.mp4", filename)
                    or filename == "rendered.mp4" or scene.get("file") != filename):
                raise ValueError("output_file должен совпадать с именем MP4 в поле file сцены.")
            if any(isinstance(other, dict) and other.get("file") == filename
                   for i, other in enumerate(scenes) if i != index):
                raise ValueError("Файл карты должен принадлежать одной сцене.")
            if set(item) - CONFIG_FIELDS - {"engine", "scene_id", "output_file", "tail_ms", "transition"}:
                raise ValueError("В элементе карты есть неизвестные поля.")
            start, end = scene.get("start_ms"), scene.get("end_ms")
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                raise ValueError("Для карты нужны start_ms и end_ms сцены.")
            # xfade consumes the outgoing clip's extra frames at the next scene's start.
            next_scene = scenes[index + 1] if index + 1 < len(scenes) else None
            transition = next_scene.get("transition") if isinstance(next_scene, dict) else "cut"
            tail = transition_ms if transition != "cut" else 0
            if "transition" in item and item["transition"] != transition:
                raise ValueError("transition карты должен совпадать с переходом в следующую сцену.")
            if "tail_ms" in item and (type(item["tail_ms"]) is not int or item["tail_ms"] != tail):
                raise ValueError(f"Для этого перехода требуется tail_ms = {tail}.")
            original = source_by_id.get(scene_id, scene)
            original_start, original_end = original.get("start_ms"), original.get("end_ms")
            if type(original_start) is not int or type(original_end) is not int or not 0 <= original_start < original_end:
                raise ValueError("Не читаются исходные тайминги карты.")
            original_duration = original_end - original_start
            duration = item.get("duration_ms", original_duration)
            total = end - start + tail
            if type(duration) is not int or duration not in (original_duration, original_duration + tail):
                raise ValueError(f"duration_ms карты должен быть {original_duration} или {original_duration + tail} с хвостом.")
            params = {**defaults, **{key: item[key] for key in CONFIG_FIELDS if key in item}, "duration_ms": total}
            out = project_dir / filename
            if out.is_symlink() or (out.exists() and not out.is_file()):
                raise ValueError("Путь карты должен быть обычным файлом внутри пакета.")
            maps.append((scene_id, out, normalize_config(params)))
        except ValueError as exc:
            raise GeneratorError(scene_id, str(exc)) from exc
    return maps


def cache_key(config: dict) -> str:
    canonical = json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    digest = hashlib.md5(canonical.encode(), usedforsecurity=False)
    for name in ("render_map.mjs", "index.jsx", "package-lock.json", "public/ne_countries.geojson"):
        digest.update(hashlib.sha256((TEMPLATE / name).read_bytes()).digest())
    return digest.hexdigest()


def cached_file(key: str) -> Path | None:
    if not re.fullmatch(KEY_PATTERN, key):
        return None
    path = CACHE / f"{key}.mp4"
    return path if path.is_file() and path.stat().st_size > 0 else None


@contextmanager
def heavy_render_lock():
    CACHE.mkdir(parents=True, exist_ok=True)
    with (CACHE / ".render.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def render_cached(config: dict) -> Path:
    key = cache_key(config)
    existing = cached_file(key)
    if existing:
        return existing
    with heavy_render_lock():
        existing = cached_file(key)
        if existing:
            return existing
        with tempfile.TemporaryDirectory(prefix=".map-", dir=CACHE) as temporary:
            work = Path(temporary)
            config_path = work / "config.json"
            config_path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            clip = work / "clip.mp4"
            with (work / "render.log").open("w+", encoding="utf-8") as log:
                proc = subprocess.Popen(
                    ["node", str(TEMPLATE / "render_map.mjs"), "--config", str(config_path), "--out", str(clip)],
                    cwd=TEMPLATE, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                )
                try:
                    status = proc.wait(timeout=900)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    raise ValueError("Remotion не завершил рендер за 15 минут.") from None
                if status or not clip.is_file() or not clip.stat().st_size:
                    log.seek(0)
                    errors = log.read()
                    detail = [line.strip() for line in errors.splitlines() if line.strip()]
                    raise ValueError(" ".join(detail[-3:])[-500:] or f"Remotion завершился с кодом {status}.")
            output = CACHE / f"{key}.mp4"
            clip.replace(output)
            return output


def prerender_generators(project_dir: Path, *, refresh: set[str] | None = None) -> None:
    for scene_id, output, config in project_maps(project_dir):
        if output.is_file() and (refresh is None or scene_id not in refresh):
            continue
        try:
            clip = render_cached(config)
            with tempfile.NamedTemporaryFile(prefix=".generator-", dir=project_dir, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                shutil.copyfile(clip, temporary)
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            raise GeneratorError(scene_id, str(exc)) from exc

