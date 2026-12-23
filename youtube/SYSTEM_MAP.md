# SYSTEM_MAP — Контур YouTube Factory (актуально на 2026-12-16)

[Общие настройки студии и резалки](STUDIO_SETTINGS.md) — монтаж, Whisper, обложки, обмен клипами, хранение и проверка.

> **Обязательные регламенты:**
> [/root/Claude/youtube/CONTRACT_v4.md](/root/Claude/youtube/CONTRACT_v4.md) — строгий единый стандарт `storyboard.json` v4.0, валидации, профилей и сборки (`hermes-01`).
> - [/root/Claude/youtube/SCRIPT_PIPELINE.md](/root/Claude/youtube/SCRIPT_PIPELINE.md) — конвейер сценариев, хуков 0–90 с и списка ассетов.
> - [/root/Claude/youtube/EDITOR_STANDARD.md](/root/Claude/youtube/EDITOR_STANDARD.md) — стандарт монтажа и рендера FFmpeg v3.2 (включая Модуль 0).

## 1. Компоненты и службы
- **Завод рендера:** /root/Claude/youtube/factory/factory_worker.py (yt_factory.service)
- **Аудио-миксер:** /root/Claude/youtube/factory/audio_mixer.py (whooshes, impacts, ui, music, loudnorm=-14)
- **Транспорт Google Drive API:** /root/Claude/youtube/factory/gdrive_sync.py (Service Account gdrive_key.json, GDRIVE_ROOT_FOLDER_ID)
- **Watchdog:** /root/Claude/youtube/factory/watchdog.py (cron каждые 5 минут: */5 * * * *)
- **Telegram-пульт:** /root/Claude/youtube/downloader-bot/yt_factory_panel.py (ideo-bot.service, @zabiray_video_bot)
- **Редактор кадров:** /root/Claude/youtube/tools/redaktor-kadrov/ (
edaktor-kadrov.service, 127.0.0.1:8100)

## 2. Хранилище (Google Drive API — папка YT_Factory)
- YT_Factory/YouTube_Inbox/<project_name>/ — входящие исходники (	imeline.json / manifest.json, аудио .mp3/.wav, изображения, .ass/оверлеи).
- YT_Factory/YouTube_Review/<project_name>/ — исходники после успешного рендера (ожидают подтверждения или пересборки).
- YT_Factory/YouTube_Ready/ — готовые отрендеренные видео (<project_name>.mp4) и контактные листы контрольных кадров.

## 3. Логика очереди и защиты исходников
1. **Триггер:** папка в YouTube_Inbox/<project_name>/ запускается автоматически, когда в ней есть аудио + изображения/сценарий.
2. **Рендер и выгрузка:** покадровая сборка clip_XXX.mp4 + concat + приёмка (fprobe, fmpeg -v error -xerror) + контактный лист → выгрузка .mp4 и контактного листа в YouTube_Ready/ через MediaFileUpload(..., resumable=True) + ссылка в Telegram.
3. **Защита исходников:** после рендера папка перемещается из YouTube_Inbox/<project_name>/ в YouTube_Review/<project_name>/.
4. **Управление из Telegram:**
   - «🔄 Пересобрать» — перемещение обратно в YouTube_Inbox/<project_name>/.
   - «✅ Опубликовано / Очистить» (с подтверждением) — удаление исходников из YouTube_Review/<project_name>/ и MP4 из YouTube_Ready/.

## 4. Раскадровка исходного выпуска

- Локальный вход принимает отдельную папку проекта в `/root/Claude/_inbox`. Положите сюжет в `input/story.txt` или сценарий в `input/script.txt`. Без озвучки план хранит реплики и словесные привязки без секунд. После добавления `input/voice.mp3` завод сопоставляет сохранённый план с Whisper. Ролик в `input/` используется для извлечения речи и превью. Немой исходник для монтажа кладите в `input/media`.
- `factory_worker.py --watch-local PROJECT_DIR` наблюдает за входными файлами одного локального проекта и запускает те же этапы, что `--local`, после их изменения. Ожидаемые кадры кладите по путям из `chto_dobavit.md`. Режим не подключается к боевой очереди или Telegram.
- `factory_worker.py --plan-only PROJECT_DIR` запускает штатный шаг «План кадров» в локальной папке и завершает работу до рендера. Читаемый вывод сохраняется в `plan_kadrov.md`, список недостающих материалов — в `chto_dobavit.md`. При сбое подбора в обоих файлах указана причина остановки.
- Локальный прогон: `youtube/downloader-bot/.venv/bin/python -B youtube/factory/factory_worker.py --local /путь/к/тестовой/папке`. Он не включает очередь, Google Drive и Telegram. Код 2 означает ожидание озвучки, модели или материалов.
- Вход: `input/voice.mp3`, `input/script.txt`, `input/brief.md`, `input/sources.md` и изображения или немые клипы в `input/media`. На выходе сценарии `script_clean.txt` и `script_lumen.txt`, таймкоды Whisper и `storyboard.json`. Готовые проекты с собственным манифестом по-прежнему идут по прежнему маршруту.
- `YT_FACTORY_VISION_ADAPTER` выбирает `ollama` (по умолчанию, `127.0.0.1:11434`), `codex` или `disabled`. `YT_FACTORY_VISION_MODEL` задаёт имя модели выбранного адаптера. Для службы параметры читаются из окружения или `youtube/factory/.env`. Для локального теста задавайте их в окружении. При сбое модели завод сохраняет фразы и переходит в `waiting_for_model`. Сохранённый план рендерится и при `YT_FACTORY_VISION_ADAPTER=disabled`.
- Для отдельной локальной проверки через существующий вход ChatGPT используйте `factory_worker.py --local-codex PROJECT_DIR gpt-6.2-sol`. Завод делает один вызов Codex в режиме только для чтения и передаёт подписанные превью и фразы с таймкодами. Файл `codex_storyboard_attempt.json` фиксирует попытку и предотвращает повтор на той же тестовой папке. Для продолжения после добавления кадров используйте `--local` с той же папкой и сохранённым планом.
- В ожидании кадров положите их по точным путям из `missing_assets.json` и повторите тот же запуск. Завод использует сохранённый план, строит `timeline.json` и собирает `draft.mp4` в 1280×720, 30 fps. Для повторного выбора кадров сохраните старый план отдельно и уберите его из рабочей папки. Новая озвучка или изменение сценария, brief, источников или навыка автоматически обновляет план.
