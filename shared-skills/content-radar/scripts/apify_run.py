#!/usr/bin/env python3
"""Запуск актора Apify без MCP-коннектора (наш сервер). Только stdlib.

  apify_run.py apify/instagram-reel-scraper input.json --out raw/acc.json
  apify_run.py apify/instagram-profile-scraper '{"usernames":["a","b"]}' --out profiles.json

Ключ: переменная APIFY_TOKEN, иначе /root/.config/apify.token.
Ждёт окончания прогона, кладёт элементы датасета в --out (JSON-массив),
печатает число элементов и стоимость прогона, если Apify её отдал.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://api.apify.com/v2/"


def token():
    t = os.environ.get("APIFY_TOKEN")
    if not t:
        p = Path("/root/.config/apify.token")
        t = p.read_text().strip() if p.exists() else ""
    if not t:
        sys.exit("нет ключа Apify: APIFY_TOKEN или /root/.config/apify.token")
    return t


def call(method, path, tok, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        "Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")[:2000].replace(tok, "[ключ]")
        sys.exit(f"Apify {e.code} на {path.split('?')[0]}: {msg}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("actor", help="например apify/instagram-reel-scraper")
    ap.add_argument("input", help="путь к JSON-файлу или JSON-строка")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-wait", type=int, default=900, help="секунд ждать прогон")
    args = ap.parse_args()

    raw = Path(args.input).read_text(encoding="utf-8") if Path(args.input).exists() else args.input
    body = json.loads(raw)
    tok = token()
    actor = args.actor.replace("/", "~")

    run = call("POST", f"acts/{actor}/runs", tok, body)["data"]
    rid = run["id"]
    print(f"прогон {rid} запущен: {args.actor}", file=sys.stderr)
    t0 = time.time()
    while run["status"] in ("READY", "RUNNING"):
        if time.time() - t0 > args.max_wait:
            sys.exit(f"прогон {rid} идёт дольше {args.max_wait} с — проверь позже: actor-runs/{rid}")
        time.sleep(5)
        run = call("GET", f"actor-runs/{rid}", tok)["data"]
    if run["status"] != "SUCCEEDED":
        sys.exit(f"прогон {rid}: {run['status']} — {run.get('statusMessage') or ''}")

    items = call("GET", f"datasets/{run['defaultDatasetId']}/items?clean=true&format=json", tok)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    usd = run.get("usageTotalUsd")
    cost = f" · ${usd:.3f}" if isinstance(usd, (int, float)) else ""
    print(f"{len(items)} элементов → {args.out}{cost}")


if __name__ == "__main__":
    main()
