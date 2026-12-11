# PULT-ZADACHI — Детальная архитектура

> Спецификация входов, выходов, состояния, зависимостей и потока данных пульта задач.

---

## 📥 Inputs (Входные данные)

| Параметр | Тип | Обязательный | Описание |
|----------|-----|--------------|----------|
| `command` | string | ✅ | Команда: `new`, `start`, `note`, `file`, `done`, `block`, `list`, `show`, `proekty` |
| `id` | string | для большинства | ID задачи (формат `t_<hash>`) |
| `project_id` | string | для `new` | ID проекта (`pins`, `insta`, `yt`, `dev`, `inbox`) |
| `kto` | enum | для `new` | Исполнитель: `codex`, `claude`, `hermes`, `mikhail` |
| `nazvanie` | string | для `new` | Название задачи |
| `poruchenie` | string | для `new` | Текст поручения дословно |
| `gotovo` | string | для `new` | Критерий готовности |
| `path` | string | для `file` | Путь к файлу |
| `rezultat` | flag | для `file` | Файл — результат задачи |
| `text` | string | для `note`/`done`/`block` | Текст заметки/итога/причины |
| `reshenie` | flag | для `note` | Пометка как решение |
| `provereno` | flag | для `done` | Подтверждение проверки |
| `kto_filter` | enum | для `list` | Фильтр по исполнителю |
| `origin` | string | всегда | Источник: `hermes`, `claude`, `codex`, `mikhail` |

---

## 📤 Outputs (Выходные данные)

| Результат | Тип | Описание |
|-----------|-----|----------|
| `task_id` | string | ID созданной/обработанной задачи |
| `task_card` | object | Полная карточка задачи (`show`) |
| `task_list` | array | Список задач (`list`) |
| `project_list` | array | Список проектов (`proekty`) |
| `file_record` | object | Запись о файле в БД |
| `status` | string | Новый статус задачи |
| `error` | string | Текст ошибки (если есть) |

---

## 🔗 Dependencies (Зависимости)

### База данных
| Компонент | Тип | Путь/Адрес | Назначение |
|-----------|-----|------------|------------|
| SQLite | Embedded | `127.0.0.1:9121` | Основное хранилище задач |
| Файловая система | Local | `/root/Claude/_inbox/` | Входные файлы |
| Файловая система | Local | `/root/Claude/mission-control/` | Скрипты, конфиги |

### CLI Инструмент
| Компонент | Путь | Назначение |
|-----------|------|------------|
| `zadacha.py` | `/root/Claude/mission-control/zadacha.py` | Основной CLI |

### Делегирование (Executors)
| Исполнитель | Команда запуска | Особенности |
|-------------|-----------------|-------------|
| Codex | `codex exec --skip-git-repo-check --sandbox workspace-write -C <dir> "..."` | Песочница, не пишет в пульт |
| Claude Code | `claude -p "Задача <id>: ..."` | Workdir=/root/Claude, тратит лимит |
| Hermes | Внутренний вызов | Через auto-task-router |
| Mikhail | Ручной | Человек |

### Внешние сервисы
| Сервис | Назначение |
|--------|------------|
| Telegram Bot API | Вход сообщений, отправка ответов |
| Cron (systemd) | Напоминания, расписание |
| Git | Версионирование файлов результатов |

---

## 💾 State (Состояние)

### Таблица tasks (основная)
| Поле | Тип | Описание |
|------|-----|----------|
| `id` | TEXT PK | `t_<hash>` |
| `project_id` | TEXT FK | `pins`, `insta`, `yt`, `dev`, `inbox` |
| `title` | TEXT | Название |
| `poruchenie` | TEXT | Текст поручения |
| `gotovo_kriteriy` | TEXT | Критерий готовности |
| `status` | TEXT | `todo`/`doing`/`review`/`done`/`blocked` |
| `kto` | TEXT | `codex`/`claude`/`hermes`/`mikhail` |
| `origin` | TEXT | `hermes`/`claude`/`codex`/`mikhail` |
| `created_at` | TEXT | ISO8601 |
| `updated_at` | TEXT | ISO8601 |
| `started_at` | TEXT | ISO8601 (при `start`) |
| `done_at` | TEXT | ISO8601 (при `done`) |

