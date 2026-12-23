"""Bounded asynchronous jobs for Studio Whisper proposals."""
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import studio_bridge as studio

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / "downloader-bot/.venv/bin/python"
ALIGNER = ROOT / "factory/studio_alignment.py"
CACHE = ROOT / "generators/cache/whisper"
LIMIT = 80 * 1024 * 1024
METADATA_LIMIT = 256 * 1024
TRANSITIONS = {"cut", "fade", "smoothleft", "smoothright", "wiperight", "zoomin", "dissolve"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".opus", ".aac"}
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-whisper")
_jobs = {}


def validate(raw):
    if not isinstance(raw, dict):
        raise ValueError("Ожидается JSON-объект.")
    scenes = raw.get("scenes")
    transition_ms = raw.get("transition_ms", 400)
    if not isinstance(scenes, list) or not 1 <= len(scenes) <= 500 or transition_ms not in (400, 500):
        raise ValueError("Нужны от 1 до 500 слайдов и transition_ms = 400 или 500.")
    ids = set()
    for scene in scenes:
        if not isinstance(scene, dict):
            raise ValueError("Некорректный слайд.")
        scene_id = scene.get("id")
        tr = scene.get("transition", "cut")
        if (not isinstance(scene_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", scene_id)
                or scene_id in ids or not isinstance(tr, str) or tr not in TRANSITIONS):
            raise ValueError("У слайда должны быть уникальный id и допустимый transition.")
        ids.add(scene_id)
        for key in ("word_anchor", "replica"):
            value = scene.get(key, "")
            if not isinstance(value, str) or len(value) > 8000:
                raise ValueError(f"{scene_id}: некорректное поле {key}.")
    return {"scenes": scenes, "transition_ms": transition_ms}


def project_audio(raw):
    job_id = raw.get("job_id")
    filename = raw.get("audio_file")
    if not isinstance(filename, str) or Path(filename).name != filename or Path(filename).suffix.lower() not in AUDIO_SUFFIXES:
        raise ValueError("Укажи имя аудиофайла из пакета проекта.")
    if not isinstance(job_id, str):
        raise ValueError("Для серверного аудио нужен job_id сохранённого пакета.")
    work = studio.job_path(job_id) / "work"
    path = work / filename
    storyboard = studio.read_json(work / "storyboard.json")
    if storyboard.get("audio_file") != filename or path.is_symlink() or not path.is_file():
        raise ValueError("Аудиофайл не найден в указанном пакете.")
    if path.stat().st_size > LIMIT:
        raise ValueError("Озвучка больше 80 МиБ.")
    return path


def _align(job_id, audio, metadata, temporary):
    try:
        with subprocess.Popen(
            [str(PYTHON), str(ALIGNER), str(audio), str(metadata)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
        ) as process:
            try:
                stdout, _ = process.communicate(timeout=1800)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, str(ALIGNER))
        proposal = json.loads(stdout.splitlines()[-1])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        proposal = {"status": "error", "error": "Whisper не смог подготовить тайминги."}
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    with _lock:
        _jobs[job_id] = proposal


def start(raw, audio, temporary):
    validated = validate(raw)
    with _lock:
        if sum(result["status"] == "pending" for result in _jobs.values()) >= 3:
            raise RuntimeError("Whisper занят. Попробуй чуть позже.")
        if len(_jobs) >= 128:
            oldest = next(job for job, result in _jobs.items() if result["status"] != "pending")
            del _jobs[oldest]
        key = uuid.uuid4().hex
        metadata = temporary / "alignment.json"
        studio.write_json(metadata, validated)
        pending = {"status": "pending", "job_id": key}
        _jobs[key] = pending
        _pool.submit(_align, key, audio, metadata, temporary)
        return pending


def status(job_id):
    with _lock:
        return _jobs.get(job_id)

