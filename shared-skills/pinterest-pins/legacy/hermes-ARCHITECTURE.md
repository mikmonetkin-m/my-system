# PINTEREST-PUBLISHING — Детальная архитектура

> Спецификация полного цикла производства и выгрузки Pinterest пинов для аккаунта MAX.

---

## 📥 Inputs (Входные данные)

| Параметр | Тип | Обязательный | Описание |
|----------|-----|--------------|----------|
| `account` | string | ✅ | Аккаунт: `MAX` или `Masha` |
| `batch_size` | integer | ✅ | Количество пинов в пачке |
| `theme` | string | ❌ | Тема серии (например, `winter`, `new_year`) |
| `style` | string | ❌ | Визуальный стиль |
| `cta_theme` | string | ❌ | Тема CTA: `velvet`, `gingerbread`, `chalet`, `spring`, `ice` |
| `per_day` | integer | ❌ | Пинов в день (для `--per-day`) |
| `start_date` | date | ❌ | Дата начала выгрузки |
| `prompts` | array | ❌ | Готовые промпты (если есть) |
| `reference_images` | array | ❌ | Референс-изображения |

---

## 📤 Outputs (Выходные данные)

| Результат | Тип | Описание |
|-----------|-----|----------|
| `raw_pngs` | array | Пути к исходным PNG (raw/) |
| `final_pngs` | array | Пути к финальным PNG с текстом (final/) |
| `manifest` | object | manifest.jsonl с метаданными |
| `csv_file` | string | Путь к Pinterest_Bulk_*.csv |
| `drive_urls` | array | Google Drive URLs загруженных файлов |
| `pinterest_pins` | array | Опубликованные пины (id, url) |
| `report` | object | Итоговый отчёт |

---

## 🔗 Dependencies (Зависимости)

### Внутренние инструменты

| Инструмент | Путь | Назначение |
|------------|------|------------|
| `ap.py` | `/tools/ap.py` | Основной CLI: approve, build, push, csv, status |
| `festive_tag.py` | `/scripts/festive_tag.py` | Наложение CTA/бирки |
| `validate_all.py` | `/tools/validate_all.py` | Валидация перед approve |
| `build_week.py` | `/tools/build_week.py` | Недельная сборка |
| `retime.py` | `/tools/retime.py` | Перепланирование дат |
| `PIL Script` | `/root/Claude/tts_models/` | Наложение текста/промпта (**Caveat Variable**) |

### Внешние API

| Сервис | Назначение |
|--------|------------|
| Google Drive API | Загрузка файлов, получение публичных ссылок |
| Pinterest API | Импорт CSV, публикация пинов |
| OpenRouter API | Генерация изображений (free models) |
| Codex CLI | Тяжёлые генерации |

### Файловая система

| Путь | Назначение |
|------|------------|
| `/root/Claude/сontent-factory/pinterest-autopilot/work/` | Рабочие директории пачек |
| `/root/Claude/сontent-factory/pinterest-autopilot/выгрузки/` | CSV файлы |
| `/root/Claude/_inbox/` | Входные файлы из Telegram |
| `/root/Claude/tts_models/` | PIL шрифты, модели (Caveat Variable) |

---

## 🔄 Data Flow (Поток данных)

```mermaid
flowchart LR
    subgraph PLAN[📋 Планирование]
        ORDER[Заказ] --> CARD[Карточка серии]
        CARD --> PREVIEW[Предпросмотр]
        PREVIEW --> APPROVAL{Одобрение}
    end
    
    subgraph GEN[🏭 Генерация]
        APPROVAL -->|Yes| CODEX[Codex / Nano Banana]
        CODEX --> RAW[raw/ PNG]
        RAW --> OVERLAY[PIL + festive_tag]
        OVERLAY --> FINAL[final/ PNG]
    end
    
    subgraph VALIDATE[✅ Валидация]
        FINAL --> VALIDATE[validate_all.py]
        VALIDATE -->|PASS| APPROVE[ap.py approve]
        VALIDATE -->|FAIL| FIX
    end
    
    subgraph BUILD[🏗️ Сборка]
        APPROVE --> BUILD[ap.py build]
        BUILD --> DRIVE[Google Drive Upload]
        DRIVE --> CSV[CSV Builder]
        CSV --> DRIVE_CSV[Drive CSV]
    end
    
    subgraph RELEASE[🚀 Релиз]
        DRIVE_CSV --> IMPORT[Pinterest Import]
        IMPORT --> PUBLISH[Published Pins]
        PUBLISH --> REPORT[Report]
    end
```

