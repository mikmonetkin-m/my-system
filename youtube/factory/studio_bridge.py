"""Authenticated Studio ZIP intake and durable YouTube factory jobs."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

ROOT = Path(os.environ.get("YT_FACTORY_STUDIO_ROOT", "/var/lib/yt-factory/studio"))
PROJECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
JOB_ID = re.compile(r"[0-9a-f]{32}")
MAX_ZIP = 500 * 1024 * 1024
MAX_EXPANDED = 1_500_000_000
MAX_FILES = 600
MAX_CENTRAL_DIRECTORY = 2 * 1024 * 1024
MAX_STORYBOARD = 2 * 1024 * 1024
WORKER_FILES = {
    "storyboard.source.json", "storyboard.proposed.json", "storyboard.raw.json", "generator.done.json",
    "whisper_words.json", "align_report.md",
    "timeline.json", "validation_errors.txt", "draft_contact_sheet.jpg", "rendered.mp4", "tmp_clips",
}


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def _lock(name: str, blocking: bool = True):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (ROOT / f".{name}.lock").open("a") as fd:
        flags = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(fd, flags)
        yield


def heavy_stage_lock(stage: str, project_id: str):
    if not PROJECT_ID.fullmatch(project_id):
        raise ValueError("Некорректный project_id.")
    return _lock(f"heavy-{stage}")


def worker_lock():
    return _lock("worker", blocking=False)


def _jobs() -> Path:
    jobs = ROOT / "jobs"
    jobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    return jobs


def job_path(job_id: str) -> Path:
    if not JOB_ID.fullmatch(job_id):
        raise ValueError("Некорректный идентификатор запуска.")
    folder = _jobs() / job_id
    if not (folder / "job.json").is_file():
        raise ValueError("Запуск не найден.")
    return folder


def staging():
    return tempfile.TemporaryDirectory(prefix=".incoming-", dir=_jobs())


def enqueue(work: Path, project_id: str, *, job_id: str | None = None,
            source_job: str | None = None, drive_inbox_id: str | None = None) -> dict:
    if not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id):
        raise ValueError("Некорректный project_id. Используйте ASCII, цифры, '_', '-' и '.'.")
    job_id = job_id or uuid.uuid4().hex
    if not JOB_ID.fullmatch(job_id):
        raise ValueError("Некорректный идентификатор запуска.")
    dest = _jobs() / job_id
    folder = work.parent
    job = {
        "id": job_id, "project_id": project_id, "created_at": timestamp(), "status": "queued",
        "mode": read_json(work / "storyboard.json")["mode"],
        "source_job": source_job, "drive_inbox_id": drive_inbox_id,
    }
    with _lock("queue"):
        if (dest / "job.json").is_file():
            return read_json(dest / "job.json")
        write_json(folder / "job.json", job)
        record_event(folder, "queued", "Запуск поставлен в очередь.")
        folder.rename(dest)
    return job


def _job_folders():
    return (folder for folder in _jobs().glob("[0-9a-f]*") if (folder / "job.json").is_file())


def queue_inbox_request(folder_id: str) -> bool:
    """Record an owner's explicit request for a Google Drive Inbox folder."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", folder_id):
        raise ValueError("Некорректный идентификатор папки Google Drive.")
    directory = ROOT / "inbox-requests"
    with _lock("inbox-requests"):
        directory.mkdir(exist_ok=True, mode=0o700)
        path = directory / (folder_id + ".json")
        if path.is_file():
            return False
        write_json(path, {"created_at": timestamp()})
    return True


