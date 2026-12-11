#!/usr/bin/env bash
# Скрины лендинга на ширине телефона, нарезанные на экраны по 1500 px, + один скрин компьютера.
#   skriny.sh <папка-страницы> [выходная папка]
#   skriny.sh miniprodukt /tmp/skriny
# Нужен локальный сервер: cd /root/Claude/insta/sait/site && python3 -m http.server 8080 --bind 127.0.0.1
set -e
PAGE=${1:?папка страницы, например miniprodukt}
OUT=${2:-/tmp/skriny_$PAGE}
HS=/root/.cache/chrome-headless-shell/chrome-headless-shell
FF=$(command -v ffmpeg || echo /root/.hermes/tools/ffmpeg-9.0.1-linux-x64/bin/ffmpeg)
URL="http://127.0.0.1:8080/$PAGE/?v=$RANDOM"
mkdir -p "$OUT"
# высоты с запасом: пустой низ просто будет фоном
"$HS" --no-sandbox --hide-scrollbars --window-size=360,16000 --screenshot="$OUT/full360.png" "$URL" >/dev/null 2>&1
"$HS" --no-sandbox --hide-scrollbars --window-size=1280,1000 --screenshot="$OUT/pc.png" "$URL" >/dev/null 2>&1
for i in $(seq 0 10); do
  "$FF" -v error -y -i "$OUT/full360.png" -vf "crop=360:1500:0:$((i*1500))" "$OUT/m$i.png"
done
echo "$OUT"