### Таблица notes
| Поле | Тип | Описание |
|------|-----|----------|
| `id` | TEXT PK | |
| `task_id` | TEXT FK | |
| `content` | TEXT | Текст заметки |
| `type` | TEXT | `note`/`reshenie`/`blocker` |
| `created_at` | TEXT | ISO8601 |

### Таблица files
| Поле | Тип | Описание |
|------|-----|----------|
| `id` | TEXT PK | |
| `task_id` | TEXT FK | |
| `path` | TEXT | Путь к файлу |
| `type` | TEXT | `input`/`rezultat` |
| `created_at` | TEXT | ISO8601 |

---

## 🔄 Data Flow (Поток данных)

```mermaid
flowchart LR
    subgraph INPUT[📥 Вход]
        CMD[CLI Command] --> PARSER
        TG[Telegram] --> PARSER
        CRON[Cron] --> PARSER
    end
    
    subgraph PARSING[🔍 Парсинг]
        PARSER --> VALIDATE[Validate Args]
        VALIDATE --> ROUTE{Command Type}
    end
    
    subgraph EXECUTION[⚙️ Исполнение]
        ROUTE -->|new| CREATE[INSERT task]
        ROUTE -->|start| UPDATE_START[UPDATE status=doing]
        ROUTE -->|note| INSERT_NOTE[INSERT note]
        ROUTE -->|file| INSERT_FILE[INSERT file]
        ROUTE -->|done| UPDATE_DONE[UPDATE status=done/review]
        ROUTE -->|block| UPDATE_BLOCK[UPDATE status=blocked]
        ROUTE -->|list/show| SELECT[SELECT query]
        ROUTE -->|proekty| SELECT_PROJ[SELECT projects]
    end
    
    subgraph DB[(SQLite DB)]
        CREATE --> DB
        UPDATE_START --> DB
        INSERT_NOTE --> DB
        INSERT_FILE --> DB
        UPDATE_DONE --> DB
        UPDATE_BLOCK --> DB
        SELECT --> DB
        SELECT_PROJ --> DB
    end
    
    subgraph OUTPUT[📤 Выход]
        DB --> FORMAT[Format Output]
        FORMAT --> CLI_OUT[CLI stdout]
        FORMAT --> TG_OUT[Telegram reply]
        FORMAT --> WEBHOOK[Webhook callback]
    end
```

---

## 🔄 Жизненный цикл задачи (State Machine)

```mermaid
stateDiagram-v2
    [*] --> Created: new
    Created --> Doing: start
    Doing --> Doing: note, file
    Doing --> Blocked: block
    Blocked --> Doing: start
    Doing --> Review: done (no --provereno)
    Doing --> Done: done --provereno
    Review --> Done: проверено
    Review --> Doing: правки
    Done --> [*]
    Blocked --> [*]: архив
```

---

## ⚠️ Error Handling

| Ошибка | Код | Реакция |
|--------|-----|---------|
| Невалидные аргументы | `E_ARGS` | Usage hint + exit 1 |
| Задача не найдена | `E_NOTFOUND` | Error msg + exit 1 |
| Неверный статус для перехода | `E_INVALID_STATE` | Error msg + exit 1 |
| DB locked | `E_DB_LOCKED` | Retry 3x × 1s, потом error |
| Файл не существует | `E_NOFILE` | Error msg + exit 1 |
| Неверный исполнитель | `E_EXECUTOR` | Error msg + exit 1 |
| Пустой текст поручения | `E_EMPTY` | Error msg + exit 1 |

---

## 📊 Метрики и логирование

