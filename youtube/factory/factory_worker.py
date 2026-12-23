#!/usr/bin/env python3
"""Автономный воркер видео-завода YouTube («Тёмная сторона смысла»).

Пайплайн:
1. Мониторит WebDAV Яндекс.Диска /YouTube_Inbox/<project_name>/ на наличие _READY.txt (FIFO).
2. Скачивает проект в изолированную папку /tmp/yt_work/<project_name>/.
3. Если нет slots.json — выравнивает voice.mp3 через faster-whisper (word_timestamps=True)
   и строит слоты (3.0–4.5с в первые 15с ролика, 4.5–6.5с далее).
4. Рендерит 1920x1080 @ 60fps:
   - пре-кроп crop=iw*0.90:ih*0.90:0:0 (кроме portrait-режима с boxblur=30:5);
   - суперсэмплинг scale=7680:4320:flags=bicubic;
   - плавные xfade (0.38с);
   - киношные титры в нижней левой трети с вертикальной линией #F59E0B@0.90.
5. Загружает <project_name>.mp4 в /YouTube_Ready/, отправляет в Telegram (sendVideo при <=48 МБ,
   иначе sendMessage со ссылкой и параметрами), удаляет /YouTube_Inbox/<project_name>/
   и зачищает /tmp/yt_work/<project_name>/.
"""
from __future__ import annotations

import json
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import requests

import audio_mixer
import thumb_gen

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("yt-factory")

FACTORY_DIR = Path(__file__).resolve().parent
WORK_ROOT = Path("/tmp/yt_work")
WEBDAV_INBOX = "/YouTube_Inbox"
WEBDAV_READY = "/YouTube_Ready"
WEBDAV_REVIEW = "/YouTube_Review"
POLL_INTERVAL = 20
XFADE_DUR = 0.38
TG_MAX_BYTES = 48 * 1024 * 1024

WHISPER_PYTHON = os.environ.get(
    "WHISPER_PYTHON",
    "/root/.hermes/installs/8a4017c4cabfe15f/environments/"
    "0f55c257012a4cba81d35324193ee65f/venv/bin/python",
)
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")

MEDIA_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".jpg", ".jpeg", ".png", ".webp"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".opus"}

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/montserrat/Montserrat-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

WHISPER_INLINE_SCRIPT = r"""
import json, os, sys
from faster_whisper import WhisperModel

audio_path = sys.argv[1]
model_name = sys.argv[2]
language = (sys.argv[3] or None) if len(sys.argv) > 3 else None
model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
segments, info = model.transcribe(
    audio_path,
    language=language,
    word_timestamps=True,
    vad_filter=True,
    beam_size=1,
)
words = []
for seg in segments:
    if seg.words:
        for w in seg.words:
            words.append({"start": float(w.start), "end": float(w.end), "word": w.word})
    else:
        words.append({"start": float(seg.start), "end": float(seg.end), "word": seg.text})
print(json.dumps({"language": info.language, "duration": float(info.duration), "words": words}, ensure_ascii=False))
"""


def _load_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip("\"'")
    return data


def load_config() -> dict[str, str]:
    merged: dict[str, str] = {}
    for p in [
        Path("/root/Claude/agents/video/reels_factory/.env"),
        Path("/root/Claude/youtube/downloader-bot/.env"),
        FACTORY_DIR / ".env",
    ]:
        merged.update(_load_env_file(p))
    for k, v in os.environ.items():
        if v:
            merged[k] = v

    tg_token = merged.get("TG_BOT_TOKEN") or merged.get("BOT_TOKEN", "")
    tg_chat = merged.get("TG_CHAT_ID") or merged.get("OWNER_ID", "")
    if not tg_chat and merged.get("ALLOWED_IDS"):
        ids = re.findall(r"\d+", merged["ALLOWED_IDS"])
        if ids:
            tg_chat = ids[0]

    return {
        "YANDEX_WEBDAV_URL": merged.get("YANDEX_WEBDAV_URL", "https://webdav.yandex.ru").rstrip("/"),
        "YANDEX_LOGIN": merged.get("YANDEX_LOGIN", ""),
        "YANDEX_APP_PASSWORD": merged.get("YANDEX_APP_PASSWORD", ""),
        "YANDEX_OAUTH_TOKEN": merged.get("YANDEX_OAUTH_TOKEN", ""),
        "TG_BOT_TOKEN": tg_token,
        "TG_CHAT_ID": tg_chat,
        "STORAGE_BACKEND": merged.get("STORAGE_BACKEND", "gdrive"),
        "YT_FACTORY_VISION_ADAPTER": merged.get("YT_FACTORY_VISION_ADAPTER", "ollama"),
        "YT_FACTORY_VISION_MODEL": merged.get("YT_FACTORY_VISION_MODEL", ""),
        "GDRIVE_ROOT_FOLDER_ID": merged.get("GDRIVE_ROOT_FOLDER_ID", ""),
        "GDRIVE_KEY_PATH": merged.get("GDRIVE_KEY_PATH", "/root/Claude/youtube/factory/gdrive_key.json"),
    }


def natural_key(name: str) -> list[Any]:
    return [int(c) if c.isdigit() else c.lower() for c in re.split(r"(\d+)", name)]


def pick_font() -> str:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


