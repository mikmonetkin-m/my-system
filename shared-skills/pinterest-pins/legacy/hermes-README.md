# PINTEREST-PUBLISHING — Визуальная архитектура

> Производство и выгрузка Pinterest пинов для аккаунта MAX. Полный цикл: производство → валидация → загрузка на Drive → CSV → импорт → публикация.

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
    classDef gate fill:#fce7f3,stroke:#db2777,stroke-width:2px
    classDef schedule fill:#fff7ed,stroke:#ea580c,stroke-width:2px

    START([📥 Заказ пинов]):::input
    
    START --> ACCOUNT{🎯 Аккаунт}:::decision
    ACCOUNT -->|MAX| PROFILE[Max Profile]:::process
    ACCOUNT -->|Masha| PROFILE[Masha Profile]:::process
    
    PROFILE --> PLAN[📋 Карточка серии]:::process
    PLAN --> PREVIEW[🖼️ Предпросмотр]:::process
    PREVIEW --> APPROVAL{✅ Михаил одобрил?}:::decision
    
    APPROVAL -->|❌ Нет| FIX[🔄 Исправление]:::process
    FIX --> PREVIEW
    APPROVAL -->|✅ Да| PRODUCE[🏭 Производство]:::process
    
    PRODUCE --> VALIDATE[✅ Валидация]:::gate
    VALIDATE -->|FAIL| FIX
    VALIDATE -->|PASS| UPLOAD[☁️ Загрузка на Drive]:::process
    
    UPLOAD --> CSV[📊 Сборка CSV]:::process
    CSV --> IMPORT[📥 Импорт в Pinterest]:::process
    IMPORT --> PUBLISH[📢 Публикация]:::process
    PUBLISH --> REPORT[📊 Отчёт]:::output
```

---

## 🔗 Связи с инструментами (Graph)

```mermaid
graph LR
    classDef core fill:#2563eb,color:#fff,stroke:#1d4ed8,stroke-width:2px
    classDef tool fill:#6b7280,color:#fff,stroke:#4b5563,stroke-width:1px
    classDef gate fill:#db2777,color:#fff,stroke:#c2410c,stroke-width:2px
    classDef schedule fill:#ea580c,color:#fff,stroke:#c2410c,stroke-width:2px
    classDef storage fill:#fef3c7,stroke:#d97706,stroke-width:2px
    classDef skill fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-width:2px

    PIN[pinterest-publishing]:::core
    
    %% Tools
    PIN --> AP[ap.py]:::tool
    PIN --> FESTIVE[festive_tag.py]:::tool
    PIN --> VALIDATE[validate_all.py]:::gate
    PIN --> DRIVE[Google Drive]:::storage
    PIN --> CSV[CSV Builder]:::tool
    PIN --> PINTEREST_API[Pinterest API]:::tool
    
    %% Skills
    PIN -.-> ROUTER[auto-task-router]:::skill
    PIN -.-> PULT[pult-zadachi]:::skill
    PIN -.-> CODEX[codex]:::skill
    PIN -.-> PIL[PIL Script]:::skill
    PIN -.-> FESTIVE_S[festive_tag.py]:::skill
    
    %% Storage
    PIN --> DRIVE[Google Drive]:::storage
    PIN --> INBOX[/root/Claude/_inbox/]:::storage
    PIN --> RAW[raw/]:::storage
    PIN --> FINAL[final/]:::storage
    PIN --> OUT[выгрузки/]:::storage
    
    %% Schedule
    PIN -.-> NIGHT[00:00-06:00 Codex]:::schedule
    PIN -.-> DAY[06:00-23:59 Nemotron]:::schedule
