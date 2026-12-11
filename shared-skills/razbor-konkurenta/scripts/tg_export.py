"""Разбор экспорта Telegram-канала (Telegram Desktop → Export chat history → HTML).

Использование:
    python3 -I tg_export.py <папка_экспорта_или_messages.html> <папка_вывода>

Читает все messages*.html, складывает посты в posts.jsonl и posts.md
(дата, текст, реакции, медиа, ссылки) и пишет stats.md: посты по месяцам,
топ по реакциям, ссылки по доменам, частота слов-маркеров продаж.
Только стандартная библиотека.
"""
import collections, glob, html, json, os, re, sys
from html.parser import HTMLParser

MARKERS = ["менторств", "наставничеств", "обучени", "курс", "анкет", "предзапис",
           "эфир", "вебинар", "мест", "24 час", "48 час", "рассрочк", "скидк",
           "бонус", "подар", "кейс", "ученик", "огн", "реакци", "розыгрыш",
           "закрыт", "бот", "клуб", "спринт", "челлендж", "$", "₽"]


class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.posts, self.cur = [], None
        self.stack = []          # классы открытых div/span
        self.field = None        # куда пишем текст: text / emoji / count / date
        self.pending_emoji = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "") or ""
        if tag in ("div", "span", "section", "figure", "p"):
            self.stack.append(cls)
        if tag == "div" and "message default" in cls:
            self.cur = {"id": a.get("id", ""), "date": "", "text": "", "reactions": 0,
                        "reaction_detail": {}, "media": [], "links": [],
                        "joined": "joined" in cls, "forwarded": False}
            self.posts.append(self.cur)
        if self.cur is None:
            return
        if tag == "div" and "pull_right date details" in cls:
            self.cur["date"] = a.get("title", "")[:19]
        elif tag == "div" and cls.startswith("text") or "rich_paragraph" in cls:
            self.field = "text"
        elif tag == "div" and "forwarded body" in cls:
            self.cur["forwarded"] = True
        elif tag == "div" and cls == "title bold" and self._inside("media"):
            self.field = "media"
        elif tag == "span" and cls == "emoji":
            self.field = "emoji"
        elif tag == "span" and cls == "count":
            self.field = "count"
        elif tag == "br" and self.field == "text":
            self.cur["text"] += "\n"
        elif tag == "a" and a.get("href", "").startswith("http"):
            self.cur["links"].append(a["href"])

    def _inside(self, word):
        return any(word in c for c in self.stack)

    def handle_endtag(self, tag):
        if tag in ("div", "span", "section", "figure", "p") and self.stack:
            cls = self.stack.pop()
            if self.field == "text" and (cls.startswith("text") or "rich_paragraph" in cls):
                self.field = None
                if self.cur is not None and "rich_paragraph" in cls:
                    self.cur["text"] += "\n"
            elif self.field in ("emoji", "count", "media"):
                self.field = None

    def handle_data(self, data):
        if self.cur is None or self.field is None:
            return
        d = data.strip()
        if self.field == "text":
            self.cur["text"] += data
        elif self.field == "media" and d:
            self.cur["media"].append(d)
        elif self.field == "emoji" and d:
            self.pending_emoji = d
        elif self.field == "count" and d:
            n = to_int(d)
            self.cur["reactions"] += n
            if self.pending_emoji:
                self.cur["reaction_detail"][self.pending_emoji] = n


def to_int(s):
    """84 -> 84, 1,2K -> 1200, 3.4M -> 3400000."""
    s = s.replace(" ", "").replace(",", ".").upper()
    mult = 1000 if s.endswith("K") else 1000000 if s.endswith("M") else 1
    num = re.sub(r"[^0-9.]", "", s) or "0"
    return int(float(num) * mult)


def load(path):
    files = sorted(glob.glob(os.path.join(path, "messages*.html")), key=lambda f: int(re.sub(r"\D", "", os.path.basename(f)) or 1)) if os.path.isdir(path) else [path]
    posts = []
    for f in files:
        p = Parser()
        p.feed(open(f, encoding="utf-8").read())
        posts += p.posts
    # «joined» — продолжение того же поста (альбом): склеиваем с предыдущим
    merged = []
    for p in posts:
        p["text"] = html.unescape(re.sub(r"\n{3,}", "\n\n", p["text"])).strip()
        if p["joined"] and merged:
            m = merged[-1]
            m["text"] = (m["text"] + "\n\n" + p["text"]).strip()
            m["media"] += p["media"]
            m["links"] += p["links"]
            m["reactions"] += p["reactions"]
            m["reaction_detail"].update(p["reaction_detail"])
            continue
        merged.append(p)
    return merged


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    posts = load(src)
    with open(os.path.join(out, "posts.jsonl"), "w", encoding="utf-8") as f:
        for p in posts:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")
    with open(os.path.join(out, "posts.md"), "w", encoding="utf-8") as f:
        for p in posts:
            if not p["text"] and not p["media"]:
                continue
            f.write(f"## {p['date']} · реакций {p['reactions']} · {', '.join(p['media']) or 'текст'}\n\n{p['text']}\n\n")
    texted = [p for p in posts if p["text"]]
    by_month = collections.Counter(p["date"][3:10] for p in posts if p["date"])
    domains = collections.Counter(re.sub(r"^https?://(www\.)?([^/]+).*", r"\2", l) for p in posts for l in p["links"])
    low = " ".join(p["text"].lower() for p in texted)
    # маркер считается только с начала слова: «бот» не должен ловиться в «работа»
    markers = {m: len(re.findall(r"(?<![а-яёa-z])" + re.escape(m), low)) for m in MARKERS}
    top = sorted(texted, key=lambda p: -p["reactions"])[:15]
    with open(os.path.join(out, "stats.md"), "w", encoding="utf-8") as f:
        f.write(f"# Статистика экспорта\n\nСообщений: {len(posts)}, с текстом: {len(texted)}\n")
        if posts:
            f.write(f"Период: {posts[0]['date']} — {posts[-1]['date']}\n")
        f.write("\n## Сообщений по месяцам (мм.гггг)\n\n")
        for m, n in sorted(by_month.items(), key=lambda x: (x[0][3:], x[0][:2])):
            f.write(f"- {m}: {n}\n")
        f.write("\n## Реакции по годам (среднее на пост с текстом)\n\n")
        years = collections.defaultdict(list)
        for p in texted:
            if p["date"]:
                years[p["date"][6:10]].append(p["reactions"])
        for y in sorted(years):
            r = years[y]
            f.write(f"- {y}: постов {len(r)}, в среднем {sum(r)//len(r)}, медиана {sorted(r)[len(r)//2]}\n")
        f.write("\n## Топ-15 по реакциям (осторожно: реакции могут быть выпрошены)\n\n")
        for p in top:
            first = p["text"].split("\n")[0][:100]
            f.write(f"- {p['reactions']} · {p['date'][:10]} · {first}\n")
        f.write("\n## Ссылки по доменам\n\n")
        for d, n in domains.most_common(20):
            f.write(f"- {d}: {n}\n")
        f.write("\n## Слова-маркеры продаж (сколько раз встречаются)\n\n")
        for m, n in sorted(markers.items(), key=lambda x: -x[1]):
            if n:
                f.write(f"- {m}: {n}\n")
    print(f"posts={len(posts)} texted={len(texted)} -> {out}")


if __name__ == "__main__":
    main()