class WebDAVClient:
    def __init__(self, base_url: str, login: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.auth = (login, password)

    def _url(self, remote_path: str) -> str:
        clean = "/" + remote_path.lstrip("/")
        encoded = urllib.parse.quote(clean, safe="/")
        return f"{self.base_url}{encoded}"

    def ensure_dir(self, remote_path: str) -> None:
        r = self.session.request("MKCOL", self._url(remote_path), timeout=20)
        if r.status_code not in (200, 201, 204, 405):
            r.raise_for_status()

    def propfind(self, remote_path: str, depth: int = 1) -> list[dict[str, Any]]:
        r = self.session.request(
            "PROPFIND",
            self._url(remote_path),
            headers={"Depth": str(depth)},
            timeout=30,
        )
        if r.status_code == 404:
            return []
        r.raise_for_status()

        ns = {"d": "DAV:"}
        root = ET.fromstring(r.content)
        items: list[dict[str, Any]] = []
        target_norm = "/" + remote_path.strip("/")

        for resp in root.findall("d:response", ns):
            href_el = resp.find("d:href", ns)
            if href_el is None or not href_el.text:
                continue
            href = urllib.parse.unquote(href_el.text)
            href_norm = "/" + href.strip("/")
            if href_norm == target_norm or (target_norm == "/" and href_norm == "/"):
                continue

            prop = resp.find(".//d:prop", ns)
            is_dir = prop is not None and prop.find("d:resourcetype/d:collection", ns) is not None
            lm_el = prop.find("d:getlastmodified", ns) if prop is not None else None
            ts = 0.0
            if lm_el is not None and lm_el.text:
                try:
                    ts = parsedate_to_datetime(lm_el.text).timestamp()
                except Exception:
                    ts = 0.0
            size_el = prop.find("d:getcontentlength", ns) if prop is not None else None
            size = int(size_el.text) if size_el is not None and size_el.text and size_el.text.isdigit() else 0
            items.append({
                "path": href_norm,
                "name": Path(href_norm).name,
                "is_dir": is_dir,
                "mtime": ts,
                "size": size,
            })
        return items

    def download_tree(self, remote_dir: str, local_dir: Path) -> None:
        local_dir.mkdir(parents=True, exist_ok=True)
        for item in self.propfind(remote_dir, depth=1):
            dst = local_dir / item["name"]
            if item["is_dir"]:
                self.download_tree(item["path"], dst)
            else:
                with self.session.get(self._url(item["path"]), stream=True, timeout=120) as r:
                    r.raise_for_status()
                    with dst.open("wb") as f:
                        for chunk in r.iter_content(chunk_size=1024 * 256):
                            if chunk:
                                f.write(chunk)

    def upload_file(self, local_file: Path, remote_path: str, oauth_token: str = "") -> None:
        if oauth_token:
            headers = {"Authorization": f"OAuth {oauth_token}"}
            for attempt in range(1, 4):
                try:
                    meta = requests.get(
                        "https://cloud-api.yandex.net/v1/disk/resources/upload",
                        params={"path": remote_path, "overwrite": "true"},
                        headers=headers,
                        timeout=30,
                    )
                    meta.raise_for_status()
                    href = meta.json()["href"]
                    with local_file.open("rb") as f:
                        r = requests.put(href, data=f, timeout=(30, 1200))
                        r.raise_for_status()
                    return
                except Exception as exc:
                    log.warning("Ошибка REST-загрузки %s (попытка %d/3): %s", remote_path, attempt, exc)
                    if attempt < 3:
                        time.sleep(5)
            raise RuntimeError(f"Не удалось загрузить {remote_path} через REST API после 3 попыток")

        # Fallback: curl -T по WebDAV (надёжнее Python requests для длинных PUT)
        login, pwd = self.session.auth
        url = self._url(remote_path)
        for attempt in range(1, 4):
            res = subprocess.run(
                ["curl", "-fsS", "-u", f"{login}:{pwd}", "-T", str(local_file), "--max-time", "1200", url],
                capture_output=True, text=True,
            )
            if res.returncode == 0:
                return
            log.warning("Ошибка curl-загрузки %s (попытка %d/3): %s", remote_path, attempt, res.stderr.strip())
            if attempt < 3:
                time.sleep(5)
        raise RuntimeError(f"Не удалось загрузить {remote_path} через curl: {res.stderr.strip()}")

    def move(self, src_path: str, dst_path: str) -> None:
        r = self.session.request(
            "MOVE",
            self._url(src_path),
            headers={"Destination": self._url(dst_path), "Overwrite": "T"},
            timeout=120,
        )
        if r.status_code not in (200, 201, 204):
            r.raise_for_status()

    def delete(self, remote_path: str) -> None:
        r = self.session.delete(self._url(remote_path), timeout=60)
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()


def ffprobe_json(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,duration",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def get_audio_duration(path: Path) -> float:
    info = ffprobe_json(path)
    dur = info.get("format", {}).get("duration")
    if dur:
        return float(dur)
    for st in info.get("streams", []):
        if st.get("duration"):
            return float(st["duration"])
    raise RuntimeError(f"Не удалось определить длительность аудио: {path}")


def get_media_dims(path: Path) -> tuple[int, int, float]:
    info = ffprobe_json(path)
    dur = float(info.get("format", {}).get("duration") or 0.0)
    for st in info.get("streams", []):
        if st.get("codec_type") == "video":
            w = int(st.get("width") or 1920)
            h = int(st.get("height") or 1080)
            sdur = float(st.get("duration") or dur or 0.0)
            return w, h, sdur
    return 1920, 1080, dur


def run_whisper_timestamps(voice_path: Path, *, language: str | None = None,
                           model: str | None = None, lock_held: bool = False) -> list[dict[str, Any]]:
    from contextlib import nullcontext

    with nullcontext() if lock_held else heavy_render_lock():
        log.info("Запуск faster-whisper (word_timestamps=True) на %s", voice_path.name)
        res = subprocess.run(
            [WHISPER_PYTHON, "-", str(voice_path), model or WHISPER_MODEL, language or ""],
            input=WHISPER_INLINE_SCRIPT,
            capture_output=True,
            text=True,
            timeout=600,
        )
    if res.returncode != 0:
        raise RuntimeError(f"Ошибка faster-whisper: {res.stderr.strip()}")
    payload = json.loads(res.stdout.strip().splitlines()[-1])
    return payload.get("words", [])


def build_slots_from_whisper(
    voice_path: Path,
    media_files: list[Path],
    audio_dur: float,
    work_dir: Path,
) -> list[dict[str, Any]]:
    words = run_whisper_timestamps(voice_path)
    word_ends = sorted({round(float(w["end"]), 3) for w in words if 0.0 < float(w["end"]) < audio_dur})

    cuts: list[tuple[float, float]] = []
    t = 0.0
    while t < audio_dur - 0.1:
        if t < 15.0:
            # Первые 15 сек: 4 быстрых слота по 3.5–4.0 сек
            min_d, target_d, max_d = 3.5, 3.75, 4.0
        else:
            min_d, target_d, max_d = 4.5, 5.5, 6.5

        rem = audio_dur - t
        if rem <= max_d:
            if rem < min_d and cuts:
                prev_s, _ = cuts[-1]
                cuts[-1] = (prev_s, round(audio_dur, 3))
            else:
                cuts.append((round(t, 3), round(audio_dur, 3)))
            break

        candidates = [we for we in word_ends if (t + min_d) <= we <= (t + max_d)]
        if candidates:
            next_t = min(candidates, key=lambda we: abs((we - t) - target_d))
        else:
            next_t = round(t + target_d, 3)

        cuts.append((round(t, 3), round(next_t, 3)))
        t = next_t

    slots: list[dict[str, Any]] = []
    for idx, (s, e) in enumerate(cuts):
        m = media_files[idx % len(media_files)]
        w, h, _ = get_media_dims(m)
        mode = "portrait" if h > w else "landscape"
        slots.append({
            "media": str(m.relative_to(work_dir)),
            "start": s,
            "end": e,
            "mode": mode,
            "is_hook": s < 15.0,
        })
    return slots


def find_project_assets(work_dir: Path) -> tuple[Path, Path | None, list[Path]]:
    voice: Path | None = None
    music: Path | None = None
    media: list[Path] = []

    for p in sorted(work_dir.rglob("*"), key=lambda x: natural_key(x.name)):
        if not p.is_file():
            continue
        low = p.name.lower()
        ext = p.suffix.lower()
        if low.startswith("voice") and ext in AUDIO_EXTS:
            voice = p
        elif low.startswith("music") and ext in AUDIO_EXTS:
            music = p
        elif ext in MEDIA_EXTS and not low.startswith("output"):
            media.append(p)

    if voice is None:
        audio_candidates = [
            p for p in sorted(work_dir.rglob("*"), key=lambda x: natural_key(x.name))
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS and not p.name.lower().startswith("music")
        ]
        if audio_candidates:
            voice = audio_candidates[0]

    if voice is None:
        raise FileNotFoundError("В проекте не найден voice.mp3 (или другой аудиофайл озвучки)")
    if not media:
        raise FileNotFoundError("В проекте не найдены визуальные медиафайлы (видео/изображения)")
    return voice, music, media


def parse_titles(work_dir: Path, project_name: str, audio_dur: float, raw_slots_obj: Any) -> list[dict[str, Any]]:
    titles: list[dict[str, Any]] = []
    if isinstance(raw_slots_obj, dict) and isinstance(raw_slots_obj.get("titles"), list):
        titles = raw_slots_obj["titles"]
    elif (work_dir / "titles.json").is_file():
        titles = json.loads((work_dir / "titles.json").read_text(encoding="utf-8"))
    elif (work_dir / "title.txt").is_file():
        lines = [ln.strip() for ln in (work_dir / "title.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            titles = [{
                "title": lines[0],
                "subtitle": lines[1] if len(lines) > 1 else "",
                "start": 0.6,
                "end": min(4.8, max(2.5, audio_dur - 0.5)),
            }]
    else:
        clean_title = project_name.replace("_", " ").strip()
        if clean_title:
            titles = [{
                "title": clean_title,
                "subtitle": "Тёмная сторона смысла",
                "start": 0.6,
                "end": min(4.6, max(2.2, audio_dur - 0.5)),
            }]
    return titles


def render_project(
    work_dir: Path,
    project_name: str,
    voice_path: Path,
    music_path: Path | None,
    slots: list[dict[str, Any]],
    titles: list[dict[str, Any]],
    audio_dur: float,
    render_mode: str = "draft",
) -> Path:
    out_mp4 = work_dir / f"{project_name}.mp4"
    font_path = pick_font()
    cmd: list[str] = ["ffmpeg", "-y"]
    filter_parts: list[str] = []

    n_slots = len(slots)
    for idx, slot in enumerate(slots):
        media_path = work_dir / slot["media"]
        if not media_path.is_file():
            raise FileNotFoundError(f"Медиафайл слота не найден: {slot['media']}")

        slot_dur = max(0.5, float(slot["end"]) - float(slot["start"]))
        render_dur = slot_dur + (XFADE_DUR if idx < n_slots - 1 else 0.0)
        is_image = media_path.suffix.lower() in IMAGE_EXTS

        if is_image:
            cmd.extend(["-loop", "1", "-t", f"{render_dur:.3f}", "-i", str(media_path)])
        else:
            cmd.extend(["-stream_loop", "-1", "-t", f"{render_dur:.3f}", "-i", str(media_path)])

        w, h, _ = get_media_dims(media_path)
        mode = slot.get("mode") or ("portrait" if h > w else "landscape")

        if mode == "portrait":
            filter_parts.append(
                f"[{idx}:v]split=2[bg{idx}][fg{idx}];"
                f"[bg{idx}]scale=1920:1080:force_original_aspect_ratio=increase,"
                f"crop=1920:1080,boxblur=30:5,setsar=1[bgb{idx}];"
                f"[fg{idx}]scale=-2:1080,setsar=1[fgs{idx}];"
                f"[bgb{idx}][fgs{idx}]overlay=(W-w)/2:(H-h)/2,"
                f"fps=60,format=yuv420p,setsar=1,setpts=PTS-STARTPTS[v{idx}]"
            )
        else:
            filter_parts.append(
                f"[{idx}:v]crop=iw*0.90:ih*0.90:0:0,"
                f"scale=3840:2160:flags=bilinear,"
                f"scale=1920:1080:flags=lanczos,"
                f"fps=60,format=yuv420p,setsar=1,setpts=PTS-STARTPTS[v{idx}]"
            )

    voice_idx = n_slots
    cmd.extend(["-i", str(voice_path)])


    # Плавные xfade (0.38с)
    if n_slots == 1:
        last_v = "v0"
    else:
        cum_dur = 0.0
        prev_label = "v0"
        for i in range(n_slots - 1):
            cum_dur += max(0.5, float(slots[i]["end"]) - float(slots[i]["start"]))
            out_label = f"xf{i}"
            filter_parts.append(
                f"[{prev_label}][v{i + 1}]xfade=transition=fade:duration={XFADE_DUR:.2f}:offset={cum_dur:.3f}[{out_label}]"
            )
            prev_label = out_label
        last_v = prev_label

    # Киношные титры в нижней левой трети с вертикальной линией #F59E0B@0.90
    if titles:
        cur = last_v
        for t_idx, t_item in enumerate(titles):
            t_start = float(t_item.get("start", 0.6))
            t_end = float(t_item.get("end", min(4.8, audio_dur)))
            main_txt = str(t_item.get("title", "")).strip()
            sub_txt = str(t_item.get("subtitle", "")).strip()
            if not main_txt:
                continue

            main_file = work_dir / f"_title_{t_idx}.txt"
            main_file.write_text(main_txt, encoding="utf-8")
            next_lbl = f"tit{t_idx}"

            chain = (
                f"[{cur}]drawbox=x=96:y=780:w=6:h=130:color=#F59E0B@0.90:t=fill:"
                f"enable='between(t,{t_start:.2f},{t_end:.2f})',"
                f"drawtext=fontfile={font_path}:textfile={main_file}:"
                f"fontsize=44:fontcolor=white:x=122:y=792:"
                f"shadowcolor=black@0.75:shadowx=2:shadowy=2:"
                f"enable='between(t,{t_start:.2f},{t_end:.2f})'"
            )
            if sub_txt:
                sub_file = work_dir / f"_subtitle_{t_idx}.txt"
                sub_file.write_text(sub_txt, encoding="utf-8")
                chain += (
                    f",drawtext=fontfile={font_path}:textfile={sub_file}:"
                    f"fontsize=26:fontcolor=#E5E7EB@0.90:x=122:y=852:"
                    f"shadowcolor=black@0.75:shadowx=1:shadowy=1:"
                    f"enable='between(t,{t_start:.2f},{t_end:.2f})'"
                )
            filter_parts.append(f"{chain}[{next_lbl}]")
            cur = next_lbl
        last_v = cur

    # Оверлеи из manifest.json / slots.json (прозрачные PNG/WebM yuva420p)
    overlays_dir = Path("/root/Claude/youtube/assets/overlays")
    impact_times: list[float] = [0.0]  # Обязательный акцент на старте (0:00)
    next_in_idx = voice_idx + 1
    for idx, slot in enumerate(slots):
        ov_name = str(slot.get("overlay") or "").strip()
        if not ov_name:
            continue
        ov_start = float(slot.get("start", 0.0))
        impact_times.append(ov_start)
        ov_path: Path | None = None
        for cand in [
            work_dir / ov_name,
            work_dir / f"{ov_name}.webm",
            work_dir / f"{ov_name}.png",
            overlays_dir / f"{ov_name}.webm",
            overlays_dir / f"{ov_name}.png",
        ]:
            if cand.is_file():
                ov_path = cand
                break
        if ov_path is not None:
            if ov_path.suffix.lower() == ".png":
                ov_dur = max(0.5, float(slot["end"]) - ov_start)
                cmd.extend(["-loop", "1", "-t", f"{ov_dur:.3f}", "-i", str(ov_path)])
            else:
                cmd.extend(["-itsoffset", f"{ov_start:.3f}", "-i", str(ov_path)])
            ov_lbl = f"ov{idx}"
            out_lbl = f"vov{idx}"
            filter_parts.append(
                f"[{next_in_idx}:v]format=yuva420p,scale=1920:1080:force_original_aspect_ratio=decrease[{ov_lbl}];"
                f"[{last_v}][{ov_lbl}]overlay=(W-w)/2:(H-h)/2:eof_action=pass:enable='gte(t,{ov_start:.3f})'[{out_lbl}]"
            )
            last_v = out_lbl
            next_in_idx += 1

    # Временные метки xfade для вушей
    xfade_times: list[float] = []
    if n_slots > 1:
        c_t = 0.0
        for i in range(n_slots - 1):
            c_t += max(0.5, float(slots[i]["end"]) - float(slots[i]["start"]))
            xfade_times.append(max(0.0, c_t - XFADE_DUR / 2.0))

    # Авто-сведение звука (whooshes, impacts, music, loudnorm)
    extra_audio_inputs, audio_filters, audio_map = audio_mixer.build_audio_mix(
        voice_idx=voice_idx,
        next_input_idx=next_in_idx,
        audio_dur=audio_dur,
        xfade_times=xfade_times,
        impact_times=sorted(set(impact_times)),
        project_music=music_path,
    )
    cmd.extend(extra_audio_inputs)
    filter_parts.extend(audio_filters)

    filter_complex_str = ";\n".join(filter_parts)

    cmd.extend([
        "-filter_complex", filter_complex_str,
        "-map", f"[{last_v}]",
        "-map", audio_map,
        "-c:v", "libx264",
        "-preset", "faster" if render_mode == "final" else "ultrafast",
        "-crf", "19" if render_mode == "final" else "22",
        "-threads", "0",
        "-r", "60",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(out_mp4),
    ])

    log.info("Запуск рендера FFmpeg -> %s", out_mp4.name)
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg завершился с ошибкой ({res.returncode}):\n{res.stderr[-2000:]}")
    return out_mp4


def publish_public_link(cfg: dict[str, str], remote_path: str) -> str:
    oauth = cfg.get("YANDEX_OAUTH_TOKEN", "")
    if oauth:
        headers = {"Authorization": f"OAuth {oauth}"}
        try:
            requests.put(
                "https://cloud-api.yandex.net/v1/disk/resources/publish",
                params={"path": remote_path},
                headers=headers,
                timeout=30,
            )
            meta = requests.get(
                "https://cloud-api.yandex.net/v1/disk/resources",
                params={"path": remote_path},
                headers=headers,
                timeout=30,
            )
            if meta.ok:
                pub = meta.json().get("public_url")
                if pub:
                    return pub
        except Exception as exc:
            log.warning("Не удалось получить public_url: %s", exc)
    return f"https://disk.yandex.ru/client/disk{remote_path}"


def send_telegram_result(
    cfg: dict[str, str],
    project_name: str,
    mp4_path: Path,
    remote_ready_path: str,
    duration_sec: float,
    thumbs: list[Path] | None = None,
) -> None:
    token = cfg["TG_BOT_TOKEN"]
    chat_id = cfg["TG_CHAT_ID"]
    if not token or not chat_id:
        log.warning("TG_BOT_TOKEN или TG_CHAT_ID не заданы, уведомление в Telegram пропущено")
        return

    size_mb = mp4_path.stat().st_size / (1024 * 1024)
    api_base = f"https://api.telegram.org/bot{token}"
    public_url = publish_public_link(cfg, remote_ready_path)

    # 1. Альбом из 3 концептов обложек (sendMediaGroup)
    if thumbs:
        media_group = []
        files_payload = {}
        opened = []
        try:
            for idx, th in enumerate(thumbs[:3]):
                field = f"photo{idx}"
                fobj = th.open("rb")
                opened.append(fobj)
                files_payload[field] = (th.name, fobj, "image/jpeg")
                item = {"type": "photo", "media": f"attach://{field}"}
                if idx == 0:
                    item["caption"] = f"🖼 Концепты обложек для «{project_name}» (A / B / C)"
                media_group.append(item)
            requests.post(
                f"{api_base}/sendMediaGroup",
                data={"chat_id": chat_id, "media": json.dumps(media_group, ensure_ascii=False)},
                files=files_payload,
                timeout=60,
            )
        finally:
            for fobj in opened:
                fobj.close()

    # 2. Текстовая карточка со ссылкой и кнопками
    card_text = (
        f"✅ Готово: {project_name}.mp4\n"
        f"📐 1920x1080 @ 60 fps | ⏱ {duration_sec:.1f} сек | 📦 {size_mb:.1f} МБ\n"
        f"🔗 Яндекс.Диск: {public_url}"
    )
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "🔄 Пересобрать черновик (1080p)", "callback_data": f"ytf:render:{project_name[:40]}"},
                {"text": "🎬 Финальный рендер (4K)", "callback_data": f"ytf:final:{project_name[:40]}"},
            ],
            [
                {"text": "✅ Опубликовано / Очистить", "callback_data": "ytf:clean_ask"},
            ],
        ]
    }
    r = requests.post(
        f"{api_base}/sendMessage",
        data={
            "chat_id": chat_id,
            "text": card_text,
            "reply_markup": json.dumps(reply_markup, ensure_ascii=False),
        },
        timeout=30,
    )
    r.raise_for_status()
    log.info("Карточка и обложки отправлены в Telegram (%.1f МБ)", size_mb)