def pending_inbox_requests() -> list[Path]:
    directory = ROOT / "inbox-requests"
    return sorted((path for path in directory.glob("*.json")
                   if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", path.stem)), key=lambda path: path.stat().st_mtime_ns)


def pending_jobs() -> list[Path]:
    pending = [(job["created_at"], folder) for folder in _job_folders()
               if (job := read_json(folder / "job.json"))["status"] in {"queued", "running"}]
    return [folder for _, folder in sorted(pending)]


def record_event(folder: Path, stage: str, detail: str, *, status: str | None = None) -> None:
    job = read_json(folder / "job.json")
    event = {"at": timestamp(), "stage": stage, "detail": detail}
    with (folder / f"run_{job['id']}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    if status:
        job["status"] = status
        write_json(folder / "job.json", job)


def last_job_event(folder: Path, job: dict) -> dict:
    last = {"stage": job["status"], "detail": "", "at": job["created_at"]}
    try:
        with (folder / f"run_{job['id']}.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    last = json.loads(line)
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return last


def status_jobs() -> list[tuple[Path, dict]]:
    """Return the worker's recorded jobs, newest first."""
    jobs = [(folder, read_json(folder / "job.json")) for folder in _job_folders()]
    return sorted(jobs, key=lambda entry: entry[1]["created_at"], reverse=True)


def project_status(job_id: str) -> str:
    selected = read_json(job_path(job_id) / "job.json")
    project_id = selected["project_id"]
    folder, job = next((folder, job) for folder, job in status_jobs() if job["project_id"] == project_id)
    last = last_job_event(folder, job)
    labels = {"queued": "в очереди", "running": "в работе", "failed": "ошибка", "paused": "пауза", "done": "готово"}
    lines = [f"📊 {project_id}", f"Статус: {labels[job['status']]} · Этап: {last['stage']}",
             f"{last['at']} · {last['detail'][-1700:]}"]
    return "\n".join(lines)


def queue_from_draft(job_id: str, *, production: bool, request_id: str) -> dict:
    parent = job_path(job_id)
    source_meta = read_json(parent / "job.json")
    if source_meta["mode"] != "draft" or source_meta["status"] not in {"done", "running"} or not (parent / "result.json").is_file():
        raise ValueError("Для этой кнопки нужен готовый черновик.")
    source_work = parent / "work"
    validated_path = source_work / "storyboard.json"
    storyboard_path = validated_path if production else source_work / "storyboard.source.json"
    if not storyboard_path.is_file():
        storyboard_path = validated_path
    storyboard = read_json(storyboard_path)
    raw_storyboard = source_work / "storyboard.raw.json"
    if raw_storyboard.is_file():
        inline = {scene["id"]: scene["generator"] for scene in read_json(raw_storyboard)["scenes"]
                  if "generator" in scene}
        for scene in storyboard["scenes"]:
            if scene["id"] in inline:
                scene["generator"] = inline[scene["id"]]
    if production:
        storyboard.update(mode="prod", alignment_mode="manual")

    suffix = "prod" if production else "draft"
    new_id = hashlib.sha256(f"button:{job_id}:{suffix}:{request_id}".encode()).hexdigest()[:32]
    with staging() as temporary:
        work = Path(temporary) / "work"
        work.mkdir()
        shutil.copytree(parent / "inputs", work, dirs_exist_ok=True, copy_function=os.link)
        # The storyboard is written independently of hard-linked input files.
        write_json(work / "storyboard.json", storyboard)
        source_storyboard = source_work / "storyboard.source.json"
        if production and (work / "generator.json").is_file() and source_storyboard.is_file():
            shutil.copy2(source_storyboard, work / source_storyboard.name)
        cache = source_work / "whisper_words.json"
        if cache.is_file():
            shutil.copy2(cache, work / cache.name)
        return enqueue(work, source_meta["project_id"], job_id=new_id, source_job=job_id)


def extract_pack(archive: Path, project_id: str, work: Path) -> None:
    if not PROJECT_ID.fullmatch(project_id):
        raise ValueError("Некорректный project_id.")
    with archive.open("rb") as source:
        # ZipFile reads the whole central directory at once. Bound it before opening the archive.
        end_record = zipfile._EndRecData(source)
        if not end_record:
            raise zipfile.BadZipFile("Не найден конец ZIP-архива.")
        if (end_record[zipfile._ECD_SIZE] > MAX_CENTRAL_DIRECTORY
                or end_record[zipfile._ECD_ENTRIES_TOTAL] > MAX_FILES * 2):
            raise ValueError("Слишком большой каталог ZIP.")
        with zipfile.ZipFile(source) as z:
            _extract_entries(z, project_id, work)
    storyboard = read_json(work / "storyboard.json")
    if not isinstance(storyboard, dict) or storyboard.get("project_id") != project_id:
        raise ValueError("project_id в storyboard.json не совпадает с полем формы.")


def _extract_entries(z: zipfile.ZipFile, project_id: str, work: Path) -> None:
    entries = z.infolist()
    file_count = sum(not item.is_dir() for item in entries)
    expanded_size = sum(item.file_size for item in entries)
    if file_count > MAX_FILES or expanded_size > MAX_EXPANDED:
        raise ValueError("Превышен лимит распаковки ZIP (1,5 ГБ, 600 файлов).")
    if expanded_size > shutil.disk_usage(work.parent).free:
        raise OSError("На сервере недостаточно места для распаковки.")
    paths = {}
    for item in entries:
        name = item.orig_filename
        parts = name.rstrip("/").split("/")
        mode = stat.S_IFMT(item.external_attr >> 16)
        if (any(part in {"", ".", ".."} for part in parts) or "\\" in name or "\x00" in name
                or PureWindowsPath(name).drive or mode not in {0, stat.S_IFREG, stat.S_IFDIR}):
            raise ValueError("ZIP содержит запрещённый путь или ссылку.")
        if item.is_dir():
            continue
        if mode == stat.S_IFDIR or tuple(parts) in paths:
            raise ValueError("ZIP содержит конфликтующие имена.")
        paths[tuple(parts)] = item
    if ("storyboard.json",) in paths:
        prefix = ()
    elif (project_id, "storyboard.json") in paths:
        prefix = (project_id,)
    else:
        raise ValueError("В ZIP нет storyboard.json в корне или в папке project_id.")
    work.mkdir()
    for parts, item in paths.items():
        relative = parts[len(prefix):]
        if parts[:len(prefix)] != prefix or not relative or relative[0] in WORKER_FILES:
            raise ValueError("ZIP содержит файлы вне пакета или зарезервированные имена.")
        if relative == ("storyboard.json",) and item.file_size > MAX_STORYBOARD:
            raise ValueError("storyboard.json больше 2 МиБ.")
        destination = work.joinpath(*relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with z.open(item) as source, destination.open("xb") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)
