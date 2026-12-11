#!/usr/bin/env python3
"""Живая страница Пинателя (Михаил 05.12.2026: «чтобы я через сайт мог сразу с тобой общаться: отметил, подправил, отправил»).

127.0.0.1:8099 → Caddy → https://pinatel.167-104-102-118.sslip.io/
Вход — тем же паролем, что у генератора рилсов (хэш из /srv/reels-generator/.env), cookie на 60 дней.

  GET  /              страница (stranica.build(live=True)) или форма входа
  POST /api/login     {password}
  GET  /api/chat      последние сообщения + чем занят пинатель
  POST /api/chat      {tekst} → ответ пинателя (hermes -p pinatel, Codex) в фоне
  POST /api/otbor     {seriya, vzyat:[…], zamena:{n:текст}, per_day} → avto_rilsy.py sobrat в фоне → лист «Проверь ролики»
  POST /api/zamena    {seriya, n} → другая подложка;  POST /api/ubrat {seriya, n} → не отправлять
  POST /api/otpravit  {seriya} → только по кнопке Михаила: ролики с листа в публикатор (08.12)
  GET  /kadry/<файл>  кадр ролика для листа
  POST /api/huki      {gipoteza?} → avto_rilsy.py huki в фоне
  POST /api/prosmotry {items:[{reel, prosmotry}]} → zhurnal.jsonl
Сообщения чата — /root/Claude/insta/kouch/chat.jsonl (туда же пишет pinok.py утром/днём/вечером).
"""
import hashlib, hmac, json, secrets, subprocess, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import stranica  # noqa: E402

MSK = ZoneInfo("Europe/Moscow")
KOUCH = Path("/root/Claude/insta/kouch")
CHAT = KOUCH / "chat.jsonl"
AVTO = Path("/srv/reels-generator/avto")
AVTO_PY = AVTO / "avto_rilsy.py"
GEN_ENV = Path("/srv/reels-generator/.env")
SECRET_F = Path("/root/.config/pinatel.secret")
if not SECRET_F.exists():
    SECRET_F.write_text(secrets.token_hex(32)); SECRET_F.chmod(0o600)
SECRET = SECRET_F.read_text().strip().encode()
LOCK = threading.Lock()
BUSY = {"tekst": ""}          # чем занят пинатель — показываем в чате
FAILS = {}


def now():
    return datetime.now(MSK).isoformat(timespec="seconds")


def say(ot, tekst):
    with LOCK, CHAT.open("a") as f:
        f.write(json.dumps({"at": now(), "ot": ot, "tekst": tekst.strip()}, ensure_ascii=False) + "\n")


def chat_tail(n=40):
    return [json.loads(l) for l in CHAT.read_text().splitlines()[-n:]] if CHAT.exists() else []


def pw_ok(pw):
    stored = next((l.split("=", 1)[1].strip().strip('"') for l in GEN_ENV.read_text().splitlines()
                   if l.startswith("SITE_PASSWORD_HASH=")), "")
    salt = stored.split("$", 1)[0]
    calc = salt + "$" + hashlib.scrypt(pw.encode(), salt=salt.encode(), n=2 ** 14, r=8, p=1).hex()
    return bool(stored) and hmac.compare_digest(calc, stored)


def make_token():
    exp = str(int(time.time()) + 60 * 86400)
    return exp + "." + hmac.new(SECRET, exp.encode(), "sha256").hexdigest()


def token_ok(t):
    try:
        exp, sig = t.split(".")
        return int(exp) > time.time() and hmac.compare_digest(sig, hmac.new(SECRET, exp.encode(), "sha256").hexdigest())
    except Exception:
        return False


def vhod_ssylka(chasov=24):
    """Ссылка входа без пароля (Михаил 05.12: «куда пароль опять делся»). Подпись своя, живёт сутки."""
    exp = str(int(time.time()) + chasov * 3600)
    return "https://pinatel.167-104-102-118.sslip.io/vhod?k=" + exp + "." + hmac.new(SECRET, b"vhod:" + exp.encode(), "sha256").hexdigest()


