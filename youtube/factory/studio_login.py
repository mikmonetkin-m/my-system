"""Single-use Studio sign-in links issued by the owner's Telegram bot."""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ORIGIN = "https://kadry.167-104-102-118.sslip.io"
ROOT = Path(os.environ.get("YT_FACTORY_STUDIO_ROOT", "/var/lib/yt-factory/studio"))
TTL_SECONDS = 600
TICKET = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORD = re.compile(r"[0-9]{8}")
OWNER_CHAT = "944660126"
BOT_ENV = Path(__file__).resolve().parents[1] / "downloader-bot" / ".env"


def database():
    ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    db = sqlite3.connect(ROOT / "studio_login.sqlite", isolation_level=None)
    db.execute("CREATE TABLE IF NOT EXISTS recovery (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS recovery_password (
        request_id TEXT PRIMARY KEY, digest TEXT NOT NULL, issued INTEGER NOT NULL, attempts INTEGER NOT NULL
    )""")
    return db


def fingerprint(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("ascii")).hexdigest()


def issue_link() -> str:
    ticket = secrets.token_urlsafe(32)
    now = int(time.time())
    with closing(database()) as db:
        db.execute("DELETE FROM recovery WHERE expires <= ?", (now,))
        db.execute("INSERT INTO recovery VALUES (?, ?)", (fingerprint(ticket), now + TTL_SECONDS))
    return f"{ORIGIN}/studio/recover#{ticket}"


def redeem(ticket: str) -> bool:
    if not isinstance(ticket, str) or not TICKET.fullmatch(ticket):
        return False
    with closing(database()) as db:
        result = db.execute(
            "DELETE FROM recovery WHERE digest=? AND expires>? RETURNING digest",
            (fingerprint(ticket), int(time.time())),
        ).fetchone()
    return result is not None


def send_password(password: str) -> None:
    token = next((line.split("=", 1)[1].strip().strip("\"'")
                  for line in BOT_ENV.read_text().splitlines() if line.startswith("BOT_TOKEN=")), "")
    if not token:
        raise RuntimeError("Telegram не настроен.")
    message = f"Временный пароль для YouTube Studio:\n\n<code>{password}</code>\n\nДействует 10 минут. Введи его на странице, где нажал кнопку."
    data = json.dumps({"chat_id": OWNER_CHAT, "text": message, "parse_mode": "HTML"}).encode()
    request = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data,
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(request, timeout=12) as response:
            if not json.load(response).get("ok"):
                raise RuntimeError("Telegram не подтвердил доставку.")
    except (URLError, OSError, ValueError):
        raise RuntimeError("Telegram не подтвердил доставку.") from None


def issue_password() -> str | None:
    now = int(time.time())
    request_id = secrets.token_urlsafe(32)
    password = f"{secrets.randbelow(100_000_000):08d}"
    with closing(database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM recovery_password WHERE issued <= ?", (now - 3600,))
        count, latest = db.execute("SELECT count(*), max(issued) FROM recovery_password").fetchone()
        if count >= 6 or (latest is not None and now - latest < 60):
            return None
        db.execute("INSERT INTO recovery_password VALUES (?, ?, ?, 6)",
                   (request_id, fingerprint(request_id + password), now))
    try:
        send_password(password)
    except (RuntimeError, OSError):
        with closing(database()) as db:
            db.execute("DELETE FROM recovery_password WHERE request_id=?", (request_id,))
        raise
    return request_id


def redeem_password(request_id: str, password: str) -> bool:
    if not TICKET.fullmatch(request_id) or not isinstance(password, str) or not PASSWORD.fullmatch(password):
        return False
    with closing(database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        found = db.execute(
            "SELECT digest FROM recovery_password WHERE request_id=? AND issued>? AND attempts>0",
            (request_id, int(time.time()) - TTL_SECONDS),
        ).fetchone()
        if not found:
            return False
        valid = hmac.compare_digest(found[0], fingerprint(request_id + password))
        db.execute("UPDATE recovery_password SET attempts=CASE WHEN ? THEN 0 ELSE attempts - 1 END WHERE request_id=?",
                   (valid, request_id))
    return valid
