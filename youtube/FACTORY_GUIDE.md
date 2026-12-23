# YouTube Factory на сервере

[Общие настройки студии и резалки](STUDIO_SETTINGS.md) — монтаж, Whisper, обложки, обмен клипами, хранение и проверка.

Открывайте этот файл из Antigravity, Codex или SSH на `hermes-01`. Рабочая папка — `/root/Claude`. Для ручного открытия навыков достаточно доступа к этим файлам. Автоматическое обнаружение навыков Antigravity в этом workspace не проверено.

## Навыки и инструкции

| Что нужно | Где открыть |
|---|---|
| Общий навык YouTube | [youtube-mentorship/SKILL.md](../shared-skills/youtube-mentorship/SKILL.md) |
| Редакторский канон YouTube v4 | [CANON_YOUTUBE.md](CANON_YOUTUBE.md) |
| Как разбирать референс и проверять монтаж | [Референс и ряд кадров](../shared-skills/youtube-mentorship/references/seriya-kadrov.md) · [Чек-лист](../shared-skills/youtube-mentorship/references/anti-shablon.md) |
| Сценарий и технический стандарт | [Конвейер сценариев](SCRIPT_PIPELINE.md) · [Стандарт монтажа](EDITOR_STANDARD.md) |
| Устройство завода и параметры запуска | [SYSTEM_MAP.md](SYSTEM_MAP.md) |
| Telegram-пульт, версии и приёмка | [TELEGRAM_WORKFLOW.md](TELEGRAM_WORKFLOW.md) |

Codex и Claude Code уже имеют ссылки на общий `youtube-mentorship` в своих каталогах навыков. Любой клиент с доступом к серверной папке может прочитать тот же `SKILL.md` напрямую. Для Antigravity первая инструкция может быть такой.

> Открой `/root/Claude/youtube/FACTORY_GUIDE.md` и следуй общему навыку и инструкции v4. Работай с папкой проекта, которую я укажу. Первый проход — только «План кадров».

## Что запускает завод

| Этап | Код |
|---|---|
| Приём проекта, извлечение речи и локальный запуск | [factory_worker.py](factory/factory_worker.py) |
| Превью, план по репликам, проверка имён и список пробелов | [storyboard.py](factory/storyboard.py) |
| Выбор адаптера и запуск Codex через существующий вход ChatGPT | [storyboard_adapters.py](factory/storyboard_adapters.py) · [storyboard_codex.py](factory/storyboard_codex.py) |
| Подготовка сценария для записи | [text_prep.py](factory/text_prep.py) |
| Сборка FFmpeg по сохранённому таймлайну | [dots_renderer.py](factory/dots_renderer.py) |

## Первый проход на новом выпуске

Создайте папку проекта в `/root/Claude/_inbox`. Положите `input/story.txt` или `input/script.txt`. При наличии добавьте `input/voice.mp3`, `input/brief.md`, `input/sources.md` и медиа в `input/media/`. Ссылку на референс и выводы из его разбора запишите в brief. Для извлечения речи и превью из исходного ролика положите видео прямо в `input/`.

Для каждого проекта завод читает зафиксированную редакцию инструкции из `skill/youtube-visual-assembly/SKILL.md`. Скопируйте туда общую v4 до первого прохода. Так позже можно продолжить тот же план с той же редакцией правил.

```bash
cd /root/Claude
project=/root/Claude/_inbox/ИМЯ_ПРОЕКТА
if [ ! -e "$project/skill/youtube-visual-assembly/SKILL.md" ]; then
  install -D -m 0644 youtube/CANON_YOUTUBE.md \
    "$project/skill/youtube-visual-assembly/SKILL.md"
fi
YT_FACTORY_VISION_ADAPTER=codex YT_FACTORY_VISION_MODEL=gpt-6.2-sol \
  youtube/downloader-bot/.venv/bin/python -B youtube/factory/factory_worker.py \
  --plan-only "$project"
```

Эта команда использует существующий вход Codex в ChatGPT. Запускайте на локальной тестовой папке. Код выхода 2 означает ожидание. Причина и список файлов находятся в `chto_dobavit.md` и `missing_assets.json`. Редакторский план — в `plan_kadrov.md`, сохранённые данные завода — в `storyboard.json`. Без озвучки словесные якоря сохраняются без секунд.

## Продолжение из сохранённого плана

Добавьте запрошенные файлы по указанным путям и, если её ещё нет, озвучку. Для сборки без модели используйте ту же папку.

```bash
cd /root/Claude
project=/root/Claude/_inbox/ИМЯ_ПРОЕКТА
YT_FACTORY_VISION_ADAPTER=disabled \
  youtube/downloader-bot/.venv/bin/python -B youtube/factory/factory_worker.py \
  --local "$project"
```

При наличии всех обязательных файлов завод создаст `timeline.json` и `draft.mp4` в папке проекта. Для слежения за входными файлами одного проекта используйте `--watch-local` с тем же путём. Локальные команды не запускают боевую очередь и Telegram.

## Доступ с другого клиента

Откройте подключение к серверу `hermes-01` и папку `/root/Claude`. Проверьте в терминале этого клиента `hostname`, `id -un` и чтение `/root/Claude/youtube/FACTORY_GUIDE.md`. Если открыт Git-чекаут, учтите, что рабочий код `youtube/factory` и локальные выпуски не входят в Git этого workspace. Если клиент работает от другого пользователя, проверьте доступ к `/root` и папке проекта. Настройки Antigravity и права на сервере не менялись.
