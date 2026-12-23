#!/usr/bin/env python3
"""Редактор кадров для YouTube-выпусков (Михаил 07.12.2026: «кидаешь 3–4 варианта промптов под визуал,
смотрим, какой лучше, потом на основе этих промптов весь ряд картинок: слайд 1, 2 … 45 — на сайте, как пинатель»).

127.0.0.1:8100 → Caddy → https://kadry.167-104-102-118.sslip.io/
Вход — паролем генератора рилсов (хэш из /srv/reels-generator/.env), cookie на 60 дней.
Ссылка входа без пароля на сутки: python3 server.py ssylka

Данные выпуска — youtube/vypuski/<выпуск>/visual/:
  redaktor.json      план (пишет координатор): stili[], kadry[], zapret, proba_kadr
  sostoyanie.json    что отметил Михаил: vybran_stil, kadry{id:{status, komment, prompt}}
  ai/<стиль>/<id>.png  картинки (загрузка со страницы или серия Codex)
  ai/seriya.json     задание серии для Codex (seriya-kadrov.md), обновляется при выборе стиля и правке промпта
Полный промпт кадра = prompt + stil выбранного стиля + zapret.
"""
import hashlib, hmac, io, json, re, secrets, shutil, subprocess, sys, threading, time, zipfile
import os, uuid
import tempfile
import zlib
from bisect import bisect_left
from datetime import datetime
from email import policy
from email.message import Message
from email.parser import BytesHeaderParser
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
VYPUSKI = Path("/root/Claude/youtube/vypuski")
HERE = Path(__file__).parent
FACTORY = HERE.resolve().parents[1] / "factory"
sys.path.insert(0, str(FACTORY))
import studio_bridge as studio
import studio_login
import studio_map_jobs
import studio_align_jobs
from align_draft import _norm_tokens
from map_prerender import MANIFEST as GENERATOR_MANIFEST, cached_file
from asset_generator import cached_preview, _source_url, _tool
from audio_mixer import AUDIO_ASSETS_DIR, _list_sfx

FACTORY_PYTHON = FACTORY.parent / "downloader-bot" / ".venv" / "bin" / "python"
GEN_ENV = Path("/srv/reels-generator/.env")
SECRET_F = Path("/root/.config/redaktor-kadrov.secret")
if not SECRET_F.exists():
    SECRET_F.write_text(secrets.token_hex(32)); SECRET_F.chmod(0o600)
SECRET = SECRET_F.read_text().strip().encode()
HOST = "https://kadry.167-104-102-118.sslip.io"
YT_CUTTER_HTML = HERE / "yt_cutter.html"
STUDIO_HTML = HERE / "yt_factory_studio.html"
STUDIO_V12_HTML = HERE / "studio_v12.html"
STUDIO_V11_HTML = HERE / "yt_factory_studio_v11.html"
SFX_PREVIEW_FILES = {"whoosh": ("whooshes", "whoosh-1.wav"), "impact": ("impacts", "drop-2.wav")}
SFX_CONTENT_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg"}


def sfx_sample(kind):
    folder, preferred = SFX_PREVIEW_FILES[kind]
    root = AUDIO_ASSETS_DIR.resolve()
    samples = [path for path in _list_sfx(folder)
               if path.suffix.lower() in SFX_CONTENT_TYPES and path.resolve().is_relative_to(root)]
    return next((path for path in samples if path.name == preferred), samples[0] if samples else None)


@lru_cache(maxsize=4)
def sfx_preview_mix(whoosh, impact, whoosh_mtime, impact_mtime):
    # The factory layers both sources at the same time and at these gains.
    output = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(whoosh), "-i", str(impact),
        "-filter_complex",
        "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-16dB[w];"
        "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-14dB[i];"
        "[w][i]amix=inputs=2:duration=longest:normalize=0[mix]",
        "-map", "[mix]", "-t", "4", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
    ], capture_output=True, timeout=8, check=True)
    return output.stdout

LOCK = threading.Lock()
EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
NAME = re.compile(r"^[\w-]{1,40}$")
FAILS = {}


def now():
    return datetime.now(MSK).isoformat(timespec="seconds")


# ---------- вход ----------
def pw_ok(pw):
    stored = next((l.split("=", 1)[1].strip().strip('"') for l in GEN_ENV.read_text().splitlines()
                   if l.startswith("SITE_PASSWORD_HASH=")), "")
    salt = stored.split("$", 1)[0]
    calc = salt + "$" + hashlib.scrypt(pw.encode(), salt=salt.encode(), n=2 ** 14, r=8, p=1).hex()
    return bool(stored) and hmac.compare_digest(calc, stored)


def sign(prefix, exp):
    return hmac.new(SECRET, prefix + exp.encode(), "sha256").hexdigest()


def make_token():
    exp = str(int(time.time()) + 60 * 86400)
    return exp + "." + sign(b"", exp)


def check(t, prefix=b""):
    try:
        exp, sig = t.split(".")
        return int(exp) > time.time() and hmac.compare_digest(sig, sign(prefix, exp))
    except Exception:
        return False


def vhod_ssylka(chasov=24):
    exp = str(int(time.time()) + chasov * 3600)
    return HOST + "/vhod?k=" + exp + "." + sign(b"vhod:", exp)


def studio_token(hours=24):
    exp = str(int(time.time()) + hours * 3600)
    return exp + "." + sign(b"studio:submit:", exp)


MULTIPART_OVERHEAD = 1024 * 1024
UPLOAD_CHUNK = 256 * 1024
STUDIO_UPLOAD = threading.BoundedSemaphore(1)
ALIGN_UPLOAD = threading.BoundedSemaphore(1)


class StudioMultipart:
    """Read a two-field browser multipart form with bounded buffers."""

    def __init__(self, stream, length, content_type):
        content = Message()
        content["Content-Type"] = content_type
        boundary = content.get_param("boundary")
        if content.get_content_type() != "multipart/form-data" or not isinstance(boundary, str):
            raise ValueError("Ожидается multipart/form-data с полями project_id и file.")
        if not re.fullmatch(r"[0-9A-Za-z'()+_,./:=?-]{1,70}", boundary):
            raise ValueError("Недопустимая граница multipart.")
        self.stream = stream
        self.remaining = length
        self.buffer = b""
        self.boundary = b"--" + boundary.encode("ascii")
        self.delimiter = b"\r\n" + self.boundary

    def fill(self, limit=UPLOAD_CHUNK):
        if not self.remaining:
            return False
        chunk = self.stream.read(min(limit, self.remaining))
        if not chunk:
            raise ValueError("Загрузка оборвалась до завершения multipart.")
        self.remaining -= len(chunk)
        self.buffer += chunk
        return True

    def headers_until(self, delimiter, limit):
        while True:
            found = self.buffer.find(delimiter)
            if 0 <= found <= limit:
                value = self.buffer[:found]
                self.buffer = self.buffer[found + len(delimiter):]
                return value
            if len(self.buffer) >= limit + len(delimiter) or not self.fill(8192):
                raise ValueError("Повреждённые или слишком длинные заголовки multipart.")

    def copy_part(self, output, limit, error):
        saved = 0
        marker = self.delimiter

        def write(chunk):
            nonlocal saved
            saved += len(chunk)
            if saved > limit:
                raise ValueError(error)
            output.write(chunk)

        while True:
            pos = self.buffer.find(marker)
            if pos >= 0:
                end = pos + len(marker)
                while len(self.buffer) < end + 2 and self.fill():
                    pass
                suffix = self.buffer[end:end + 2]
                if suffix in (b"\r\n", b"--"):
                    write(self.buffer[:pos])
                    self.buffer = self.buffer[end + 2:]
                    return suffix == b"--", saved
                # A boundary prefix inside the ZIP is data unless the delimiter ends here.
                write(self.buffer[:pos + 1])
                self.buffer = self.buffer[pos + 1:]
            else:
                keep = len(marker) - 1
                if len(self.buffer) > keep:
                    write(self.buffer[:-keep])
                    self.buffer = self.buffer[-keep:]
                if not self.fill():
                    raise ValueError("Нет закрывающей границы multipart.")

    def read(self, archive_path):
        if self.headers_until(b"\r\n", 72) != self.boundary:
            raise ValueError("Неверное начало multipart.")
        fields = set()
        project_id = ""
        for _ in range(2):
            raw_headers = self.headers_until(b"\r\n\r\n", 8192)
            part = BytesHeaderParser(policy=policy.default).parsebytes(raw_headers + b"\r\n\r\n")
            name = part.get_param("name", header="content-disposition")
            if (part.defects or part.get_content_disposition() != "form-data"
                    or name not in {"project_id", "file"} or name in fields):
                raise ValueError("В форме должны быть ровно по одному полю project_id и file.")
            fields.add(name)
            if name == "project_id":
                value = io.BytesIO()
                final, _ = self.copy_part(value, 96, "Слишком длинный project_id.")
                project_id = value.getvalue().decode("ascii").strip()
            else:
                filename = part.get_filename() or ""
                if not filename.lower().endswith(".zip"):
                    raise ValueError("В поле file ожидается ZIP-файл.")
                with archive_path.open("xb") as output:
                    final, size = self.copy_part(output, studio.MAX_ZIP, "ZIP больше 500 МиБ.")
                if not size:
                    raise ValueError("ZIP пуст.")
            if final:
                break
        if fields != {"project_id", "file"} or not final or not project_id:
            raise ValueError("В форме должны быть непустые поля project_id и file.")
        while len(self.buffer) < 2 and self.fill(2 - len(self.buffer)):
            pass
        if self.remaining or self.buffer not in (b"", b"\r\n"):
            raise ValueError("Лишние данные после закрывающей границы multipart.")
        return project_id


