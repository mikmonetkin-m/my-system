# My System — Единый переносимый комплект правил и модулей для AI-агентов

Этот репозиторий содержит переносимый набор глобальных правил, инструкций и рабочих модулей для AI-агентов (**Antigravity**, **Gemini**, **Codex** и совместимых инструментов). Комплект очищен от личных секретов, `.env`, паролей и приватных данных.

## Подключение глобальных правил

При запуске агента в этой папке (или после установки правил в глобальную папку `.gemini`) агент **обязан** прочитать и соблюдать все правила из каталога `global-rules/`:

1. [`global-rules/quota-model-hint.md`](global-rules/quota-model-hint.md) — оценка сложности задачи в начале диалога и подсказка по выбору `Thinking effort` (`Low` / `High` / `Extra High`) для экономии квоты.
2. [`global-rules/accuracy-critical-thinking.md`](global-rules/accuracy-critical-thinking.md) — режим максимальной точности, проверяемости источников и критического мышления (запрет на выдумывание фактов и неверные ссылки).
3. [`global-rules/workspace-hygiene.md`](global-rules/workspace-hygiene.md) — гигиена рабочего пространства, хранение файлов в текущем workspace, резервные копии перед правками и защита секретов.

## Структура комплекта и рабочие модули

- `GEMINI.md` — мастер-инструкция для Antigravity / Gemini.
- `AGENTS.md` — идентичная мастер-инструкция для Codex / универсальных агентов.
- `global-rules/` — глобальные правила агента (`trigger: always_on`).
- `copywriting-system/` — система копирайтинга и продающих текстов ([`copywriting-system/README.md`](copywriting-system/README.md), [`copywriting-system/Единые_правила_текстов.md`](copywriting-system/Единые_правила_текстов.md), [`copywriting-system/Система продающих текстов.md`](copywriting-system/Система%20продающих%20текстов.md)).
- `shared-skills/` — библиотека переиспользуемых навыков (скиллов) для контента, анализа, дизайна и автоматизации ([`shared-skills/README.md`](shared-skills/README.md)).
- `УСТАНОВИТЬ_ПРАВИЛА.bat` — установка/обновление правил из `global-rules/` в глобальную папку пользователя (`%USERPROFILE%\.gemini\config\rules\`) в один клик (Windows).
- `ОБНОВИТЬ.bat` — подтягивает свежие изменения из GitHub (`git pull --ff-only`) и сразу обновляет локальные глобальные правила.

## Быстрый старт (Windows)

1. Склонируйте репозиторий в удобную папку:
   ```cmd
   git clone https://github.com/mikmonetkin-m/my-system.git
   ```
2. Запустите `УСТАНОВИТЬ_ПРАВИЛА.bat` двойным кликом — все файлы из `global-rules\` скопируются в `%USERPROFILE%\.gemini\config\rules\`.
3. Для получения обновлений в дальнейшем запускайте `ОБНОВИТЬ.bat`.