```

---

## 🔄 Полный цикл производства (Pipeline)

```mermaid
flowchart TD
    classDef input fill:#dbeafe,stroke:#2563eb,stroke-width:2px
    classDef process fill:#f0fdf4,stroke:#16a34a,stroke-width:2px
    classDef gate fill:#fce7f3,stroke:#db2777,stroke-width:2px
    classDef output fill:#fce7f3,stroke:#db2777,stroke-width:2px
    classDef tool fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,stroke-dasharray: 5 5
    classDef schedule fill:#fff7ed,stroke:#ea580c,stroke-width:2px

    subgraph PLAN[📋 Планирование]
        ORDER[Заказ] --> ACCOUNT[Аккаунт + Профиль]
        ACCOUNT --> CARD[Карточка серии]
        CARD --> PREVIEW[Предпросмотр]
        PREVIEW --> APPROVE{Одобрение}
    end
    
    subgraph PRODUCE[🏭 Производство]
        APPROVE -->|Да| GEN[Генерация\nCodex/Nano Banana]
        GEN --> RAW[raw/ PNG]
        RAW --> OVERLAY[Наложение текста\nPIL + festive_tag]
        OVERLAY --> FINAL[final/ PNG]
    end
    
    subgraph VALIDATE[✅ Валидация]
        FINAL --> VALIDATE[validate_all.py]
        VALIDATE -->|PASS| BUILD
        VALIDATE -->|FAIL| FIX[Исправление]
        FIX --> FINAL
    end
    
    subgraph BUILD[🏗️ Сборка]
        BUILD[ap.py approve/build] --> DRIVE_UP[Google Drive]
        DRIVE_UP --> CSV[CSV Builder]
        CSV --> DRIVE_CSV[Drive CSV]
    end
    
    subgraph RELEASE[🚀 Выпуск]
        DRIVE_CSV --> IMPORT[Pinterest Import]
        IMPORT --> PUBLISH[Публикация]
        PUBLISH --> REPORT[Отчёт]
    end
    
    subgraph SCHEDULE[📅 Расписание]
        NIGHT[00:00-06:00] --> HEAVY[Тяжёлые: Codex/Генерация]
        DAY[06:00-23:59] --> LIGHT[Лёгкие: Nemotron/DeepSeek/PIL]
        EVERY_2H[Каждые 2ч] --> CHECK[Status Check]
    end
```

---

## 🔗 Связи с инструментами (Graph)

```mermaid
graph LR
    classDef core fill:#2563eb,color:#fff,stroke:#1d4ed8,stroke-width:2px
    classDef tool fill:#6b7280,color:#fff,stroke:#4b5563,stroke-width:1px
    classDef gate fill:#db2777,color:#fff,stroke:#c2410c,stroke-width:2px
    classDef schedule fill:#ea580c,color:#fff,stroke:#c2410c,stroke-width:2px
    classDef storage fill:#fef3c7,stroke:#d97706,stroke-width:2px
    classDef skill fill:#7c3aed,color:#fff,stroke:#6d28d9,stroke-width:2px
    classDef schedule fill:#fff7ed,stroke:#ea580c,stroke-width:2px

    PIN[pinterest-publishing]:::core
    
    %% Core Tools
    PIN --> AP[ap.py]:::tool
    PIN --> FESTIVE[festive_tag.py]:::tool
    PIN --> VALIDATE[validate_all.py]:::gate
    PIN --> PIL[PIL Script]:::tool
    
    %% Storage
    PIN --> DRIVE[Google Drive]:::storage
    PIN --> INBOX[/root/Claude/_inbox/]:::storage
    PIN --> RAW[raw/]:::storage
    PIN --> FINAL[final/]:::storage
    PIN --> OUT[выгрузки/]:::storage
    
    %% External APIs
    PIN --> PINTEREST[Pinterest API]:::tool
    PIN --> DRIVE_API[Google Drive API]:::tool
    
    %% AI Models
    PIN -.-> CODEX[codex]:::skill
    PIN -.-> NEMOTRON[Nemotron 3 Ultra]:::tool
    PIN -.-> DEEPSEEK[DeepSeek]:::tool
    PIN -.-> RECRAFT[Recraft/Seedream]:::tool
    
    %% Skills
    PIN -.-> ROUTER[auto-task-router]:::skill
    PIN -.-> PULT[pult-zadachi]:::skill
    PIN -.-> CODEX_S[codex]:::skill
    PIN -.-> PIL_S[PIL Script]:::skill
    PIN -.-> ROUTER[auto-task-router]:::skill
    
    %% Schedule
    PIN -.-> NIGHT[00:00-06:00]:::schedule
    PIN -.-> DAY[06:00-23:59]:::schedule
