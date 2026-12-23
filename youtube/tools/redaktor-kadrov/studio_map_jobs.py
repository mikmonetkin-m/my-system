"""Non-blocking Studio preview jobs, sharing the factory's map cache."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from map_prerender import cache_key, cached_file, normalize_config, render_cached
from asset_generator import cached_preview, preview_cache_key, preview_config, render_preview

ASSET_ENGINES = {"cut-youtube": "yt_clip", "render-motion": "motion_card"}

_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-map")
_jobs: dict[str, dict] = {}
_active: dict[str, str] = {}


def _done(key, kind):
    base = "map-file" if kind == "render-map" else "asset-file"
    return {"status": "done", "url": f"/studio-v11/api/{base}/{key}.mp4"}


def _render(job_id, key, kind, render):
    try:
        result = _done(render().stem, kind)
    except Exception as exc:
        result = {"status": "error", "error": str(exc)[-500:] or "Не удалось собрать вставку."}
    with _lock:
        _jobs[job_id] = result
        _active.pop(key, None)


def start(raw, kind="render-map"):
    if kind == "render-map":
        config = normalize_config(raw)
        key = cache_key(config)
        exists = cached_file
        def render():
            return render_cached(config)
    else:
        config, overlay = preview_config(ASSET_ENGINES[kind], raw)
        key = preview_cache_key(config, overlay)
        exists = cached_preview
        def render():
            return render_preview(config, overlay)
    with _lock:
        if exists(key):
            return _done(key, kind)
        if key in _active:
            return {"status": "pending", "job_id": _active[key]}
        if len(_active) >= 4:
            raise RuntimeError("Очередь предпросмотра занята. Попробуй чуть позже.")
        if len(_jobs) >= 128:
            oldest = next(job for job, state in _jobs.items() if state["status"] != "pending")
            del _jobs[oldest]
        job_id = uuid.uuid4().hex
        pending = {"status": "pending", "job_id": job_id}
        _jobs[job_id] = pending
        _active[key] = job_id
        _pool.submit(_render, job_id, key, kind, render)
        return pending


def status(job_id):
    with _lock:
        return _jobs.get(job_id)

