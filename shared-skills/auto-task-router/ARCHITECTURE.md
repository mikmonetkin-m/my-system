# AUTO_TASK_ROUTER — Детальная архитектура

> Спецификация входов, выходов, состояния, зависимостей и потока данных.

---

## 📥 Inputs (Входные данные)

| Параметр | Тип | Обязательный | Описание |
|----------|-----|--------------|----------|
| `task` | string | ✅ | Текст задачи от пользователя |
| `context` | object | ❌ | Дополнительный контекст (файлы, ссылки, история) |
| `priority` | enum | ❌ | `high` / `normal` / `low` |
| `deadline` | datetime | ❌ | Желаемое время завершения |
| `recurring` | boolean | ❌ | true = повторяющаяся задача |

### Источники входа:
- Прямое сообщение пользователя в Telegram
- Пульт задач (`zadacha.py new ...`)
- Крон-задание (расписание)
- Вебхук / API

---

## 📤 Outputs (Выходные данные)

| Результат | Тип | Описание |
|-----------|-----|----------|
| `execution_result` | object | Статус, логи, метрики выполнения |
| `files` | array | Пути к созданным/изменённым файлам |
| `model_used` | string | Какая модель сработала |
| `verification` | object | Результат проверки критериев |
| `skill_update` | object | Что добавлено в SKILL/MEMORY |
| `report` | string | Краткий отчёт для пользователя |

---

## 🔗 Dependencies (Зависимости)

### Внешние модели (API)
| Модель | Провайдер | Fallback | Лимиты |
|--------|-----------|----------|--------|
| Nemotron 3 Ultra | OpenRouter (free) | GLM-4.5-Flash | 1000 req/day после $10 |
| Nemotron 3.5 Super VL | OpenRouter (free) | — | 1000 req/day |
| GLM-4.5-Flash | OpenRouter (free) | — | 1000 req/day |
| DeepSeek V3.1 | OpenRouter (paid) | DeepSeek R1 | $0.14/1M in |
| DeepSeek R1 | OpenRouter (paid) | — | $0.55/1M in |

### Локальные инструменты
| Инструмент | Путь | Требования |
|------------|------|------------|
| Piper TTS | `/root/Claude/tts_models/` | CPU, ONNX models |
| PIL Script | `/root/Claude/tts_models/` | Python, Pillow, LiberationSansNarrow |
| Codex | `codex exec` | Песочница, лимиты токенов |

### Навыки (Skills)
| Навык | Роль | Вызов |
|-------|------|-------|
| `pult-zadachi` | Пульт задач | `python3 zadacha.py ...` |
| `codex` | Кодекс задачи | `codex exec ...` |
| `auto-task-router` | Сам себя (рекурсия для подзадач) | Внутренний |

### Инфраструктура
| Компонент | Назначение |
|-----------|------------|
| Пульт задач (`/root/Claude/mission-control/zadacha.py`) | Реестр задач, статусы, файлы |
| Крон (`cronjob_manage`) | Напоминания, расписание |
| Крон ночной (00:00-06:00) | Окно для Codex |

---

## 💾 State (Состояние между вызовами)

### Сохраняемое в SKILL/MEMORY:
```json
{
  "task_pattern": "название_типа_задачи",
  "successful_model": "nemotron-3-ultra:free",
  "model_args": {},
  "verification_criteria": "как проверяли успех",
  "last_success": "2026-11-21T12:00:00Z",
  "failure_count": 0,
  "reserve_model": "glm-4.5-flash:free"
}
```

### Временное состояние (в памяти процесса):
- Текущая задача и её контекст
- Выбранная модель и её параметры
- Промежуточные результаты проверок
- Статус выполнения (running / waiting / done / failed)

---

## 🔄 Data Flow (Поток данных)

```mermaid
flowchart LR
    subgraph Input
        A[User Task] --> B[Router]
    end
    
    subgraph Decision
        B --> C{Skill Memory?}
        C -->|Yes| D[Load Model]
        C -->|No| E[Select from Table]
    end
    
    subgraph Execution
        D --> F[Execute]
        E --> F
        F --> G[Monitor]
    end
    
    subgraph Verification
        G --> H{Pass?}
        H -->|Yes| I[Save to Skill]
        H -->|No| J[Reserve Model]
        J --> F
    end
    
    subgraph Output
        I --> K[Update Skill Memory]
        I --> L[Close on Pult]
        I --> M[Report to User]
    end
```

---

## ⚠️ Error Handling

| Ошибка | Детекция | Реакция | Эскалация |
|--------|----------|---------|-----------|
| Модель недоступна | Timeout / 5xx | Резервная модель | После 2 провалов → User |
| Лимит токенов | 429 / quota exceeded | Ждать сброс / ночное окно | User уведомление |
| Неверный результат | Проверка критериев failed | Резерв / правка промпта | После 2 провалов → User |
| Файл не создан | Проверка выходов | Повтор с исправлением | User |
| Пульт недоступен | Connection error | Повтор через 30с | User |

---

## 📊 Метрики и логирование

| Метрика | Где хранится | Частота |
|---------|--------------|---------|
| Задач выполнено | SKILL + пульт | Каждая задача |
| Успешность по моделям | SKILL memory | Каждая задача |
| Время выполнения | Логи пульта | Каждая задача |
| Ошибки по типам | Логи + SKILL | Каждая ошибка |
| Использование лимитов | OpenRouter dashboard | Реальное время |

---

## 🔧 Конфигурация (Config)

```yaml
# ~/.hermes/skills/autonomous-ai-agents/auto-task-router/config.yaml
router:
  default_day_model: "nvidia/nemotron-3-ultra:free"
  default_night_model: "codex"
  reserve_models:
    - "zai/glm-4.5-flash:free"
    - "deepseek/deepseek-chat-v3.1"
  
  schedule:
    codex_window: "00:00-06:00"
    day_window: "06:00-23:59"
    status_check_interval: "2h"
  
  verification:
    max_retries: 2
    timeout: "10m"
    criteria_required: true
  
  escalation:
    max_auto_retries: 2
    notify_user_on_failure: true
```

---

## 📁 Файловая структура

```
/root/.hermes/skills/autonomous-ai-agents/auto-task-router/
├── SKILL.md              # Основной манифест
├── README.md             # Визуальная архитектура (Mermaid)
├── ARCHITECTURE.md       # Этот файл — детальная спецификация
├── config.yaml           # Конфигурация (опционально)
├── references/           # Справочники
│   ├── model-table.md    # Таблица моделей
│   └── verification.md   # Критерии проверки
└── scripts/              # Вспомогательные скрипты (опционально)
    ├── verify_result.py
    └── update_skill.py
```

---

## 🔄 Жизненный цикл задачи

```mermaid
stateDiagram-v2
    [*] --> Received: Новая задача
    Received --> CheckingSkill: Проверка SKILL
    CheckingSkill --> ModelSelected: Модель выбрана
    ModelSelected --> Running: Запуск
    Running --> Verifying: Ожидание результата
    Verifying --> Success: Критерии пройдены
    Verifying --> Retry: Провал (до 2 раз)
    Retry --> ModelSelected: Резервная модель
    Success --> SkillUpdate: Обновление SKILL
    Success --> PultClose: Закрытие на пульте
    Success --> UserReport: Отчёт пользователю
    Success --> [*]
```

---

## 📝 История версий

| Версия | Дата | Автор | Изменения |
|--------|------|-------|-----------|
| 1.0.0 | 2026-11-21 | Hermes Agent | Создание, базовая архитектура |