def vhod_ok(k):
    try:
        exp, sig = k.split(".")
        return int(exp) > time.time() and hmac.compare_digest(sig, hmac.new(SECRET, b"vhod:" + exp.encode(), "sha256").hexdigest())
    except Exception:
        return False


def v_bot(tekst, knopka=None):
    env = {k.strip(): v.strip().strip('"') for k, _, v in (l.partition("=") for l in
           Path("/root/.hermes/profiles/pinatel/.env").read_text().splitlines()) if v and not k.lstrip().startswith("#")}
    import urllib.parse, urllib.request
    d = {"chat_id": env["TELEGRAM_ALLOWED_USERS"].split(",")[0].strip(), "text": tekst, "disable_web_page_preview": "true"}
    if knopka:
        d["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": knopka[0], "url": knopka[1]}]]})
    urllib.request.urlopen(f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/sendMessage",
                           urllib.parse.urlencode(d).encode(), timeout=20).read()


ZAPROS = {"t": 0}


def fon(zanyat, fn):
    def run():
        BUSY["tekst"] = zanyat
        try:
            fn()
        except Exception as ex:
            say("pinatel", f"Сбой: {ex}"[:600])
        finally:
            BUSY["tekst"] = ""
    threading.Thread(target=run, daemon=True).start()


def otvet_pinatelya():
    istoriya = "\n".join(f"{'Михаил' if m['ot'] == 'mikhail' else 'Пинатель'}: {m['tekst']}" for m in chat_tail(14))
    prompt = (
        "Ты Пинатель (навык pinatel). Это живой чат с Михаилом, НЕ отчёт координатору: не пиши полей «Задача/Роль/Сделано/Проверки/Вопросы», номеров задач и путей к файлам. Отвечаешь Михаилу в чате на своей странице pinatel.167-104-102-118.sslip.io. "
        "Сначала прочитай /root/Claude/insta/kouch/plan.json, /srv/reels-generator/avto/zhurnal.jsonl и черновики "
        "/srv/reels-generator/avto/chernoviki/. Отвечай коротко, по-русски, как коуч: что делать ему сейчас и что ты уже сделал. "
        "Можешь править plan.json (задачи дня, парковка, история) — страница живая, пересобирать не нужно. "
        "Новые хуки: python3 /srv/reels-generator/avto/avto_rilsy.py huki --n 15 [--gipoteza Gx]. "
        "Собирать ролики (sobrat) — ТОЛЬКО если Михаил в последнем сообщении сам назвал номера хуков и серию; ролики встают на лист «Проверь ролики» на странице. "
        "otpravit (в публикатор) — ТОЛЬКО если Михаил прямо написал, что ролики проверил и можно отправлять. Другую подложку для №n: avto_rilsy.py zamenit <серия> --n N. "
        "Цифры просмотров из его сообщения запиши в zhurnal.jsonl (поле prosmotry). Без markdown-разметки.\n\n"
        f"Переписка (последнее — новое сообщение Михаила):\n{istoriya}")
    r = subprocess.run(["/root/.local/bin/hermes", "-p", "pinatel", "-z", prompt], capture_output=True, text=True, timeout=600, cwd="/root/Claude")
    say("pinatel", (r.stdout or "").strip() or "Не смог ответить (пустой ответ). Напиши ещё раз или в бот «Пинатель».")