---

## 💾 State (Состояние)

### Ledger (manifest.jsonl)

```json
{
  "pin_id": "748",
  "prompt": "Праздничная fashion-фотография...",
  "board": "AI-фотосессии | нейрофото и AI-портреты",
  "link": "https://t.me/smaginlab_bot?start=c1793101518277-ds&p=748",
  "date": "2026-11-21T09:30:00",
  "cta_theme": "velvet",
  "raw_path": "raw/20.11.26_748.png",
  "final_path": "final/20.11.26_748.png",
  "prompt_json": "20.11.26_748.prompt.json",
  "sha256_raw": "sha256...",
  "sha256_final": "sha256...",
  "status": "approved|built|uploaded|imported|published",
  "drive_url": "https://drive.google.com/uc?export=download&id=...",
  "pinterest_id": "123456789",
  "pinterest_url": "https://pin.it/..."
}
```

### Статусы пина

| Статус | Описание |
|--------|----------|
| `generated` | Сгенерирован (raw) |
| `overlaid` | Текст наложен (final) |
| `validated` | Прошёл validate_all.py |
| `approved` | ap.py approve выполнен |
| `built` | ap.py build выполнен |
| `uploaded` | Загружен на Drive |
| `csv_ready` | CSV создан |
| `imported` | Импортирован в Pinterest |
| `published` | Опубликован |
| `failed` | Ошибка на этапе |

---

## 🔄 Data Flow (Детальный)

```mermaid
flowchart LR
    subgraph PLAN[📋 Планирование]
        ORDER[Заказ] --> CARD[Карточка серии]
        CARD --> PREVIEW[Предпросмотр 1 кадр]
        PREVIEW --> APPROVAL{Одобрение}
    end
    
    subgraph GEN[🏭 Генерация]
        APPROVAL -->|Yes| CODEX[Codex / Nano Banana]
        CODEX --> RAW[raw/ PNG]
        RAW --> OVERLAY[PIL + festive_tag]
        OVERLAY --> FINAL[final/ PNG]
    end
    
    subgraph VALIDATE[✅ Валидация]
        FINAL --> VALIDATE[validate_all.py]
        VALIDATE -->|PASS| APPROVE[ap.py approve]
        VALIDATE -->|FAIL| FIX[Исправление]
    end
    
    subgraph BUILD[🏗️ Сборка]
        APPROVE --> BUILD[ap.py build]
        BUILD --> DRIVE[Google Drive Upload]
        DRIVE --> CSV[CSV Builder]
        CSV --> DRIVE_CSV[Drive CSV]
    end
    
    subgraph RELEASE[🚀 Релиз]
        DRIVE_CSV --> IMPORT[Pinterest Import]
        IMPORT --> PUBLISH[Published Pins]
        PUBLISH --> REPORT[Report]
    end
```

---

## 🎯 Валидация (validate_all.py)

| Проверка | Команда | Критерий | Действие при FAIL |
|----------|---------|----------|-------------------|
| PNG декодируется | `ffprobe -v error` | Exit code 0 | Блок approve |
| Размеры | `identify` | 1000×1500 (2:3) | Блок approve |
| Промпт не пустой | `len(prompt) > 20` | True | Блок approve |
| Промпт в описании | `prompt in description` | True | Блок approve |
| CTA / Board / Link | Не пустые | True | Блок approve |
| Ledger ↔ Files | SHA256 match | True | Блок approve |
| Уникальность хешей | Все уникальны | True | Блок approve |
| CTA на месте | `festive_tag` applied | True | Warning |

