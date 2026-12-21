#!/usr/bin/env python3
"""Пинки по расписанию для конвейера reels_factory и Пульта (pult.smaginlab.ru).

  pinok.py utro | den | vecher [--dry-run]
  cron: 06:30, 11:00, 17:30 UTC = 09:30, 14:00, 20:30 МСК
"""
import argparse
import json
import sqlite3
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
KOUCH = Path("/root/Claude/insta/kouch")
FACTORY = Path("/root/Claude/agents/video/reels_factory")
PULT_DB = Path("/root/.local/share/mikhail-mission-control/state.sqlite3")
STATE = KOUCH / "pinok_state.json"
ENV = Path("/root/.hermes/profiles/pinatel/.env")
PULT_HOOKS_URL = "https://pult.smaginlab.ru/?tab=hooks"

HOOK_MODES = ("СМЫСЛЫ", "ТЕХНИЧКА")
HOOKS_ALARM_THRESHOLD = 10
SLOTS_ALARM_THRESHOLD = 7
MAX_ASSET_USES = 8


def load_env(env_path=ENV):
    return {
        k.strip(): v.strip().strip('"')
        for k, _, v in (l.partition("=") for l in env_path.read_text(encoding="utf-8").splitlines())
        if v and not k.lstrip().startswith("#")
    }


