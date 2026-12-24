#!/usr/bin/env python3
"""Build a Reels batch and deliver it to Yandex.Disk, Telegram, or both."""
import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

import sync_media

ROOT = Path(__file__).resolve().parent
PY = sys.executable
APPROVED_JSON = ROOT / "approved_hooks.json"
VERIF_PATH = ROOT / "output" / "build_verification.json"
CLOUD_REPORT_PATH = ROOT / "output" / "cloud_upload_report.json"
OUT_MP4 = (ROOT / "output" / "mp4").resolve()
OUT_CAPTIONS = (ROOT / "output" / "captions").resolve()


def ensure_approved_available(count: int, mode: str, approved_ids_raw: str):
    """Stop early before touching sync_media or raw_media if approved_hooks.json lacks free hooks."""
    if not APPROVED_JSON.is_file():
        raise SystemExit(f"Не найден файл утверждённых хуков: {APPROVED_JSON}")
    db = json.loads(APPROVED_JSON.read_text(encoding="utf-8"))
    if approved_ids_raw.strip():
        by_id = {int(r["id"]): r for r in db}
        explicit = [int(x.strip()) for x in approved_ids_raw.split(",") if x.strip()]
        missing = [aid for aid in explicit if aid not in by_id]
        if missing:
            raise SystemExit(f"Утверждённые хуки не найдены в {APPROVED_JSON}: {missing}")
        return
    free = [r for r in db if r.get("mode") == mode and not r.get("used")]
    if len(free) < count:
        raise SystemExit(
            f"ОСТАНОВКА: в {APPROVED_JSON} недостаточно свободных (\"used\": false) хуков в режиме {mode}: "
            f"нужно {count}, доступно {len(free)}. "
            f"Одобрите кандидатов во вкладке «Хуки» Пульта или запустите generate_batch.py --candidates-only. "
            f"Фоны в raw_media и /Reels_Raw не затронуты."
        )


