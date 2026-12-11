"""Снимок YouTube-канала по публичным страницам (без входа и без API-ключа).

Использование:
    python3 -I yt_channel.py <@handle или ссылка на канал> <папка_вывода> [видео|shorts|posts ...]

Пишет snapshot.json и snapshot.md: метаданные канала, последние ролики
(название, просмотры, давность, длительность), Shorts, посты (текст, лайки, слайды).
Просмотры постов YouTube публично не показывает, поэтому только лайки.
"""
import json, os, re, sys, urllib.request, datetime

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ru,en", "Cookie": "CONSENT=YES+1"})
    return urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")


def initial(page):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", page, re.S)
    return json.loads(m.group(1)) if m else {}


def walk(o, key):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            yield from walk(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from walk(x, key)


def txt(r):
    if not r:
        return ""
    if isinstance(r, str):
        return r
    if "simpleText" in r:
        return r["simpleText"]
    if "content" in r:
        return r["content"]
    return "".join(x.get("text", "") for x in r.get("runs", []))


def base_url(arg):
    if arg.startswith("http"):
        return re.sub(r"/(videos|shorts|posts|community|featured)/?$", "", arg.split("?")[0].rstrip("/"))
    return "https://www.youtube.com/" + (arg if arg.startswith("@") else "@" + arg)


def main():
    base, out = base_url(sys.argv[1]), sys.argv[2]
    tabs = sys.argv[3:] or ["videos", "shorts", "posts"]
    os.makedirs(out, exist_ok=True)
    snap = {"source": base, "fetched_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M"), "channel": {}}
    root = initial(fetch(base))
    for m in walk(root, "channelMetadataRenderer"):
        snap["channel"] = {"title": m.get("title"), "url": m.get("vanityChannelUrl"), "description": m.get("description", "")}
        break
    for h in walk(root, "pageHeaderViewModel"):
        parts = [txt(p.get("text")) for p in walk(h, "metadataParts") for p in p]
        snap["channel"]["header"] = [p for p in parts if p]
        break
    if "videos" in tabs:
        d = initial(fetch(base + "/videos"))
        snap["videos"] = [{"id": v.get("videoId"), "title": txt(v.get("title")), "views": txt(v.get("viewCountText")),
                           "published": txt(v.get("publishedTimeText")), "length": txt(v.get("lengthText"))}
                          for v in walk(d, "videoRenderer")]
        for l in walk(d, "lockupViewModel"):  # новая вёрстка YouTube (2025+)
            meta = l.get("metadata", {}).get("lockupMetadataViewModel", {})
            raw = [x for row in walk(meta, "metadataParts") for x in row]
            parts = [txt(x.get("text")) for x in raw]
            labels = [x.get("accessibilityLabel", "") for x in raw]
            badge = next(iter(walk(l, "thumbnailBadgeViewModel")), {})
            snap["videos"].append({"id": l.get("contentId"), "title": txt(meta.get("title")),
                                   "views": next((p for p, lab in zip(parts, labels) if "просмотр" in lab or "view" in lab), ""),
                                   "published": next((x for x in parts if "назад" in x or "ago" in x), ""),
                                   "length": badge.get("text", "")})
    if "shorts" in tabs:
        d = initial(fetch(base + "/shorts"))
        snap["shorts"] = []
        for v in walk(d, "shortsLockupViewModel"):
            o = v.get("overlayMetadata", {})
            snap["shorts"].append({"title": txt(o.get("primaryText")), "views": txt(o.get("secondaryText")),
                                   "id": next(iter(walk(v, "videoId")), None)})
    if "posts" in tabs:
        d = initial(fetch(base + "/posts"))
        snap["posts"] = []
        for p in walk(d, "backstagePostRenderer"):
            att = p.get("backstageAttachment", {}) or {}
            snap["posts"].append({"id": p.get("postId"), "published": txt(p.get("publishedTimeText")),
                                  "likes": txt(p.get("voteCount")), "attachment": next(iter(att), None),
                                  "slides": len(list(walk(att, "thumbnails"))), "text": txt(p.get("contentText"))})
    json.dump(snap, open(os.path.join(out, "snapshot.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open(os.path.join(out, "snapshot.md"), "w", encoding="utf-8") as f:
        c = snap["channel"]
        f.write(f"# {c.get('title')} — снимок {snap['fetched_utc']} UTC\n\n{base}\n\n{' · '.join(c.get('header', []))}\n\n{c.get('description','')[:600]}\n")
        for key, cols in (("videos", ["published", "views", "length", "title"]), ("shorts", ["views", "title"]), ("posts", ["published", "likes", "slides", "text"])):
            rows = snap.get(key)
            if rows is None:
                continue
            f.write(f"\n## {key} ({len(rows)})\n\n| {' | '.join(cols)} |\n|{'---|' * len(cols)}\n")
            for r in rows:
                f.write("| " + " | ".join(str(r.get(k, "")).replace("\n", " ").replace("|", "/")[:120] for k in cols) + " |\n")
    print(f"{snap['channel'].get('title')}: videos={len(snap.get('videos', []))} shorts={len(snap.get('shorts', []))} posts={len(snap.get('posts', []))} -> {out}")


if __name__ == "__main__":
    main()