def load_json(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def collect_hooks_metrics(factory=FACTORY):
    approved = load_json(factory / "approved_hooks.json", [])
    candidates = load_json(factory / "candidate_hooks.json", [])

    free_by_mode = {m: 0 for m in HOOK_MODES}
    for item in approved:
        if not item.get("used"):
            mode = item.get("mode", "OTHER")
            free_by_mode[mode] = free_by_mode.get(mode, 0) + 1

    cand_by_mode = {}
    for item in candidates:
        mode = item.get("mode", "OTHER")
        cand_by_mode[mode] = cand_by_mode.get(mode, 0) + 1

    low_modes = [m for m in HOOK_MODES if free_by_mode.get(m, 0) < HOOKS_ALARM_THRESHOLD]
    return {
        "свободные": free_by_mode,
        "тревога_хуки": bool(low_modes),
        "мало_в_режимах": low_modes,
        "кандидатов_в_пульте": len(candidates),
        "кандидаты_по_режимам": cand_by_mode,
    }


def collect_asset_metrics(factory=FACTORY):
    usage = load_json(factory / "asset_usage.json", {})
    raw_dir = factory / "raw_media"
    if raw_dir.exists():
        names = sorted(p.name for p in raw_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    else:
        names = sorted(usage.keys())

    active_sources = 0
    free_slots = 0
    for name in names:
        uses = int(usage.get(name, {}).get("uses", 0))
        if uses < MAX_ASSET_USES:
            active_sources += 1
            free_slots += MAX_ASSET_USES - uses

    return {
        "активных_исходников": active_sources,
        "доступно_слотов": free_slots,
        "тревога_фоны": free_slots < SLOTS_ALARM_THRESHOLD,
    }


def _to_msk_date(ts_str):
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(MSK).date()
    except ValueError:
        return None


def collect_today_batch(factory=FACTORY, now=None):
    today = (now or datetime.now(MSK)).date()
    output = factory / "output"
    delivery = load_json(output / "delivery_report.json", {})
    cloud = load_json(output / "cloud_upload_report.json", {})

    delivered_today = False
    delivered_count = 0
    for item in delivery.get("items", []):
        if _to_msk_date(item.get("delivered_at")) == today:
            delivered_today = True
            delivered_count += 1

    uploaded_today = _to_msk_date(cloud.get("uploaded_at")) == today
    uploaded_count = int(cloud.get("count", 0)) if uploaded_today else 0

    return {
        "сборка_сегодня": delivered_today or uploaded_today,
        "доставлено_сегодня": delivered_count,
        "загружено_в_облако_сегодня": uploaded_count,
    }


def collect_pult_tasks(pult_db=PULT_DB, now=None):
    if not pult_db.exists():
        return {"review": [], "doing_stalled": [], "ошибка": "state.sqlite3 не найден"}
    now_utc = (now or datetime.now(MSK)).astimezone(timezone.utc)
    try:
        conn = sqlite3.connect(f"file:{pult_db}?mode=ro", uri=True)
        row = conn.execute("select payload from ledger").fetchone()
        conn.close()
        ledger = json.loads(row[0]) if row else {}
    except Exception as ex:
        return {"review": [], "doing_stalled": [], "ошибка": str(ex)}

    review = []
    doing_stalled = []
    for task in ledger.get("tasks", []):
        status = task.get("status")
        title = task.get("title", "")
        if status == "review":
            review.append({"id": task.get("id"), "title": title, "next_action": task.get("next_action", "")})
        elif status == "doing":
            try:
                upd = datetime.fromisoformat(task["updated_at"].replace("Z", "+00:00"))
                if upd.tzinfo is None:
                    upd = upd.replace(tzinfo=timezone.utc)
                age_days = (now_utc - upd).days
            except Exception:
                age_days = 0
            if age_days > 3:
                doing_stalled.append({"id": task.get("id"), "title": title, "days": age_days})

    doing_stalled.sort(key=lambda x: x["days"], reverse=True)
    return {
        "review_всего": len(review),
        "review": review[:5],
        "doing_больше_3_дней_всего": len(doing_stalled),
        "doing_больше_3_дней": doing_stalled[:5],
    }


def format_fallback(kogda, facts):
    hooks = facts["хуки"]
    assets = facts["фоны"]
    batch = facts["пачка_сегодня"]
    pult = facts["пульт"]
    plan = facts["план"]

    smy = hooks["свободные"].get("СМЫСЛЫ", 0)
    teh = hooks["свободные"].get("ТЕХНИЧКА", 0)
    cands = hooks["кандидатов_в_пульте"]
    slots = assets["доступно_слотов"]
    sources = assets["активных_исходников"]
    rev_n = pult.get("review_всего", 0)
    stalled_n = pult.get("doing_больше_3_дней_всего", 0)
    fokus = plan.get("fokus") or "тесты Reels на reels_factory"

    alerts = []
    if hooks["тревога_хуки"]:
        alerts.append(f"мало хуков ({', '.join(hooks['мало_в_режимах'])})")
    if assets["тревога_фоны"]:
        alerts.append(f"мало слотов по фонам ({slots} < 7) — залей в /Reels_Raw")

    if kogda == "utro":
        lines = [
            f"Утро. Фокус дня: {fokus}",
            f"• Хуки свободны: СМЫСЛЫ {smy}, ТЕХНИЧКА {teh}" + (" ⚠️" if hooks["тревога_хуки"] else ""),
            f"• Кандидаты в Пульте: {cands} шт.",
            f"• Фоны: {sources} активных, {slots} слотов рендера" + (" ⚠️ пора залить в /Reels_Raw" if assets["тревога_фоны"] else ""),
            f"• Пульт: в review — {rev_n}, висят в doing >3 дн. — {stalled_n}",
        ]
        if pult.get("review"):
            lines.append(f"• Ждёт приёмки: {pult['review'][0]['title']}")
        return "\n".join(lines[:10])

    if kogda == "den":
        if batch["сборка_сегодня"] and not alerts:
            return ""
        lines = ["Дневная проверка завода:"]
        if not batch["сборка_сегодня"]:
            lines.append("• Пачка Reels сегодня ещё не собиралась.")
        else:
            lines.append(f"• Пачка сегодня собрана ({batch['доставлено_сегодня']} шт.).")
        if alerts:
            lines.append("• Внимание: " + "; ".join(alerts) + ".")
        if cands:
            lines.append(f"• В Пульте ждут проверки {cands} кандидатов хуков.")
        return "\n".join(lines[:4])

    # vecher
    lines = ["Итог дня по заводу:"]
    if batch["сборка_сегодня"]:
        lines.append(f"• Пачка собрана: доставлено {batch['доставлено_сегодня']}, в облаке {batch['загружено_в_облако_сегодня']}.")
    else:
        lines.append("• Сегодня сборка пачки Reels не зафиксирована.")
    lines.append(f"• Запас на завтра: хуки СМЫСЛЫ {smy} / ТЕХНИЧКА {teh}, слотов фонов {slots}.")
    if alerts:
        lines.append("• На завтра нужно: " + "; ".join(alerts) + ".")
    elif cands:
        lines.append(f"• В Пульте есть {cands} кандидатов хуков — можно отобрать к утру.")
    lines.append(f"• В review Пульта: {rev_n} задач.")
    return "\n".join(lines)


def build_request(kogda, st, kouch=KOUCH, factory=FACTORY, pult_db=PULT_DB, now=None):
    """Read-only facts + prompt for utro / den / vecher; safe with test fixtures."""
    now = now or datetime.now(MSK)
    plan = load_json(kouch / "plan.json", {})
    chat = load_jsonl(kouch / "chat.jsonl")
    owner = [m for m in chat if m.get("ot") == "mikhail"]
    recent = [m for m in owner if datetime.fromisoformat(m["at"]).timestamp() > st.get("posledniy", 0)]

    hooks = collect_hooks_metrics(factory)
    assets = collect_asset_metrics(factory)
    batch = collect_today_batch(factory, now=now)
    pult = collect_pult_tasks(pult_db, now=now)

    facts = {
        "время": now.isoformat(timespec="seconds"),
        "пинок": kogda,
        "с_прошлого_пинка": recent or "нет новых локальных записей",
        "план": {k: plan.get(k) for k in ("fokus", "segodnya", "pinok", "celi_nedeli")},
        "хуки": hooks,
        "фоны": assets,
        "пачка_сегодня": batch,
        "пульт": pult,
    }

    if kogda == "utro":
        mode_rule = (
            "Утренний пинок (09:30 МСК). Дай краткую сводку завода "
            "(свободные хуки СМЫСЛЫ и ТЕХНИЧКА, остаток слотов по фонам, кандидаты в Пульте, задачи в review) "
            "и главный фокус дня. Максимум 8–10 коротких строк, без воды и канцелярита."
        )
    elif kogda == "den":
        mode_rule = (
            "Дневной пинок (14:00 МСК). Проверь, ушла ли дневная пачка Reels и нет ли критической нехватки "
            "хуков (< 10) или слотов фонов (< 7). Максимум 3–4 короткие строки, только по делу."
        )
    else:
        mode_rule = (
            "Вечерний пинок (20:30 МСК). Короткий итог дня по собранным пачкам и задачам, "
            "плюс напоминание залить фоны в /Reels_Raw или отобрать хуки в Пульте, если запас низкий. "
            "Максимум 5–7 коротких строк."
        )

    prompt = (
        "Ты Пинатель — личный коуч-маркетолог Михаила. Пиши по-русски, спокойно и живо, без канцелярита, "
        "без markdown-заголовков, без внутренних путей к файлам. Опирайся только на переданные факты, не выдумывай цифры.\n"
        f"{mode_rule}\n"
        "Факты: " + json.dumps(facts, ensure_ascii=False)
    )
    fallback = format_fallback(kogda, facts)
    return facts, prompt, fallback


def prepare_message(kogda, st, kouch=KOUCH, factory=FACTORY, pult_db=PULT_DB, now=None, use_llm=True):
    """Composition path excluding Telegram and state writes."""
    facts, prompt, fallback = build_request(kogda, st, kouch=kouch, factory=factory, pult_db=pult_db, now=now)
    # Quiet mode for den when today's batch is assembled and there are no shortages.
    if kogda == "den" and not fallback:
        return ""
    if not use_llm:
        return fallback
    r = subprocess.run(
        ["/root/.local/bin/hermes", "-p", "pinatel", "-z", prompt],
        capture_output=True,
        text=True,
        timeout=300,
        cwd="/root/Claude",
    )
    return (r.stdout or "").strip() or fallback


def main():
    parser = argparse.ArgumentParser(description="Пинатель: утренний, дневной и вечерний пинок")
    parser.add_argument("kogda", nargs="?", default="utro", choices=("utro", "den", "vecher"))
    parser.add_argument("--dry-run", action="store_true", help="Сформировать текст без отправки в Telegram и записи состояния")
    parser.add_argument("--no-llm", action="store_true", help="Использовать детерминированный шаблон без вызова hermes")
    args = parser.parse_args()

    st = load_json(STATE, {"ignor": 0, "posledniy": 0})
    tekst = prepare_message(args.kogda, st, use_llm=not args.no_llm)

    if not tekst:
        print(f"тихий режим ({args.kogda}): пачка сегодня собрана, критических затыков нет")
        return

    if args.dry_run:
        print(tekst)
        return

    e = load_env()
    chat_id = e["TELEGRAM_ALLOWED_USERS"].split(",")[0].strip()
    markup = {"inline_keyboard": [[{"text": "Открыть Пульт / Хуки", "web_app": {"url": PULT_HOOKS_URL}}]]}
    data = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": tekst[:4000],
        "disable_web_page_preview": "true",
        "reply_markup": json.dumps(markup, ensure_ascii=False),
    }).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{e['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=30) as resp:
        ok = json.loads(resp.read()).get("ok")

    with (KOUCH / "chat.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now(MSK).isoformat(timespec="seconds"), "ot": "pinatel", "tekst": tekst}, ensure_ascii=False) + "\n")
    STATE.write_text(json.dumps({"ignor": 0, "posledniy": datetime.now().timestamp(), "kogda": args.kogda, "ok": ok}), encoding="utf-8")
    print("отправлено" if ok else "Telegram не принял")


if __name__ == "__main__":
    main()