def upload_ready_and_cleanup(verif_path: Path = VERIF_PATH) -> dict:
    """Upload rendered MP4 + caption .txt pairs to /Reels_Ready/batch_YYYY-MM-DD_HHMM/ and clean local output/mp4 & output/captions."""
    verif = json.loads(verif_path.read_text(encoding="utf-8"))
    records = verif.get("records") or []
    if not records:
        raise RuntimeError("No records in build_verification.json")

    cfg = sync_media.dav_config(require_auth=True)
    base = cfg["base"]
    ready_root = cfg["ready_dir"]
    try:
        tz = ZoneInfo("Europe/Moscow")
    except Exception:
        tz = timezone.utc
    batch_folder = datetime.now(tz).strftime("batch_%Y-%m-%d_%H%M")
    remote_batch_dir = f"{ready_root}/{batch_folder}"

    uploaded = []
    with requests.Session() as sess:
        sess.auth = (cfg["login"], cfg["password"])
        sync_media.ensure_dir(sess, base, ready_root)
        sync_media.ensure_dir(sess, base, remote_batch_dir)

        for rec in records:
            mp4 = Path(rec["video"])
            cap = Path(rec["text"])
            if not mp4.is_file() or not cap.is_file():
                raise RuntimeError(f"Missing rendered pair for reel {rec.get('id')}: {mp4}, {cap}")
            actual_md5 = hashlib.md5(mp4.read_bytes()).hexdigest()
            if actual_md5 != rec.get("md5"):
                raise RuntimeError(f"MD5 mismatch for {mp4}: expected {rec.get('md5')}, got {actual_md5}")

            remote_mp4 = f"{remote_batch_dir}/{mp4.name}"
            remote_cap = f"{remote_batch_dir}/{cap.name}"
            sync_media.upload_file(sess, base, remote_mp4, mp4)
            sync_media.upload_file(sess, base, remote_cap, cap)
            uploaded.append({
                "id": rec["id"],
                "local_video": str(mp4),
                "local_caption": str(cap),
                "remote_video": remote_mp4,
                "remote_caption": remote_cap,
                "md5": actual_md5,
            })

    summary = {
        "channel": "yandex_disk_webdav",
        "remote_dir": remote_batch_dir,
        "count": len(uploaded),
        "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "items": uploaded,
    }
    CLOUD_REPORT_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    removed_mp4 = 0
    removed_cap = 0
    for item in uploaded:
        mp4_p = Path(item["local_video"]).resolve()
        cap_p = Path(item["local_caption"]).resolve()
        if mp4_p.parent == OUT_MP4 and mp4_p.is_file():
            mp4_p.unlink()
            removed_mp4 += 1
        if cap_p.parent == OUT_CAPTIONS and cap_p.is_file():
            cap_p.unlink()
            removed_cap += 1

    print(
        f"UPLOADED {len(uploaded)} pairs -> {remote_batch_dir} | CLEANUP: removed {removed_mp4} mp4 and {removed_cap} captions",
        file=sys.stderr,
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description="Run full autonomous Reels batch pipeline")
    parser.add_argument("--count", type=int, default=5)
    parser.add_argument("--mode", choices=("СМЫСЛЫ", "ТЕХНИЧКА"), default="СМЫСЛЫ")
    parser.add_argument("--theme", default="Запуск первого мини-продукта без съёмок себя и долгой подготовки")
    parser.add_argument("--skip-sync", action="store_true", help="Skip Yandex.Disk sync_media.py (use existing raw_media/)")
    parser.add_argument("--from-approved", action="store_true", help="Use approved_hooks.json (default mode)")
    parser.add_argument("--generate-new", action="store_true", help="Opt-out of default --from-approved and generate fresh hooks via gpt-6.1-sol")
    parser.add_argument("--approved-ids", default="")
    parser.add_argument("--from-batch", action="store_true", help="Validate existing batch.json (skip gpt-6.1-sol and gpt-6-luna) and build/upload")
    delivery = parser.add_mutually_exclusive_group()
    delivery.add_argument("--to-tg", action="store_true", help="Deliver to Telegram Publikator as well as Yandex.Disk (default behavior)")
    delivery.add_argument("--telegram-only", action="store_true", help="Deliver only to the Telegram Publikator (skip Yandex.Disk upload)")
    delivery.add_argument("--yandex-only", "--no-tg", action="store_true", help="Skip Telegram Publikator and upload only to Yandex.Disk")
    args = parser.parse_args()

    if args.from_batch and (args.from_approved or args.generate_new):
        parser.error("--from-batch cannot be combined with --from-approved or --generate-new")
    if args.from_approved and args.generate_new:
        parser.error("--from-approved cannot be combined with --generate-new")

    if args.from_batch:
        subprocess.run([PY, str(ROOT / "generate_batch.py"), "--from-batch"], check=True)
        if not args.skip_sync:
            subprocess.run([PY, str(ROOT / "sync_media.py")], check=True)
    else:
        use_approved = not args.generate_new
        if use_approved:
            ensure_approved_available(args.count, args.mode, args.approved_ids)
        if not args.skip_sync:
            subprocess.run([PY, str(ROOT / "sync_media.py")], check=True)

        gen_cmd = [
            PY, str(ROOT / "generate_batch.py"),
            "--count", str(args.count),
            "--mode", args.mode,
            "--theme", args.theme,
        ]
        if use_approved:
            gen_cmd.append("--from-approved")
            if args.approved_ids:
                gen_cmd.extend(["--approved-ids", args.approved_ids])
        subprocess.run(gen_cmd, check=True)

    subprocess.run([PY, str(ROOT / "build_local.py"), "--cleanup"], check=True)

    if args.telegram_only:
        subprocess.run([PY, str(ROOT / "deliver_preview.py"), "--cleanup"], check=True)
        return
    if not args.yandex_only:
        subprocess.run([PY, str(ROOT / "deliver_preview.py")], check=True)

    summary = upload_ready_and_cleanup()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