def _folder_media_snapshot(dav: WebDAVClient, remote_dir: str) -> tuple[bool, int, float]:
    """Возвращает (есть_аудио_и_медиа, суммарный_размер, макс_mtime)."""
    children = dav.propfind(remote_dir, depth=1)
    has_audio = False
    has_media = False
    total_size = 0
    max_mtime = 0.0
    for c in children:
        if c["is_dir"]:
            continue
        ext = Path(c["name"]).suffix.lower()
        if ext in AUDIO_EXTS:
            has_audio = True
        elif ext in MEDIA_EXTS:
            has_media = True
        total_size += int(c.get("size") or 0)
        max_mtime = max(max_mtime, float(c.get("mtime") or 0.0))
    return (has_audio and has_media), total_size, max_mtime


def find_next_fifo_project(dav: WebDAVClient) -> tuple[str, str] | None:
    dirs = [item for item in dav.propfind(WEBDAV_INBOX, depth=1) if item["is_dir"]]
    candidates: list[tuple[float, str, str, int]] = []
    for d in dirs:
        ok, size1, mtime = _folder_media_snapshot(dav, d["path"])
        if ok:
            candidates.append((mtime or d["mtime"], d["name"], d["path"], size1))
    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], natural_key(x[1])))
    _, name, path, size1 = candidates[0]
    log.info("Найден проект %s (%d байт), проверка стабильности 10с...", name, size1)
    time.sleep(10)
    ok2, size2, _ = _folder_media_snapshot(dav, path)
    if ok2 and size2 == size1:
        return name, path
    log.info("Размер проекта %s изменился (%d -> %d), ждём завершения загрузки", name, size1, size2)
    return None


