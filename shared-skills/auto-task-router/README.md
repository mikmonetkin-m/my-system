# AUTO_TASK_ROUTER — Визуальная архитектура

> Автоматический роутер задач: выбор модели, выполнение, проверка, фиксация. Работает с **Claude** и **Codex** одинаково.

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
    classDef skill fill:#ede9fe,stroke:#7c3aed,stroke-width:2px
    classDef schedule fill:#fff7ed,stroke:#ea580c,stroke-width:2px

    START([📥 Новая задача]):::input
    
    START --> CHECK_SKILL{🔍 Есть решение\nв SKILL/MEMORY?}:::decision
    
    CHECK_SKILL -->|✅ Да| USE_SKILL[📋 Взять модель\nиз SKILL]:::skill
    CHECK_SKILL -->|❌ Нет| SELECT_MODEL[📊 Выбрать по\nтаблице моделей]:::process
    
    USE_SKILL --> EXECUTE[🚀 Запуск задачи]:::process
    SELECT_MODEL --> EXECUTE
    
    EXECUTE --> WAIT[⏳ Ожидание\nрезультата]:::process
    WAIT --> CHECK_RESULT{✅ Результат\nсоответствует\nкритериям?}:::decision
    
    CHECK_RESULT -->|✅ Успех| FIX_SUCCESS[💾 Фиксация в SKILL\n+ `done --provereno`]:::output
    CHECK_RESULT -->|❌ Провал| TRY_RESERVE[🔄 Резервная модель\n/ исправление]:::tool
    
    TRY_RESERVE --> EXECUTE
    FIX_SUCCESS --> CLOSE[✅ Закрытие на пульте\n+ отчёт]:::output
    
    CLOSE --> UPDATE_SKILL[📝 Обновление SKILL\nпри повторяющихся]:::skill
    UPDATE_SKILL --> END([🏁 Готово]):::output
```

---

## 🔗 Связи с инструментами и скиллами (Graph)

```mermaid
graph LR
    classDef core fill:#2563eb,color:#fff,stroke:#1d4ed8,stroke-width:2px
    classDef model fill:#16a34a,color:#fff,stroke:#15803d,stroke-width:2px
    classDef tool fill:#6b7280,color:#fff,stroke:#4b5563,stroke-width:1px
    classDef skill fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-width:2px
    classDef schedule fill:#ea580c,color:#fff,stroke:#c2410c,stroke-width:2px

    AUTO[auto-task-router]:::core
    
    %% Models
    AUTO --> NEMO[Nemotron 3 Ultra :free]:::model
    AUTO --> DEEP[DeepSeek V3.1]:::model
    AUTO --> CODEX[Codex]:::model
    AUTO --> GLM[GLM-4.5-Flash :free]:::model
    
    %% Local tools
    AUTO --> PIPER[Piper TTS]:::tool
    AUTO --> PIL[PIL Script]:::tool
    AUTO --> RIVER[Riverflow/Recraft]:::tool
    
    %% Skills
    AUTO --> PULT[pult-zadachi]:::skill
    AUTO --> CODEX_SKILL[codex skill]:::skill
    
    %% Schedule
    AUTO --> NIGHT[00:00-06:00\nCodex window]:::schedule
    AUTO --> DAY[06:00-23:59\nNemotron/DeepSeek]:::schedule
    
    %% Reverse dependencies
    PULT --> AUTO
    CODEX_SKILL --> AUTO
```

---

## ⏱ Расписание (Timeline)

```mermaid
timeline
    title Расписание auto-task-router
    00:00 - 06:00 : 🌙 Codex Window : Тяжёлые генерации, фото, видео
    06:00 - 23:59 : ☀️ Day Window : Nemotron / DeepSeek / PIL / Piper
    Every 2h      : 🔄 Status Check : Проверка статуса Codex задач на пульте
    On Task       : ⚡ Immediate : Новая задача → сразу в роутер
