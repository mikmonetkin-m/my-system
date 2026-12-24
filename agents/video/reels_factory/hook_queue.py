"""Shared JSON queue for the Reels generator and the Pult (HOOK_ENGINEERING standard)."""

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from hook_standard import (
    DEFAULT_CTA_SCREEN, HIGHLIGHT_BANNED_RE, HOOK_FORBIDDEN_RE,
    validate_cta_screen, validate_hook_fields, anchor_rotation_errors, start_word_rotation_errors,
)


@contextmanager
def hooks_lock(directory: Path):
    fd = os.open(directory / ".hooks.lock", os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW, 0o664)
    with os.fdopen(fd, "r") as lock:
        info = os.fstat(fd)
        if info.st_uid == os.geteuid() and not info.st_mode & 0o004:
            # The service's umask must not hide the lock from the workspace CLI.
            os.fchmod(fd, 0o664)
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load_json_list(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise RuntimeError(f"{path} must contain a JSON array of objects")
    return data


def save_json_shared(path: Path, rows: list[dict]):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
            out.close()
            tmp.chmod(0o664)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def hook_key(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", text.casefold()) or text.split())


def import_candidates(directory: Path, items: list) -> list[dict]:
    if not isinstance(items, list):
        raise ValueError("Ожидается JSON-массив кандидатов.")

    candidate_path = directory / "candidate_hooks.json"
    with hooks_lock(directory):
        candidates = load_json_list(candidate_path)
        approved = load_json_list(directory / "approved_hooks.json")
        legacy = load_json_list(directory / "approved_hooks_legacy.json")
        rejected = load_json_list(directory / "rejected_hooks.json")
        seen = {
            hook_key(str(row.get("hook_screen") or row.get("hook") or ""))
            for row in candidates + approved + legacy + rejected
        }
        next_id = 1 + max(
            max((int(row.get("id", 0)) for row in candidates + rejected), default=0),
            max((int(row.get("candidate_id", 0)) for row in approved), default=0),
        )

        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        added = []
        for item in items:
            if not isinstance(item, dict) or item.get("mode") not in ("СМЫСЛЫ", "ТЕХНИЧКА"):
                continue
            hook = item.get("hook_screen") if isinstance(item.get("hook_screen"), str) else item.get("hook")
            highlight = item.get("highlight")
            cta = item.get("cta_screen") if isinstance(item.get("cta_screen"), str) and item.get("cta_screen").strip() else DEFAULT_CTA_SCREEN
            if not isinstance(hook, str) or not isinstance(highlight, str):
                continue
            hook, highlight, cta = hook.strip(), highlight.strip(), cta.strip()
            normalized = dict(item, hook_screen=hook, highlight=highlight, cta_screen=cta)
            if validate_hook_fields(normalized):
                continue
            if anchor_rotation_errors(added + [normalized]).get(len(added)):
                continue
            if start_word_rotation_errors(added + [normalized]).get(len(added)):
                continue
            try:
                hook.encode("utf-8")
            except UnicodeEncodeError:
                continue
            key = hook_key(hook)
            if key in seen:
                continue
            row = {
                "id": next_id,
                "mode": item["mode"],
                "hook_screen": hook,
                "hook": hook,
                "highlight": highlight,
                "cta_screen": cta,
                "created_at": created_at,
            }
            for opt in ("angle", "stream", "cluster"):
                if isinstance(item.get(opt), str) and item[opt].strip():
                    row[opt] = item[opt].strip()
            added.append(row)
            seen.add(key)
            next_id += 1

        if added:
            save_json_shared(candidate_path, candidates + added)
    return added