JOB_MARKER = WORK_ROOT / ".current_job.json"
NO_MANIFEST_STATE = WORK_ROOT / ".no_manifest_notified.json"


def _load_no_manifest_state() -> dict[str, str]:
    if NO_MANIFEST_STATE.is_file():
        try:
            return json.loads(NO_MANIFEST_STATE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_no_manifest_state(state: dict[str, str]) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    NO_MANIFEST_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_job_marker(project_name: str, started_at: float, stage: str) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    JOB_MARKER.write_text(
        json.dumps({"project": project_name, "started_at": started_at, "stage": stage}, ensure_ascii=False),
        encoding="utf-8",
    )


def _send_tg_error(cfg: dict[str, str], project_name: str, stage: str, err: Exception) -> None:
    token = cfg.get("TG_BOT_TOKEN", "")
    chat_id = cfg.get("TG_CHAT_ID", "")
    if not token or not chat_id:
        return
    reason = str(err).strip()[-400:]
    msg = (
        f"🚨 Ошибка сборки проекта: {project_name}\n"
        f"Этап: {stage}\n"
        f"Причина: {reason}"
    )
    try:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat_id, "text": msg},
            timeout=20,
        )
    except Exception:
        log.exception("Не удалось отправить алерт об ошибке в Telegram")


def process_project(dav: WebDAVClient, cfg: dict[str, str], project_name: str, remote_dir: str) -> None:
    work_dir = WORK_ROOT / project_name
    work_dir.mkdir(parents=True, exist_ok=True)

    started_at = time.time()
    current_stage = "download"
    _write_job_marker(project_name, started_at, current_stage)

    try:
        log.info("=== Обработка проекта: %s ===", project_name)
        dav.download_tree(remote_dir, work_dir)
        voice_path, music_path, media_files = find_project_assets(work_dir)
        audio_dur = get_audio_duration(voice_path)
        current_stage = "whisper_slots"
        _write_job_marker(project_name, started_at, current_stage)

        manifest_file = work_dir / "manifest.json"
        files_now = [f for f in work_dir.rglob("*") if f.is_file()]
        sig = f"{len(files_now)}:{sum(f.stat().st_size for f in files_now)}"
        nm_state = _load_no_manifest_state()

        if not manifest_file.is_file():
            if nm_state.get(project_name) != sig:
                msg = f"⚠️ Сборка проекта {project_name} приостановлена: в папке нет файла manifest.json (порядок слайдов не задан)."
                log.warning(msg)
                if cfg.get("TG_BOT_TOKEN") and cfg.get("TG_CHAT_ID"):
                    requests.post(
                        f"https://api.telegram.org/bot{cfg['TG_BOT_TOKEN']}/sendMessage",
                        data={"chat_id": cfg["TG_CHAT_ID"], "text": msg},
                        timeout=20,
                    )
                nm_state[project_name] = sig
                _save_no_manifest_state(nm_state)
            else:
                log.info("Пропуск %s: manifest.json всё ещё отсутствует (уведомление уже отправлено)", project_name)
            return

        if project_name in nm_state:
            nm_state.pop(project_name, None)
            _save_no_manifest_state(nm_state)

        raw_slots_obj: Any = json.loads(manifest_file.read_text(encoding="utf-8"))
        if isinstance(raw_slots_obj, dict):
            slots = raw_slots_obj.get("scenes") or raw_slots_obj.get("slots") or []
        else:
            slots = raw_slots_obj

        if not slots:
            raise ValueError("manifest.json не содержит массива scenes/slots")

        def _resolve_local_file(pattern: str) -> Path | None:
            if not pattern:
                return None
            exact = work_dir / pattern
            if exact.is_file():
                return exact
            if "..." in pattern:
                prefix, suffix = pattern.split("...", 1)
                for f in work_dir.rglob("*"):
                    if f.is_file() and f.name.startswith(prefix) and (not suffix or f.name.endswith(suffix)):
                        return f
                for f in work_dir.rglob("*"):
                    if f.is_file() and f.name.startswith(prefix):
                        return f
            return None

        # Нормализация поля file -> media и проверка наличия всех файлов до рендера
        for s in slots:
            if "file" in s and "media" not in s:
                s["media"] = s["file"]
            resolved = _resolve_local_file(str(s.get("media", "")))
            if resolved is not None:
                s["media"] = str(resolved.relative_to(work_dir))
                mf = resolved
            else:
                mf = work_dir / str(s.get("media", ""))
            if not s.get("media") or not mf.is_file():
                missing_name = s.get("media") or "<не указан>"
                msg = f"⚠️ Сборка проекта {project_name} остановлена: отсутствует файл {missing_name}"
                log.warning(msg)
                if cfg.get("TG_BOT_TOKEN") and cfg.get("TG_CHAT_ID"):
                    requests.post(
                        f"https://api.telegram.org/bot{cfg['TG_BOT_TOKEN']}/sendMessage",
                        data={"chat_id": cfg["TG_CHAT_ID"], "text": msg},
                        timeout=20,
                    )
                return
        log.info("Загружен manifest.json (%d сцен)", len(slots))

        titles = parse_titles(work_dir, project_name, audio_dur, raw_slots_obj)
        out_mp4 = work_dir / f"{project_name}.mp4"
        need_render = True
        if out_mp4.is_file() and out_mp4.stat().st_size > 10000:
            try:
                _w, _h, _d = get_media_dims(out_mp4)
                if _d > 1.0:
                    need_render = False
                    log.info("Найден готовый %s (%.1f сек), пропускаем повторный рендер", out_mp4.name, _d)
            except Exception:
                pass

        if need_render:
            render_mode = "final" if project_name.startswith("FINAL_") else "draft"
            current_stage = f"ffmpeg_render ({render_mode})"
            _write_job_marker(project_name, started_at, current_stage)
            out_mp4 = render_project(
                work_dir, project_name, voice_path, music_path, slots, titles, audio_dur, render_mode=render_mode
            )
        current_stage = "upload_ready"
        _write_job_marker(project_name, time.time(), current_stage)

        remote_ready_path = f"{WEBDAV_READY}/{project_name}.mp4"
        thumbs = thumb_gen.generate_thumbnails(work_dir, project_name, media_files, pick_font())
        try:
            dav.upload_file(out_mp4, remote_ready_path, oauth_token=cfg.get("YANDEX_OAUTH_TOKEN", ""))
            log.info("Загружено на Яндекс.Диск: %s", remote_ready_path)
            send_telegram_result(cfg, project_name, out_mp4, remote_ready_path, audio_dur, thumbs=thumbs)
        except Exception as up_exc:
            if out_mp4.is_file() and out_mp4.stat().st_size <= TG_MAX_BYTES and cfg.get("TG_BOT_TOKEN") and cfg.get("TG_CHAT_ID"):
                log.warning("Ошибка загрузки на Диск (%s), отправляю файл напрямую в Telegram...", up_exc)
                api_base = f"https://api.telegram.org/bot{cfg['TG_BOT_TOKEN']}"
                with out_mp4.open("rb") as vf:
                    r = requests.post(
                        f"{api_base}/sendVideo",
                        data={
                            "chat_id": cfg["TG_CHAT_ID"],
                            "caption": f"🎬 {project_name}.mp4 (резервная отправка в Telegram)",
                            "supports_streaming": "true",
                        },
                        files={"video": (out_mp4.name, vf, "video/mp4")},
                        timeout=300,
                    )
                    r.raise_for_status()
                send_telegram_result(cfg, project_name, out_mp4, remote_ready_path, audio_dur, thumbs=thumbs)
            else:
                raise

        review_dir = f"{WEBDAV_REVIEW}/{project_name}"
        dav.move(remote_dir, review_dir)
        log.info("Исходник перемещён в Review: %s", review_dir)
        shutil.rmtree(work_dir, ignore_errors=True)
        log.info("Временная папка зачищена: %s", work_dir)
    except Exception as e:
        _send_tg_error(cfg, project_name, current_stage, e)
        raise
    finally:
        if JOB_MARKER.is_file():
            JOB_MARKER.unlink(missing_ok=True)