```

---

## 📊 Таблица моделей (Decision Matrix)

| Тип задачи | Основная модель | Резерв | Где запускать | Скилл |
|------------|-----------------|--------|---------------|-------|
| Координация / парсинг / простой код | `nemotron-3-ultra:free` | `glm-4.5-flash:free` | Hermes | — |
| Сложная логика / рефакторинг / архитектура | `deepseek-chat-v3.1` | `deepseek-r1` | Hermes | — |
| Тяжёлые генерации / фото / видео | **Codex** (`codex exec`) | — | Codex песочница | `codex` |
| Озвучка уроков | **Piper TTS** (local) | Kokoro TTS | Сервер | — |
| Наложение текста на пины | **PIL скрипт** (local) | Riverflow/Recraft | Сервер | — |
| Поиск в вебе | `web_search` / `web_extract` | `browser_exec` | Hermes | — |
| Файлы / пульт / крон | Локальные скрипты / `zadacha.py` | — | Hermes | `pult-zadachi` |

---

## ⏰ Расписание запуска

| Время (МСК) | Окно | Действие |
|-------------|------|----------|
| **00:00 – 06:00** | 🌙 **Codex Window** | Запуск тяжёлых Codex задач |
| **06:00 – 23:59** | ☀️ **Day Window** | Лёгкие задачи: Nemotron / DeepSeek / PIL / Piper |
| **Каждые 2ч** | 🔄 **Status Check** | Проверка статуса Codex задач на пульте |
| **При новой задаче** | ⚡ **Immediate** | Новая задача → сразу в роутер |

---

## 🔄 Процесс обработки повторяющихся задач

```mermaid
flowchart TD
    classDef first fill:#dbeafe,stroke:#2563eb
    classDef repeat fill:#f0fdf4,stroke:#16a34a
    classDef fail fill:#fef3c7,stroke:#d97706
    classDef success fill:#f0fdf4,stroke:#16a34a

    NEW[🆕 Первая встреча задачи]:::first
    NEW --> TABLE[📊 Выбор по таблице моделей]
    TABLE --> SKILL_WRITE[💾 Запись в SKILL: задача → модель]
    SKILL_WRITE --> EXEC[🚀 Выполнение]
    
    REPEAT[🔁 Повторная встреча]:::repeat
    REPEAT --> SKILL_READ[📖 Чтение модели из SKILL]
    SKILL_READ --> EXEC
    
    EXEC --> CHECK{Результат?}
    CHECK -->|Успех| OK[✅ Готово]
    CHECK -->|Провал 1| RETRY1[🔄 Резервная модель]
    RETRY1 --> EXEC
    CHECK -->|Провал 2| FAIL[❌ Эскалация к пользователю]:::fail
```

---

## 📋 Чек-лист перед закрытием задачи

```mermaid
flowchart LR
    classDef check fill:#f0fdf4,stroke:#16a34a
    
    A[📁 Результат есть]:::check --> B[✅ Проверен по критериям]:::check
    B --> C[📝 `done --provereno` на пульте]:::check
    C --> D[📝 SKILL обновлён]:::check
    D --> E[📤 Отчёт пользователю]:::check
```

---

## 🚨 Эскалация

```mermaid
sequenceDiagram
    participant Router as auto-task-router
    participant User as Пользователь
    
    Router->>Router: Не знаю модель / проверку / действие
    Router->>User: ❓ Вопрос с вариантами
    User-->>Router: ✅ Ответ
    Router->>Router: Продолжение выполнения
```

---

## 📁 Связанные файлы

| Файл | Описание |
|------|----------|
| `SKILL.md` | Основной файл скилла (метаданные, алгоритм, таблицы) |
| `README.md` | Этот файл — визуальная архитектура |
| `ARCHITECTURE.md` | Детальная спецификация входов/выходов/состояния |
| `references/` | Справочные материалы (опционально) |

---

## 🔧 Инструменты и модели

### Модели (OpenRouter)
- **Nemotron 3 Ultra** (`nvidia/nemotron-3-ultra:free`) — координация, парсинг, код
- **Nemotron 3.5 Super VL** (`nvidia/nemotron-3.5-super-vl:free`) — мультимодальная
- **GLM-4.5-Flash** (`zai/glm-4.5-flash:free`) — инструкции, русский
- **DeepSeek V3.1** (`deepseek/deepseek-chat-v3.1`) — сложная логика, код
- **DeepSeek R1** (`deepseek/deepseek-r1`) — реzoning, планирование

### Локальные инструменты
- **Piper TTS** — озвучка уроков (CPU, русские голоса: irina, dmitri)
- **PIL Script** — наложение текста на пины (LiberationSansNarrow)
- **Codex** — тяжёлые генерации (песочница, только 00:00-06:00)

---

## 📌 Версии

| Версия | Дата | Изменения |
|--------|------|-----------|
| 1.0.0 | 2026-11-21 | Создание, базовая архитектура |