```

---

## 📋 Этапы производства (Pipeline Stages)

| Этап | Инструмент | Вход | Выход | Гейт |
|------|------------|------|-------|------|
| 1. Планирование | Ручной | Заказ | Карточка серии | Одобрение Михаила |
| 2. Предпросмотр | Codex/Nano Banana | Карточка | 1 кадр | Одобрение Михаила |
| 3. Генерация | Codex/Nano Banana | Карточка | raw/ PNG | — |
| 4. Наложение текста | **PIL (Caveat Variable) + festive_tag.py** | raw/ PNG | final/ PNG | — |
| 5. Валидация | validate_all.py | final/ + .prompt.json | PASS/FAIL | **Гейт: PASS = approve** |
| 6. Approve | ap.py approve | final/ + .prompt.json | Ledger updated | — |
| 6. Build | ap.py build | Ledger | Drive upload + CSV | — |
| 7. Drive Upload | ap.py push | final/ + CSV | Google Drive | — |
| 8. CSV | ap.py csv | Ledger + Drive URLs | CSV файл | — |
| 8. Import | Ручной / API | CSV файл | Pinterest Queue | — |
| 9. Publish | Pinterest | Queue | Опубликованные пины | — |

---

## ⏰ Расписание (Schedule)

```mermaid
timeline
    title Ежедневное расписание Pinterest
    00:00 - 06:00 : 🌙 Codex Window : Тяжёлые генерации, Codex
    06:00 - 09:00 : 🌅 Morning : Проверки, легкие задачи
    09:00 - 12:00 : 🌤 Midday : Nemotron/DeepSeek, PIL, валидация
    12:00 - 15:00 : 🌞 Afternoon : Сборка, загрузка, CSV
    15:00 - 18:00 : 🌇 Evening : Загрузка на Drive, импорт
    18:00 - 23:59 : 🌙 Night : Проверки, отчёты, планирование
    Every 2h      : 🔄 Status Check : Проверка статуса задач
```

---

## 🎯 Правила Михаила (Key Rules)

| Правило | Описание |
|---------|----------|
| **Гейт предпросмотра** | 1 кадр → Оценка Михаила → Серия. Никаких параллельных веток. |
| **Codex только ночью** | 00:00–06:00 МСК. Днём — только лёгкие задачи. |
| **Free models днём** | Nemotron/GLM/ERNIE через OpenRouter (после $10). |
| **Pre-build валидация** | `validate_all.py` перед `approve`. Блокирует пустые промпты. |
| **PIL для текста** | **PIL + festive_tag.py** вместо AI-моделей. Бесплатно, точно, оффлайн. |
| **Мин. 10 пинов/день** | Не растягивать. `--per-day` для текущей выгрузки. |
| **Парные → разные дни** | Минимум 3 дня между похожими. Перемешивать категории. |
| **Превью сразу** | Готовый предпросмотр → сразу в чат. Не держать у себя. |
| **Не смешивать аккаунты** | MAX и Masha — разные потоки, доски, боты. |
| **CTA = часть сцены** | Festive бирки (festive_tag.py), не чёрные кнопки. |

---

## 🎨 Наложение текста (PIL + festive_tag)

```mermaid
flowchart LR
    subgraph INPUT[📥 Вход]
        PNG[final/ PNG] --> OVERLAY
        THEME[THEMES dict] --> OVERLAY
        PROMPT[Prompt text] --> OVERLAY
    end
    
    subgraph PROCESS[⚙️ Обработка]
        OVERLAY --> FONT[Font: **Caveat Variable** (700/650 weight)]
        FONT --> POSITION[Position: **справа внизу**, 80px от правого края, **80-100px от низа**]
        POSITION --> COLOR[Color: amber/olive, alpha 180-210]
        COLOR --> SHADOW[Shadow: 1px, alpha 60-80]
    end
    
    subgraph OUTPUT[📤 Выход]
        SHADOW --> FINAL[final/ with text]
        FINAL --> CTA[CTA: festive_tag.py]
        CTA --> THEME[THEMES: velvet/gingerbread/chalet/spring/ice]
    end
