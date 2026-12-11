#!/usr/bin/env python3
"""Пинки по расписанию (Михаил 05.12.2026: «присылать и подпинывать утром, днём, вечером; если не успеваю, туплю — подгонять»).

  pinok.py utro | den | vecher        (cron: 06:30, 11:00, 17:30 UTC = 9:30, 14:00, 20:30 МСК)

Смотрит, что Михаил сделал с прошлого пинка (отбор хуков, просмотры, сообщения в чате). Не сделал — тон на ступень жёстче
(0 мягко → 1 прямо → 2 жёстко, без оскорблений), сделал — снова спокойно. Утром, если отбирать нечего, сам готовит
пачку хуков следующей гипотезы. Текст пишет пинатель (hermes -p pinatel), шлёт бот «Пинатель» с кнопкой на страницу,
копия — в чат страницы (insta/kouch/chat.jsonl).
"""
import json, subprocess, sys, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
KOUCH = Path("/root/Claude/insta/kouch")
AVTO = Path("/srv/reels-generator/avto")
STATE = KOUCH / "pinok_state.json"
URL = "https://pinatel.167-104-102-118.sslip.io/"
ENV = Path("/root/.hermes/profiles/pinatel/.env")
TON = ["спокойно и по-дружески", "прямо, без сюсюканья: он пропустил прошлый пинок", "жёстко и коротко, как тренер, который видит, что человек сливается (без оскорблений): пропущено уже два пинка подряд"]


def env():
    return {k.strip(): v.strip().strip('"') for k, _, v in (l.partition("=") for l in ENV.read_text().splitlines())
            if v and not k.lstrip().startswith("#")}


def jl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def chernoviki():
    return [json.loads(p.read_text()) | {"_mtime": p.stat().st_mtime} for p in sorted((AVTO / "chernoviki").glob("*.json"))
            if json.loads(p.read_text()).get("status") == "zhdyot_otbora"]


def aktivnost_s(ts):
    """Что Михаил сделал после момента ts (unix)."""
    dela = []
    for m in jl(KOUCH / "chat.jsonl"):
        if m["ot"] == "mikhail" and datetime.fromisoformat(m["at"]).timestamp() > ts:
            dela.append(m["tekst"][:80])
    for p in (AVTO / "chernoviki").glob("*.json"):
        if json.loads(p.read_text()).get("status") == "sobrano" and p.stat().st_mtime > ts:
            dela.append("отобрал хуки")
    z = AVTO / "zhurnal.jsonl"
    if z.exists() and z.stat().st_mtime > ts and any(r.get("prosmotry") is not None for r in jl(z)):
        dela.append("внёс просмотры")
    return dela


def main():
    kogda = sys.argv[1] if len(sys.argv) > 1 else "utro"
    st = json.loads(STATE.read_text()) if STATE.exists() else {"ignor": 0, "posledniy": 0}
    dela = aktivnost_s(st["posledniy"]) if st["posledniy"] else ["первый пинок"]
    ignor = 0 if dela else min(2, st["ignor"] + 1)

    if kogda == "utro" and not chernoviki():
        subprocess.run(["python3", str(AVTO / "avto_rilsy.py"), "huki", "--n", "15"], capture_output=True, text=True, timeout=600)
    ch = chernoviki()
    zh = jl(AVTO / "zhurnal.jsonl")
    segodnya = datetime.now(MSK).strftime("%d.%m")
    na_segodnya = [r for r in zh if r.get("data") == segodnya]
    bez_cifr = [r for r in zh if r.get("prosmotry") is None and r.get("data") not in (None, "ОБРАЗЕЦ")
                and datetime.strptime(r["data"] + f".{datetime.now(MSK).year}", "%d.%m.%Y").date() < datetime.now(MSK).date()]
    plan = json.loads((KOUCH / "plan.json").read_text())
    fakty = {
        "время": {"utro": "утро", "den": "день", "vecher": "вечер"}[kogda],
        "сделал с прошлого пинка": dela or "ничего",
        "хуки ждут отбора": [f"{c['gipoteza']['id']} «{c['gipoteza']['nazvanie']}», висят {int((datetime.now().timestamp() - c['_mtime']) / 3600)} ч" for c in ch],
        "роликов на сегодня в публикаторе (выложить)": len(na_segodnya),
        "выложенные ролики без цифр просмотров": len(bez_cifr),
        "цели недели": [c["tekst"] for c in plan.get("celi_nedeli", [])],
        "всего тестовых роликов отправлено": len([r for r in zh if r.get("data") != "ОБРАЗЕЦ"]),
    }
    zadacha = {"utro": "Утренний пинок: одна главная задача на сегодня (обычно — отобрать хуки и выложить ролики дня).",
               "den": "Дневной пинок: проверь, сделано ли утреннее; если нет — один конкретный шаг на 2 минуты.",
               "vecher": "Вечерний пинок: итог дня и просьба прислать просмотры выложенных роликов (впиши на странице или пришли скрин)."}[kogda]
    prompt = (f"Ты Пинатель. Напиши Михаилу короткое сообщение в Telegram (3–6 строк), живой речью, без отчётных полей и путей. "
              f"{zadacha} Тон: {TON[ignor]}. Не выдумывай цифр, опирайся только на факты. Кнопка на страницу будет под сообщением — "
              f"не вставляй ссылку. Факты: {json.dumps(fakty, ensure_ascii=False)}")
    r = subprocess.run(["/root/.local/bin/hermes", "-p", "pinatel", "-z", prompt], capture_output=True, text=True, timeout=300, cwd="/root/Claude")
    tekst = (r.stdout or "").strip()
    if not tekst:
        tekst = {"utro": "Доброе утро. Хуки ждут отбора — 2 минуты, и ролики сами уйдут в публикатор.",
                 "den": "Как там хуки? Отметь галочками на странице — остальное сделаю я.",
                 "vecher": "Вечер. Впиши просмотры сегодняшних роликов — без цифр не поймём, какая гипотеза работает."}[kogda]
    if kogda == "utro" and ch:
        c = ch[0]
        tekst += f"\n\n{c['gipoteza']['id']} «{c['gipoteza']['nazvanie']}»:\n" + "\n".join(
            f"{i}. {h['hook']}" for i, h in enumerate(c["hooks"], 1)) + "\n\nОтветь номерами (1,3,5-9 или «все») — тут или галочками на странице."

    sys.path.insert(0, str(Path(__file__).parent))
    from server import vhod_ssylka
    e = env()
    chat_id = e["TELEGRAM_ALLOWED_USERS"].split(",")[0].strip()
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": tekst[:4000], "disable_web_page_preview": "true",
                                   "reply_markup": json.dumps({"inline_keyboard": [[{"text": "Открыть пинателя", "url": vhod_ssylka()}]]})}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{e['TELEGRAM_BOT_TOKEN']}/sendMessage", data, timeout=30) as resp:
        ok = json.loads(resp.read()).get("ok")
    with (KOUCH / "chat.jsonl").open("a") as f:
        f.write(json.dumps({"at": datetime.now(MSK).isoformat(timespec="seconds"), "ot": "pinatel", "tekst": tekst}, ensure_ascii=False) + "\n")
    STATE.write_text(json.dumps({"ignor": ignor, "posledniy": datetime.now().timestamp(), "kogda": kogda, "ok": ok}))
    print("отправлено" if ok else "Telegram не принял", "· тон", ignor)


if __name__ == "__main__":
    main()
