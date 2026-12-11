#!/usr/bin/env python3
"""Content Radar — детерминированная часть: база, скоринг, матрица, гэпы.

Только stdlib. Интерпретация и классификация — не здесь, их делает Claude.

  radar.py baseline raw/*.json --out scored.json
  radar.py matrix scored.json classify.json --adjacent @a,@b
"""

import argparse
import json
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONTENT = ["tutorial", "list", "story", "myth", "before_after", "hot_take",
           "teardown", "experiment", "day_in_life", "comparison", "answer", "skit"]
VISUAL = ["talking_head", "green_screen", "screen_rec", "text_broll", "vo_broll",
          "motion", "split", "street", "hands", "slides", "avatar"]

MIN_REELS = 12
MIN_MEDIAN = 500
WINNER = 2.0
MIN_PATTERN = 2   # меньше — намёк, а не паттерн
BREAKOUT = 5.0


def load_items(paths):
    import glob as _glob
    items = []
    for p in paths:
        for path in (sorted(_glob.glob(p)) if any(ch in p for ch in "*?[") else [p]):
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            items.extend(data if isinstance(data, list) else data.get("items", [data]))
    return items


def views(item):
    """Просмотры и флаг прокси-метрики."""
    for key in ("videoPlayCount", "videoViewCount"):
        v = item.get(key)
        if isinstance(v, (int, float)) and v > 0:
            return float(v), False
    likes = item.get("likesCount") or 0
    comments = item.get("commentsCount") or 0
    proxy = float(likes) + 3.0 * float(comments)
    return (proxy, True) if proxy > 0 else (0.0, True)


def age_days(item, now):
    ts = item.get("timestamp")
    if not ts:
        return None
    try:
        return (now - datetime.fromisoformat(str(ts).replace("Z", "+00:00"))).days
    except ValueError:
        return None


def percentile(sorted_vals, q):
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def baseline(args):
    now = datetime.now(timezone.utc)
    by_account = {}
    skipped_fresh = 0
    for item in load_items(args.raw):
        user = item.get("ownerUsername") or item.get("username")
        if not user:
            continue
        if item.get("isPinned"):
            continue
        age = age_days(item, now)
        if age is None or age < args.min_age_days:
            skipped_fresh += 1
            continue
        v, proxy = views(item)
        if v <= 0:
            continue
        by_account.setdefault(user.lower(), []).append({
            "shortCode": item.get("shortCode") or item.get("id"),
            "url": item.get("url") or item.get("inputUrl"),
            "views": v,
            "proxy": proxy,
            "likes": item.get("likesCount"),
            "comments": item.get("commentsCount"),
            "shares": item.get("sharesCount"),
            "duration": item.get("videoDuration"),
            "age_days": age,
            "caption": (item.get("caption") or "")[:400],
            "transcript": (item.get("transcript") or "")[:2000] or None,
        })

    accounts, scored, base_pool, dropped = [], [], [], []
    for user, reels in sorted(by_account.items()):
        vals = sorted(r["views"] for r in reels)
        median = statistics.median(vals)
        p90 = percentile(vals, 0.90)
        if len(reels) < MIN_REELS:
            dropped.append((user, len(reels), f"<{MIN_REELS} рилсов"))
            continue
        if median < MIN_MEDIAN:
            dropped.append((user, len(reels), f"медиана {median:.0f} <{MIN_MEDIAN}"))
            continue
        noise = p90 / median if median else 0.0
        w_cut, b_cut = max(WINNER, noise), max(BREAKOUT, noise)
        n_win = n_break = 0
        for r in reels:
            ratio = r["views"] / median
            r.update(account=user, median=median, ratio=round(ratio, 2),
                     flag="breakout" if ratio >= b_cut else
                          "winner" if ratio >= w_cut else "base")
            if r["flag"] == "breakout":
                n_break += 1
            elif r["flag"] == "winner":
                n_win += 1
            if r["flag"] == "base":
                base_pool.append({k: r[k] for k in
                                  ("shortCode", "url", "account", "ratio", "flag", "caption")})
            else:
                scored.append(r)
        accounts.append({
            "account": user, "reels": len(reels), "median": round(median),
            "p90": round(p90), "noise_floor": round(noise, 2),
            "winner_cut": round(w_cut, 2), "breakout_cut": round(b_cut, 2),
            "winners": n_win, "breakouts": n_break,
            "proxy_metric": any(r["proxy"] for r in reels),
        })

    scored.sort(key=lambda r: -r["ratio"])
    out = {"generated": now.isoformat(timespec="seconds"),
           "min_age_days": args.min_age_days,
           "skipped_fresh": skipped_fresh,
           "accounts": accounts, "dropped": dropped,
           "scored": scored, "base": base_pool}
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"аккаунтов зачтено: {len(accounts)} · отброшено: {len(dropped)}")
    print(f"рилсов исключено как свежие (<{args.min_age_days} дн.): {skipped_fresh}")
    print(f"winners: {sum(a['winners'] for a in accounts)} · "
          f"breakouts: {sum(a['breakouts'] for a in accounts)}\n")
    print("| @аккаунт | рилсов | медиана | p90 | шум | winners | breakouts |")
    print("|---|---|---|---|---|---|---|")
    for a in accounts:
        mark = " ⚠прокси" if a["proxy_metric"] else ""
        print(f"| @{a['account']}{mark} | {a['reels']} | {a['median']:,} | {a['p90']:,} "
              f"| ×{a['noise_floor']} | {a['winners']} | {a['breakouts']} |".replace(",", " "))
    for user, n, why in dropped:
        print(f"| @{user} | {n} | нет данных | | | | {why} |")
    print("\n| ratio | флаг | @аккаунт | ссылка |")
    print("|---|---|---|---|")
    for r in scored[:60]:
        print(f"| ×{r['ratio']} | {r['flag']} | @{r['account']} | {r['url']} |")
    if args.out:
        print(f"\n→ {args.out}", file=sys.stderr)