import zipfile
import shutil
from dots_renderer import ffprobe_duration, render_dots_project
from storyboard import WaitingForStoryboard, media_files, prepare_storyboard, script_versions, source_videos
from gdrive_sync import GDriveClient
from compile_timeline import compile_project
from align_draft import propose_alignment
import studio_bridge as studio
from map_prerender import GeneratorError, heavy_render_lock, prerender_generators, project_maps
from asset_generator import finalize_generator_manifest, generator_manifest, pending_inserts, prerender_assets

GDRIVE_STATE_FILE = WORK_ROOT / ".gdrive_state.json"


def _load_gdrive_state() -> dict[str, dict[str, str]]:
    if GDRIVE_STATE_FILE.is_file():
        try:
            data = json.loads(GDRIVE_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_gdrive_state(state: dict[str, dict[str, str]]) -> None:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    GDRIVE_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _send_tg_text(cfg: dict[str, str], text: str) -> None:
    token = cfg.get("TG_BOT_TOKEN", "")
    chat_id = cfg.get("TG_CHAT_ID", "")
    if not token or not chat_id:
        return
    api_base = f"https://api.telegram.org/bot{token}"
    # Split safely under Telegram 4096-char limit
    chunk_size = 3800
    for i in range(0, len(text), chunk_size):
        requests.post(
            f"{api_base}/sendMessage",
            json={"chat_id": chat_id, "text": text[i:i + chunk_size]},
            timeout=30,
        )


def _gdrive_folder_sig(gd: GDriveClient, folder_id: str) -> str:
    entries: list[tuple[str, str, str]] = []
    for item in gd.list_children(folder_id):
        name = item.get("name", "")
        if item.get("mimeType") == "application/vnd.google-apps.folder":
            if name == "scenes":
                for sub in gd.list_children(item["id"]):
                    entries.append((f"scenes/{sub.get('name', '')}", str(sub.get("size", "")), str(sub.get("modifiedTime", ""))))
        else:
            entries.append((name, str(item.get("size", "")), str(item.get("modifiedTime", ""))))
    entries.sort()
    return hashlib.sha256(json.dumps(entries, ensure_ascii=False).encode("utf-8")).hexdigest()


def _clean_work_dir_keep_cache(work_dir: Path) -> None:
    keep = {"tmp_clips", "whisper_words.json"}
    if not work_dir.exists():
        return
    for item in list(work_dir.iterdir()):
        if item.name in keep:
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)


