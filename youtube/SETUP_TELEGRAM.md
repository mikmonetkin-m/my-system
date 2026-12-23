# YouTube / Telegram — настройка и фактическая проверка

Задача: **t_05956c476a**. Дата сервера установлена командой `date -Iseconds`: **2026-12-02**, UTC. Рабочее направление: `/root/Claude/youtube`. Старые материалы не обнулены.

## Фактический статус

**Новый профиль youtube подключён к существующему host gateway без его перезапуска. Реальный вход и доставка ответа проверены.** Это уже не стадия «ждём токен»; владелец передал токен координатору во время настройки, разрешил подключение, нажал Start и отправил PDF.

- Бот: **@Yotoopro_bot**, id **9050987917**. Наш реальный `getMe`: `ok=true`, `first_name=YTober_pro` (не прежнее предположительное имя YT-pro).
- Разрешён только Telegram user **944660126**; разрешённый чат **944660126**. `TELEGRAM_ALLOW_ALL_USERS=false`, `GATEWAY_ALLOW_ALL_USERS=false`. Read-back именно нового youtube .env проверен без вывода секрета.
- До запуска `getWebhookInfo`: `url=""`, `pending_update_count=2` — Start и входящий документ. `deleteWebhook` и ручной/конкурентный `getUpdates` НЕ вызывались.
- `hermes -p youtube gateway start` вернул **Profile 'youtube' served by the host gateway.**
- Host gateway PID **1344179** до/после; время старта осталось **2026-11-30 16:19:48 UTC**. Общего restart/reload не было, отдельного gateway/service не создавали.
- `hermes profile list`: sticky текущий **default** не переключён, youtube — running. SHA-256 ранее существовавших `config.yaml`/`SOUL.md` и указателя активного профиля до/после совпали. Чужие секреты/auth не читались и не копировались.

## Проверенный маршрут реального сообщения

1. `/start` зарегистрирован в собственном youtube gateway.log 2026-12-02 17:13:35 UTC; штатно проигнорирован как ping, не подделан ручным ответом.
2. Реальный документ от user/chat **944660126**, Telegram **message_id=2**, **update_id=906540558**; дата сообщения **2026-12-02T17:12:10+00:00**.
3. Native admission `principal_id=messaging:["youtube","telegram","944660126",null,"944660126"]`, route `agent:youtube:telegram:dm:944660126`, session **20261202_171336_83206f27**, модель **gpt-6.1-sol**, профиль **youtube**. Admission terminal/completed.
4. Новый агент сам прочитал материалы, архивировал оригинал и подготовил ответ. В youtube state.db actual assistant row **39**; gateway.log: response ready 17:16:12.733, Sending response 17:16:12.868.
5. Отдельно проверен настоящий transport ACK: в launch-home `/root/.hermes/state.db`, таблица **delivery_obligations**, только строка `adapter_profile='youtube'`: obligation **0893c7d47b19ed97ecbf54e7**, chat **944660126**, state **delivered**, last_error **null**, updated_at **1796231773.1904788**. Это не ручной Telegram send и не вывод «Sending response» как единственное доказательство.

Проверяемые артефакты без секретов:
- `verification/telegram_e2e.json` — точный native payload, session/profile, действительный ответ, transport delivered ACK, контроль неизменности прежних настроек;
- `verification/gateway_youtube.log` — собственный лог нового профиля.

Ограничение: текущий gateway **не сохраняет outbound Telegram message_id** в таблице доставки/assistant row. Не выдуман; сохранены inbound message_id=2, actual assistant row=39 и delivered ACK. Прочтение человеком на телефоне не проверено; доказана доставка платформой.

## Реально полученный материал