def sobrat(b):
    seriya = b["seriya"]
    vz = ",".join(str(int(x)) for x in b["vzyat"])
    cmd = ["python3", str(AVTO_PY), "sobrat", seriya, "--vzyat", vz, "--per-day", str(int(b.get("per_day") or 3))]
    for k, t in (b.get("zamena") or {}).items():
        cmd += ["--zamena", f"{int(k)}={t}"]
    say("mikhail", f"Беру хуки {vz} из серии {seriya}" + (f", правки: {', '.join(b['zamena'])}" if b.get("zamena") else ""))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    gotovo = [l.strip().replace(" → на лист", "") for l in r.stdout.splitlines() if "→ на лист" in l]
    warn = [l.strip("! ") for l in r.stdout.splitlines() if l.startswith("!")]
    say("pinatel", f"Собрал {len(gotovo)} роликов — посмотри их на странице, блок «Проверь ролики». В публикатор отправлю после твоего «Отправить».\n"
        + "\n".join(gotovo) + ("\n" + "\n".join(warn) if warn else ""))


def avto(*args, timeout=1800):
    r = subprocess.run(["python3", str(AVTO_PY), *map(str, args)], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:])
    return r.stdout


def zamena(b):
    avto("zamenit", b["seriya"], "--n", int(b["n"]))


def ubrat(b):
    avto("ubrat", b["seriya"], "--n", int(b["n"]))


def otpravit(b):
    out = avto("otpravit", b["seriya"], timeout=3600)
    ushlo = [l.strip() for l in out.splitlines() if "→ публикатор" in l]
    say("mikhail", f"Ролики серии {b['seriya']} проверил — отправляй")
    say("pinatel", f"Готово: {len(ushlo)} роликов в чате публикатора.\n" + "\n".join(ushlo))


def huki(b):
    cmd = ["python3", str(AVTO_PY), "huki", "--n", "15"] + (["--gipoteza", b["gipoteza"]] if b.get("gipoteza") else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-400:])
    say("pinatel", "Новая пачка хуков на странице — отметь галочками и жми «Собрать».\n" + r.stdout.split("\n\nОтбор")[0])


def prosmotry(items):
    z = AVTO / "zhurnal.jsonl"
    m = {str(i["reel"]): int(i["prosmotry"]) for i in items}
    rows = [json.loads(l) for l in z.read_text().splitlines() if l.strip()]
    for r in rows:
        if r.get("reel") in m:
            r["prosmotry"] = m[r["reel"]]
    z.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    say("mikhail", f"Внёс просмотры по {len(m)} роликам: " + ", ".join(str(v) for v in m.values()))