```

---

## 🎨 Festive Tag Themes (CTA)

| Тема | Стиль | Цвета | Использование |
|------|-------|-------|---------------|
| `velvet` | Бархат, золото | Burgundy, Gold | Праздничные, вечерние |
| `gingerbread` | Пряник, глазурь | Brown, Cream | Новый год, рождество |
| `chalet` | Дерево, шерсть | Brown, Cream, Green | Зимние, уютные |
| `spring` | Цветы, свежесть | Green, Pink | Весна, обновление |
| `ice` | Лёд, кристаллы | Blue, White, Silver | Зима, мороз |

```bash
# Запуск
uv run --no-project --with pillow python festive_tag.py raw/N.png final/ДД.ММ.ГГ_N.png <theme>
```

---

## 📊 Валидация (validate_all.py)

| Проверка | Критерий | Действие при FAIL |
|----------|----------|-------------------|
| PNG декодируется | `ffprobe -v error` | Блок |
| Размеры | 1000×1500 (2:3) | Блок |
| Промпт не пустой | > 20 символов | Блок |
| Промпт в описании | Вхождение в Description | Блок |
| CTA / Board / Link | Не пустые | Блок |
| Ledger ↔ Files | SHA256 совпадают | Блок |
| Уникальность хешей | Все уникальны | Блок |

---

## 📁 Структура файлов

```
/root/Claude/сontent-factory/pinterest-autopilot/
├── tools/
│   ├── ap.py              # Основной CLI
│   ├── festive_tag.py     # Наложение CTA/бирки
│   ├── validate_all.py    # Валидация перед approve
│   ├── build_week.py      # Недельная сборка
│   ├── retime.py          # Перепланирование дат
│   └── prompt_pin_rules.json # Правила промптов
├── data/
│   ├── settings.json      # Настройки аккаунта
│   └── link_note.txt      # Текст ссылки
├── work/
│   ├── 20.11.26_p748-777/ # Рабочая директория пачки
│   │   ├── manifest.jsonl
│   │   ├── raw/           # Исходные PNG
│   │   ├── final/         # PNG с текстом
│   │   └── *.prompt.json  # Метаданные промптов
├── выгрузки/
│   └── Pinterest_Bulk_*.csv
├── assets/
│   └── postcard-lettering-approved/
│       ├── approved-example.png
│       ├── lettering-element.png
│       ├── STYLE.md
│       └── style.json
└── scripts/
    └── festive_tag.py     # Основной скрипт CTA
```

---

## 📦 Экспорт и импорт

```mermaid
flowchart LR
    subgraph BUILD[🏗️ ap.py build]
        LEDGER[Ledger] --> DRIVE[Google Drive]
        DRIVE --> CSV[CSV Builder]
        CSV --> DRIVE_CSV[Drive CSV]
    end
    
    subgraph RELEASE[🚀 Релиз]
        DRIVE_CSV --> IMPORT[Pinterest Import]
        IMPORT --> QUEUE[Pinterest Queue]
        QUEUE --> PUBLISH[Published Pins]
        PUBLISH --> REPORT[Report]
    end
    
    subgraph DRIVE[Google Drive]
        FOLDER[/Pinterest/выгрузки/]
        FILES[PNG files]
        CSV_FILE[Pinterest_Bulk_*.csv]
    end
```

---

## 📊 Формат CSV (Pinterest Bulk)

| Поле | Описание | Пример |
|------|----------|--------|
| Title | Заголовок пина | "Бордовое платье в опере" |
| Media URL | Ссылка на Google Drive | `https://drive.google.com/uc?export=download&id=...` |
| Pinterest board | Доска | "AI-фотосессии | нейрофото и AI-портреты" |
| Thumbnail | Миниатюра | (auto) |
| Description | Описание + промпт | "Промпт: ... 50 промптов для AI-фото — в подарок, по ссылке." |
| Link | Ссылка перехода | `https://t.me/smaginlab_bot?start=...&p=748` |
| Publish date | Дата публикации | `2026-11-21T09:30:00` |
| Keywords | Ключевые слова | "ai фото, нейросеть картинки..." |

---

## 📁 Структура рабочей директории пачки

```
work/YYYY.MM.DD_pXXX-YYY/
├── manifest.jsonl          # Манифест: pin_id, prompt, board, link, date
├── raw/
│   ├── YY.MM.DD_XXX.png
│   └── ...
├── final/
│   ├── YY.MM.DD_XXX.png
│   └── ...
├── *.prompt.json           # Метаданные промпта
└── ledger.json             # Состояние каждого пина
```

---

## 📦 Экспорт и импорт

