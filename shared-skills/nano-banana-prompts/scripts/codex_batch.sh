#!/usr/bin/env bash
# Поручить Codex одну часть пакета промптов (только текст) и сразу проверить результат.
#
#   bash codex_batch.sh <бриф.txt> <результат.json> [референс1.jpg ...]
#
# Бриф пишет координатор по шаблону из SKILL.md (раздел «Поручить другому агенту»).
# Одна часть — не больше 10 промптов и 6 картинок: 20.11 задание на 30 промптов + 14 картинок
# не уложилось в таймаут и ничего не вернуло.
set -euo pipefail
SKILL="$(cd "$(dirname "$0")/.." && pwd)"
brief="$1"; out="$2"; shift 2
imgs=(); for f in "$@"; do imgs+=("--image=$f"); done
log="${out%.json}.codex.log"
# 25.11: бриф говорил «прочитай навык», но и «не вызывай инструменты» — Codex файлы не открыл
# и написал промпты на свой вкус (28 лет, 300 слов). Теперь текст навыка вкладывается в задание целиком.
full="${out%.json}.task.txt"
{
  cat "$brief"
  printf '\n\n===== НАВЫК nano-banana-prompts — выполнять дословно, он важнее твоих привычек =====\n'
  for f in SKILL.md references/prompt-anatomy.md references/topic-mode.md; do
    printf '\n----- %s -----\n' "$f"; cat "$SKILL/$f"
  done
  if [ ${#imgs[@]} -gt 0 ]; then printf '\n----- references/reference-mode.md -----\n'; cat "$SKILL/references/reference-mode.md"; fi
  printf '\n----- examples/example-pack.json (образец формата и уровня; героинь, сцены и фразы не копировать) -----\n'
  cat "$SKILL/examples/example-pack.json"
} >"$full"
timeout "${CODEX_TIMEOUT:-900}" codex exec --skip-git-repo-check -s read-only \
  --output-schema "$SKILL/references/pack.schema.json" -o "$out" "${imgs[@]}" \
  - <"$full" >"$log" 2>&1 || { echo "Codex не вернул результат (код $?), лог: $log"; exit 2; }
python3 "$SKILL/scripts/pack.py" check "$out"