def _prepare_raw_project(gd: GDriveClient | None, work_dir: Path, project_name: str,
                         adapter_name: str | None = None, model: str | None = None) -> Path:
    for archive in sorted(work_dir.glob("*.zip")):
        with zipfile.ZipFile(archive) as packaged:
            for item in packaged.infolist():
                path = work_dir / item.filename
                if not path.resolve().is_relative_to(work_dir.resolve()):
                    raise ValueError(f"Недопустимый путь в ZIP: {item.filename}")
                if not path.exists():
                    packaged.extract(item, work_dir)

    preferred = [work_dir / "input/voice.mp3", work_dir / "voice.mp3"]
    candidates = sorted(
        p for directory in (work_dir / "input", work_dir)
        for p in directory.glob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    )
    voice = next((p for p in preferred if p.is_file()), candidates[0] if candidates else None)
    if voice is None:
        videos = source_videos(work_dir)
        if videos:
            source = videos[0]
            if any(stream["codec_type"] == "audio" for stream in ffprobe_json(source)["streams"]):
                with source.open("rb") as clip:
                    digest = hashlib.file_digest(clip, "sha256").hexdigest()
                cache = work_dir / ".factory"
                cache.mkdir(exist_ok=True)
                voice = cache / f"{digest}.wav"
                if not voice.exists():
                    temp = voice.with_suffix(".part.wav")
                    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(source),
                                    "-map", "0:a:0", "-c:a", "pcm_s16le", str(temp)],
                                   check=True, capture_output=True)
                    temp.replace(voice)

    prepared = (work_dir / "manifest.json").exists() or (work_dir / "timeline.json").exists()
    if (work_dir / "storyboard.json").exists() or not prepared:
        prepare_storyboard(work_dir, voice, run_whisper_timestamps, adapter_name=adapter_name, model=model)
    else:
        script_versions(work_dir)
    if voice is None:
        raise WaitingForStoryboard("Ожидается озвучка выпуска.")
    return voice


def run_local_project(work_dir: Path, adapter_name: str | None = None, model: str | None = None,
                      plan_only: bool = False) -> int:
    work_dir = work_dir.resolve(strict=True)
    try:
        voice = _prepare_raw_project(None, work_dir, work_dir.name, adapter_name=adapter_name, model=model)
    except WaitingForStoryboard as exc:
        log.info("%s", exc)
        return 2
    if plan_only:
        print(work_dir / "plan_kadrov.md")
        print(work_dir / "chto_dobavit.md")
        return 0
    output, sheet = render_dots_project(work_dir, voice, work_dir / "draft.mp4")
    print(output)
    print(sheet)
    return 0


def run_v4_local(work_dir: Path) -> int:
    work_dir = work_dir.resolve(strict=True)
    res = compile_for_render(work_dir)
    if not res.ok:
        print("VALIDATION_FAILED")
        for err in res.errors:
            print(err)
        return 1
    assert res.timeline is not None
    mode = res.timeline["mode"]
    out_name = "draft_v1.mp4" if mode == "draft" else f"{res.timeline['project_id']}.mp4"
    voice_path = work_dir / res.timeline["source_audio"]
    out_mp4, sheet_path = render_dots_project(work_dir, voice_path, work_dir / out_name)
    for w in res.warnings:
        print(f"WARNING: {w}")
    print(out_mp4)
    print(sheet_path)
    return 0


def watch_local_project(work_dir: Path) -> None:
    work_dir = work_dir.resolve(strict=True)
    previous = None
    pending = None
    while True:
        inputs = [*(work_dir / "input").rglob("*"), *(work_dir / "skill").rglob("*")]
        inputs.extend(p for p in work_dir.iterdir() if p.suffix.lower() in AUDIO_EXTS | {".zip"}
                      or p.name in {"script.txt", "story.txt", "story.md", "brief.md", "sources.md"})
        snapshot = {}
        for path in inputs:
            try:
                if path.is_file():
                    stat = path.stat()
                    snapshot[path] = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                continue
        if snapshot != previous and snapshot == pending:
            previous = snapshot
            try:
                run_local_project(work_dir)
            except (OSError, ValueError, subprocess.SubprocessError):
                log.exception("Локальный запуск не завершён. Ожидается изменение входных файлов.")
        pending = snapshot
        time.sleep(2)


def prepare_generated_assets(work_dir: Path, *, supplied_assets: Path | None = None,
                             after_alignment: bool = False) -> None:
    generated = prerender_assets(work_dir, refresh=after_alignment, supplied_assets=supplied_assets)
    maps = project_maps(work_dir) if generator_manifest(work_dir).is_file() else []
    if maps:
        refresh = {scene_id for scene_id, path, _ in maps
                   if supplied_assets is not None and not (supplied_assets / path.name).is_file()}
        prerender_generators(work_dir, refresh=refresh)
    if generated or maps:
        finalize_generator_manifest(work_dir)


