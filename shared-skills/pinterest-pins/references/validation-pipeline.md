# Валидация пачки перед approve/build

## Зачем

21.11.2026: 60 пинов (748–777) ушли в CSV с пустыми промптами. В Pinterest Description попали только сюжет и призыв. Причина: сборщик записал пустой `prompt`, `verify_release.py` проверял только наличие файлов/хешей, не содержание полей CSV. `ap.py` не имел pre-build гейта.

## Жёсткий гейт в ap.py

`approve` → запускает `validate_all.py` → **только при PASS** даёт approve. `build` не запускается без approve.

## validate_all.py — чек-лист

```python
# validate_all.py — вызывается ap.py approve --batch <workdir>
# Возвращает 0 при PASS, 1 при FAIL с выводом ошибок в stderr

checks = [
    ("PNG декодируются", lambda: all(ffprobe_ok(f) for f in png_files)),
    ("Размеры 1000×1500", lambda: all(check_size(f) for f in png_files)),
    ("Уникальные хеши", lambda: len(set(sha256(f) for f in png_files)) == len(png_files)),
    ("Промпты не пустые", lambda: all(len(p.get('prompt','').strip()) > 20 for p in ledger)),
    ("Есть CTA/board/Link", lambda: all(p.get('cta') and p.get('board') and p.get('link') for p in ledger)),
    ("Ledger ↔ файлы", lambda: set(ledger_pngs) == set(disk_pngs)),
    ("CSV схема валидна", lambda: validate_csv_schema(csv_path)),
]
```

## Ошибки, которые ловит гейт

| Этап | Что падает | Как ловится |
|------|-----------|-------------|
| Промпты | Пустые уходят в CSV | `len(prompt.strip()) > 20` |
| Картинки | Не декодируются / битой файл | `ffprobe -v error` |
| Drive | Не загрузились / не те файлы | `sha256` сверка после `moveto` |
| CSV | Не те колонки / пустые ячейки | Pydantic схема |
| Импорт | Pinterest не принял | Чтение ответа API, запись `import_id` |
| Журнал | Не записался / рассинхрон | Атомарная транзакция с импортом |

## Атомарный журнал

Одна транзакция: `import_ok` + запись в `autopilot_log.json` + метка в ledger. Никаких "забыл записать".

## CLI команда

```bash
python3 autopilot.py validate --batch 748-777  # PASS/FAIL
python3 autopilot.py run --batch 748-777      # полный цикл: validate → approve → build → moveto → import → log
```