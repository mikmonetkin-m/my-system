#!/usr/bin/env bash
# Метаданные + расшифровка ролика YouTube (автосубтитры) через yt-dlp (uvx, без установки).
# Использование: yt_video.sh <ссылка> <папка_вывода> [язык=ru]
# Результат: <id>.info.json, <id>.<lang>.json3, transcript.txt (блоки по 30 сек), meta.md
# Если субтитров нет — скачать аудио (yt-dlp -x) и расшифровать навыком transcribe.
set -euo pipefail
URL="$1"; OUT="$2"; LANG_="${3:-ru}"
UVX="${UVX:-/root/.local/bin/uvx}"
mkdir -p "$OUT"
"$UVX" yt-dlp -q --no-warnings --skip-download --write-info-json --write-auto-subs --write-subs \
  --sub-langs "${LANG_},${LANG_}-orig" --sub-format json3 -o "$OUT/%(id)s.%(ext)s" "$URL" || true
python3 -I - "$OUT" <<'PY'
import glob, json, sys, os
out = sys.argv[1]
info = glob.glob(os.path.join(out, "*.info.json"))
subs = sorted(glob.glob(os.path.join(out, "*.json3")), key=lambda f: ("-orig" not in f))
if info:
    i = json.load(open(info[0], encoding="utf-8"))
    with open(os.path.join(out, "meta.md"), "w", encoding="utf-8") as f:
        f.write(f"# {i.get('title')}\n\nКанал: {i.get('channel')} ({i.get('uploader_id')}), подписчиков: {i.get('channel_follower_count')}\n"
                f"Дата: {i.get('upload_date')}, длительность: {i.get('duration')} с, просмотры: {i.get('view_count')}, лайки: {i.get('like_count')}, комментарии: {i.get('comment_count')}\n\n"
                f"## Описание\n\n{i.get('description','')}\n\n## Главы\n\n" + "\n".join(f"- {int(c['start_time'])//60:02d}:{int(c['start_time'])%60:02d} {c['title']}" for c in (i.get('chapters') or [])) + "\n")
if subs:
    d = json.load(open(subs[0], encoding="utf-8"))
    lines, cur, buf = [], None, ""
    for e in d.get("events", []):
        s = "".join(x.get("utf8", "") for x in e.get("segs", []) or []).replace("\n", " ").strip()
        if not s:
            continue
        t = e["tStartMs"] // 1000
        if t // 30 != cur:
            if buf:
                lines.append(buf.strip())
            cur, buf = t // 30, f"[{t//60:02d}:{t%60:02d}] "
        buf += s + " "
    lines.append(buf.strip())
    open(os.path.join(out, "transcript.txt"), "w", encoding="utf-8").write("\n".join(lines))
print(f"meta={'yes' if info else 'no'} transcript={'yes' if subs else 'NO — нужен transcribe'} -> {out}")
PY