def compile_for_render(work_dir: Path, *, supplied_assets: Path | None = None,
                       assets_prepared: bool = False):
    if not assets_prepared:
        prepare_generated_assets(work_dir, supplied_assets=supplied_assets)
    storyboard_path = work_dir / "storyboard.json"
    storyboard = studio.read_json(storyboard_path) if storyboard_path.is_file() else {}
    if isinstance(storyboard, dict) and storyboard.get("alignment_mode") == "auto_whisper":
        check = compile_project(work_dir, submit_check=True, generate_sheet=False)
        if not check.ok:
            return check
        project_id = storyboard["project_id"]
        with studio.heavy_stage_lock("whisper", project_id):
            original = work_dir / "storyboard.source.json"
            if not original.is_file():
                studio.write_json(original, storyboard)
            proposed, _ = propose_alignment(work_dir, original, transcribe_fn=run_whisper_timestamps)
            studio.write_json(storyboard_path, studio.read_json(proposed))
        prepare_generated_assets(work_dir, supplied_assets=supplied_assets, after_alignment=True)
        return compile_project(work_dir, generate_sheet=True)

    def transcribe(audio):
        with studio.heavy_stage_lock("whisper", storyboard["project_id"]):
            return run_whisper_timestamps(audio)

    return compile_project(work_dir, transcribe_fn=transcribe, generate_sheet=True)


def _telegram_factory(cfg: dict[str, str], method: str, *, data: dict, files=None) -> None:
    token = cfg.get("TG_BOT_TOKEN", "")
    if not token:
        raise RuntimeError("У бота YouTube не настроен токен.")
    try:
        url = f"https://api.telegram.org/bot{token}/{method}"
        if files:
            response = requests.post(url, data=data, files=files, timeout=(10, 180))
        else:
            response = requests.post(url, json=data, timeout=(10, 30))
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"Telegram {method}: {type(exc).__name__}") from None
    if not response.ok or not payload.get("ok"):
        detail = payload.get("description", "ошибка API")
        raise RuntimeError(f"Telegram {method}: {response.status_code} · {detail}")


