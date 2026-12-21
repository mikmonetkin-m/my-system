#!/usr/bin/env bash
# Публикатор: шлёт готовый контент в личный Telegram-бот Михаила.
# Каждый элемент — ОТДЕЛЬНЫМ сообщением: дата | видео/карусель | текст.
set -euo pipefail

# Opt-in strict route validates before credentials, FFmpeg or network use.
if [ "${1:-}" = "guarded-batch" ]; then
  shift
  exec python3 "$(dirname "$(readlink -f "$0")")/guarded_batch.py" "$@"
fi

CFG="${PUBLIKATOR_CONFIG:-/root/.config/publikator.json}"
TOKEN="${TELEGRAM_PUBLIKATOR_TOKEN:-}"
CHAT="${TELEGRAM_PUBLIKATOR_CHAT:-}"
if { [ -z "$TOKEN" ] || [ -z "$CHAT" ]; } && [ -f "$CFG" ]; then
  TOKEN=$(python3 -c "import json;print(json.load(open('$CFG')).get('token',''))")
  CHAT=$(python3 -c "import json;print(json.load(open('$CFG')).get('chat_id',''))")
fi
API="https://api.telegram.org/bot$TOKEN"

read_text(){ if [ -f "$1" ]; then cat "$1"; else printf '%s' "$1"; fi; }
ok(){ python3 -c "import sys,json;d=json.load(sys.stdin);sys.exit(0 if d.get('ok') else 1)"; }

send_text(){ curl -s "$API/sendMessage" --data-urlencode "chat_id=$CHAT" \
   --data-urlencode "text=$(read_text "$1")" -d disable_web_page_preview=true | ok; }
send_date(){ [ -n "${1:-}" ] || return 0; echo "→ дата: $1"; send_text "📅 Публикация: $1"; }

send_reel(){ # $1=видео $2=текст  (дата — через env DATE)
  send_date "${DATE:-}"
  echo "→ видео: $1"
  # 25.11: обложка = первый кадр (с хуком) + размеры — иначе Telegram показывает превью без надписи
  local th; th=$(mktemp --suffix=.jpg)
  ffmpeg -v error -y -i "$1" -frames:v 1 -vf "scale=320:-2" -q:v 3 "$th"
  local wh; wh=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$1")
  local dur; dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$1" | cut -d. -f1)
  curl -s "$API/sendVideo" -F "chat_id=$CHAT" -F "video=@$1" -F "supports_streaming=true" \
    -F "width=${wh%x*}" -F "height=${wh#*x}" -F "duration=${dur:-0}" \
    -F "thumbnail=attach://thumb" -F "thumb=@$th" | ok
  rm -f "$th"
  echo "→ текст отдельным сообщением"; send_text "$2"; }

send_carousel(){ # $1=текст, далее картинки (дата — через env DATE)
  local cap="$1"; shift
  send_date "${DATE:-}"
  local media="[" first=1 i=0 forms=()
  for img in "$@"; do
    [ $first -eq 1 ] || media+=","
    media+="{\"type\":\"photo\",\"media\":\"attach://p$i\"}"
    forms+=(-F "p$i=@$img"); first=0; i=$((i+1))
  done; media+="]"
  echo "→ карусель: $# картинок альбомом"
  curl -s "$API/sendMediaGroup" -F "chat_id=$CHAT" "${forms[@]}" -F "media=$media" | ok
  echo "→ текст отдельным сообщением"; send_text "$cap"; }

# batch: JSON-список постов. Каждый пост шлётся как date|media|text отдельными сообщениями.
# [{"date":"14.11 10:00","type":"reel","video":"v.mp4","text":"t.txt"},
#  {"date":"15.11","type":"carousel","images":["a.jpg","b.jpg"],"text":"c.txt"}]
send_batch(){ python3 - "$1" <<'PY'
import json,sys,subprocess,os
posts=json.load(open(sys.argv[1]))
me=os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])),"") # noop
script="/root/.claude/skills/publikator/publikator.sh"
for n,p in enumerate(posts,1):
    env=dict(os.environ); 
    if p.get("date"): env["DATE"]=str(p["date"])
    if p.get("type")=="carousel":
        cmd=[script,"carousel",p["text"],*p["images"]]
    else:
        cmd=[script,"reel",p["video"],p["text"]]
    print(f"=== пост {n}/{len(posts)} ({p.get('type','reel')}) ===")
    subprocess.run(cmd,env=env,check=True)
print("batch готов")
PY
}

case "${1:-}" in
  init)   curl -s "$API/getUpdates" | python3 -c 'import sys,json
d=json.load(sys.stdin)
ids={u.get("message",{}).get("chat",{}).get("id") for u in d.get("result",[])}
ids={x for x in ids if x}
print("chat_id кандидаты:", ids or "пусто — нажми Start у бота и повтори")';;
  date)      shift; send_date "$1"; echo "ok";;
  text)      shift; send_text "$1"; echo "ok";;
  reel)      shift; send_reel "$1" "$2"; echo "ok";;
  carousel)  shift; send_carousel "$@"; echo "ok";;
  batch)     shift; send_batch "$1";;
  *) echo "usage: publikator.sh {init|date D|text T|reel VIDEO TEXT|carousel TEXT IMG...|batch manifest.json}  (дата для reel/carousel: DATE=... перед командой)"; exit 2;;
esac
