#!/usr/bin/env bash
# Сборка PDF-гайда: HTML → PDF (размер страницы берётся из @page в HTML),
# затем контакт-лист всех страниц и автоматическая проверка (proverka.py).
# Запуск: bash sobrat.sh "путь/Гайд.html" [папка-для-обзора]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
HTML="$(realpath "$1")"
OUT_DIR="${2:-$(dirname "$HTML")}"
PDF="${HTML%.html}.pdf"
OBZOR="$OUT_DIR/obzor_$(basename "${HTML%.html}").png"
CHROME="${CHROME:-}"
if [ -z "$CHROME" ]; then
  for c in /usr/bin/google-chrome /usr/bin/chromium /root/.cache/chrome-headless-shell/chrome-headless-shell \
           /root/Claude/insta/reelfactory/node_modules/.remotion/chrome-headless-shell/linux64/chrome-headless-shell-linux64/chrome-headless-shell; do
    [ -x "$c" ] && CHROME="$c" && break
  done
fi
[ -n "$CHROME" ] || { echo "Не найден Chrome: задай CHROME=/путь"; exit 1; }
"$CHROME" --headless --no-sandbox --disable-gpu --no-pdf-header-footer \
  --virtual-time-budget=8000 "--print-to-pdf=$PDF" "file://$HTML" 2>/dev/null
uv run -q --with pymupdf --with pillow python "$HERE/proverka.py" "$PDF" "$OBZOR"
