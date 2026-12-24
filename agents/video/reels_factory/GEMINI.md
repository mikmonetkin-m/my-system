# Единые инструкции Reels Factory (Antigravity и Codex)

Перед любой работой с хуками, описаниями и пачками Reels в `/root/Claude/agents/video/reels_factory/` Antigravity и Codex ОБЯЗАНЫ:

1. **Прочитать единственный мастер-стандарт** `/root/Claude/shared-skills/huki/HOOK_ENGINEERING.md`. Навыки и промпты только ссылаются на него; локальная ссылка `.agent/skills/faceless-reels-pipeline` ведёт в общую папку.
2. **Сверяться с двумя базами во избежание дублей и повторения брака:**
   - `/root/Claude/agents/video/reels_factory/approved_hooks.json` — утверждённый золотой фонд;
   - `/root/Claude/agents/video/reels_factory/rejected_hooks.json` — архив отклонённого брака.
3. **Запрещена серверная ИИ-генерация новых хуков:** новые хуки в очередь попадают только через импорт готового JSON (`POST /api/hooks/import` в Пульте или `generate_batch.py --import-file`), а готовая пачка в `batch.json` собирается командой `python3 run_batch.py --from-batch` (по умолчанию отправляет готовую пачку в Telegram Публикатор и выгружает копию на Яндекс.Диск; для пропуска Публикатора нужен флаг `--yandex-only`).