```mermaid
flowchart LR
    subgraph BUILD[🏗️ ap.py build]
        LEDGER[Ledger] --> DRIVE[Google Drive]
        DRIVE --> CSV[CSV Builder]
        CSV --> DRIVE_CSV[Drive CSV]
    end
    
    subgraph RELEASE[🚀 Релиз]
        DRIVE_CSV --> IMPORT[Pinterest Import]
        IMPORT --> QUEUE[Pinterest Queue]
        QUEUE --> PUBLISH[Published Pins]
        PUBLISH --> REPORT[Report]
    end
    
    subgraph DRIVE[Google Drive]
        FOLDER[/Pinterest/выгрузки/]
        FILES[PNG files]
        CSV_FILE[Pinterest_Bulk_*.csv]
    end
```

---

## 📊 Формат CSV (Pinterest Bulk)

| Поле | Описание | Пример |
|------|----------|--------|
| Title | Заголовок пина | "Бордовое платье в опере" |
| Media URL | Ссылка на Google Drive | `https://drive.google.com/uc?export=download&id=...` |
| Pinterest board | Доска | "AI-фотосессии | нейрофото и AI-портреты" |
| Thumbnail | Миниатюра | (пусто = авто) |
| Description | Описание + промпт | "Промпт: ... 50 промптов для AI-фото — в подарок, по ссылке." |
| Link | Ссылка перехода | `https://t.me/smaginlab_bot?start=...&p=748` |
| Publish date | Дата публикации | `2026-11-21T09:30:00` |
| Keywords | Ключевые слова | "ai фото, нейросеть картинки..." |

---

## 📁 Структура рабочей директории пачки

```
work/YYYY.MM.DD_pXXX-YYY/
├── manifest.jsonl          # Манифест: pin_id, prompt, board, link, date
├── raw/
│   ├── YY.MM.DD_XXX.png
│   └── ...
├── final/
│   ├── YY.MM.DD_XXX.png
│   └── ...
├── *.prompt.json           # Метаданные промпта
└── ledger.json             # Состояние: generated/approved/built/uploaded/imported/published
```

---

## 📦 Google Drive структура

```
/Pinterest/выгрузки/
├── PNG файлы (final/)
│   ├── 20.11.26_748.png
│   └── ...
└── CSV файлы
    └── Pinterest_Bulk_21.11.2026_pins_748-805.csv
```

---

## ⚙️ Конфигурация (config.yaml)

```yaml
pinterest:
  accounts:
    MAX:
      profile: "/root/.codex/skills/masha-sharit-pins/"
      boards:
        - "AI-фотосессии | нейрофото и AI-портреты"
        - "Дизайн ИИ | визуальные идеи и AI-дизайн"
      link_base: "https://t.me/smaginlab_bot?start=c1793101518277-ds"
      cta_link_note: "50 промптов для AI-фото — в подарок, по ссылке"
    Masha:
      profile: "/root/Claude/launch-planner/max/"
      boards: [...]
  
  defaults:
    per_day: 12
    min_per_day: 10
    aspect_ratio: "2:3"
    dimensions: "1000x1500"
    cta_themes: ["velvet", "gingerbread", "chalet", "spring", "ice"]
  
  validation:
    min_prompt_length: 20
    required_dimensions: [1000, 1500]
    required_fields: ["prompt", "board", "link", "cta_theme"]
  
  schedule:
    codex_window: "00:00-06:00"
    min_per_day: 10
    max_per_day: 20
```

---

## 📁 Структура скилла

```
/root/.hermes/skills/social-media/pinterest-publishing/
├── SKILL.md              # Основной манифест
├── README.md             # Визуальная архитектура (Mermaid)
├── ARCHITECTURE.md       # Детальная спецификация
├── config.yaml           # Конфигурация
├── references/
│   ├── prompt_pin_rules.json
│   ├── export-and-release.md
│   ├── validation-pipeline.md
│   └── postcards-and-previews.md
├── scripts/
│   ├── festive_tag.py
│   ├── ap.py
│   ├── validate_all.py
│   ├── build_week.py
│   └── retime.py
└── assets/
    └── postcard-lettering-approved/
        ├── approved-example.png
        ├── lettering-element.png
        ├── STYLE.md
        └── style.json
```

---

## 📌 Версии

| Версия | Дата | Изменения |
|--------|------|-----------|
| 1.0.0 | 2026-11-03 | Базовый скилл |
| 1.1.0 | 2026-11-21 | Визуальная архитектура, Mermaid диаграммы |
| 1.2.0 | 2026-11-21 | **Исправлены визуальные правила: Caveat Variable шрифт, body_width 420px, промпт справа внизу близко к низу (80-100px от низа), без фоновой панели, только тень/контур** |