---

## 🎯 Визуальные правила оформления пинов (ОБЯЗАТЕЛЬНО)

### Промпт на картинке

| Параметр | Значение |
|----------|----------|
| **Шрифт** | **Caveat Variable** (Google Fonts), weight 700/650 |
| **Размер заголовка** | 50-64pt (bold) |
| **Размер тела** | 32-48pt (regular/medium) |
| **Межстрочный интервал** | 38-42px |
| **Макс. строк** | 14 |
| **Ширина блока** | **400-450px** (не 560!) |
| **Позиция** | **Справа внизу**, 80px от правого края, **80-100px от низа** |
| **Выравнивание** | По правому краю |
| **Цвет текста** | Amber/cream (#D8A046 / #FFF8E7) |
| **Тень/контур** | Тёмная полупрозрачная (rgba(0,0,0,0.7)), offset 1px |
| **Фон** | **Без панели**, только тень/контур для читаемости |
| **Заголовок** | «Промпт» (крупно, выше блока) |

### CTA кнопка (festive_tag.py)

| Параметр | Значение |
|----------|----------|
| **Позиция** | Снизу по центру, 90-100px от низа |
| **Тема** | velvet / gingerbread / chalet / spring / ice |
| **Текст** | По ротации pin_number mod 8 |
| **Стиль** | Бирка/наклейка в стиле сцены, с звёздочками |

### CTA ротация (pin_number mod 8)

| N | Текст |
|---|-------|
| 0 | «Свой промпт за 5 минут» |
| 1 | «Сделай такой же пин» |
| 2 | «Сделай такую же картинку» |
| 3 | «Такой же пин за 5 минут» |
| 4 | «Промпт под твою тему — по ссылке» |
| 5 | «Повтори эту картинку у себя» |
| 6 | «Научись делать такие же картинки» |
| 7 | «Свой промпт за 5 минут — по ссылке» |

### Description (Pinterest)

- Заканчивается коротким CTA: «Свой промпт за 5 минут — по ссылке»
- Ссылка: `https://t.me/smaginlab_bot?start=c1793101518277-ds`

---

## 🔧 ap.py Команды

| Команда | Описание |
|---------|----------|
| `ap.py approve --batch work/...` | Одобрить пачку после валидации |
| `ap.py build --batch work/...` | Собрать: Drive upload + CSV |
| `ap.py push --batch work/...` | Загрузить на Drive |
| `ap.py csv --batch work/...` | Собрать CSV |
| `ap.py status` | Статус: следующий номер, запас, расписание |
| `ap.py verify --batch work/...` | Проверить соответствие Ledger ↔ Files |

---

## 📊 CSV Format (Pinterest Bulk)

| Поле | Описание | Пример |
|------|----------|--------|
| Title | Заголовок | "Бордовое платье в опере" |
| Media URL | Google Drive link | `https://drive.google.com/uc?export=download&id=...` |
| Pinterest board | Board name | "AI-фотосессии \| нейрофото и AI-портреты" |
| Thumbnail | Thumbnail URL | (auto) |
| Description | Prompt + CTA | "Промпт: ... 50 промптов для AI-фото — в подарок, по ссылке." |
| Link | Link to bot | `https://t.me/smaginlab_bot?start=...&p=748` |
| Publish date | ISO 8601 | `2026-11-21T09:30:00` |
| Keywords | Comma separated | "ai фото, нейросеть картинки..." |

---

## 📁 Структура рабочей директории

```
work/YYYY.MM.DD_pXXX-YYY/
├── manifest.jsonl          # Мастер-манефест
├── ledger.json             # Состояние каждого пина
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

## 📁 Файловая структура скилла

```
/root/.hermes/skills/social-media/pinterest-publishing/
├── SKILL.md              # Основной манифест
├── README.md             # Визуальная архитектура
├── ARCHITECTURE.md       # Этот файл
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