# ---------- данные ----------
def vdir(v):
    if not NAME.match(v or ""):
        return None
    d = VYPUSKI / v / "visual"
    return d if (d / "redaktor.json").exists() else None


def load(d):
    plan = json.loads((d / "redaktor.json").read_text())
    sf = d / "sostoyanie.json"
    st = json.loads(sf.read_text()) if sf.exists() else {}
    st.setdefault("vybran_stil", None); st.setdefault("kadry", {}); st.setdefault("stili", {})
    return plan, st


def save_state(d, st):
    st["obnovleno"] = now()
    tmp = d / "sostoyanie.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1)); tmp.replace(d / "sostoyanie.json")


def img_path(d, stil, kid):
    for p in sorted((d / "ai" / stil).glob(kid + ".*")):
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return p
    return None


def kadr_prompt(plan, st, k):
    return (st["kadry"].get(k["id"], {}).get("prompt") or k["prompt"]).strip()


def full_prompt(plan, st, k, stil):
    return f"Widescreen 16:9. {kadr_prompt(plan, st, k)} Style: {stil['stil']} {plan['zapret']}"


def write_seriya(d, plan, st):
    """Задание серии для Codex по seriya-kadrov.md — с выбранным стилем и правками промптов."""
    sid = st.get("vybran_stil")
    stil = next((s for s in plan["stili"] if s["id"] == sid), None)
    if not stil or plan.get("pisat_seriyu") is False:
        return
    et = img_path(d, sid, plan.get("proba_kadr", "k01"))
    ser = {"vypusk": plan["vypusk"], "etalon": str(et) if et else "",
           "stil": stil["stil"] + " Match the painting style, palette and brushwork of the reference image; do not copy its composition.",
           "zapret": plan["zapret"], "out_dir": str(d / "ai" / sid),
           "kadry": [{"id": k["id"], "scena": k["scena"], "prompt": kadr_prompt(plan, st, k),
                     **({"generator": k["generator"]} if k.get("generator") else {})} for k in plan["kadry"]],
           "istochnik": "редактор кадров, " + now()}
    (d / "ai" / "seriya.json").write_text(json.dumps(ser, ensure_ascii=False, indent=1))


def api_view(v):
    d = vdir(v)
    plan, st = load(d)
    imgs = {}
    for s in plan["stili"]:
        for k in plan["kadry"]:
            p = img_path(d, s["id"], k["id"])
            if p:
                imgs[f"{s['id']}/{k['id']}"] = int(p.stat().st_mtime)
    for s in plan["stili"]:
        k = next(k for k in plan["kadry"] if k["id"] == plan.get("proba_kadr", "k01"))
        s["polny"] = full_prompt(plan, st, k, s)
    stil = next((s for s in plan["stili"] if s["id"] == st["vybran_stil"]), None)
    for k in plan["kadry"]:
        k["prompt_tek"] = kadr_prompt(plan, st, k)
        k["polny"] = full_prompt(plan, st, k, stil) if stil else ""
    return {"plan": plan, "st": st, "imgs": imgs}


def thumb(src):
    t = src.parent / ".mini" / (src.stem + ".jpg")
    if not t.exists() or t.stat().st_mtime < src.stat().st_mtime:
        t.parent.mkdir(exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vf", "scale=720:-2", "-q:v", "4", str(t)],
                       check=True, timeout=60)
    return t


