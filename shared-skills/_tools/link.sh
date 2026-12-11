#!/usr/bin/env bash
# Подключает каждый навык из общей папки к Claude Code и Codex ссылкой.
# Гермес читает папку целиком через skills.external_dirs.
set -euo pipefail
SHARED=/root/Claude/shared-skills
for agent_dir in /root/.claude/skills /root/.codex/skills; do
  mkdir -p "$agent_dir"
  for skill in "$SHARED"/*/; do
    name=$(basename "$skill")
    [ -f "$skill/SKILL.md" ] || continue
    target="$agent_dir/$name"
    if [ -L "$target" ]; then
      [ "$(readlink -f "$target")" = "$(readlink -f "$skill")" ] && continue
      ln -sfn "${skill%/}" "$target"; echo "исправлена ссылка: $target"
    elif [ -e "$target" ]; then
      echo "ВНИМАНИЕ: $target — личная копия, не ссылка. Слить в общую папку вручную."
    else
      ln -s "${skill%/}" "$target"; echo "подключено: $target"
    fi
  done
done
grep -q "$SHARED" /root/.hermes/config.yaml && echo "Гермес: external_dirs указывает на общую папку" || echo "ВНИМАНИЕ: Гермес не подключён к $SHARED"
