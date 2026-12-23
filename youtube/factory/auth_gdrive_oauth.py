"""Install the bot's Google Drive refresh token after a private write check."""

from __future__ import annotations

import getpass
import hashlib
import os
import secrets
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values, set_key
from google_auth_oauthlib.flow import Flow

from gdrive_sync import BOT_ENV, FOLDER_MIME, OWNER_EMAIL, SCOPES, TOKEN_URI, GDriveClient

TEST_FOLDER = "1QC8cRt_2611om_cSCEEz1hQ5Xby_aYxD"


def authorize(client_id: str, client_secret: str) -> str:
    port = 49152 + secrets.randbelow(16384)
    redirect = f"http://127.0.0.1:{port}/"
    flow = Flow.from_client_config(
        {"installed": {"client_id": client_id, "client_secret": client_secret,
                       "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth", "token_uri": TOKEN_URI,
                       "redirect_uris": [redirect]}},
        scopes=SCOPES,
        redirect_uri=redirect,
        autogenerate_code_verifier=True,
    )
    url, state = flow.authorization_url(access_type="offline", prompt="consent", login_hint=OWNER_EMAIL)
    print(f"Откройте ссылку в браузере и войдите как {OWNER_EMAIL}:\n{url}", flush=True)
    print("Если страница 127.0.0.1 не загрузится, строка адреса всё равно содержит ответ Google.", flush=True)
    answer = urlsplit(getpass.getpass("Вставьте полный адрес возврата Google: ").strip())
    expected = urlsplit(redirect)
    if (answer.scheme, answer.netloc, answer.path) != (expected.scheme, expected.netloc, expected.path):
        raise ValueError("Вставьте полный адрес 127.0.0.1 из браузера.")
    fields = parse_qs(answer.query)
    if fields.get("state") != [state]:
        raise ValueError("Адрес возврата не соответствует этому запуску.")
    code = fields.get("code", [])
    if len(code) != 1 or fields.get("error"):
        raise ValueError("Google не выдал код. Проверьте настройки согласия и повторите вход.")
    try:
        flow.fetch_token(code=code[0])
    except Exception as exc:
        raise ValueError("Google отклонил обмен кода. Повторите вход из нового запуска.") from exc
    token = flow.credentials.refresh_token
    if not token:
        raise ValueError("Google не выдал refresh token.")
    return token


def verify_write(settings: dict, directory: Path) -> str:
    root = settings["GDRIVE_YT_FACTORY_FOLDER_ID"]
    drive = GDriveClient("", root, settings=settings)
    folder = drive.file_metadata(TEST_FOLDER, "name,mimeType,parents,trashed")
    if (root not in folder.get("parents", []) or folder.get("trashed") or folder.get("mimeType") != FOLDER_MIME
            or not folder.get("name", "").startswith("Telegram_Acceptance_")):
        raise ValueError("Нужна отдельная тестовая папка внутри YT_Factory.")

    def assert_private(file_id):
        permissions = drive.private_readers(file_id)
        if ({p["type"] for p in permissions} != {"user"} or
                not any(p.get("emailAddress", "").casefold() == OWNER_EMAIL for p in permissions)):
            raise ValueError("Нужна закрытая папка с доступом владельца.")

    assert_private(TEST_FOLDER)
    probe = directory / "vps_oauth_write_check.txt"
    payload = b"YT_Factory: owner OAuth refresh token upload verified from VPS.\n"
    probe.write_bytes(payload)
    file_id, link = drive.upload_file_once(probe, TEST_FOLDER)
    assert_private(file_id)
    result = drive.file_metadata(file_id, "sha256Checksum,ownedByMe,parents")
    if (result.get("sha256Checksum") != hashlib.sha256(payload).hexdigest()
            or not result.get("ownedByMe") or TEST_FOLDER not in result.get("parents", [])):
        raise ValueError("Не удалось подтвердить файл и владельца после пробной записи.")
    return link


def install_token(token: str, snapshot: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=BOT_ENV.parent, prefix=".oauth-", suffix=".env", delete=False) as output:
        output.write(snapshot)
        staged = Path(output.name)
    try:
        success, _, _ = set_key(staged, "GDRIVE_OAUTH_REFRESH_TOKEN", token, quote_mode="always")
        if not success:
            raise OSError("Не удалось записать OAuth в .env.")
        staged.chmod(0o600)
        if BOT_ENV.read_bytes() != snapshot:
            raise ValueError(".env изменился во время входа. Запустите утилиту снова.")
        staged.replace(BOT_ENV)
    finally:
        staged.unlink(missing_ok=True)


def main() -> None:
    os.umask(0o077)
    settings = dotenv_values(BOT_ENV, interpolate=False)
    snapshot = BOT_ENV.read_bytes()
    keys = ("GDRIVE_OAUTH_CLIENT_ID", "GDRIVE_OAUTH_CLIENT_SECRET", "GDRIVE_YT_FACTORY_FOLDER_ID")
    absent = [key for key in keys if not settings.get(key)]
    if absent:
        raise SystemExit("Сначала заполните в .env: " + ", ".join(absent))
    try:
        token = authorize(settings[keys[0]], settings[keys[1]])
        with tempfile.TemporaryDirectory(prefix="yt-drive-oauth-") as directory:
            link = verify_write({**settings, "GDRIVE_OAUTH_REFRESH_TOKEN": token}, Path(directory))
        install_token(token, snapshot)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"OAuth не установлен. {exc}") from None
    except Exception as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        raise SystemExit(f"OAuth не установлен. Ошибка Google Drive: {status or type(exc).__name__}.") from None
    print("Пробная запись от владельца подтверждена. OAuth сохранён в .env с правами 600.")
    print(link)
    print("В Telegram откройте «Статус выпуска» и нажмите «Повторить выгрузку».")


if __name__ == "__main__":
    main()