LOGIN = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Пинатель — вход</title><style>body{margin:0;background:#1d1e21;color:#f1efe9;font:17px -apple-system,Segoe UI,Roboto,sans-serif;
display:flex;min-height:100vh;align-items:center;justify-content:center}form{width:300px}input,button{width:100%;box-sizing:border-box;font:inherit;padding:14px;border-radius:12px;margin-top:10px}
input{background:#26282c;border:1px solid #34373c;color:#f1efe9}button{background:#E87A3E;border:0;font-weight:700}p{color:#a3a29c;font-size:14px}</style>
<form onsubmit="event.preventDefault();fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:pw.value})}).then(r=>r.ok?location.reload():r.json().then(j=>err.textContent=j.error))">
<h1>Пинатель</h1><input id="pw" type="password" placeholder="Пароль" autofocus><button>Войти</button>
<button type="button" style="background:transparent;color:#f1efe9;border:1px solid #34373c;font-weight:500" onclick="fetch('/api/vhod',{method:'POST'}).then(r=>r.json()).then(j=>err.textContent=j.error||'Ссылка ушла в бот «Пинатель» — нажми там кнопку.')">Без пароля — ссылка в бот</button>
<p>Пароль тот же, что у генератора рилсов.</p><p id="err"></p></form></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", cookie=None):
        data = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        if cookie:
            self.send_header("Set-Cookie", f"pn={cookie}; Max-Age={60 * 86400}; Path=/; HttpOnly; Secure; SameSite=Lax")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

    def authed(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "pn" and token_ok(v):
                return True
        return False

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        if self.path.startswith("/vhod?k="):
            if vhod_ok(self.path.split("k=", 1)[1]):
                self.send_response(302); self.send_header("Location", "/")
                self.send_header("Set-Cookie", f"pn={make_token()}; Max-Age={60 * 86400}; Path=/; HttpOnly; Secure; SameSite=Lax")
                self.end_headers(); return
            return self.send(200, LOGIN.replace("<p id=\"err\"></p>", "<p id=\"err\">Ссылка устарела — запроси новую.</p>"), "text/html; charset=utf-8")
        if not self.authed():
            return self.send(200 if self.path == "/" else 401, LOGIN if self.path == "/" else {"error": "нужен вход"},
                             "text/html; charset=utf-8" if self.path == "/" else "application/json; charset=utf-8")
        if self.path == "/":
            return self.send(200, stranica.build(live=True), "text/html; charset=utf-8")
        if self.path == "/api/chat":
            return self.send(200, {"msgs": chat_tail(), "busy": BUSY["tekst"]})
        if self.path.startswith("/kadry/"):
            name = self.path.split("/kadry/", 1)[1].split("?")[0]
            f = AVTO / "kadry" / name
            if "/" in name or ".." in name or not f.is_file():
                return self.send(404, {"error": "нет кадра"})
            return self.send(200, f.read_bytes(), "image/jpeg")
        self.send(404, {"error": "нет такого"})

    def do_POST(self):
        b = self.body()
        if self.path == "/api/login":
            ip = self.headers.get("X-Forwarded-For", "?").split(",")[0]
            n, t = FAILS.get(ip, (0, 0))
            if n >= 5 and time.time() - t < 600:
                return self.send(429, {"error": "Много попыток, подожди 10 минут"})
            if not pw_ok(str(b.get("password", ""))):
                FAILS[ip] = (n + 1, time.time()); return self.send(401, {"error": "Неверный пароль"})
            FAILS.pop(ip, None)
            return self.send(200, {"ok": True}, cookie=make_token())
        if self.path == "/api/vhod":
            if time.time() - ZAPROS["t"] < 60:
                return self.send(429, {"error": "Ссылка уже ушла — проверь бот «Пинатель»"})
            ZAPROS["t"] = time.time()
            v_bot("Вход на страницу пинателя — кнопка ниже (действует сутки, потом запомнит на 60 дней).", ("Открыть пинателя", vhod_ssylka()))
            return self.send(200, {"ok": True})
        if not self.authed():
            return self.send(401, {"error": "нужен вход"})
        if BUSY["tekst"] and self.path in ("/api/chat", "/api/otbor", "/api/huki", "/api/zamena", "/api/ubrat", "/api/otpravit"):
            return self.send(409, {"error": f"Пинатель занят: {BUSY['tekst']}. Подожди минуту."})
        if self.path == "/api/chat":
            t = str(b.get("tekst", "")).strip()[:4000]
            if not t:
                return self.send(400, {"error": "пусто"})
            say("mikhail", t); fon("думает", otvet_pinatelya); return self.send(200, {"ok": True})
        if self.path == "/api/otbor":
            if not b.get("seriya") or not b.get("vzyat"):
                return self.send(400, {"error": "нет серии или номеров"})
            fon("собирает ролики", lambda: sobrat(b)); return self.send(200, {"ok": True})
        if self.path == "/api/huki":
            fon("пишет хуки", lambda: huki(b)); return self.send(200, {"ok": True})
        if self.path in ("/api/zamena", "/api/ubrat", "/api/otpravit"):
            if not b.get("seriya") or (self.path != "/api/otpravit" and not b.get("n")):
                return self.send(400, {"error": "нет серии или номера"})
            fn, txt = {"/api/zamena": (zamena, "меняет подложку"), "/api/ubrat": (ubrat, "убирает ролик"),
                       "/api/otpravit": (otpravit, "отправляет в публикатор")}[self.path]
            fon(txt, lambda: fn(b)); return self.send(200, {"ok": True})
        if self.path == "/api/prosmotry":
            prosmotry(b.get("items") or []); return self.send(200, {"ok": True})
        self.send(404, {"error": "нет такого"})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()
