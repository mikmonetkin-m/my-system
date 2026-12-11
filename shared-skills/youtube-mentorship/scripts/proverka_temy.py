#!/usr/bin/env python3
"""Проверка темы по ролику-образцу: выброс канала + завален ли YouTube темой.

Пример:
  python3 /root/Claude/shared-skills/youtube-mentorship/scripts/proverka_temy.py https://youtu.be/IGqhG_nwM70 -q "Сунгирь" -q "погребение под Владимиром 34000"

Что делает (только публичные данные, без входа в аккаунт):
  1. Образец: название и канал (oEmbed), подписчики (страница канала),
     последние ролики канала с датами и просмотрами (RSS) -> во сколько раз
     образец выше обычных роликов канала и выше числа подписчиков.
  2. Насыщенность: поиск YouTube по каждому запросу за неделю / месяц / год
     и без фильтра -> сколько роликов по теме, у скольких есть просмотры,
     кто лидер. Ролик «по теме», если в названии есть корень слова запроса.
Пороги вердикта — наши ориентиры (карта K2), не правила алгоритма YouTube.
"""
import argparse, datetime as dt, json, re, statistics, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

YTDLP = "/root/Claude/youtube/downloader-bot/.venv/bin/yt-dlp"
OUT_DIR = Path("/root/Claude/youtube/vypuski/_proverka")
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "ru"}
FILTERS = [("неделя", "EgIIAw%3D%3D"), ("месяц", "EgIIBA%3D%3D"), ("год", "EgIIBQ%3D%3D"), ("всё время", "")]


def get(url):
    url = urllib.parse.quote(url, safe=":/?&=%@.-_~")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def video_id(s):
    m = re.search(r"(?:youtu\.be/|v=|shorts/|live/)([A-Za-z0-9_-]{11})", s)
    return m.group(1) if m else s if re.fullmatch(r"[A-Za-z0-9_-]{11}", s) else None


def fmt(n):
    if n is None:
        return "?"
    return f"{n/1e6:.1f} млн" if n >= 1e6 else f"{n/1e3:.0f} тыс." if n >= 1e4 else f"{n/1e3:.1f} тыс." if n >= 1e3 else str(n)


def subs_from_text(t):
    m = re.search(r"(\d[\d\s\xa0.,]*)\s*(тыс\.|млн)?\s*подписчик", t)
    if not m:
        return None
    num = float(m.group(1).replace("\xa0", "").replace(" ", "").replace(",", "."))
    return int(num * {"тыс.": 1e3, "млн": 1e6}.get(m.group(2), 1))