# ---------- страницы ----------
LOGIN = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Редактор кадров</title><style>body{background:#16171a;color:#f1efe9;font:16px system-ui;display:grid;place-items:center;min-height:90vh}
form{display:grid;gap:12px;width:280px}input,button{font:inherit;padding:12px;border-radius:10px;border:1px solid #34373c;background:#202226;color:#f1efe9}
button{background:#E87A3E;color:#16171a;font-weight:700;border:0}
.telegram-login{background:#202226;color:#f1efe9;border:1px solid #34373c}</style></head><body>
<form onsubmit="event.preventDefault();fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:pw.value})}).then(r=>r.ok?location.reload():r.json().then(j=>err.textContent=j.error))">
<b>Редактор кадров</b><input id="pw" type="password" placeholder="Пароль" autofocus><button>Войти</button>
<button class="telegram-login" id="requestPassword" type="button">Прислать пароль в Telegram</button>
<div id="passwordStatus" role="status"></div><div id="err" style="color:#ff8a80"></div></form>
<script>
document.getElementById('requestPassword').addEventListener('click', async ({currentTarget: button}) => {
  const status = document.getElementById('passwordStatus');
  button.disabled = true;
  status.textContent = 'Отправляю пароль…';
  try {
    const response = await fetch('/api/studio/request-password', {method: 'POST'});
    const result = await response.json();
    status.textContent = result.ok ? 'Пароль отправлен в Telegram. Введи его здесь.' : result.error;
    if (result.ok) {
      document.getElementById('err').textContent = '';
      document.getElementById('pw').focus();
    }
  } catch {
    status.textContent = 'Не удалось отправить пароль. Попробуй ещё раз.';
  } finally {
    button.disabled = false;
  }
});
</script></body></html>"""

RECOVER_STUDIO = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Вход в Studio</title>
<style>body{background:#16171a;color:#f1efe9;font:17px system-ui;display:grid;place-items:center;min-height:90vh}
main{max-width:340px;padding:20px}button{font:inherit;background:#E87A3E;border:0;border-radius:10px;padding:12px;color:#16171a}
a{color:#8ac7ff}</style></head><body><main><h1>Вход в Studio</h1><button id="enter">Подтвердить вход</button>
<p id="status" role="status"></p><a href="https://t.me/zabiray_video_bot?start=studio_login" rel="noreferrer">Запросить новую ссылку в Telegram</a></main>
<script>
const ticket = location.hash.slice(1);
history.replaceState(null, '', '/studio/recover');
const button = document.getElementById('enter');
const status = document.getElementById('status');
if (!ticket) {
  button.disabled = true;
  status.textContent = 'Открой одноразовую ссылку из Telegram.';
}
button.addEventListener('click', async () => {
  button.disabled = true;
  try {
    const result = await fetch('/api/studio/recover', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ticket})
    });
    if (result.ok) {
      location.replace('/studio');
    } else if (result.status === 403) {
      status.textContent = 'Ссылка истекла или уже использована. Запроси новую в Telegram.';
    } else {
      throw new Error();
    }
  } catch {
    button.disabled = false;
    status.textContent = 'Сервер не ответил. Попробуй ещё раз.';
  }
});
</script></body></html>"""


def index_html():
    rows = []
    for p in sorted(VYPUSKI.glob("*/visual/redaktor.json")):
        try:
            pl = json.loads(p.read_text())
            rows.append(f'<a href="/v/{pl["vypusk"]}">{pl["vypusk"]} — {pl.get("nazvanie", "")} <span>{len(pl["kadry"])} кадров</span></a>')
        except Exception:
            pass
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Редактор кадров</title><style>body{{background:#16171a;color:#f1efe9;font:17px system-ui;max-width:720px;margin:40px auto;padding:0 16px}}
a{{display:block;padding:18px;margin:10px 0;background:#202226;border-radius:12px;color:#f1efe9;text-decoration:none}}a span{{color:#9a9890;float:right}}</style></head>
<body><h1>Редактор кадров</h1>{''.join(rows) or 'Выпусков пока нет'}</body></html>"""


YT_CUT_LIMIT = threading.BoundedSemaphore(2)
MOTION_BAKE_LIMIT = threading.BoundedSemaphore(2)
PIPER_BIN = Path("/root/.local/share/piper/venv/bin/piper")
PIPER_VOICES = {
    "dmitri": Path("/root/.local/share/piper/voices/ru_RU-dmitri-medium.onnx"),
    "denis": Path("/root/.local/share/piper/voices/ru_RU-denis-medium.onnx"),
    "irina": Path("/root/Claude/tts_models/ru_RU-irina-medium.onnx"),
}
AUDIO_PUNCH_LIMIT = threading.BoundedSemaphore(2)


def _clean_tts_text(raw: str) -> str:
    # Remove '+' stress markers before Piper so it never reads the word "плюс"
    return re.sub(r"\+([а-яА-ЯёЁ])", r"\1", str(raw or "")).replace("+", "").strip()


def _piper_synth(text: str, voice_key: str, out_wav: Path):
    if not PIPER_BIN.exists():
        raise RuntimeError("Piper TTS не найден на сервере.")
    model = PIPER_VOICES.get(voice_key) or PIPER_VOICES["dmitri"]
    if not model.exists():
        raise RuntimeError(f"Модель голоса не найдена: {model.name}")
    clean = _clean_tts_text(text)
    if not clean:
        raise ValueError("Введи текст для озвучки.")
    proc = subprocess.run(
        [str(PIPER_BIN), "--model", str(model), "--output_file", str(out_wav)],
        input=clean,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0 or not out_wav.exists() or out_wav.stat().st_size == 0:
        raise RuntimeError((proc.stderr or "piper failed").strip()[:250])


def _probe_audio_duration(path: Path) -> float:
    out = subprocess.check_output([
        "/usr/local/bin/ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ], text=True, timeout=15).strip()
    return float(out)


def _mean_volume_db(path: Path, start: float = None, end: float = None) -> float:
    cmd = ["/usr/local/bin/ffmpeg", "-nostdin"]
    if start is not None and start >= 0:
        cmd += ["-ss", f"{start:.3f}"]
    if end is not None and start is not None and end > start:
        cmd += ["-t", f"{end - start:.3f}"]
    cmd += ["-i", str(path), "-af", "volumedetect", "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    m = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", proc.stderr or "")
    return float(m.group(1)) if m else -20.0


def _build_atempo_chain(ratio: float) -> str:
    # ratio = src_dur / target_dur (>1 speeds up, <1 slows down)
    r = max(0.5, min(2.0, ratio))
    filters = []
    while r > 2.0:
        filters.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        filters.append("atempo=0.5")
        r /= 0.5
    filters.append(f"atempo={r:.4f}")
    return ",".join(filters)



def cut_seconds(value):
    if not isinstance(value, str):
        raise ValueError("Старт и конец укажи строками в секундах, ММ:СС или ЧЧ:ММ:СС.")
    raw = value.strip()
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) > 3 or not all(re.fullmatch(r"[0-9]{1,8}", p) for p in parts[:-1]) or not re.fullmatch(r"[0-9]{1,8}(?:[.,][0-9]{1,3})?", parts[-1]):
            raise ValueError("Нужны секунды, ММ:СС(.д) или ЧЧ:ММ:СС(.д).")
        nums = [float(p.replace(",", ".")) for p in parts]
        if any(n >= 60 for n in nums[1:]):
            raise ValueError("Минуты и секунды после двоеточия должны быть от 00 до 59.")
        seconds = 0.0
        for n in nums:
            seconds = seconds * 60 + n
        return seconds
    parts = re.split(r"[:.,]", raw)
    if len(parts) > 3 or not all(re.fullmatch(r"[0-9]{1,8}", p) for p in parts):
        raise ValueError("Нужны секунды, ММ:СС или ЧЧ:ММ:СС.")
    if any(int(p) >= 60 for p in parts[1:]):
        raise ValueError("Минуты и секунды после двоеточия должны быть от 00 до 59.")
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds


def cut_parameters(data):
    if not isinstance(data, dict):
        raise ValueError("Отправь объект JSON с параметрами вырезки.")
    # The studio sends scene_id. The standalone cutter accepts a user-facing name.
    if "filename" in data:
        raw = data["filename"]
        if not isinstance(raw, str):
            raise ValueError("Имя файла должно быть строкой.")
        stem = re.sub(r"(?i)\.mp4$", "", raw.strip())
        scene = re.sub(r"[^a-zA-Zа-яА-ЯёЁ0-9_-]+", "_", stem).strip("_-")[:100] or "clip"
    else:
        scene = data.get("scene_id", "clip")
        if not isinstance(scene, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", scene):
            raise ValueError("Некорректный номер слайда.")
    start, end = cut_seconds(data.get("start")), cut_seconds(data.get("end"))
    if not 0 < end - start <= 90:
        raise ValueError("Конец должен быть позже старта. Максимальная длина фрагмента — 90 секунд.")
    crop, sepia = data.get("crop", True), data.get("sepia", False)
    if type(crop) is not bool or type(sepia) is not bool:
        raise ValueError("Для crop и sepia нужны значения true или false.")
    try:
        url = _source_url({"url": data.get("url")})
    except ValueError:
        raise ValueError("Укажи ссылку на конкретное видео YouTube.") from None
    return scene, url, start, end, crop, sepia


def render_youtube_cut(work, scene, url, start, end, crop, sepia):
    # A signed stream can expire between resolution and seeking. Resolve once more.
    for attempt in range(2):
        try:
            return encode_youtube_cut(work, scene, url, start, end, crop, sepia)
        except RuntimeError:
            if attempt:
                raise
            (work / (scene + ".mp4")).unlink(missing_ok=True)


def encode_youtube_cut(work, scene, url, start, end, crop, sepia):
    downloader, ffmpeg = _tool("yt-dlp"), _tool("ffmpeg")
    result = work / (scene + ".mp4")
    stream = subprocess.run([
        downloader, "--ignore-config", "--no-playlist", "--quiet", "--no-warnings",
        "--socket-timeout", "12", "--retries", "1", "--extractor-retries", "1",
        "--js-runtimes", "node", "--check-formats", "-f",
        "bv[ext=mp4][height<=1080][protocol=https]/b[ext=mp4][height<=1080][protocol=https]"
        "/bv[ext=mp4][height<=1080]/b[ext=mp4][height<=1080]",
        "--dump-json", "--", url
    ], cwd=work, capture_output=True, text=True, timeout=90)
    if stream.returncode:
        raise RuntimeError("YouTube не отдал MP4. Проверь доступность ролика и повтори попытку.")
    info = json.loads(stream.stdout or "{}")
    source = info.get("url", "")
    headers = "".join(f"{k}: {v}\r\n" for k,v in info.get("http_headers",{}).items()
                      if k.lower() in {"user-agent","accept","accept-language","referer","origin","sec-fetch-mode"}
                      and not re.search(r"[\r\n]",v))
    if not source.startswith("https://") or "\n" in source:
        raise RuntimeError("YouTube не отдал MP4. Проверь доступность ролика и повтори попытку.")
    width, height = (2074, 1166) if crop else (1920, 1080)
    filters = [f"scale={width}:{height}:force_original_aspect_ratio=increase",
               "crop=1920:1080", "setsar=1", "fps=30"]
    if sepia:
        filters.extend(["eq=saturation=0.75", "colorbalance=rm=0.065:gm=0.018:bm=-0.06"])
    output = subprocess.run([
        ffmpeg, "-nostdin", "-v", "error", "-rw_timeout", "20000000",
        "-headers", headers, "-protocol_whitelist", "https,tls,tcp,crypto", "-threads", "3",
        "-ss", str(start), "-to", str(end), "-i", source,
        "-map", "0:v:0", "-an", "-sn", "-dn", "-filter_threads", "3",
        "-vf", ",".join(filters), "-c:v", "libx264", "-threads", "3",
        "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-progress", "pipe:1", str(result)
    ], cwd=work, capture_output=True, text=True, timeout=180)
    if output.returncode or not result.is_file():
        raise RuntimeError("FFmpeg не смог прочитать поток или вырезать фрагмент. Проверь ссылку и таймкоды.")
    frames = re.findall(r"^frame=(\d+)$", output.stdout, re.M)
    if not frames or int(frames[-1]) < (end-start)*30 - 1:
        raise RuntimeError("Не удалось получить весь отрезок. Проверь длительность ролика и таймкоды.")
    return result


WHISPER_CACHE = Path("/tmp/whisper_cache")
WHISPER_LOCK = threading.Lock()
WHISPER_UPLOADS = threading.BoundedSemaphore(4)


def read_whisper_form(handler, directory):
    length = int(handler.headers.get("Content-Length", "0"))
    if not 0 < length <= studio_align_jobs.LIMIT + studio_align_jobs.METADATA_LIMIT + 16384:
        raise ValueError("Пустой запрос или озвучка больше 80 МиБ.")
    form = StudioMultipart(handler.rfile, length, handler.headers["Content-Type"])
    if form.headers_until(b"\r\n", 72) != form.boundary:
        raise ValueError("Неверное начало формы.")
    seen = set()
    for index in range(2):
        headers = form.headers_until(b"\r\n\r\n", 8192)
        part = BytesHeaderParser(policy=policy.default).parsebytes(headers + b"\r\n\r\n")
        name = part.get_param("name", header="content-disposition")
        if (part.defects or part.get_content_disposition() != "form-data"
                or name not in {"audio", "scenes"} or name in seen):
            raise ValueError("Нужны поля audio и scenes.")
        seen.add(name)
        if name == "scenes":
            buf = io.BytesIO()
            final, _ = form.copy_part(buf, studio_align_jobs.METADATA_LIMIT, "Слишком много текста.")
            scenes = studio_align_jobs.validate({"scenes": json.loads(buf.getvalue())})["scenes"]
        else:
            suffix = Path(part.get_filename() or "").suffix.lower()
            if suffix not in studio_align_jobs.AUDIO_SUFFIXES:
                raise ValueError("Загрузи озвучку в MP3 или WAV.")
            audio = directory / ("voice" + suffix)
            with audio.open("xb") as output:
                final, size = form.copy_part(output, studio_align_jobs.LIMIT, "Озвучка больше 80 МиБ.")
            if not size:
                raise ValueError("Озвучка пустая.")
        if final != (index == 1):
            raise ValueError("Нужны ровно два поля — audio и scenes.")
    return audio, scenes


def whisper_recognition(audio):
    with audio.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    WHISPER_CACHE.mkdir(mode=0o700, exist_ok=True)
    if (WHISPER_CACHE.is_symlink() or WHISPER_CACHE.stat().st_uid != os.geteuid()
            or WHISPER_CACHE.stat().st_mode & 0o022):
        raise OSError("Unsafe cache directory")
    path = WHISPER_CACHE / (digest + ".json")

    def cached():
        try:
            data = json.loads(path.read_bytes())
            if (data["sha256"] == digest and data["language"] == "ru" and
                    isinstance(data["words"], list) and isinstance(data["duration_ms"], int)):
                return data
        except (FileNotFoundError, ValueError, TypeError, KeyError):
            pass
        return None

    data = cached()
    if data is not None:
        return data
    with WHISPER_LOCK:
        data = cached()
        if data is not None:
            return data
        probe = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                                "-format_whitelist", "mp3,wav,mov,ogg,flac,aac",
                                "-select_streams", "a:0", "-show_entries", "format=duration:stream=codec_type",
                                "-of", "json", str(audio)], capture_output=True, timeout=20)
        info = json.loads(probe.stdout or b"{}")
        if probe.returncode or not info.get("streams") or not info.get("format", {}).get("duration"):
            raise ValueError("Не удалось прочитать озвучку. Проверь MP3 или WAV.")
        duration = round(float(info["format"]["duration"]) * 1000)
        if not 0 < duration <= 7200000:
            raise ValueError("Длительность озвучки должна быть не больше двух часов.")
        # Use the same local model, word timestamps and render lock as the factory.
        script = ("import json,sys; from pathlib import Path; "
                  "from factory_worker import run_whisper_timestamps; "
                  "print(json.dumps(run_whisper_timestamps(Path(sys.argv[1]), language='ru', model='small')))")
        result = subprocess.run([str(FACTORY_PYTHON), "-B", "-c", script, str(audio)],
                                cwd=FACTORY, capture_output=True, timeout=1800, check=True)
        words = json.loads(result.stdout.splitlines()[-1])
        data = {"sha256": digest, "language": "ru", "duration_ms": duration, "words": words}
        studio.write_json(path, data)
        return data


def whisper_timings(scenes, recognition):
    duration = recognition["duration_ms"]
    count = len(scenes)
    if duration < 34 * count:
        raise ValueError("Озвучка слишком короткая для этого числа слайдов.")
    tokens, starts, positions = [], [], {}
    for word in recognition["words"]:
        for token in _norm_tokens(word["word"]):
            positions.setdefault(token, []).append(len(tokens))
            tokens.append(token)
            starts.append(round(word["start"] * 1000))
    if not tokens:
        raise ValueError("Whisper не нашёл речи. Проверь озвучку.")
    # Only consider words ahead of the previous match. Fall back to a shorter
    # prefix if Whisper missed a word, then interpolate between reliable cuts.
    cursor = 0
    fixed = {0: 0, count: duration}
    last = 0
    weights = [0]
    for i, scene in enumerate(scenes):
        replica = _norm_tokens(scene.get("replica", ""))
        anchor = _norm_tokens(scene.get("word_anchor", ""))
        weights.append(weights[-1] + max(1, len(replica) or len(anchor)))
        match = None
        for query in (anchor[:8], replica[:6]):
            if not query:
                continue
            # Allow one misheard opening word when the following phrase matches.
            for skip in range(2 if len(query) >= 4 else 1):
                candidates = positions.get(query[skip], [])
                begin = bisect_left(candidates, cursor+skip)
                minimum = 3 if skip else min(2, len(query))
                for size in range(len(query)-skip, minimum-1, -1):
                    phrase = query[skip:skip+size]
                    match = next((j-skip for j in candidates[begin:] if tokens[j:j+size] == phrase), None)
                    if match is not None:
                        break
                if match is not None:
                    break
            if match is not None:
                break
        if match is None:
            continue
        if i:
            boundary = starts[match]
            if not fixed[last] + 34*(i-last) <= boundary <= duration - 34*(count-i):
                continue
            fixed[i] = boundary
            last = i
        cursor = match + 1
    cuts = [0] * (count+1)
    anchors = sorted(fixed)
    for left, right in zip(anchors, anchors[1:]):
        slack = fixed[right] - fixed[left] - 34*(right-left)
        for i in range(left, right+1):
            share = (weights[i]-weights[left]) / (weights[right]-weights[left])
            cuts[i] = fixed[left] + 34*(i-left) + round(slack*share)
    return {"ok": True, "duration_ms": duration, "scenes": [
        {"id": scene["id"], "start_ms": cuts[i], "end_ms": cuts[i+1],
         "duration": (cuts[i+1]-cuts[i])/1000} for i, scene in enumerate(scenes)]}


class H(BaseHTTPRequestHandler):
    def align_whisper(self):
        def error(code, message):
            self.close_connection = True
            return self.send(code, {"ok": False, "error": message}, cache="private, no-store")

        if not self.authed():
            return error(401, "Войди в Студию v12.")
        if self.headers.get_content_type() != "multipart/form-data":
            return error(400, "Нужна форма с полями audio и scenes.")
        if not WHISPER_UPLOADS.acquire(blocking=False):
            return error(429, "Whisper занят. Попробуй чуть позже.")
        try:
            self.connection.settimeout(90)
            with tempfile.TemporaryDirectory(prefix="studio-voice-") as tmp:
                audio, scenes = read_whisper_form(self, Path(tmp))
                result = whisper_timings(scenes, whisper_recognition(audio))
            return self.send(200, result, cache="private, no-store")
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return error(400, "Проверь формат JSON в scenes.")
        except ValueError as exc:
            return error(400, str(exc)[:250])
        except (OSError, subprocess.SubprocessError, RuntimeError, KeyError, IndexError, OverflowError):
            return error(500, "Whisper не смог обработать озвучку. Повтори попытку.")
        finally:
            WHISPER_UPLOADS.release()


    def cut_youtube(self):
        if not self.authed():
            return self.send(401, {"error": "Войди в редактор ещё раз."})
        if self.headers.get_content_type() != "application/json":
            return self.send(400, {"error": "Нужен запрос JSON."})
        try:
            params = cut_parameters(json.loads(self.body(limit=16384)))
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return self.send(400, {"error": "Не удалось прочитать JSON."})
        except ValueError as exc:
            return self.send(400, {"error": str(exc)})
        if not YT_CUT_LIMIT.acquire(timeout=2):
            return self.send(500, {"error": "Обе очереди вырезки заняты. Повтори чуть позже."})
        work = Path("/tmp/yt_cuts") / uuid.uuid4().hex
        try:
            try:
                work.parent.mkdir(mode=0o700, exist_ok=True)
                if work.parent.is_symlink() or work.parent.stat().st_uid != os.geteuid():
                    raise OSError("Unsafe temp directory")
                work.mkdir(mode=0o700)
                video = render_youtube_cut(work, *params)
            except subprocess.TimeoutExpired:
                return self.send(500, {"error": "Время ожидания YouTube или FFmpeg истекло. Попробуй ещё раз."})
            except OSError:
                return self.send(500, {"error": "Не удалось запустить вырезку. Проверь инструменты и место на сервере."})
            except (ValueError, RuntimeError) as exc:
                return self.send(500, {"error": str(exc)})
            with video.open("rb") as src:
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(video.stat().st_size))
                fallback = video.name if video.name.isascii() else "clip.mp4"
                disposition = f'attachment; filename="{fallback}"'
                if not video.name.isascii():
                    disposition += "; filename*=UTF-8''" + quote(video.name)
                self.send_header("Content-Disposition", disposition)
                self.send_header("Cache-Control", "private, no-store")
                self.end_headers()
                shutil.copyfileobj(src, self.wfile, 256 * 1024)
        finally:
            shutil.rmtree(work, ignore_errors=True)
            YT_CUT_LIMIT.release()


    def log_message(self, *a):
        pass

    def audio_tts_preview(self):
        if not self.authed():
            return self.send(401, {"error": "Войди в редактор ещё раз."})
        if not AUDIO_PUNCH_LIMIT.acquire(blocking=False):
            return self.send(429, {"error": "TTS занят. Подожди пару секунд."})
        try:
            data = json.loads(self.body(limit=65536))
            tts_text = str(data.get("text") or "").strip()
            voice = str(data.get("voice") or "dmitri").strip().lower()
            if not tts_text:
                return self.send(400, {"error": "Пустой текст."})
            with tempfile.TemporaryDirectory(prefix="tts-prev-") as tmp:
                out_wav = Path(tmp) / "frag.wav"
                _piper_synth(tts_text, voice, out_wav)
                wav_bytes = out_wav.read_bytes()
            return self.send(200, wav_bytes, "audio/wav", cache="private, no-store")
        except ValueError as exc:
            return self.send(400, {"error": str(exc)[:200]})
        except Exception as exc:
            return self.send(500, {"error": "Ошибка TTS: " + str(exc)[:250]})
        finally:
            AUDIO_PUNCH_LIMIT.release()

    def audio_replace_segment(self):
        if not self.authed():
            return self.send(401, {"error": "Войди в редактор ещё раз."})
        if not AUDIO_PUNCH_LIMIT.acquire(blocking=False):
            return self.send(429, {"error": "Сервер уже обрабатывает аудио. Подожди секунду."})
        try:
            from email.parser import BytesParser
            from email.policy import default as email_policy

            ctype_hdr = self.headers.get("Content-Type") or ""
            fields = {}
            files = {}
            if "multipart/form-data" in ctype_hdr.lower():
                raw_body = self.body(limit=45 * 1024 * 1024)
                msg = BytesParser(policy=email_policy).parsebytes(
                    f"Content-Type: {ctype_hdr}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + raw_body
                )
                for part in msg.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    fname = part.get_filename()
                    payload = part.get_payload(decode=True) or b""
                    if fname or name in ("voiceover_audio", "replacement_audio"):
                        files[name] = (fname or "audio.bin", payload)
                    elif name:
                        fields[name] = payload.decode("utf-8", errors="replace")
            else:
                fields = json.loads(self.body(limit=65536))

            pid = re.sub(r"[^a-zA-Z0-9_-]", "_", str(fields.get("project_id") or "draft"))[:64].strip("_") or "draft"
            start_sec = float(fields.get("start_sec", 0))
            end_sec = float(fields.get("end_sec", 0))
            fit_slot = str(fields.get("fit_slot", "true")).lower() not in ("false", "0", "no")
            tts_text = str(fields.get("tts_text") or "").strip()
            voice = str(fields.get("voice") or "dmitri").strip().lower()
            if end_sec <= start_sec or (end_sec - start_sec) < 0.08:
                return self.send(400, {"error": "Некорректный диапазон [start_sec .. end_sec]."})

            proj_dir = HERE / "_drafts" / pid
            proj_dir.mkdir(parents=True, exist_ok=True)
            vo_path = proj_dir / "voiceover.mp3"

            with tempfile.TemporaryDirectory(prefix="punch-in-") as tmp:
                tmp_p = Path(tmp)
                src_vo = tmp_p / "src_vo.input"
                if "voiceover_audio" in files and files["voiceover_audio"][1]:
                    src_vo.write_bytes(files["voiceover_audio"][1])
                elif vo_path.exists():
                    shutil.copy2(vo_path, src_vo)
                else:
                    cand = Path("/root/Claude/youtube/vypuski") / pid / "voiceover.mp3"
                    if cand.exists():
                        shutil.copy2(cand, src_vo)
                    else:
                        return self.send(400, {"error": "Не найден исходный voiceover.mp3."})

                # Backup current voiceover before overwrite
                ts_tag = time.strftime("%Y%m%d_%H%M%S")
                backup_name = f"voiceover_backup_{ts_tag}.mp3"
                backup_path = proj_dir / backup_name
                shutil.copy2(src_vo, backup_path)

                vo_wav = tmp_p / "vo.wav"
                subprocess.run([
                    "/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                    "-i", str(src_vo), "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(vo_wav)
                ], check=True, timeout=60)
                total_dur = _probe_audio_duration(vo_wav)
                start_sec = max(0.0, min(start_sec, total_dur - 0.08))
                end_sec = max(start_sec + 0.08, min(end_sec, total_dur))
                slot_dur = end_sec - start_sec

                # Prepare replacement audio
                rep_raw = tmp_p / "rep_raw.input"
                if "replacement_audio" in files and files["replacement_audio"][1]:
                    rep_raw.write_bytes(files["replacement_audio"][1])
                elif tts_text:
                    rep_wav_gen = tmp_p / "rep_tts.wav"
                    _piper_synth(tts_text, voice, rep_wav_gen)
                    shutil.copy2(rep_wav_gen, rep_raw)
                else:
                    return self.send(400, {"error": "Передай новый аудиофайл или текст для TTS."})

                rep_wav = tmp_p / "rep.wav"
                subprocess.run([
                    "/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                    "-i", str(rep_raw), "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(rep_wav)
                ], check=True, timeout=45)

                # Match loudness of replacement to target segment
                target_db = _mean_volume_db(vo_wav, start_sec, end_sec)
                rep_db = _mean_volume_db(rep_wav)
                gain_db = max(-18.0, min(18.0, target_db - rep_db))

                rep_dur = _probe_audio_duration(rep_wav)
                af_parts = [f"volume={gain_db:.2f}dB"]
                if fit_slot and rep_dur > 0.05:
                    ratio = rep_dur / slot_dur
                    if 0.6 <= ratio <= 1.85:
                        af_parts.append(_build_atempo_chain(ratio))
                    elif ratio > 1.85:
                        af_parts.append(_build_atempo_chain(1.85))
                    af_parts.append(f"apad=pad_dur={slot_dur:.3f}")
                    af_parts.append(f"atrim=0:{slot_dur:.3f}")
                af_parts.append("asetpts=PTS-STARTPTS")

                rep_fit = tmp_p / "rep_fit.wav"
                subprocess.run([
                    "/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                    "-i", str(rep_wav), "-af", ",".join(af_parts),
                    "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(rep_fit)
                ], check=True, timeout=45)

                # Splice with 25ms crossfades at both boundaries
                cf = 0.025
                out_mp3 = tmp_p / "out.mp3"
                has_prefix = start_sec > 0.05
                has_suffix = (total_dur - end_sec) > 0.05
                if has_prefix and has_suffix:
                    pre = tmp_p / "pre.wav"
                    suf = tmp_p / "suf.wav"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(vo_wav),
                                    "-t", f"{start_sec:.3f}", "-c:a", "pcm_s16le", str(pre)], check=True, timeout=30)
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(vo_wav),
                                    "-ss", f"{end_sec:.3f}", "-c:a", "pcm_s16le", str(suf)], check=True, timeout=30)
                    fc = f"[0:a][1:a]acrossfade=d={cf}:c1=tri:c2=tri[a1];[a1][2:a]acrossfade=d={cf}:c1=tri:c2=tri[out]"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                                    "-i", str(pre), "-i", str(rep_fit), "-i", str(suf),
                                    "-filter_complex", fc, "-map", "[out]",
                                    "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True, timeout=60)
                elif has_prefix:
                    pre = tmp_p / "pre.wav"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(vo_wav),
                                    "-t", f"{start_sec:.3f}", "-c:a", "pcm_s16le", str(pre)], check=True, timeout=30)
                    fc = f"[0:a][1:a]acrossfade=d={cf}:c1=tri:c2=tri[out]"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                                    "-i", str(pre), "-i", str(rep_fit),
                                    "-filter_complex", fc, "-map", "[out]",
                                    "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True, timeout=60)
                elif has_suffix:
                    suf = tmp_p / "suf.wav"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(vo_wav),
                                    "-ss", f"{end_sec:.3f}", "-c:a", "pcm_s16le", str(suf)], check=True, timeout=30)
                    fc = f"[0:a][1:a]acrossfade=d={cf}:c1=tri:c2=tri[out]"
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                                    "-i", str(rep_fit), "-i", str(suf),
                                    "-filter_complex", fc, "-map", "[out]",
                                    "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True, timeout=60)
                else:
                    subprocess.run(["/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                                    "-i", str(rep_fit), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True, timeout=60)

                shutil.copy2(out_mp3, vo_path)
                new_dur = _probe_audio_duration(vo_path)

            return self.send(200, {
                "ok": True,
                "audio_url": f"/api/audio/draft/{pid}/voiceover.mp3?v={int(time.time()*1000)}",
                "backup_file": backup_name,
                "duration": round(new_dur, 3),
                "slot_sec": round(slot_dur, 3),
                "gain_db": round(gain_db, 2),
                "tts_engine": f"piper:{voice}",
            })
        except ValueError as exc:
            return self.send(400, {"error": str(exc)[:200]})
        except Exception as exc:
            return self.send(500, {"error": "Ошибка замены озвучки: " + str(exc)[:280]})
        finally:
            AUDIO_PUNCH_LIMIT.release()

    def save_draft(self):
        if not self.authed():
            return self.send(401, {"error": "Войди в редактор ещё раз."})
        try:
            raw = self.body(limit=10 * 1024 * 1024)
            data = json.loads(raw)
            if not isinstance(data, dict):
                return self.send(400, {"error": "Нужен объект JSON."})
            pid = re.sub(r"[^a-zA-Z0-9_-]", "_", str(data.get("project_id") or "draft"))[:64].strip("_") or "draft"
            draft_dir = HERE / "_drafts"
            draft_dir.mkdir(exist_ok=True)
            out = draft_dir / f"{pid}.json"
            out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            return self.send(200, {"ok": True, "project_id": pid, "saved_at": time.time()})
        except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
            return self.send(400, {"error": str(exc)[:200]})

    def bake_motion(self):
        if not self.authed():
            return self.send(401, {"error": "Войди в редактор ещё раз."})
        if not MOTION_BAKE_LIMIT.acquire(blocking=False):
            return self.send(429, {"error": "Сервер уже рендерит моушн-графику. Подожди пару секунд."})
        try:
            ctype = (self.headers.get_content_type() or "").lower()
            ext = ".webm" if "webm" in ctype else ".mp4"
            raw = self.body(limit=40 * 1024 * 1024)
            if not raw:
                return self.send(400, {"error": "Пустой видеофайл."})
            q = parse_qs(urlparse(self.path).query)
            raw_name = (q.get("name", ["motion"])[0] or "motion").strip()
            safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", raw_name)[:60].strip("_") or "motion"
            out_name = f"{safe_name}_motion.mp4"
            with tempfile.TemporaryDirectory(prefix="bake-motion-") as tmp:
                inp = Path(tmp) / ("input" + ext)
                out = Path(tmp) / out_name
                inp.write_bytes(raw)
                cmd = [
                    "/usr/local/bin/ffmpeg", "-nostdin", "-y", "-v", "error",
                    "-i", str(inp),
                    "-an",
                    "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,fps=30,setsar=1",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(out),
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
                if proc.returncode != 0 or not out.exists() or out.stat().st_size == 0:
                    err = (proc.stderr or "ffmpeg failed").strip()[:300]
                    return self.send(500, {"error": "Не удалось сконвертировать MP4: " + err})
                mp4_bytes = out.read_bytes()
            return self.send(
                200,
                mp4_bytes,
                "video/mp4",
                extra={"Content-Disposition": f'attachment; filename="{out_name}"'},
                cache="private, no-store",
            )
        except ValueError as exc:
            return self.send(413, {"error": str(exc)[:200]})
        except subprocess.TimeoutExpired:
            return self.send(504, {"error": "Таймаут конвертации MP4."})
        except Exception as exc:
            return self.send(500, {"error": "Ошибка конвертации MP4: " + str(exc)[:200]})
        finally:
            MOTION_BAKE_LIMIT.release()

    def send(self, code, body, ctype="application/json; charset=utf-8", cookie=None, extra=None, *, cache="no-cache"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if cookie:
            self.send_header("Set-Cookie", f"rk={cookie}; Max-Age={60 * 86400}; Path=/; HttpOnly; Secure; SameSite=Lax")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def cookie_value(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def authed(self):
        return check(self.cookie_value("rk"))

    def body(self, limit=1 << 20):
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 <= n <= limit:
            raise ValueError("слишком большой файл")
        return self.rfile.read(n)

    def studio_headers(self):
        return {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
        }

    def do_OPTIONS(self):
        if urlparse(self.path).path in {"/api/submit_pack", "/studio-v11/api/submit-pack"}:
            return self.send(204, b"", extra=self.studio_headers())
        self.send(404, {"error": "нет такого действия"})

    def recover_studio(self):
        cache = "private, no-store"
        if self.headers.get("Origin") != HOST:
            return self.send(403, {"error": "Открой ссылку на сайте Studio."}, cache=cache)
        try:
            payload = json.loads(self.body(limit=512))
            ticket = payload.get("ticket") if isinstance(payload, dict) else None
        except (ValueError, UnicodeError):
            return self.send(400, {"error": "Некорректный запрос."}, cache=cache)
        if not studio_login.redeem(ticket):
            return self.send(403, {"error": "Ссылка истекла или уже использована."}, cache=cache)
        return self.send(200, {"ok": True}, cookie=make_token(), cache=cache)

    def request_studio_password(self):
        cache = "private, no-store"
        if self.headers.get("Origin") != HOST:
            return self.send(403, {"error": "Запроси пароль на странице входа в редактор."}, cache=cache)
        try:
            request_id = studio_login.issue_password()
        except (OSError, RuntimeError):
            return self.send(502, {"error": "Не удалось отправить пароль в Telegram. Попробуй ещё раз."}, cache=cache)
        if request_id is None:
            return self.send(429, {"error": "Подожди перед повторным запросом. Если пароль уже пришёл, введи его здесь."}, cache=cache)
        recovery_cookie = (f"rk_recovery={request_id}; Max-Age={studio_login.TTL_SECONDS}; "
                           "Path=/api/login; HttpOnly; Secure; SameSite=Strict")
        return self.send(200, {"ok": True}, extra={"Set-Cookie": recovery_cookie}, cache=cache)

    def submit_pack(self, *, generators=False):
        extra = self.studio_headers()
        bearer = self.headers.get("Authorization", "").split(None, 1)
        bearer_ok = len(bearer) == 2 and bearer[0].lower() == "bearer" and check(bearer[1], b"studio:submit:")
        origin = self.headers.get("Origin")
        cookie_ok = origin in {None, HOST, "http://127.0.0.1:8100"} and self.authed()
        if not (bearer_ok or cookie_ok):
            return self.send(401, {"error": "Войдите в редактор или передайте Authorization: Bearer <токен Studio>."}, extra=extra)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send(400, {"error": "Некорректный Content-Length."}, extra=extra)
        if not 0 < length <= studio.MAX_ZIP + MULTIPART_OVERHEAD:
            code = 413 if length > studio.MAX_ZIP + MULTIPART_OVERHEAD else 400
            return self.send(code, {"error": "Ожидается multipart с ZIP до 500 МиБ."}, extra=extra)
        if not STUDIO_UPLOAD.acquire(blocking=False):
            return self.send(503, {"error": "Уже идёт загрузка пакета. Повторите после завершения."}, extra=extra)
        try:
            with studio.staging() as directory:
                archive = Path(directory) / "upload.zip"
                work = Path(directory) / "work"
                multipart = StudioMultipart(self.rfile, length, self.headers.get("Content-Type", ""))
                self.connection.settimeout(180)
                try:
                    project_id = multipart.read(archive)
                finally:
                    self.connection.settimeout(None)
                with archive.open("rb") as uploaded:
                    job_id = hashlib.file_digest(uploaded, "sha256").hexdigest()[:32]
                studio.extract_pack(archive, project_id, work)
                archive.unlink()
                if generators and (work / GENERATOR_MANIFEST).is_file():
                    metadata = studio.read_json(work / "storyboard.json")
                    if metadata.get("mode") not in ("draft", "prod"):
                        raise ValueError("В storyboard.json укажи mode: draft или prod.")
                else:
                    result = subprocess.run(
                        [str(FACTORY_PYTHON), str(FACTORY / "compile_timeline.py"), str(work), "--submit-check"],
                        capture_output=True, text=True, timeout=60,
                    )
                    if result.returncode:
                        error = result.stdout.strip().removeprefix("VALIDATION_FAILED\n")
                        raise ValueError(error[:3000] or "Не удалось проверить storyboard.json.")
                job = studio.enqueue(work, project_id, job_id=job_id)
        except (ValueError, zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError,
                FileExistsError, IsADirectoryError, NotADirectoryError, subprocess.TimeoutExpired) as exc:
            return self.send(400, {"error": f"Пакет не принят. {exc}"}, extra=extra)
        except TimeoutError:
            return self.send(408, {"error": "Загрузка прервалась по таймауту чтения."}, extra=extra)
        except OSError:
            return self.send(503, {"error": "Очередь сборки временно недоступна."}, extra=extra)
        finally:
            STUDIO_UPLOAD.release()
        return self.send(202, {"ok": True, "project_id": project_id, "status": job["status"], "job_id": job["id"]}, extra=extra)

    def render_map(self, kind="render-map"):
        if not self.authed() or self.headers.get("Origin") != HOST:
            return self.send(403, {"error": "Войди в Studio v11."}, cache="private, no-store")
        if self.headers.get_content_type() != "application/json":
            return self.send(415, {"error": "Требуется application/json."}, cache="private, no-store")
        self.connection.settimeout(10)
        try:
            result = studio_map_jobs.start(json.loads(self.body(limit=65536)), kind)
        except (ValueError, UnicodeError) as exc:
            return self.send(400, {"error": str(exc)[:450] or "Некорректные параметры вставки."}, cache="private, no-store")
        except RuntimeError as exc:
            return self.send(429, {"error": str(exc)}, cache="private, no-store")
        except (OSError, TimeoutError):
            return self.send(503, {"error": "Предпросмотр временно недоступен."}, cache="private, no-store")
        finally:
            self.connection.settimeout(None)
        return self.send(202 if result["status"] == "pending" else 200, result, cache="private, no-store")

    def align_audio(self):
        cache = "private, no-store"
        if not self.authed() or self.headers.get("Origin") != HOST:
            return self.send(403, {"error": "Войди в Studio v11."}, cache=cache)
        if not ALIGN_UPLOAD.acquire(blocking=False):
            return self.send(429, {"error": "Озвучка уже загружается."}, cache=cache)
        directory = None
        transferred = False
        self.connection.settimeout(60)
        try:
            studio_align_jobs.CACHE.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix=".alignment-", dir=studio_align_jobs.CACHE))
            media_type = self.headers.get_content_type()
            if media_type == "application/json":
                raw = json.loads(self.body(studio_align_jobs.METADATA_LIMIT))
                studio_align_jobs.validate(raw)
                audio = studio_align_jobs.project_audio(raw)
            elif media_type == "multipart/form-data":
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= studio_align_jobs.LIMIT + studio_align_jobs.METADATA_LIMIT + 16384:
                    raise ValueError("Озвучка больше 80 МиБ или тело запроса пусто.")
                multipart = StudioMultipart(self.rfile, length, self.headers["Content-Type"])
                if multipart.headers_until(b"\r\n", 72) != multipart.boundary:
                    raise ValueError("Некорректное начало формы.")
                seen = set()
                for index in range(2):
                    headers = multipart.headers_until(b"\r\n\r\n", 8192)
                    part = BytesHeaderParser(policy=policy.default).parsebytes(headers + b"\r\n\r\n")
                    name = part.get_param("name", header="content-disposition")
                    if (part.defects or part.get_content_disposition() != "form-data"
                            or name not in {"metadata", "file"} or name in seen):
                        raise ValueError("Нужны поля metadata и file.")
                    seen.add(name)
                    if name == "metadata":
                        output = io.BytesIO()
                        final, _ = multipart.copy_part(output, studio_align_jobs.METADATA_LIMIT, "Слишком много текста.")
                        raw = json.loads(output.getvalue())
                        studio_align_jobs.validate(raw)
                    else:
                        suffix = Path(part.get_filename() or "").suffix.lower()
                        if suffix not in studio_align_jobs.AUDIO_SUFFIXES:
                            raise ValueError("Поддерживаются MP3, WAV, M4A, OGG, FLAC, Opus и AAC.")
                        audio = directory / ("voice" + suffix)
                        with audio.open("xb") as output:
                            final, size = multipart.copy_part(output, studio_align_jobs.LIMIT, "Озвучка больше 80 МиБ.")
                        if size == 0:
                            raise ValueError("Озвучка пустая.")
                    if final != (index == 1):
                        raise ValueError("В форме должны быть ровно два поля.")
            else:
                return self.send(415, {"error": "Нужен multipart с аудио или JSON с job_id и audio_file."}, cache=cache)
            result = studio_align_jobs.start(raw, audio, directory)
            transferred = True
            return self.send(202, result, cache=cache)
        except (ValueError, UnicodeError, KeyError) as exc:
            self.close_connection = True
            return self.send(400, {"error": str(exc)[:500]}, cache=cache)
        except RuntimeError as exc:
            return self.send(429, {"error": str(exc)}, cache=cache)
        except OSError:
            self.close_connection = True
            return self.send(503, {"error": "Не удалось принять озвучку."}, cache=cache)
        finally:
            if directory and not transferred:
                shutil.rmtree(directory, ignore_errors=True)
            self.connection.settimeout(None)
            ALIGN_UPLOAD.release()

    def sfx_preview(self, kind):
        cache = "private, no-store"
        if not self.authed():
            return self.send(401, {"error": "Войди в Studio v11."}, cache=cache)
        if kind not in {*SFX_PREVIEW_FILES, "whoosh_and_impact"}:
            return self.send(404, {"error": "Неизвестный звуковой эффект."}, cache=cache)
        try:
            if kind == "whoosh_and_impact":
                whoosh, impact = sfx_sample("whoosh"), sfx_sample("impact")
                if whoosh and impact:
                    data = sfx_preview_mix(whoosh, impact, whoosh.stat().st_mtime_ns, impact.stat().st_mtime_ns)
                    if data:
                        return self.send(200, data, "audio/wav", cache="private, max-age=600")
            else:
                sample = sfx_sample(kind)
                if sample and sample.stat().st_size:
                    return self.send(200, sample.read_bytes(), SFX_CONTENT_TYPES[sample.suffix.lower()],
                                     cache="private, max-age=600")
        except (OSError, subprocess.SubprocessError):
            pass
        return self.send(404, {"error": "Звуковой сэмпл недоступен."}, cache=cache)

    def studio_project_pack(self, job_id):
        cache = "private, no-store"
        if not self.authed():
            return self.send(401, {"error": "Войди в Studio v11."}, cache=cache)
        try:
            folder = studio.job_path(job_id)
            work = folder / "work"
            plan = work / "storyboard.json"
            storyboard = studio.read_json(plan)
            filenames = {scene.get("file") for scene in storyboard["scenes"]}
            filenames.update((storyboard.get("audio_file"), storyboard.get("music_file")))
            manifest = next((work / filename for filename in ("generator.json", "generator.done.json")
                             if (work / filename).is_file()), None)
            assets = [(work / name) for name in filenames if isinstance(name, str) and Path(name).name == name
                      and not name.startswith(".") and name not in studio.WORKER_FILES
                      and name not in {"storyboard.json", "generator.json"}]
            with tempfile.TemporaryFile() as output:
                with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as pack:
                    pack.write(plan, "storyboard.json")
                    if manifest and not manifest.is_symlink():
                        pack.write(manifest, "generator.json")
                    for asset in sorted(assets):
                        if not asset.is_symlink() and asset.is_file():
                            pack.write(asset, asset.name)
                size = output.tell()
                output.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(size))
                self.send_header("Cache-Control", cache)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                try:
                    shutil.copyfileobj(output, self.wfile, length=256 * 1024)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        except (ValueError, KeyError, OSError):
            return self.send(404, {"error": "Исходники сборки недоступны."}, cache=cache)

    def map_api_get(self, path):
        if not self.authed():
            return self.send(401, {"error": "Войди в Studio v11."}, cache="private, no-store")
        job = re.fullmatch(r"/studio-v11/api/(render-map|cut-youtube|render-motion|align-audio)/([a-f0-9]{32})", path)
        if job:
            jobs = studio_align_jobs if job[1] == "align-audio" else studio_map_jobs
            stage = jobs.status(job[2])
            if stage is not None:
                return self.send(200, stage, cache="private, no-store")
        match = re.fullmatch(r"/studio-v11/api/map-file/([a-f0-9]{32})\.mp4", path)
        asset = re.fullmatch(r"/studio-v11/api/asset-file/([a-f0-9]{64})\.mp4", path)
        clip = cached_file(match[1]) if match else cached_preview(asset[1]) if asset else None
        if clip:
            with clip.open("rb") as source:
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(clip.stat().st_size))
                self.send_header("Cache-Control", "private, max-age=86400")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                shutil.copyfileobj(source, self.wfile, length=256 * 1024)
            return
        return self.send(404, {"error": "Задание или клип не найден."}, cache="private, no-store")

    def do_GET(self):
        u = urlparse(self.path); parts = [p for p in u.path.split("/") if p]
        if u.path.startswith("/studio-v11/api/sfx-preview/"):
            return self.sfx_preview(u.path.removeprefix("/studio-v11/api/sfx-preview/"))
        project = re.fullmatch(r"/studio-v11/api/projects/([a-f0-9]{32})/pack", u.path)
        if project:
            return self.studio_project_pack(project[1])
        if u.path.startswith("/studio-v11/api/"):
            return self.map_api_get(u.path)
        if u.path == "/yt-cutter":
            page = YT_CUTTER_HTML.read_bytes() if self.authed() else LOGIN
            return self.send(200, page, "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/studio-v12/login":
            if self.authed():
                return self.send(302, b"", extra={"Location": "/studio-v12"}, cache="private, no-store")
            login = LOGIN.replace("location.reload()", "location.replace('/studio-v12')", 1)
            return self.send(200, login, "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/studio-v12":
            if not self.authed():
                return self.send(302, b"", extra={"Location": "/studio-v12/login"}, cache="private, no-store")
            return self.send(200, STUDIO_V12_HTML.read_bytes(), "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/studio-v11/login":
            if self.authed():
                return self.send(302, b"", extra={"Location": "/studio-v11"}, cache="private, no-store")
            login = LOGIN.replace("location.reload()", "location.replace('/studio-v11')", 1)
            return self.send(200, login, "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/studio-v11":
            if not self.authed():
                if re.fullmatch(r"[a-f0-9]{32}", parse_qs(u.query).get("job", [""])[0]):
                    return self.send(200, LOGIN, "text/html; charset=utf-8", cache="private, no-store")
                return self.send(302, b"", extra={"Location": "/studio-v11/login"}, cache="private, no-store")
            return self.send(200, STUDIO_V11_HTML.read_bytes(), "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/studio/recover":
            return self.send(200, RECOVER_STUDIO, "text/html; charset=utf-8",
                             extra={"Referrer-Policy": "no-referrer"}, cache="private, no-store")
        if u.path == "/studio/login":
            if self.authed():
                return self.send(302, b"", extra={"Location": "/studio"}, cache="private, no-store")
            login = LOGIN.replace("location.reload()", "location.replace('/studio')", 1)
            return self.send(200, login, "text/html; charset=utf-8", cache="private, no-store")
        if u.path in {"/studio", "/studio.html"}:
            if not self.authed():
                return self.send(302, b"", extra={"Location": "/studio/login"}, cache="private, no-store")
            try:
                html = STUDIO_HTML.read_bytes()
            except FileNotFoundError:
                return self.send(404, "Файл Studio пока не загружен в редактор.",
                                 "text/plain; charset=utf-8", cache="private, no-store")
            return self.send(200, html, "text/html; charset=utf-8", cache="private, no-store")
        if u.path == "/vhod":
            if check(parse_qs(u.query).get("k", [""])[0], b"vhod:"):
                self.send_response(302)
                self.send_header("Set-Cookie", f"rk={make_token()}; Max-Age={60 * 86400}; Path=/; HttpOnly; Secure; SameSite=Lax")
                self.send_header("Location", "/"); self.end_headers(); return
            return self.send(403, "Ссылка устарела", "text/plain; charset=utf-8")
        if not self.authed():
            return self.send(401 if u.path.startswith("/api") else 200, LOGIN if not u.path.startswith("/api") else {"error": "нужен вход"},
                             "text/html; charset=utf-8" if not u.path.startswith("/api") else "application/json; charset=utf-8")
        if u.path == "/":
            return self.send(200, index_html(), "text/html; charset=utf-8")
        if len(parts) == 2 and parts[0] == "v" and vdir(parts[1]):
            return self.send(200, (HERE / "stranica.html").read_text(), "text/html; charset=utf-8")
        if len(parts) == 3 and parts[:2] == ["api", "v"] and vdir(parts[2]):
            return self.send(200, api_view(parts[2]))
        if len(parts) == 4 and parts[0] in ("img", "full") and vdir(parts[1]) and NAME.match(parts[2]) and NAME.match(parts[3]):
            p = img_path(vdir(parts[1]), parts[2], parts[3])
            if not p:
                return self.send(404, {"error": "нет картинки"})
            if parts[0] == "img":
                p = thumb(p)
            ct = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(p.suffix.lower(), "image/png")
            extra = {"Content-Disposition": f'inline; filename="{parts[1]}_{parts[2]}_{p.name}"'} if parts[0] == "full" else None
            return self.send(200, p.read_bytes(), ct, extra=extra)
        if len(parts) == 3 and parts[0] == "zip" and vdir(parts[1]) and NAME.match(parts[2]):
            d = vdir(parts[1]); plan, _ = load(d); buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                for n, k in enumerate(plan["kadry"], 1):
                    p = img_path(d, parts[2], k["id"])
                    if p:
                        z.write(p, f"{n:02d}_{k['id']}{p.suffix.lower()}")
            return self.send(200, buf.getvalue(), "application/zip",
                             extra={"Content-Disposition": f'attachment; filename="{parts[1]}_stil_{parts[2]}.zip"'})
        self.send(404, {"error": "нет такой страницы"})

    def do_POST(self):
        u = urlparse(self.path); parts = [p for p in u.path.split("/") if p]
        if u.path == "/api/align_whisper":
            return self.align_whisper()
        if u.path == "/api/cut_youtube":
            return self.cut_youtube()
        if u.path == "/api/bake_motion":
            return self.bake_motion()
        if u.path == "/api/save_draft":
            return self.save_draft()
        if u.path == "/api/audio/tts_preview":
            return self.audio_tts_preview()
        if u.path == "/api/audio/replace_segment":
            return self.audio_replace_segment()
        if u.path == "/api/studio/request-password":
            return self.request_studio_password()
        if u.path == "/api/studio/recover":
            return self.recover_studio()
        if u.path == "/api/submit_pack":
            return self.submit_pack()
        if u.path == "/studio-v11/api/submit-pack":
            return self.submit_pack(generators=True)
        if u.path in {"/studio-v11/api/render-map", "/studio-v11/api/cut-youtube", "/studio-v11/api/render-motion"}:
            return self.render_map(parts[-1])
        if u.path == "/studio-v11/api/align-audio":
            return self.align_audio()
        ip = self.headers.get("X-Forwarded-For", "")
        if u.path == "/api/login":
            try:
                password = json.loads(self.body(limit=8192) or b"{}").get("password", "")
            except (ValueError, AttributeError):
                return self.send(400, {"error": "Не удалось прочитать пароль."})
            recovery_id = self.cookie_value("rk_recovery")
            if studio_login.redeem_password(recovery_id, password):
                FAILS.pop(ip, None)
                return self.send(200, {"ok": True}, cookie=make_token(),
                                 extra={"Set-Cookie": "rk_recovery=; Max-Age=0; Path=/api/login; HttpOnly; Secure; SameSite=Strict"},
                                 cache="private, no-store")
            if FAILS.get(ip, 0) >= 10:
                return self.send(429, {"error": "много попыток, попробуй через час"})
            try:
                ok = pw_ok(password)
            except Exception:
                ok = False
            if ok:
                return self.send(200, {"ok": True}, cookie=make_token())
            FAILS[ip] = FAILS.get(ip, 0) + 1
            return self.send(403, {"error": "неверный пароль"})
        if not self.authed():
            return self.send(401, {"error": "нужен вход"})
        try:
            # загрузка картинки: /api/upload/<выпуск>/<стиль>/<кадр>, тело — сам файл
            if len(parts) == 5 and parts[:2] == ["api", "upload"] and vdir(parts[2]) and NAME.match(parts[3]) and NAME.match(parts[4]):
                d = vdir(parts[2]); plan, _ = load(d)
                if parts[3] not in {s["id"] for s in plan["stili"]} or parts[4] not in {k["id"] for k in plan["kadry"]}:
                    return self.send(400, {"error": "нет такого стиля или кадра"})
                ext = EXT.get((self.headers.get("Content-Type") or "").split(";")[0].strip())
                if not ext:
                    return self.send(400, {"error": "нужна картинка PNG, JPG или WEBP"})
                data = self.body(40 << 20)
                if len(data) < 1000:
                    return self.send(400, {"error": "пустой файл"})
                folder = d / "ai" / parts[3]; folder.mkdir(parents=True, exist_ok=True)
                with LOCK:
                    old = img_path(d, parts[3], parts[4])
                    if old:  # прежнюю версию не теряем
                        (folder / ".staroe").mkdir(exist_ok=True)
                        old.replace(folder / ".staroe" / f"{old.stem}_{int(time.time())}{old.suffix}")
                    (folder / (parts[4] + ext)).write_bytes(data)
                return self.send(200, {"ok": True})
            # отметки: /api/sostoyanie/<выпуск>
            if len(parts) == 3 and parts[:2] == ["api", "sostoyanie"] and vdir(parts[2]):
                d = vdir(parts[2]); b = json.loads(self.body() or b"{}")
                with LOCK:
                    plan, st = load(d)
                    if b.get("op") == "stil":
                        if b.get("id") not in {s["id"] for s in plan["stili"]}:
                            return self.send(400, {"error": "нет такого стиля"})
                        st["vybran_stil"] = b["id"]; st["vybran_kogda"] = now()
                    elif b.get("op") == "kadr":
                        k = next((k for k in plan["kadry"] if k["id"] == b.get("id")), None)
                        if not k:
                            return self.send(400, {"error": "нет такого кадра"})
                        z = st["kadry"].setdefault(k["id"], {})
                        for f in ("status", "komment", "prompt"):
                            if f in b:
                                val = str(b[f]).strip()[:4000]
                                if f == "prompt" and val == k["prompt"]:
                                    val = ""
                                if val:
                                    z[f] = val
                                else:
                                    z.pop(f, None)
                        z["kogda"] = now()
                        if set(z) == {"kogda"}:
                            st["kadry"].pop(k["id"])
                    elif b.get("op") == "stil_komment":
                        st["stili"][b.get("id", "")] = {"komment": str(b.get("komment", ""))[:2000], "kogda": now()}
                    else:
                        return self.send(400, {"error": "неизвестная операция"})
                    save_state(d, st)
                    write_seriya(d, plan, st)
                return self.send(200, api_view(parts[2]))
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        self.send(404, {"error": "нет такого действия"})


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "ssylka":
        print(vhod_ssylka()); sys.exit()
    if len(sys.argv) == 2 and sys.argv[1] == "studio-token":
        print(studio_token()); sys.exit()
    ThreadingHTTPServer(("127.0.0.1", 8100), H).serve_forever()