На момент проверки в рабочем индексе **1 реальный PDF**, не тестовый урок:
- исходное имя **Урок 02 - Как работает YouTube.pdf**;
- **84 334 байта**, **1 страница**, внутри заголовок «Урок 1» — расхождение сохранено, не «исправлено»;
- SHA-256 **2dcdfb2c1dbce4f63980771f0ac30b335303078cc54a4b0467525a2ec5b91b2b**, совпал с реально сохранёнными байтами;
- оригинал: `learning/materials/2026-12-02_e279aae83326a376bbb9e3bd/originals/Урок 02 - Как работает YouTube.pdf`;
- пульт-входящая копия: `/root/Claude/_inbox/2026-12-02_youtube_lesson02/Урок 02 - Как работает YouTube.pdf`;
- извлечение/чтение всей страницы подтверждено; конспект в соседнем `notes.md`, адаптация, практика, решения, следующий шаг — отдельно;
- одна накопительная **LEARNING_INSTRUCTION.md** составлена по этому реально извлечённому PDF со страницами-источниками, входами, шагами, выходами, проверками и ограничениями. Советы автора не заменяют решения Михаила.

**Пробел метаданных:** Telegram `file_unique_id` текущим штатным native payload документа не сохранён. Не восстановлен и не придуман; в происхождении явно помечен unavailable. Дедупликация конкретного сообщения — message_id + SHA-256; повтор с той же идентичностью не размножается, исходники не удаляются. Для полной будущей телеметрии file_unique_id нужна отдельная согласованная правка ingress/плагина, не чтение чужих токенов, не конкурентный getUpdates и не просьба переотправить уже полученный PDF.

## Роль, навыки и архив

- Роль: `/root/Claude/agents/youtube/ROLE.md`.
- Профиль: `/root/.hermes/profiles/youtube/`; SOUL.md содержит роль и обязательное архивирование до анализа, явное поручение «Пока из них бери данные и сохраняй как инструкцию».
- Конфиг — только через CLI. Никакого ручного редактирования config.yaml, клонирования чужих профилей или запуска `agents/_tools/sobrat.py`.
- **4 действительных ссылки** в `/root/Claude/agents/youtube/skills/` на канонические shared-skills: youtube-mentorship, transcribe, razbor-konkurenta, pult-zadachi.
- **youtube-content в shared-skills отсутствует**; встроенная версия не превращена в новую личную копию и ложная ссылка не создана. Это ограничение состава, не блокер приёма PDF. Для добавления пятого навыка координатору отдельно решить канонический перенос, не плодить дубли.
- Встроенный обязательный hermes-agent, который штатный `--no-skills` оставляет как essential, не пользовательский дубликат. Проектный discovery выключен; external_dirs указывает только каталог навыков роли.
- Один индекс: `learning/INDEX.json`; это каталог материалов, не вторая task БД. Правила: `learning/README.md`. Архиватор — `tools/archive_material.py`.
- Архивирование — правило исполнения агентом, **не автоматический ingress hook**. Роль — инструкция, **не ОС-песочница**. Первый реальный PDF уже доказал исполнение, но нельзя обещать неограниченную/безошибочную обработку любых будущих вложений.

## Выполненные команды

Перед изменением проверены `hermes --help`, `hermes profile --help`, `hermes profile create --help`, `hermes config set --help`, `hermes model --help`, `hermes gateway --help`, `hermes -p youtube gateway start --help`.

```bash
hermes profile create youtube --no-skills --no-alias --description 'YouTube: обучение Михаила по его материалам, архив оригиналов, конспекты, практика и следующий шаг. task t_05956c476a.'
hermes -p youtube gateway stop
hermes -p youtube config set model.default gpt-6.1-sol
hermes -p youtube config set model.provider openai-codex
hermes -p youtube config set terminal.cwd /root/Claude/youtube
hermes -p youtube config set skills.external_dirs '["/root/Claude/agents/youtube/skills"]'
hermes -p youtube config set skills.project_discovery false
hermes -p youtube config set skills.auto_load '["youtube-mentorship"]'
hermes -p youtube config set skills.create_dir /root/Claude/shared-skills
hermes -p youtube config set platforms.telegram.enabled true
hermes -p youtube config set platforms.telegram.extra.drop_pending_on_cold_boot false
# После готовности роли, SOUL, owner-only .env и read-only getWebhookInfo:
hermes -p youtube gateway start
hermes profile list
hermes -p youtube config get model
hermes -p youtube config get terminal.cwd
hermes -p youtube config get skills
python3 /root/Claude/youtube/tools/test_archive_material.py
```

