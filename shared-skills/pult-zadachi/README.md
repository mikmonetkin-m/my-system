# PULT-ZADACHI — Визуальная архитектура

> Единый пульт задач Михаила и связь с Claude/Codex. Все поручения, решения, файлы и результаты — в одном реестре.

---

## 🎯 Общий алгоритм (Flowchart)

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'primaryColor': '#2563eb', 'edgeLabelBackground': '#f8fafc'}}}%%
flowchart TD
    classDef input fill:#dbeafe,stroke:#2563eb,stroke-width:2px
    classDef process fill:#f0fdf4,stroke:#16a34a,stroke-width:2px
    classDef decision fill:#fef3c7,stroke:#d97706,stroke-width:2px
    classDef output fill:#fce7f3,stroke:#db2777,stroke-width:2px
    classDef tool fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,stroke-dasharray: 5 5
    classDef skill fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-width:2px
    classDef storage fill:#fef3c7,stroke:#d97706,stroke-width:2px

    START([📥 Поручение /\nЗадача / Файл]):::input
    
    START --> SOURCE{📍 Источник}:::decision
    
    SOURCE -->|📱 Telegram| TELEGRAM[Telegram Bot]:::tool
    SOURCE -->|💻 VS Code| CLAUDE[Claude Code]:::tool
    SOURCE -->|⏰ Cron| CRON[Cron Job]:::tool
    SOURCE -->|🔗 Webhook| WEBHOOK[HTTP API]:::tool
    
    TELEGRAM --> PARSE[📝 Парсинг команды]:::process
    CLAUDE --> PARSE
    CRON --> PARSE
    WEBHOOK --> PARSE
    
    PARSE --> CMD_TYPE{🔧 Тип команды}:::decision
    
    CMD_TYPE -->|new| CREATE[➕ Создать задачу]:::process
    CMD_TYPE -->|start| START_TASK[▶️ Взять в работу]:::process
    CMD_TYPE -->|note| ADD_NOTE[📝 Добавить заметку]:::process
    CMD_TYPE -->|file| ADD_FILE[📎 Прикрепить файл]:::process
    CMD_TYPE -->|done| CLOSE_TASK[✅ Завершить задачу]:::process
    CMD_TYPE -->|block| BLOCK_TASK[🚫 Заблокировать]:::process
    CMD_TYPE -->|list/show| QUERY[🔍 Запрос списка/карточки]:::process
    CMD_TYPE -->|proekty| LIST_PROJECTS[📋 Список проектов]:::process
    
    CREATE --> DB[(SQLite\n/tasks.db)]:::storage
    START_TASK --> DB
    ADD_NOTE --> DB
    ADD_FILE --> DB
    CLOSE_TASK --> DB
    BLOCK_TASK --> DB
    QUERY --> DB
    LIST_PROJECTS --> DB
    
    DB --> RESPONSE[📤 Ответ пользователю]:::output
    
    %% Reverse: delegation
    DELEGATE[🤝 Делегирование]:::skill
    ROUTER[auto-task-router]:::skill -.-> DELEGATE
    DELEGATE --> CLAUDE_CODE[Claude Code]:::tool
    DELEGATE --> CODEX[Codex]:::tool
    DELEGATE --> HERMES[Hermes]:::skill
    
    CLAUDE_CODE -.-> DB
    CODEX -.-> DB
    HERMES -.-> DB
```

---

## 🔗 Связи с инструментами и скиллами (Graph)

```mermaid
graph LR
    classDef core fill:#2563eb,color:#fff,stroke:#1d4ed8,stroke-width:2px
    classDef skill fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-width:2px
    classDef tool fill:#6b7280,color:#fff,stroke:#4b5563,stroke-width:1px
    classDef storage fill:#fef3c7,stroke:#d97706,stroke-width:2px
    classDef external fill:#ea580c,color:#fff,stroke:#c2410c,stroke-width:2px

    PULT[pult-zadachi]:::core
    
    %% Database
    PULT --> DB[(SQLite\n127.0.0.1:9121)]:::storage
    
    %% CLI
    PULT --> CLI[zadacha.py]:::tool
    
    %% Delegation targets
    PULT --> CLAUDE[Claude Code]:::external
    PULT --> CODEX[Codex]:::external
    PULT --> HERMES[Hermes]:::skill
    PULT --> ROUTER[auto-task-router]:::skill
    
    %% File handling
    PULT --> INBOX[/root/Claude/_inbox/]:::storage
    
    %% Reverse
    ROUTER -.-> PULT
    CODEX -.-> PULT
    CLAUDE_CODE[Claude Code]:::external -.-> PULT
    HERMES -.-> PULT
