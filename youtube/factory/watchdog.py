#!/usr/bin/env python3
"""Независимый сторож (Watchdog) для YouTube-завода.

Проверяет раз в 5 минут по cron:
1. Активность yt_factory.service (перезапускает при падении).
2. Зависание рендера по /tmp/yt_work/.current_job.json (> 15 мин).
3. Свободное место на диске (< 3 ГБ).
Хранит состояние алертов в /tmp/yt_watchdog_state.json для защиты от спама.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

FACTORY_DIR = Path(__file__).resolve().parent
if str(FACTORY_DIR) not in sys.path:
    sys.path.insert(0, str(FACTORY_DIR))

from factory_worker import load_config  # noqa: E402

JOB_MARKER = Path("/tmp/yt_work/.current_job.json")
STATE_FILE = Path("/tmp/yt_watchdog_state.json")
STALL_SECONDS = 15 * 60
MIN_FREE_BYTES = 3 * (1024 ** 3)


def _load_state() -> dict[str, bool]:
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save_state(state: dict[str, bool]) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def send_alert(cfg: dict[str, str], text: str) -> None:
    token = cfg.get("TG_BOT_TOKEN", "")
    chat_id = cfg.get("TG_CHAT_ID", "")
    if not token or not chat_id:
        print("TG_BOT_TOKEN или TG_CHAT_ID не заданы", file=sys.stderr)
        return
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": text},
        timeout=20,
    )
    r.raise_for_status()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-alert", action="store_true", help="Отправить тестовый алерт в Telegram")
    args = parser.parse_args()

    cfg = load_config()
    if args.test_alert:
        send_alert(cfg, "✅ Watchdog YouTube-завода активен: тестовый алерт доставлен.")
        print("TEST_ALERT_SENT")
        return 0

    state = _load_state()

    # 1. Проверка yt_factory.service
    svc = subprocess.run(["systemctl", "is-active", "yt_factory.service"], capture_output=True, text=True)
    if svc.stdout.strip() != "active":
        subprocess.run(["systemctl", "restart", "yt_factory.service"], capture_output=True, text=True)
        if not state.get("service_down"):
            send_alert(cfg, "⚠️ Служба yt_factory.service упала и была перезапущена")
            state["service_down"] = True
    else:
        state["service_down"] = False

    # 2. Проверка зависания рендера (> 15 мин)
    stalled = False
    if JOB_MARKER.is_file():
        try:
            job = json.loads(JOB_MARKER.read_text(encoding="utf-8"))
            elapsed = time.time() - float(job.get("started_at", time.time()))
            if elapsed > STALL_SECONDS:
                stalled = True
                if not state.get("job_stalled"):
                    proj = job.get("project", "?")
                    stage = job.get("stage", "?")
                    send_alert(cfg, f"⏳ Рендер проекта {proj} завис (идёт > 15 мин на этапе {stage})")
                    state["job_stalled"] = True
        except Exception:
            pass
    if not stalled:
        state["job_stalled"] = False

    # 3. Контроль свободного места (< 3 ГБ)
    free_bytes = shutil.disk_usage("/").free
    if free_bytes < MIN_FREE_BYTES:
        if not state.get("low_disk"):
            free_gb = free_bytes / (1024 ** 3)
            send_alert(cfg, f"💾 Мало места на VPS: осталось {free_gb:.2f} ГБ")
            state["low_disk"] = True
    else:
        state["low_disk"] = False

    _save_state(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
