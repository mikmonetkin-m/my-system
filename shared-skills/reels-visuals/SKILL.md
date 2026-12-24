---
name: reels-visuals
description: "Единый стандарт (VISUAL_STYLE_NB.md) и 5-осевой генератор промптов для фоновых картинок Reels под Nano Banana (9:16, тихий комфорт, без лица, тёмный центр под белый текст, безопасные отступы). Использовать при генерации фонов для Reels, подготовке ТЗ для Nano Banana / Flow и настройке Visual QA в ReelsMaker."
---

# Reels Visuals (Nano Banana Standard)

Единственный источник правды: `/root/Claude/shared-skills/reels-visuals/VISUAL_STYLE_NB.md`
(зеркалируется в `/root/.codex/skills/reels-visuals/` через симлинк).

## Генератор пачек промптов (без дублей)
```bash
python3 /root/Claude/shared-skills/reels-visuals/scripts/gen_nb_prompts.py --count 10
```
Параметры:
- `--count N` (по умолчанию `10`, можно `15`, `20`).
- `--seed S` (опционально для воспроизводимости).
- `--json` (вывод в JSON для ReelsMaker / агентов).

Перед выдачей промптов обязательно соблюдать все разделы `VISUAL_STYLE_NB.md` (А–Д).
