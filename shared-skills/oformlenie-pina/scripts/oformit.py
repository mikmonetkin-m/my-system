#!/usr/bin/env python3
"""Пакетное оформление пинов в зафиксированном формате B3 (v4).

Вход — JSON: {"<номер пина>": ["<путь к чистому мастеру>", "<полный промпт 280–380 знаков>"], ...}
Пути — абсолютные или относительно папки автопилота.
Выход — папка с готовыми PNG (ДД.ММ.ГГ_NNN.png, если задан --date, иначе NNN_B3.png),
подтверждения .prompt.json и один общий лист sheet.jpg с номерами.

Запуск:
  uv run --no-project --with pillow python /root/Claude/shared-skills/oformlenie-pina/scripts/oformit.py \
      --items prompts.json --out work/<пачка>/final [--date 22.11.26]
"""
import argparse, json, sys
from pathlib import Path
AP = Path("/root/Claude/сontent-factory/pinterest-autopilot")
sys.path.insert(0, str(AP / "tools"))
import pin_layout as PL
from PIL import Image, ImageDraw, ImageFont

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True); ap.add_argument("--out", required=True); ap.add_argument("--date")
    a = ap.parse_args()
    items = json.loads(Path(a.items).read_text(encoding="utf-8"))
    out = Path(a.out); out = out if out.is_absolute() else AP / out; out.mkdir(parents=True, exist_ok=True)
    R = PL.load_rules()                      # печать формата проверяется здесь
    done, failed = [], []
    for pin, (src, prompt) in items.items():
        src = Path(src); src = src if src.is_absolute() else AP / src
        name = f"{a.date}_{pin}.png" if a.date else f"{pin}_B3.png"
        try:
            PL.render(src, out / name, prompt.strip(), R=R); done.append((pin, out / name))
        except PL.Fail as e:
            failed.append((pin, str(e)))
    if done:
        f = ImageFont.truetype(str(AP / "assets/fonts/Inter-SemiBold.ttf"), 30)
        cols = min(5, len(done)); rows = (len(done) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * 410 + 10, rows * 660 + 10), (238, 234, 226)); d = ImageDraw.Draw(sheet)
        for i, (pin, p) in enumerate(done):
            x, y = 10 + (i % cols) * 410, 10 + (i // cols) * 660
            sheet.paste(Image.open(p).convert("RGB").resize((400, 600)), (x, y)); d.text((x + 6, y + 608), str(pin), font=f, fill=(30, 30, 30))
        sheet.save(out / "sheet.jpg", quality=88)
    print(f"Готово: {len(done)} пин(ов) в {out}" + (f"; общий лист {out / 'sheet.jpg'}" if done else ""))
    for pin, err in failed:
        print(f"НЕ ОФОРМЛЕН {pin}: {err}")
    sys.exit(1 if failed else 0)

if __name__ == "__main__":
    main()
