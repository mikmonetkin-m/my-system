# Строгая приёмка точного набора (opt-in)

Это локальная проверка документов и байтов, не проверка личности автора.
Координатор включает её явно для нового этапа. Старый done/verified не является
приёмкой изменённого набора. Существующие legacy-команды остаются доступны.

Manifest — непустой JSON-массив объектов публикатора: `video` + `text`
(или `type: carousel`, `images`, `text`), опционально `date`, `type: reel`.
Все пути абсолютные, канонические, существующие локальные файлы. URL запрещены:
для ссылок отсутствует доказанная проверка удалённых байтов. Новая ссылка
не становится принятой благодаря совпадению имени или описанию.

Контролёр после независимой проверки пишет JSON:

```json
{
  "schema": 1,
  "task_id": "t_...",
  "scope": "review_remaining_v2",
  "stage": "preview",
  "verdict": "accepted",
  "executor": "video/codex/run-id",
  "reviewer": "kontrolyor/claude/run-id",
  "reviewer_role": "kontrolyor",
  "evidence": "Что лично открыл и проверил; замечания",
  "files": {"/absolute/manifest.json": "sha256", "/absolute/video.mp4": "sha256", "/absolute/text.txt": "sha256"}
}
```

`files` — точное равенство всему набору, включая сам manifest. Получить инвентарь
можно `inventory('/absolute/manifest.json')` из `artifact_gate.py`; это не
заменяет визуальную/смысловую проверку. `stage` — preview или ready;
`verdict` accepted допустим только при реальной приёмке данной стадии.
Для отказа — `verdict: rejected`; шлюз его не пропустит.

Проверка без побочных действий:

```sh
python3 /root/Claude/shared-skills/auto-task-router/artifact_gate.py --task t_ID --scope VERSION --manifest /abs/manifest.json --verdict /abs/verdict.json --purpose preview
```

В `zapusk.sh kontrolyor` включение: `ZAPUSK_GATE_MANIFEST`,
`ZAPUSK_GATE_SCOPE`, `ZAPUSK_GATE_VERDICT` (новый, ещё не существующий путь),
`ZAPUSK_GATE_PURPOSE=preview|ready` (по умолчанию ready).
Даже `ZAPUSK_BEZ_TG=1` не отключает проверку. Слова из отчёта больше не
интерпретируются как приёмка. Legacy-отчёт только уведомляет о наличии отчёта.
Launcher не запускает Контролёра автоматически после исполнителя.

`zadacha.py done t_ID "итог" --ot ... --provereno --fail /abs/manifest.json
--gate-manifest /abs/manifest.json --gate-scope VERSION --gate-verdict /abs/verdict.json`
проверяет ready до обращения к Store и сохраняет ссылку и хеш вердикта в задаче.
Это снимок приёмки, а не обещание неизменности файлов в будущем. При доставке
проверка выполняется заново. Прямые операции с Store/старый done не защищены.

Доставка — отдельное разрешение координатора на основании реального решения
Михаила, а не вывод из accepted. JSON разрешения:

```json
{"task_id":"t_ID","scope":"VERSION","verdict_sha256":"sha256 самого verdict.json","action":"deliver","authorized_by":"mikhail","destination":"telegram:CHAT_ID","source_event":"точная запись решения в существующей задаче пульта"}
```

```sh
bash /root/Claude/shared-skills/publikator/publikator.sh guarded-batch /abs/manifest.json --task t_ID --scope VERSION --verdict /abs/verdict.json --permission /abs/permission.json --check-only
```

Без `--check-only` это реальная доставка: применять только при разрешении.
Проверяется фактический chat ID из существующих env/config, отдельное разрешение,
ready и точные байты. Отправляются проверенные копии из приватной временной папки,
затем папка удаляется. Частичная отправка при сетевом сбое возможна; автоматического
повтора и защиты от повторной доставки нет.

Границы: JSON не подписан, reviewer/source_event — утверждения доверенного
координатора, не аутентификация и не автоматическое чтение решения из БД.
Общий пользователь может подделать документы/изменить код. Нет защиты произвольного
ответа LLM, прямого Telegram/curl/hermes, старого batch/reel/text, UI пульта.
Нет сетевой проверки URL, скрытого фонового процесса, новой очереди или реестра.
Для принятой URL-версии нужен отдельный доказанный маршрут; здесь она запрещена.