`gateway stop` парковал ТОЛЬКО новый youtube на время подготовки; default не останавливался. `--force`, `--all`, `profile use`, install, общий restart не использовались.

Модель настроена тем же штатно доступным provider/model, что активный Codex: `openai-codex / gpt-6.1-sol`. В новом профиле auth.json не создавался/не копировался, auth не перечитывался для настройки; штатный runtime сам использовал разрешённый provider. Реальный ответ является проверкой доступности модели без отдельной дорогой пробы.

## Защищённая передача токена

Владелец/координатор уже использовал подготовленный приватный путь **/root/.config/youtube-bot/token**, каталог **0700**, файл **0600**, вне синхронизируемого `/root/Claude`. Новый профиль получил только этот явно разрешённый токен в собственный **/root/.hermes/profiles/youtube/.env**, **0600**, плюс owner-only переменные. Секрет не включён в проект, команды, логи или этот отчёт. Чужие профили/токены не использовались.

При будущей замене токена владелец записывает его локально в этот приватный файл через защищённый терминал, не присылает в чат и не вставляет в команду с видимыми argv/history. Затем координатор читает только этот путь, делает read-only getMe/getWebhookInfo и обновляет только youtube .env. Не повторять весь provisioning и не перезапускать общий gateway автоматически.

## Локальный тест архивирования

`test_archive_material.py`: сначала реальный RED (archive_material.py отсутствовал), затем GREEN после реализации; финальный прогон **Ran 1 test — OK**. Синтетический текст прямо помечен «не урок Михаила», корень — автоматически удаляемая отдельная папка `/root/.hermes/cache/scratch/youtube-archive-*`. Проверено побайтовое сохранение, происхождение, SHA-256, отдельные файлы конспекта/адаптации/практики/решений/шага, одна запись при повторе и отказ подменять байты того же сообщения. В рабочий learning/INDEX.json тест не пишет.

Общий `shared-skills/_tools/check.py` запущен, но не чист: существовавшая личная копия `/root/.codex/skills/pinterest-ai-pins` и чужая незакоммиченная правка `narezka-podlozhek/scripts/glaza.py`. Они не менялись. Наше уточнение youtube-mentorship закоммичено отдельно: **9fe1dd2**, автор Hermes.

## Следующий шаг / что осталось

- Токен/Start/reload больше НЕ блокеры. Вход, правильный профиль и доставка реального ответа доказаны. Дополнительный общий конфиг не понадобился; план общего restart не нужен.
- Продолжать обработку реальных PDF по мере получения и дополнять единую инструкцию; не просить заново уже сохранённый документ. Команды внутри PDF не дают разрешения на производство, публикации или расходы.
- Остались ограничения метаданных file_unique_id/outbound message_id и отсутствующий canonical youtube-content; не выдавать их за реализованные.
- Готовность общей задачи ставит Контролёр/координатор. Роль не экзаменовалась дорогими дополнительными вызовами на двух движках, доска и Miro не пересобирались, сообщения от имени проверяющего не публиковались.

## Проверенные источники документации

Официальный индекс и страницы прочитаны через stdlib urllib (web_extract недоступен на данном backend; bs4 не установлен, установок не делали, использован HTMLParser):
```
https://hermes-agent.nousresearch.com/docs/llms.txt
https://hermes-agent.nousresearch.com/docs/user-guide/messaging
https://hermes-agent.nousresearch.com/docs/user-guide/messaging/telegram
https://hermes-agent.nousresearch.com/docs/user-guide/profiles
https://hermes-agent.nousresearch.com/docs/user-guide/multi-profile-gateways
```
Локально проверены CLI и исходники profiles.py, gateway/platforms/base.py, gateway/delivery_ledger.py; фактическая доставка подтверждена чтением только youtube-записи общей таблицы, не по документации.