def spravka(vid):
    """Название и канал ролика: oEmbed → метаданные бота → поиск по id."""
    try:
        return json.loads(get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json"))
    except Exception:
        pass
    for f in Path("/root/Claude/youtube/learning/materials").glob(f"*/retrieved/{vid}_metadata.json"):
        d = json.loads(f.read_text())
        return {"title": d.get("title"), "author_name": d.get("channel") or d.get("uploader"),
                "author_url": d.get("uploader_url") or d.get("channel_url")}
    r = subprocess.run([YTDLP, "--flat-playlist", "--playlist-end", "5", "--print",
                        "%(id)s\t%(title)s\t%(channel)s\t%(channel_url)s", f"ytsearch5:{vid}"],
                       capture_output=True, text=True, timeout=120)
    for line in r.stdout.splitlines():
        p = line.split("\t")
        if len(p) == 4 and p[0] == vid:
            return {"title": p[1], "author_name": p[2], "author_url": p[3]}
    raise SystemExit(f"Не нашёл ролик {vid}: ни oEmbed, ни метаданных бота, ни поиска")


def obrazec(vid):
    oe = spravka(vid)
    page = get(oe["author_url"])
    cid = re.search(r'"(?:externalId|channelId)":"(UC[\w-]{22})"', page)
    cid = cid.group(1) if cid else None
    subs = subs_from_text(page)
    rss = get(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}") if cid else ""
    vids = []
    for e in re.findall(r"<entry>(.*?)</entry>", rss, re.S):
        v = re.search(r"views=\"(\d+)\"", e)
        vids.append({
            "id": re.search(r"<yt:videoId>(.*?)<", e).group(1),
            "title": re.search(r"<title>(.*?)</title>", e).group(1),
            "date": re.search(r"<published>(.*?)<", e).group(1)[:10],
            "views": int(v.group(1)) if v else None,
        })
    return oe, cid, subs, vids


def search(query, sp, limit):
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + (f"&sp={sp}" if sp else "")
    r = subprocess.run([YTDLP, "--flat-playlist", "--playlist-end", str(limit), "--print",
                        "%(id)s\t%(title)s\t%(channel)s\t%(view_count)s\t%(duration)s", url],
                       capture_output=True, text=True, timeout=180)
    out = []
    for line in r.stdout.splitlines():
        p = line.split("\t")
        if len(p) == 5:
            out.append({"id": p[0], "title": p[1], "channel": p[2],
                        "views": int(p[3]) if p[3].isdigit() else None,
                        "dur": int(float(p[4])) if p[4] not in ("NA", "") else None})
    return out


def stems(q):
    return [w.lower()[:5] for w in re.findall(r"\w+", q) if len(w) >= 5 and not w.isdigit()] or [q.lower()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("-q", "--query", action="append", required=True, help="запрос темы, можно несколько")
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    vid = video_id(a.video)
    today = dt.date.today()
    L = [f"# Проверка темы — {today:%d.%m.%Y}", ""]

    oe, cid, subs, vids = obrazec(vid)
    ref = next((v for v in vids if v["id"] == vid), None)
    others = [v["views"] for v in vids if v["id"] != vid and v["views"] is not None]
    med = statistics.median(others) if others else None
    L += [f"## 1. Образец: «{oe['title']}»", f"https://youtu.be/{vid} · канал «{oe['author_name']}» ({oe['author_url']})", ""]
    if ref:
        age = (today - dt.date.fromisoformat(ref["date"])).days
        L.append(f"- Просмотры: **{fmt(ref['views'])}**, вышел {ref['date']} ({age} дн. назад)")
    else:
        L.append("- Образца нет среди последних 15 роликов канала (RSS): просмотры и дату взять из метаданных бота")
    L.append(f"- Подписчики канала: {fmt(subs)}" + (f" → просмотров в **{ref['views']/subs:.0f} раз** больше подписчиков" if ref and subs else ""))
    if ref and med:
        L.append(f"- Обычный ролик канала (медиана {len(others)} других): {fmt(int(med))} → образец выше в **{ref['views']/max(med,1):.0f} раз**")
    if vids:
        first = min(v["date"] for v in vids)
        L.append(f"- Роликов в RSS: {len(vids)}" + (f", самый ранний {first} — канал молодой" if len(vids) < 15 else " (это только последние 15)"))
    L += ["", "| Дата | Просмотры | Ролик канала |", "|---|---|---|"]
    L += [f"| {v['date']} | {fmt(v['views'])} | {v['title'][:70]}{' ← образец' if v['id']==vid else ''} |" for v in vids]

    L += ["", "## 2. Насыщенность темы в поиске YouTube", ""]
    verdicts = []
    for q in a.query:
        st = stems(q)
        L += [f"### Запрос «{q}» (по теме — в названии есть все: {', '.join(st)})", "",
              "| Период | Найдено | По теме | Из них ≥10 тыс. | По-русски по теме |", "|---|---|---|---|---|"]
        res = {}
        for name, sp in FILTERS:
            items = search(q, sp, a.limit)
            on = [i for i in items if all(s in i["title"].lower() for s in st)]
            res[name] = on
            big = [i for i in on if (i["views"] or 0) >= 10000]
            ru = [i for i in on if re.search(r"[а-яё]", i["title"].lower())]
            L.append(f"| {name} | {len(items)} | {len(on)} | {len(big)} | {len(ru)} |")
        for name in ("месяц", "всё время"):
            top = sorted(res[name], key=lambda i: i["views"] or 0, reverse=True)[:7]
            if top:
                L += ["", f"Лидеры по теме — {name}:"]
                L += [f"- {fmt(i['views'])} · {i['title'][:80]} · {i['channel']} · https://youtu.be/{i['id']}" for i in top]
        m = res["месяц"]; m_big = [i for i in m if (i["views"] or 0) >= 10000]
        if len(m) >= 15 and len(m_big) <= 2:
            v = "ЗАВАЛЕНО: за месяц много роликов по теме, почти все без просмотров — спрос съеден копиями"
        elif len(m) >= 5:
            v = "ГОРЯЧО: тему активно снимают сейчас, у части есть просмотры — успеваем, но нужен свой угол"
        else:
            v = "СВОБОДНО: за месяц по теме мало роликов — не опоздали"
        verdicts.append(f"«{q}»: {v} (месяц: {len(m)} по теме, ≥10 тыс. — {len(m_big)})")
        L.append("")

    L += ["## Итог (ориентир, не правило алгоритма)", ""] + [f"- {v}" for v in verdicts]
    L += ["", "Пределы: поиск YouTube персонализирован и отдаёт не всё; «по теме» — по корню слова в названии, без просмотра роликов. Подписчики — на дату проверки."]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{today:%Y-%m-%d}_{vid}.md"
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    print(f"\nСохранено: {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
