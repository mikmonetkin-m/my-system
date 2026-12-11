#!/usr/bin/env python3
"""Серия кадров выпуска через Pollinations — запасной путь к Codex image_gen.

Читает то же задание, что и Codex: <выпуск>/visual/ai/seriya.json
(формат — shared-skills/youtube-mentorship/references/seriya-kadrov.md).
Рисует все недостающие кадры параллельно и кладёт <out_dir>/<id>.jpg —
редактор кадров (kadry.*) показывает их сразу.

  python3 seriya_polli.py <seriya.json> --smeta          # сколько кадров и сколько стоит, ничего не рисует
  python3 seriya_polli.py <seriya.json> --tolko k03      # один предпросмотр
  python3 seriya_polli.py <seriya.json>                  # вся серия (только после «делай серию»)

Кадр, у которого уже есть файл (.png/.jpg/.webp), пропускается: запуск можно повторить.
Ошибка баланса или лимита останавливает всю серию.
"""
import argparse
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

POLLI = "polli"
EXTS = (".png", ".jpg", ".jpeg", ".webp")
STOP_WORDS = ("paid balance", "insufficient", "402", "budget", "not authenticated")
# ждать и повторить: лимит одновременных запросов без пополнения; дорогая модель держит резерв на балансе, пока рисует другой кадр
BUSY = ("CONCURRENCY_LIMIT", "requests in progress are using")
REF_HINT = "Match the painting style, palette and brushwork of the reference image; do not copy its composition."


def run_polli(args, timeout=240):
    p = subprocess.run([POLLI, *args], capture_output=True, text=True, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def polli_json(args):
    code, out = run_polli(["--json", *args], timeout=60)
    if code != 0:
        sys.exit(f"polli {' '.join(args)}: {out}")
    return json.loads(out)


def existing(out_dir, kid):
    for p in sorted(out_dir.glob(kid + ".*")):
        if p.suffix.lower() in EXTS and p.stat().st_size > 0:
            return p
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seriya", type=Path)
    ap.add_argument("--model", default="klein", help="модель Pollinations (по умолчанию klein = Flux 2 Klein)")
    ap.add_argument("--width", type=int, default=1536)
    ap.add_argument("--height", type=int, default=864)
    ap.add_argument("--seed", type=int, default=42, help="один seed на всю серию держит стиль ровнее")
    ap.add_argument("--potoki", type=int, default=3, help="сколько кадров одновременно (без пополнения — не больше 3)")
    ap.add_argument("--tolko", default="", help="id через запятую: k03 или k03,k07")
    ap.add_argument("--zanovo", action="store_true", help="перерисовать кадры из --tolko, даже если файл есть")
    ap.add_argument("--smeta", action="store_true", help="только посчитать кадры и цену")
    a = ap.parse_args()

    ser = json.loads(a.seriya.read_text())
    out_dir = Path(ser["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    stil = ser.get("stil", "").replace(REF_HINT, "").strip()
    zapret = ser.get("zapret", "").strip()
    tolko = {x.strip() for x in a.tolko.split(",") if x.strip()}
    if a.zanovo and not tolko:
        sys.exit("--zanovo только вместе с --tolko: перерисовываются названные кадры, не вся серия")

    ruchnye = [k["id"] for k in ser["kadry"] if k.get("generator") == "nano-banana"]
    kadry = [k for k in ser["kadry"] if (not tolko or k["id"] in tolko) and k["id"] not in ruchnye]
    if ruchnye:
        print(f"пропускаю {len(ruchnye)} кадров для Nano Banana (рисует Михаил): {', '.join(ruchnye)}")
    if tolko - {k["id"] for k in kadry}:
        sys.exit(f"нет таких кадров в задании: {sorted(tolko - {k['id'] for k in kadry})}")
    todo = [k for k in kadry if a.zanovo or not existing(out_dir, k["id"])]

    est = polli_json(["gen", "image", "estimate", "--model", a.model, "--width", str(a.width),
                      "--height", str(a.height), "--estimate"])
    per = float(est.get("pollen") or 0)
    bal = float(polli_json(["usage"]).get("pollen") or 0)
    total = per * len(todo)
    print(f"модель {est.get('model')}: {len(todo)} к рисованию из {len(kadry)}, "
          f"${per:.4f} за кадр, всего ≈${total:.2f}, баланс ${bal:.2f}")
    if a.smeta or not todo:
        return
    if per and total > bal:
        sys.exit("баланса не хватает на серию — сказать Михаилу, ничего не рисую")

    status_path = out_dir / "seriya_status.json"
    status = json.loads(status_path.read_text()) if status_path.exists() else []
    by_id = {s.get("id"): s for s in status if isinstance(s, dict)}
    lock = threading.Lock()
    stop = threading.Event()

    def save(kid, rec):
        with lock:
            by_id[kid] = rec
            order = [k["id"] for k in ser["kadry"]]
            rows = sorted(by_id.values(), key=lambda r: order.index(r["id"]) if r["id"] in order else 1e9)
            status_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1))

    def one(k):
        kid = k["id"]
        prompt = f"Widescreen 16:9. {k['prompt'].strip()} Style: {stil} {zapret}".strip()
        if stop.is_set():
            save(kid, {"id": kid, "fail": "", "status": "не сделано: серия остановлена", "prompt": prompt})
            return
        target = out_dir / f"{kid}.jpg"
        if a.zanovo:
            for old in out_dir.glob(kid + ".*"):
                if old.suffix.lower() in EXTS:
                    old.unlink()
        t0 = time.time()
        for popytka in range(8):
            code, out = run_polli(["gen", "image", prompt, "--model", a.model, "--width", str(a.width),
                                   "--height", str(a.height), "--seed", str(a.seed), "--output", str(target)])
            if code == 0 or not any(b in out for b in BUSY):
                break
            time.sleep(4 + 3 * popytka)
        ok = code == 0 and target.exists() and target.stat().st_size > 0
        if not ok and any(w in out.lower() for w in STOP_WORDS):
            stop.set()
        rec = {"id": kid, "fail": str(target) if ok else "", "razmer": target.stat().st_size if ok else 0,
               "status": "ок" if ok else f"не сделано: {out[-300:]}", "model": a.model,
               "sekund": round(time.time() - t0, 1), "prompt": prompt}
        save(kid, rec)
        print(f"{kid}: {rec['status'][:120]} ({rec['sekund']} с)", flush=True)

    with ThreadPoolExecutor(max_workers=max(1, a.potoki)) as ex:
        list(ex.map(one, todo))

    bad = [r for r in by_id.values() if r["id"] in {k["id"] for k in todo} and r["status"] != "ок"]
    print(f"готово: {len(todo) - len(bad)} из {len(todo)}; статус — {status_path}")
    if stop.is_set():
        print("серия остановлена по ошибке баланса/лимита — сказать Михаилу")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
