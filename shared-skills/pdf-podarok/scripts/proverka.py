"""Проверка PDF-гайда по стандарту навыка pdf-podarok (раздел «Самопроверка»).
Запуск: uv run -q --with pymupdf --with pillow python proverka.py Гайд.pdf [obzor.png]
Делает контакт-лист всех страниц и печатает найденные нарушения.
Глазами всё равно смотреть: сетку, переносы, водяные знаки, опечатки."""
import re, sys
import pymupdf
from PIL import Image

pdf = sys.argv[1]
d = pymupdf.open(pdf)
n = d.page_count
problems, notes = [], []

# 1. объём
if not 12 <= n <= 16:
    problems.append(f"страниц {n}, нужно 12–16")

texts = [p.get_text() for p in d]

# 1. оглавление на 2-й странице
if n > 1 and re.search(r"что внутри|содержание|оглавление", texts[1], re.I):
    problems.append("на стр. 2 похоже на оглавление — его не делаем")

# 3. ссылки: ровно одна и на последней странице
links = [(i + 1, l.get("uri")) for i, p in enumerate(d) for l in p.get_links() if l.get("uri")]
if len(links) != 1:
    problems.append(f"кликабельных ссылок {len(links)}, нужна ровно 1: " + ", ".join(f"стр.{p} {u}" for p, u in links[:20]))
elif links[0][0] != n:
    problems.append(f"единственная ссылка не на последней странице: {links[0]}")
if len(links) == 1:
    pg, uri = links[0]
    if not uri or "[" in uri or "ССЫЛКА" in uri or not uri.startswith("http"):
        problems.append(f"стр. {pg}: ссылка не рабочая — {uri!r}")
    else:
        notes.append(f"кнопка → {uri} (проверить, что открывается страница оплаты)")

full = "\n".join(texts)
# 4. рубли
for m in re.finditer(r"\d[\d\s ]*\s?(?:Р|P|руб\.?|р\.)(?![А-Яа-яA-Za-z])", full):
    problems.append(f"цена без ₽: «{m.group(0).strip()}»")

# 5. заглушки, нумерация
for i, t in enumerate(texts, 1):
    if "ЗАГЛУШКА" in t:
        problems.append(f"стр. {i}: осталась ЗАГЛУШКА (нужен скриншот/картинка)")
    br = re.findall(r"\[[^\]]{2,}\]", t)
    if br:
        notes.append(f"стр. {i}: [скобки] {br[:3]} — если это не пропуск в промпте, заполнить")
    if i > 1:
        want = f"{i:02d} / {n}"
        if want not in t.replace(" ", " "):
            problems.append(f"стр. {i}: нет колонтитула «{want}»")

# эмодзи
emo = re.findall(r"[\U0001F300-\U0001FAFF☀-⛿⭐]", full)
if emo:
    problems.append(f"эмодзи в тексте: {''.join(sorted(set(emo)))}")

# 7. контакт-лист
if len(sys.argv) > 2:
    ims = []
    for p in d:
        pix = p.get_pixmap(dpi=60)
        ims.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    w, h = ims[0].size
    cols = 5
    rows = (len(ims) + cols - 1) // cols
    s = Image.new("RGB", (w * cols + 8 * (cols - 1), h * rows + 8 * (rows - 1)), "#888")
    for i, im in enumerate(ims):
        s.paste(im, ((i % cols) * (w + 8), (i // cols) * (h + 8)))
    s.save(sys.argv[2])
    notes.append(f"контакт-лист → {sys.argv[2]}")

print(f"{n} стр. → {pdf}")
for x in notes:
    print("  ·", x)
if problems:
    print("НАРУШЕНИЯ:")
    for x in problems:
        print("  ✗", x)
    sys.exit(1)
print("Автопроверка пройдена. Дальше — глазами по контакт-листу.")