| Событие | Лог | Где |
|---------|-----|-----|
| Команда получена | `INFO` | stdout + syslog |
| Задача создана | `INFO` | DB + syslog |
| Статус изменён | `INFO` | DB + syslog |
| Файл прикреплён | `INFO` | DB + syslog |
| Ошибка | `ERROR` | stderr + syslog |
| Делегирование | `INFO` | DB + syslog |

---

## 🔧 Конфигурация

```yaml
# ~/.hermes/skills/autonomous-ai-agents/pult-zadachi/config.yaml
pult:
  db:
    host: "127.0.0.1"
    port: 9121
    file: "/root/Claude/mission-control/tasks.db"
  
  inbox:
    root: "/root/Claude/_inbox"
  
  cli:
    path: "/root/Claude/mission-control/zadacha.py"
    default_origin: "hermes"
  
  projects:
    - id: "pins"
      name: "Pinterest AI"
    - id: "insta"
      name: "Instagram/SmaginLab"
    - id: "yt"
      name: "YouTube"
    - id: "dev"
      name: "Development"
    - id: "inbox"
      name: "Inbox / Разное"
  
  executors:
    - codex
    - claude
    - hermes
    - mikhail
  
  statuses:
    - todo
    - doing
    - review
    - done
    - blocked
```

---

## 📁 Файловая структура

```
/root/.hermes/skills/autonomous-ai-agents/pult-zadachi/
├── SKILL.md              # Основной манифест
├── README.md             # Визуальная архитектура (Mermaid)
├── ARCHITECTURE.md       # Этот файл
├── config.yaml           # Конфигурация
├── references/
│   └── commands.md       # Справочник команд
└── scripts/
    └── migrate.py        # Миграции БД (опционально)
```

---

## 🔗 Связанные скиллы

| Скилл | Тип связи | Описание |
|-------|-----------|----------|
| `auto-task-router` | ⟷ | Роутер создаёт задачи, читает статус |
| `codex` | → | Пульт запускает Codex, получает файлы |
| `claude-code` | → | Пульт запускает Claude, получает результат |
| `hermes-agent` | → | Пульт делегирует Hermes |
| `pinterest-publishing` | ← | Читает задачи, пишет результаты |
| `youtube-mentorship` | ← | Читает задачи |
| `systematic-debugging` | ← | Методология отладки |

---

## 📋 API команды (CLI)

### Создание задачи
```bash
python3 zadacha.py new \
  --proekt pins \
  --kto codex \
  --nazvanie "Название" \
  --poruchenie "Текст поручения" \
  --gotovo "Критерий готовности" \
  --ot hermes
```

### Взять в работу
```bash
python3 zadacha.py start t_abc123 --ot hermes
```

### Добавить заметку/решение
```bash
python3 zadacha.py note t_abc123 "Текст" --reshenie --ot hermes
```

### Прикрепить файл
```bash
python3 zadacha.py file t_abc123 /path/to/file --rezultat --ot hermes
```

### Завершить задачу
```bash
python3 zadacha.py done t_abc123 "Итог" --fail /path/to/result --provereno --ot hermes
```

### Заблокировать
```bash
python3 zadacha.py block t_abc123 "Причина" --ot hermes
```

### Список задач
```bash
python3 zadacha.py list --kto codex        # только codex
python3 zadacha.py list --vse              # все
```

### Показать задачу
```bash
python3 zadacha.py show t_abc123
```

### Проекты
```bash
python3 zadacha.py proekty
```

---

## 📁 Файловая структура

```
/root/.hermes/skills/autonomous-ai-agents/pult-zadachi/
├── SKILL.md              # Основной манифест
├── README.md             # Визуальная архитектура
├── ARCHITECTURE.md       # Этот файл
├── config.yaml           # Конфигурация
├── references/
│   └── commands.md       # Справочник команд
└── scripts/
    └── migrate.py        # Миграции БД
```

---

## 📌 Версии

| Версия | Дата | Изменения |
|--------|------|-----------|
| 1.0.0 | 2026-11-17 | Базовые команды |
| 1.1.0 | 2026-11-21 | Визуальная архитектура, Mermaid диаграммы |