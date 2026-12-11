#!/usr/bin/env python3
"""Локальная транскрипция рилсов: yt-dlp тянет аудио, Whisper распознаёт.

Ни видео, ни аудио в контекст не попадают — на выходе только текст.

  transcribe.py scored.json --out transcripts.json --model small --lang ru
  transcribe.py https://instagram.com/reel/ABC/ https://instagram.com/reel/DEF/

Нужны: yt-dlp, ffmpeg, whisper.  brew install yt-dlp ffmpeg && pip install -U openai-whisper
Instagram часто не отдаёт рилс анонимно — тогда --cookies-from-browser chrome (флаг --cookies).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


# Наш сервер: yt-dlp лежит в окружении бота загрузок, вместо Python-whisper — whisper.cpp.
YTDLP_FALLBACK = "/root/Claude/youtube/downloader-bot/.venv/bin/yt-dlp"
WCPP_MODEL = "/root/Claude/insta/reelfactory/models/ggml-large-v3-turbo.bin"


def tool_path(tool):
    found = shutil.which(tool)
    if not found and tool == "yt-dlp" and Path(YTDLP_FALLBACK).exists():
        found = YTDLP_FALLBACK
    return found


def have(tool):
    return tool_path(tool) is not None


def whisper_cpp():
    """whisper-cli + модель, если обычного whisper нет."""
    model = Path(os.environ.get("WHISPER_CPP_MODEL", WCPP_MODEL))
    return shutil.which("whisper-cli") and model.exists() and str(model)


def urls_from(args):
    out = []
    for a in args.targets:
        if a.startswith("http"):
            out.append(a)
            continue
        data = json.loads(Path(a).read_text(encoding="utf-8"))
        pool = data.get("scored", data) if isinstance(data, dict) else data
        for r in pool:
            if r.get("url"):
                out.append(r["url"])
    seen, uniq = set(), []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq[: args.limit]


def short_code(url):
    m = re.search(r"/(?:reel|reels|p)/([A-Za-z0-9_-]+)", url)
    return m.group(1) if m else re.sub(r"\W+", "", url)[-12:]


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="+", help="ссылки на рилсы либо scored.json")
    ap.add_argument("--out", default="transcripts.json")
    ap.add_argument("--model", default="small", help="tiny|base|small|medium (по умолчанию small)")
    ap.add_argument("--lang", default="ru")
    ap.add_argument("--cookies", metavar="BROWSER",
                    help="браузер, из которого брать куки: chrome|safari|firefox")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--workdir", default="audio")
    args = ap.parse_args()

    cpp = None if have("whisper") else whisper_cpp()
    missing = [t for t in ("yt-dlp", "ffmpeg", "whisper") if not have(t)
               and not (t == "whisper" and cpp)]
    if missing:
        brew = [t for t in missing if t in ("yt-dlp", "ffmpeg")]
        fix = []
        if brew:
            fix.append("brew install " + " ".join(brew))
        if "whisper" in missing:
            fix.append("pip install -U openai-whisper")
        sys.exit("нет инструментов: " + ", ".join(missing) + "\n  " + " && ".join(fix))

    work = Path(args.workdir)
    work.mkdir(exist_ok=True)
    urls = urls_from(args)
    model_name = Path(cpp).name if cpp else args.model
    print(f"рилсов к распознаванию: {len(urls)} · модель {model_name}", file=sys.stderr)

    result, failed = {}, []
    for i, url in enumerate(urls, 1):
        code = short_code(url)
        txt = work / f"{code}.txt"
        if txt.exists():
            result[code] = txt.read_text(encoding="utf-8").strip()
            print(f"[{i}/{len(urls)}] {code} — из кэша", file=sys.stderr)
            continue

        audio = work / f"{code}.m4a"
        if not audio.exists():
            cmd = [tool_path("yt-dlp"), "-q", "--no-warnings", "-f", "ba", "-x",
                   "--audio-format", "m4a", "-o", str(work / f"{code}.%(ext)s"), url]
            if args.cookies:
                cmd[1:1] = ["--cookies-from-browser", args.cookies]
            if subprocess.run(cmd).returncode != 0 or not audio.exists():
                failed.append((code, "скачивание"))
                print(f"[{i}/{len(urls)}] {code} — не скачался", file=sys.stderr)
                continue

        if cpp:
            wav = work / f"{code}.wav"
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(audio),
                            "-ar", "16000", "-ac", "1", str(wav)])
            w = subprocess.run(["whisper-cli", "-m", cpp, "-l", args.lang, "-otxt",
                                "-of", str(work / code), "-f", str(wav)],
                               capture_output=True, text=True)
            wav.unlink(missing_ok=True)
        else:
            w = subprocess.run(["whisper", str(audio), "--model", args.model,
                                "--language", args.lang, "--output_format", "txt",
                                "--output_dir", str(work), "--verbose", "False"],
                               capture_output=True, text=True)
        if w.returncode != 0 or not txt.exists():
            failed.append((code, "распознавание"))
            print(f"[{i}/{len(urls)}] {code} — whisper упал", file=sys.stderr)
            continue

        result[code] = txt.read_text(encoding="utf-8").strip()
        audio.unlink(missing_ok=True)
        print(f"[{i}/{len(urls)}] {code} — {len(result[code])} симв.", file=sys.stderr)

    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nготово: {len(result)} из {len(urls)} → {args.out}", file=sys.stderr)
    if failed:
        print("не вышло: " + ", ".join(f"{c} ({why})" for c, why in failed), file=sys.stderr)
        if any(why == "скачивание" for _, why in failed) and not args.cookies:
            print("Instagram мог не отдать рилс анонимно — повтори с "
                  "--cookies chrome", file=sys.stderr)


if __name__ == "__main__":
    main()