def read_classify(path):
    """{shortCode: "content,visual"} либо {shortCode: {"content":..,"visual":..}}"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for code, val in raw.items():
        if isinstance(val, str):
            c, _, v = val.partition(",")
            c, v = c.strip(), v.strip()
        else:
            c, v = val.get("content", "").strip(), val.get("visual", "").strip()
        if c not in CONTENT or v not in VISUAL:
            sys.exit(f"{code}: неизвестная ось '{c}' / '{v}' — см. references/axes.md")
        out[code] = (c, v)
    return out


def matrix(args):
    data = json.loads(Path(args.scored).read_text(encoding="utf-8"))
    cls = read_classify(args.classify)
    adjacent = {a.strip().lstrip("@").lower() for a in (args.adjacent or "").split(",") if a.strip()}

    layers = {"niche": {}, "adjacent": {}}
    missed_winners, skipped_base = [], 0
    for r in data["scored"] + data.get("base", []):
        key = cls.get(r["shortCode"])
        if not key:
            if r["flag"] == "base":
                skipped_base += 1
            else:
                missed_winners.append(r["shortCode"])
            continue
        layer = "adjacent" if r["account"] in adjacent else "niche"
        cell = layers[layer].setdefault(key, {"total": 0, "winners": 0, "breakouts": 0, "reels": []})
        cell["total"] += 1
        if r["flag"] == "breakout":
            cell["breakouts"] += 1
            cell["winners"] += 1
        elif r["flag"] == "winner":
            cell["winners"] += 1
        cell["reels"].append(r)

    for name, grid in layers.items():
        if not grid:
            continue
        print(f"\n## слой: {name}\n")
        cols = [v for v in VISUAL if any((r, v) in grid for r in CONTENT)]
        print("| content ↓ / visual → | " + " | ".join(cols) + " |")
        print("|---" * (len(cols) + 1) + "|")
        for row in CONTENT:
            if not any((row, c) in grid for c in cols):
                continue
            cells = []
            for c in cols:
                g = grid.get((row, c))
                if not g:
                    cells.append("·")
                else:
                    s = f"{g['winners']}w" if g["winners"] else f"0/{g['total']}"
                    if g["breakouts"]:
                        s += f"/{g['breakouts']}b"
                    if g["total"] <= 2:
                        s += "?"
                    cells.append(s)
            print(f"| **{row}** | " + " | ".join(cells) + " |")

    grid, adj = layers["niche"], layers["adjacent"]

    def evidence(cells):
        """Победители, breakout'ы и число разных аккаунтов по набору клеток."""
        wins = sum(grid[k]["winners"] for k in cells if k in grid)
        breaks = sum(grid[k]["breakouts"] for k in cells if k in grid)
        accs = {r["account"] for k in cells if k in grid
                for r in grid[k]["reels"] if r["flag"] != "base"}
        return wins, breaks, len(accs)

    # Ось подтверждена, если по ней >= 2 победителей ЛИБО хотя бы один breakout.
    # Порог стоит только на выводе о пустых клетках: сами победители учитываются все,
    # по одному, независимо от того, повторился формат у кого-то ещё или нет.
    rows_ok, cols_ok = {}, {}
    for r in CONTENT:
        w, b, a = evidence([(r, c) for c in VISUAL])
        if w >= MIN_PATTERN or b >= 1:
            rows_ok[r] = (w, b, a)
    for c in VISUAL:
        w, b, a = evidence([(r, c) for r in CONTENT])
        if w >= MIN_PATTERN or b >= 1:
            cols_ok[c] = (w, b, a)

    def weight(t):
        w, b, _ = t
        return w + 2 * b

    open_gaps = sorted(
        ((weight(rows_ok[r]) + weight(cols_ok[c]), r, c)
         for r in rows_ok for c in cols_ok if (r, c) not in grid),
        reverse=True)

    print("\n## гэпы\n")
    if open_gaps:
        print("**open** (строка и столбец подтверждены: "
              f">={MIN_PATTERN} победителей либо хотя бы один breakout), сильные сверху:")
        for _, r, c in open_gaps[:8]:
            rw, rb, ra = rows_ok[r]
            cw, cb, ca = cols_ok[c]
            print(f"- `{r} × {c}` — строка {rw}w/{rb}b у {ra} акк., "
                  f"столбец {cw}w/{cb}b у {ca} акк.")
        if len(open_gaps) > 8:
            print(f"- … ещё {len(open_gaps) - 8}")
    else:
        print("**open**: нет. Ни одна ось не набрала "
              f">={MIN_PATTERN} победителей и ни одного breakout — "
              "выборка мала, расширь ростер.")

    for kind, cells, note in (
        ("borrowed", [k for k, g in adj.items() if g["winners"] >= 2 and k not in grid],
         "выигрывает в смежном слое, в нише пусто"),
        ("crowded", [k for k, g in grid.items() if g["total"] >= 5 and g["breakouts"] >= 2],
         "работает, но тесно"),
        ("dead", [k for k, g in grid.items() if g["total"] >= 3 and not g["winners"]],
         "пробовали и не тянет"),
    ):
        body = ", ".join(f"`{r} × {c}`" for r, c in sorted(cells)) or "—"
        print(f"\n**{kind}** ({note}): {body}")

    if not data.get("base"):
        print("\n`dead` не посчитан: в classify.json нет базовых рилсов. "
              "Чтобы различать «никто не пробовал» и «пробовали и провалились», "
              "классифицируй ещё и выборку из scored.json → base.")
    if missed_winners:
        print(f"\n⚠ победители без классификации: {len(missed_winners)} — "
              f"{', '.join(missed_winners[:12])}")
    if skipped_base:
        print(f"базовых рилсов не классифицировано: {skipped_base} "
              f"(нужны только для `dead`, можно оставить как есть)")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("baseline", help="медиана, шумовой порог, winners/breakouts")
    b.add_argument("raw", nargs="+", help="сырые JSON-датасеты Apify (можно маской)")
    b.add_argument("--min-age-days", type=int, default=14)
    b.add_argument("--out", default="scored.json")
    b.set_defaults(func=baseline)

    m = sub.add_parser("matrix", help="матрица и гэпы по классификации")
    m.add_argument("scored")
    m.add_argument("classify")
    m.add_argument("--adjacent", help="ники смежного слоя через запятую")
    m.set_defaults(func=matrix)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