def send_telegram_gdrive_result(cfg: dict[str, str], job: dict, result: dict, video: Path) -> None:
    mode = job["mode"]
    title = "✅ Черновик готов" if mode == "draft" else "✅ Финальный рендер готов"
    caption = (
        f"{title}: {job['project_id']}\n\n"
        f"🎬 Ролик: {result['video_link']}\n"
        f"🖼 Контактный лист: {result['sheet_link']}\n"
        f"📁 Папка выпуска: {result['folder_link']}"
    )
    common = {"chat_id": "944660126"}
    markup = {"inline_keyboard": [[
        {"text": "✅ В Production", "callback_data": f"ytf:bridge_prod:{job['id']}"},
        {"text": "🔁 Пересобрать", "callback_data": f"ytf:bridge_rebuild:{job['id']}"},
        {"text": "📊 Статус", "callback_data": f"ytf:bridge_status:{job['id']}"},
    ]]}
    if mode == "draft":
        common["reply_markup"] = markup
    if video.stat().st_size <= TG_MAX_BYTES and len(caption.encode("utf-16-le")) // 2 <= 1024:
        if mode == "draft":
            common["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        with video.open("rb") as source:
            _telegram_factory(cfg, "sendVideo", data={**common, "caption": caption, "supports_streaming": "true"},
                              files={"video": (video.name, source, "video/mp4")})
    else:
        size_mb = video.stat().st_size / (1024 * 1024)
        _telegram_factory(cfg, "sendMessage", data={**common, "text": f"{caption}\n\nФайл {size_mb:.1f} МБ"})


def _drive_destination(gd: GDriveClient, job: dict, folder: Path) -> dict:
    checkpoint = folder / "destination.json"
    if checkpoint.is_file():
        return studio.read_json(checkpoint)
    project_id = job["project_id"]
    if job["mode"] == "draft":
        output_id = gd.ensure_subfolder(gd.review_id, project_id)
        pattern = r"draft_v(\d+)\.mp4"
        versions = [int(match[1]) for item in gd.list_children(output_id)
                    if (match := re.fullmatch(pattern, item["name"]))]
        version = max(versions, default=0) + 1
        video_name = f"draft_v{version}.mp4"
    else:
        output_id = gd.ready_id
        names = {item["name"] for item in gd.list_children(output_id)}
        video_name = f"{project_id}.mp4"
        version = 1
        while video_name in names:
            version += 1
            video_name = f"{project_id}_v{version}.mp4"
    destination = {
        "folder": output_id,
        "video": video_name,
        "sheet": f"{Path(video_name).stem}_contact_sheet.jpg",
    }
    studio.write_json(checkpoint, destination)
    return destination


def _stage_inputs(work: Path, folder: Path) -> None:
    inputs = folder / "inputs"
    if inputs.is_dir():
        return
    with tempfile.TemporaryDirectory(prefix=".inputs-", dir=folder) as temporary:
        target = Path(temporary) / "inputs"
        shutil.copytree(work, target, ignore=shutil.ignore_patterns(*studio.WORKER_FILES), copy_function=os.link)
        (target / "storyboard.json").unlink()
        target.rename(inputs)


def process_studio_job(gd: GDriveClient, cfg: dict[str, str], folder: Path) -> None:
    job = studio.read_json(folder / "job.json")
    project_id = job["project_id"]
    work = folder / "work"
    stage = "prepare"

    def event(next_stage: str, detail: str, *, status: str | None = None):
        nonlocal stage
        stage = next_stage
        _write_job_marker(project_id, time.time(), stage)
        studio.record_event(folder, stage, detail, status=status)

    try:
        event(stage, "Подготовка исходного пакета.", status="running")
        _stage_inputs(work, folder)
        build_path = folder / "build.json"
        rendered = work / "rendered.mp4"
        sheet = work / "draft_contact_sheet.jpg"
        if not (build_path.is_file() and rendered.is_file() and sheet.is_file()):
            storyboard = studio.read_json(work / "storyboard.json")
            if pending_inserts(work, storyboard) or generator_manifest(work).is_file():
                event("generators", "Подготовка карт и видео-вставок.")
                prepare_generated_assets(work, supplied_assets=folder / "inputs")
            if storyboard.get("alignment_mode") == "auto_whisper":
                event("whisper", "Поиск якорей и выравнивание таймингов.")
            else:
                event("validate", "Проверка утверждённых таймингов и аудит Whisper.")
            compiled = compile_for_render(work, supplied_assets=folder / "inputs", assets_prepared=True)
            if not compiled.ok:
                raise ValueError("\n".join(compiled.errors))
            event(f"render_{job['mode']}", "Рендер видео и контактного листа.")
            render_dots_project(work, work / compiled.timeline["source_audio"], rendered)
            studio.write_json(build_path, {"warnings": compiled.warnings})

        event("upload", "Выгрузка версии в Google Drive.")
        destination = _drive_destination(gd, job, folder)
        artifacts = folder / "artifacts"
        artifacts.mkdir(exist_ok=True)
        video = artifacts / destination["video"]
        versioned_sheet = artifacts / destination["sheet"]
        current_sheet = artifacts / sheet.name
        for original, copy in ((rendered, video), (sheet, versioned_sheet), (sheet, current_sheet)):
            if not copy.exists():
                os.link(original, copy)
        result_path = folder / "result.json"
        if not result_path.is_file():
            _, video_link = gd.upload_file_once(video, destination["folder"])
            _, sheet_link = gd.upload_file_once(versioned_sheet, destination["folder"])
            if job["mode"] == "draft":
                gd.update_contact_sheet(current_sheet, destination["folder"])
            folder_link = gd.folder_link(destination["folder"])
            studio.write_json(result_path, {"video_link": video_link, "sheet_link": sheet_link, "folder_link": folder_link})

        if job["drive_inbox_id"]:
            sources = gd.ensure_subfolder(gd.ensure_subfolder(gd.review_id, project_id), "sources")
            if any(item["id"] == job["drive_inbox_id"] for item in gd.list_children(gd.inbox_id)):
                gd.move_folder(job["drive_inbox_id"], gd.inbox_id, sources)

        event("telegram", "Доставка ролика или ссылки владельцу.")
        receipt = folder / "telegram.json"
        if not receipt.is_file():
            send_telegram_gdrive_result(cfg, job, studio.read_json(result_path), video)
            studio.write_json(receipt, {"delivered_at": studio.timestamp()})
            warnings = studio.read_json(build_path)["warnings"]
            if warnings:
                message = f"⚠️ {project_id}\n" + "\n".join(warnings)
                try:
                    for start in range(0, len(message), 3000):
                        _telegram_factory(cfg, "sendMessage",
                                          data={"chat_id": "944660126", "text": message[start:start + 3000]})
                except RuntimeError as exc:
                    log.warning("Не удалось отправить предупреждения для %s: %s", project_id, exc)
        event("done", f"Готово: {video.name}. Доставлено в Telegram.", status="done")
        shutil.rmtree(work / "tmp_clips", ignore_errors=True)
    except GeneratorError as exc:
        detail = f"{project_id} | {exc.scene_id} | generator.json | {str(exc)[:800]}"
        log.warning("%s", detail)
        studio.record_event(folder, "generators", detail, status="paused")
        try:
            _telegram_factory(cfg, "sendMessage", data={"chat_id": "944660126", "text": detail})
        except RuntimeError as notify_error:
            log.warning("Не удалось сообщить о паузе генератора: %s", notify_error)
    except Exception as exc:
        stderr = getattr(exc, "stderr", "") or ""
        detail = re.sub(r"(?:bot)?\d{6,}:[\w-]{20,}", "[скрыто]", f"{exc}\n{stderr}".strip())[-2500:]
        log.error("Проект %s, этап %s: %s", project_id, stage, detail)
        studio.record_event(folder, stage, detail, status="failed")
        try:
            _telegram_factory(cfg, "sendMessage",
                              data={"chat_id": "944660126", "text": f"⚠️ {project_id} · {stage}\n{detail}"})
        except RuntimeError as notify_error:
            log.warning("Не удалось доставить ошибку: %s", notify_error)
    finally:
        JOB_MARKER.unlink(missing_ok=True)


def process_gdrive_project(gd: GDriveClient, cfg: dict[str, str], proj: dict) -> None:
    name, folder_id = proj["name"], proj["id"]
    folder_sig = _gdrive_folder_sig(gd, folder_id)
    job_id = hashlib.sha256(f"drive:{folder_id}:{folder_sig}".encode()).hexdigest()[:32]
    try:
        studio.job_path(job_id)
        return
    except ValueError:
        pass
    state = _load_gdrive_state()
    if state.get(folder_id, {}).get("sig") == folder_sig:
        return
    try:
        with studio.staging() as temporary:
            work = Path(temporary) / "work"
            work.mkdir()
            gd.download_folder(folder_id, work)
            metadata = studio.read_json(work / "storyboard.json")
            if not isinstance(metadata, dict) or not pending_inserts(work, metadata):
                checked = compile_project(work, submit_check=True, generate_sheet=False)
                if not checked.ok:
                    raise ValueError("\n".join(checked.errors))
            if not isinstance(metadata, dict) or metadata.get("mode") not in ("draft", "prod"):
                raise ValueError("В storyboard.json укажи mode: draft или prod.")
            project_id = metadata.get("project_id")
            if not isinstance(project_id, str):
                raise ValueError("Укажи project_id в storyboard.json.")
            studio.enqueue(work, project_id, job_id=job_id, drive_inbox_id=folder_id)
    except (ValueError, OSError) as exc:
        _send_tg_text(cfg, f"⛔ Папка {name}: {str(exc)[:3000]}")
        state[folder_id] = {"sig": folder_sig, "status": "validation_failed"}
        _save_gdrive_state(state)


def process_requested_inbox(gd: GDriveClient, cfg: dict[str, str]) -> None:
    requests = studio.pending_inbox_requests()
    if not requests:
        return
    projects = {project["id"]: project for project in gd.list_inbox_projects()}
    for request in requests:
        project = projects.get(request.stem)
        if project:
            process_gdrive_project(gd, cfg, project)
        else:
            _send_tg_text(cfg, "Папка для запуска больше не находится в YouTube_Inbox.")
        request.unlink(missing_ok=True)


def main_gdrive(cfg: dict[str, str]) -> int:
    key_path = Path(cfg.get("GDRIVE_KEY_PATH") or "/root/Claude/youtube/factory/gdrive_key.json")
    root_id = cfg.get("GDRIVE_ROOT_FOLDER_ID", "").strip()
    if not key_path.exists() or not root_id:
        log.error("Google Drive не настроен: проверьте ключ и GDRIVE_ROOT_FOLDER_ID в .env")
        return 1
    gd = GDriveClient(key_path, root_id)
    gd.ensure_structure()
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    log.info("yt_factory запущен. Пакеты Studio и запуск Google Drive Inbox по команде владельца.")
    with studio.worker_lock():
        while True:
            try:
                for folder in studio.pending_jobs():
                    process_studio_job(gd, cfg, folder)
                process_requested_inbox(gd, cfg)
                for folder in studio.pending_jobs():
                    process_studio_job(gd, cfg, folder)
            except Exception as exc:
                log.error("Ошибка очереди: %s", exc)
            time.sleep(POLL_INTERVAL)


def main() -> int:
    cfg = load_config()
    if cfg.get("STORAGE_BACKEND", "gdrive").strip().lower() == "gdrive":
        return main_gdrive(cfg)
    log.error("STORAGE_BACKEND=%s не поддерживается по CONTRACT v4.0 (требуется gdrive)", cfg.get("STORAGE_BACKEND"))
    return 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--v4":
        raise SystemExit(run_v4_local(Path(sys.argv[2])))
    if len(sys.argv) == 3 and sys.argv[1] == "--local":
        raise SystemExit(run_local_project(Path(sys.argv[2])))
    if len(sys.argv) == 4 and sys.argv[1] == "--local-codex":
        raise SystemExit(run_local_project(Path(sys.argv[2]), adapter_name="codex", model=sys.argv[3]))
    if len(sys.argv) == 3 and sys.argv[1] == "--plan-only":
        raise SystemExit(run_local_project(Path(sys.argv[2]), plan_only=True))
    if len(sys.argv) == 3 and sys.argv[1] == "--watch-local":
        try:
            watch_local_project(Path(sys.argv[2]))
        except KeyboardInterrupt:
            raise SystemExit(0)
    raise SystemExit(main())
