#!/usr/bin/env bash
# Обработка голоса «A» (решение Михаила 26.11.2026): ярче, без гула низов и шума, тон его.
# Единственное место, где живёт эта цепочка. Остальные документы ссылаются сюда.
#   bash golos_a.sh ВХОД.mp4 ВЫХОД.mp4   — видео: картинка копируется, звук обрабатывается
#   bash golos_a.sh ВХОД.m4a ВЫХОД.m4a   — только звук
set -euo pipefail
IN="$1"; OUT="$2"
EQ="highpass=f=100,equalizer=f=250:t=q:w=1.2:g=-4,equalizer=f=3500:t=q:w=1.0:g=4,equalizer=f=10000:t=q:w=0.8:g=3,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,loudnorm=I=-14:TP=-1"
if ffprobe -v error -select_streams v:0 -show_entries stream=codec_type -of csv=p=0 "$IN" | grep -q video; then
  ffmpeg -hide_banner -loglevel error -y -i "$IN" -map 0:v -map 0:a -c:v copy -af "$EQ" -c:a aac -b:a 192k -ar 48000 -movflags +faststart "$OUT"
else
  ffmpeg -hide_banner -loglevel error -y -i "$IN" -af "$EQ" -c:a aac -b:a 192k -ar 48000 "$OUT"
fi
echo "голос A: $OUT"