```

---

## 📋 Команды (Command Reference)

| Команда | Описание | Пример |
|---------|----------|--------|
| `proekty` | Список проектов | `python3 zadacha.py proekty` |
| `new` | Новое поручение | `new --proekt pins --kto codex --nazvanie "..." --poruchenie "..." --gotovo "критерий"` |
| `start <id>` | Взять в работу | `start t_abc123 --ot hermes` |
| `note <id> "..."` | Заметка/решение | `note t_abc123 "решил использовать..." --reshenie --ot hermes` |
| `file <id> <path>` | Прикрепить файл | `file t_abc123 /path/to/file --rezultat --ot hermes` |
| `done <id> "итог"` | Завершить | `done t_abc123 "готово" --fail /path --provereno --ot hermes` |
| `block <id> "причина"` | Заблокировать | `block t_abc123 "ждёт вводные" --ot hermes` |
| `list` | Открытые задачи | `list --kto codex` |
| `list --vse` | Все задачи | `list --vse` |
| `show <id>` | Карточка задачи | `show t_abc123` |
| `proekty` | Проекты | `proekty` |

---

## 🗄 Схема базы данных (SQLite)

```mermaid
erDiagram
    PROJECTS ||--o{ TASKS : has
    TASKS ||--o{ NOTES : has
    TASKS ||--o{ FILES : has
    TASKS ||--o{ TAGS : has
    
    PROJECTS {
        string id PK
        string name
        string created_at
        string updated_at
    }
    
    TASKS {
        string id PK
        string project_id FK
        string title
        string poruchenie
        string gotovo_kriteriy
        string status "todo/doing/done/blocked/review"
        string kto "codex/claude/hermes/mikhail"
        string created_at
        string updated_at
        string started_at
        string done_at
    }
    
    NOTES {
        string id PK
        string task_id FK
        string content
        string type "note/reshenie/blocker"
        string created_at
    }
    
    FILES {
        string id PK
        string task_id FK
        string path
        string type "input/rezultat"
        string created_at
    }
    
    TAGS {
        string id PK
        string task_id FK
        string name
    }
```

---

## 🔄 Жизненный цикл задачи

```mermaid
stateDiagram-v2
    [*] --> Created: new command
    Created --> Doing: start
    Doing --> Doing: note/file
    Doing --> Blocked: block
    Blocked --> Doing: start (разблокировка)
    Doing --> Review: done (без --provereno)
    Doing --> Done: done --provereno
    Review --> Done: проверено
    Review --> Doing: правки
    Done --> [*]
    Blocked --> [*]: архив
```

---

## 🔗 Делегирование (Delegation)

```mermaid
sequenceDiagram
    participant User
    participant Pult as pult-zadachi
    participant Router as auto-task-router
    participant Claude as Claude Code
    participant Codex as Codex
    participant Hermes as Hermes
    
    User->>Pult: new --kto codex "задача"
    Pult->>Pult: Создать задачу, status=todo
    Pult-->>User: task_id
    
    User->>Pult: start task_id
    Pult->>Pult: status=doing
    
    alt Delegation to Codex
        Pult->>Router: Делегировать Codex
        Router->>Codex: codex exec "Задача id: ..."
        Codex-->>Router: Результат (файлы)
        Router->>Pult: Файлы + статус
    else Delegation to Claude
        Pult->>Router: Делегировать Claude
        Router->>Claude: claude -p "Задача id: ..."
        Claude-->>Router: Результат
        Router->>Pult: Результат
    else Delegation to Hermes
        Pult->>Router: Делегировать Hermes
        Router->>Hermes: Задача id: ...
        Hermes-->>Router: Результат
        Router->>Pult: Результат
    end
    
    Pult->>Pult: Файлы сохранены, статус=review/done
    Pult-->>User: Готово / На ревью
```

---

## 📊 Команды для работы с файлами

```mermaid
flowchart LR
    subgraph IN[📥 Вход]
        T1[Telegram attachment] --> INBOX[/root/Claude/_inbox/YYYY-MM-DD_name/]
        T2[Claude Code file] --> INBOX
    end
    
    subgraph PROCESS[⚙️ Обработка]
        INBOX --> SAVE[Сохранение в _inbox/]
        SAVE --> ATTACH[file task_id path --rezultat]
    end
    
    subgraph STORAGE[💾 Хранилище]
        ATTACH --> DB[(SQLite: files table)]
        ATTACH --> FS[Файловая система]
    end
    
    subgraph OUTPUT[📤 Выход]
        DB --> SHOW[show task_id]
        FS --> CLAUDE[Claude Code видит в VS Code]
    end
```

---

## 📁 Структура файлов

```
/root/.hermes/skills/autonomous-ai-agents/pult-zadachi/
├── SKILL.md              # Основной манифест
├── README.md             # Этот файл — визуальная архитектура
├── ARCHITECTURE.md       # Детальная спецификация
└── references/
    └── commands.md       # Справочник команд
```

---

## 🔧 Конфигурация

```yaml
# ~/.hermes/skills/autonomous-ai-agents/pult-zadachi/config.yaml
pult:
  db_path: "127.0.0.1:9121"  # SQLite via network
  db_file: "/root/Claude/mission-control/tasks.db"
  inbox_root: "/root/Claude/_inbox"
  cli_path: "/root/Claude/mission-control/zadacha.py"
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

## 📁 Связанные файлы

| Файл | Описание |
|------|----------|
| `SKILL.md` | Основной манифест с командами |
| `README.md` | Этот файл — визуальная архитектура |
| `ARCHITECTURE.md` | Детальная спецификация |
| `references/commands.md` | Полный справочник команд |

---

## 📌 Версии

| Версия | Дата | Изменения |
|--------|------|-----------|
| 1.0.0 | 2026-11-17 | Создание, базовые команды |
| 1.1.0 | 2026-11-21 | Добавлена визуальная архитектура |