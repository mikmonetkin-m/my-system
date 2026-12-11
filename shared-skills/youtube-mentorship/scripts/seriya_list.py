#!/usr/bin/env python3
"""Общий лист и сводка серии ИИ-кадров по seriya.json (см. references/seriya-kadrov.md).
Запуск: uv run --with pillow python3 seriya_list.py <seriya.json> [--cols 4]"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont

def main():
    spec_p = sys.argv[1]; cols = int(sys.argv[sys.argv.index("--cols") + 1]) if "--cols" in sys.argv else 4
    spec = json.load(open(spec_p)); base = os.path.dirname(os.path.abspath(spec_p))
    out = spec["out_dir"] if os.path.isabs(spec["out_dir"]) else os.path.join(base, spec["out_dir"])
    items = ([{"id": "эталон", "scena": "утверждённый образец", "file": spec["etalon"]}] if spec.get("etalon") else []) + \
            [dict(k, file=os.path.join(out, k["id"] + ".png")) for k in spec["kadry"]]
    tw, th, pad, lab = 480, 270, 16, 54
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * (th + lab) + pad), (28, 29, 32))
    d = ImageDraw.Draw(sheet)
    fp = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"
    f = ImageFont.truetype(fp, 18) if os.path.exists(fp) else ImageFont.load_default()
    done = missing = 0
    for i, it in enumerate(items):
        x = pad + (i % cols) * (tw + pad); y = pad + (i // cols) * (th + lab)
        if os.path.exists(it["file"]):
            im = Image.open(it["file"]).convert("RGB"); im.thumbnail((tw, th)); sheet.paste(im, (x + (tw - im.width) // 2, y + (th - im.height) // 2))
            done += it["id"] != "эталон"
        else:
            d.rectangle((x, y, x + tw, y + th), outline=(90, 90, 90), width=2); d.text((x + tw // 2, y + th // 2), "нет файла", font=f, fill=(150, 150, 150), anchor="mm")
            missing += 1
        sc = it["scena"] if len(it["scena"]) <= 46 else it["scena"][:45] + "…"
        d.text((x, y + th + 6), f"{it['id']} · {sc}", font=f, fill=(215, 215, 215))
    p = os.path.join(out, "_obshiy_list.jpg"); sheet.save(p, quality=86)
    print(json.dumps({"gotovo": done, "net_faila": missing, "vsego": len(spec["kadry"]), "list": p}, ensure_ascii=False))

if __name__ == "__main__":
    main()
