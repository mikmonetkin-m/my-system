"""Smagin Lab. Python >= 3.10 + system cryptography. Mobile Mission Control gateway."""
import hashlib, hmac, json, os, sys, time, urllib.request, urllib.parse, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sqlite3
import fcntl
import uuid
import stat
import base64
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import coordinator
from contextlib import closing
from datetime import datetime, timezone

MAX_AUDIO = 32 * 1024 * 1024
TOKEN = os.environ['BOT_TOKEN'].strip()
OWNER = int(os.environ['OWNER_ID'])
assert OWNER > 0 and TOKEN
BASE = 'https://pult.smaginlab.ru/'
EXPECTED_BOT = 'smaginlab_pult_bot'
HERE = Path(__file__).resolve().parent
HOOKS_DIR = Path(os.environ.get('REELS_HOOKS_DIR', '/var/lib/reels-hooks'))
REELS_FACTORY = Path('/root/Claude/agents/video/reels_factory')
sys.path.append(str(HOOKS_DIR if (HOOKS_DIR / 'hook_queue.py').is_file() else REELS_FACTORY))
from hook_standard import RULES, HOOK_MIN, HOOK_MAX, validate_hook_fields
from hook_queue import DEFAULT_CTA_SCREEN, HIGHLIGHT_BANNED_RE, hooks_lock, import_candidates, save_json_shared, validate_cta_screen

HOOKS_POST_PATHS = ('/api/hooks', '/api/hooks/generate', '/api/hooks/approve', '/api/hooks/reject', '/api/hooks/build-batch')
HOOKS_IMPORT_PATH = '/api/hooks/import'
MAX_HOOKS_IMPORT = 1024 * 1024

# @germes_prod11_bot is the owner's existing WebApp entry point. Validate its
# Telegram signature without sharing/changing either bot's secret token.
# https://core.telegram.org/bots/webapps#validating-data-for-third-party-use
WEBAPP_BOT_ID = 9090068735
TELEGRAM_PUBLIC_KEY = bytes.fromhex('e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d')


def allowed(raw):
    try:
        pairs = urllib.parse.parse_qsl(raw, keep_blank_values=True, strict_parsing=True, max_num_fields=40)
        data = dict(pairs)
        if len(data) != len(pairs):
            return False
        received = data.pop('hash')
        body = '\n'.join(f'{k}={data[k]}' for k in sorted(data))
        key = hmac.digest(b'WebAppData', TOKEN.encode(), 'sha256')
        if not hmac.compare_digest(received, hmac.new(key, body.encode(), 'sha256').hexdigest()):
            signature = data.pop('signature')
            signature = base64.b64decode(signature + '=' * (-len(signature) % 4), altchars=b'-_', validate=True)
            body = f'{WEBAPP_BOT_ID}:WebAppData\n' + '\n'.join(f'{k}={data[k]}' for k in sorted(data))
            Ed25519PublicKey.from_public_bytes(TELEGRAM_PUBLIC_KEY).verify(signature, body.encode())
        return -30 <= time.time() - int(data['auth_date']) <= 300 and json.loads(data['user'])['id'] == OWNER
    except (TypeError, KeyError, ValueError, RecursionError, InvalidSignature):
        return False


def disk():
    total, used, free = shutil.disk_usage('/')
    unit = 1024 ** 3
    return dict(
        pct=round(used * 100 / (used + free), 1),
        used=round(used / unit, 2),
        free=round(free / unit, 2),
        total=round(total / unit, 2),
    )


def tasks():
    rows = json.loads(Path(os.environ['TASKS_JSON']).read_text(encoding='utf-8'))
    if not isinstance(rows, list):
        raise ValueError()
    clean = []
    seen = set()
    for r in rows:
        t = {k: r[k] for k in ('id', 'name', 'owner', 'status', 'next')}
        if not all(isinstance(s, str) for s in t.values()) or not t['id'] or t['id'] in seen:
            raise ValueError()
        for opt in ('project', 'acceptance', 'note'):
            val = r.get(opt)
            if isinstance(val, str) and val:
                t[opt] = val[:700]
        reels = r.get('reels')
        if isinstance(reels, dict):
            clean_reels = {}
            for rk in ('product', 'theme', 'mode', 'codeword'):
                rv = reels.get(rk)
                if isinstance(rv, str) and rv.strip():
                    clean_reels[rk] = rv.strip()[:500]
            rc = reels.get('count')
            if isinstance(rc, int) and 1 <= rc <= 100:
                clean_reels['count'] = rc
            if clean_reels:
                t['reels'] = clean_reels
        audio = r.get('audio')
        if (
            isinstance(audio, dict)
            and isinstance(audio.get('sha256'), str)
            and re.fullmatch(r'[0-9a-f]{64}', audio['sha256'])
            and isinstance(audio.get('label'), str)
            and os.environ.get('REVIEW_MEDIA_DIR')
        ):
            t['audio'] = {'sha256': audio['sha256'], 'label': audio['label'][:140]}
        seen.add(t['id'])
        clean.append(t)
    return clean


def review_journal():
    db = sqlite3.connect(Path(os.environ['STATE_DIR']) / 'reviews.sqlite3')
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (
            task_id TEXT NOT NULL, audio_sha256 TEXT NOT NULL, owner_id INTEGER NOT NULL,
            decision TEXT NOT NULL, comment TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY (task_id, audio_sha256)
        )""")
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def record_review(task_id, audio_id, decision, comment):
    with closing(review_journal()) as db, db:
        inserted = db.execute(
            'INSERT OR IGNORE INTO reviews VALUES (?, ?, ?, ?, ?, ?)',
            (task_id, audio_id, OWNER, decision, comment, datetime.now(timezone.utc).isoformat()),
        )
        if inserted.rowcount == 1:
            return True
        previous = db.execute(
            'SELECT decision, comment FROM reviews WHERE task_id=? AND audio_sha256=?',
            (task_id, audio_id),
        ).fetchone()
        return previous == (decision, comment)


def review_export():
    with closing(review_journal()) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute('SELECT * FROM reviews ORDER BY created_at')]


def is_pilot_task(task):
    return coordinator.is_reels_task(task)


def overview_tasks():
    rows = tasks()
    for task in rows:
        if is_pilot_task(task):
            task['isPilot'] = True
            task['reels'] = coordinator.extract_reels_params(task)
    if not os.environ.get('REVIEW_MEDIA_DIR'):
        return rows
    with closing(review_journal()) as db:
        for task in rows:
            if 'audio' not in task:
                continue
            saved = db.execute(
                'SELECT decision, comment FROM reviews WHERE task_id=? AND audio_sha256=? AND owner_id=?',
                (task['id'], task['audio']['sha256'], OWNER),
            ).fetchone()
            if saved:
                task['savedReview'] = {'decision': saved[0], 'comment': saved[1]}
    return rows


def _hooks_dir():
    if HOOKS_DIR.is_dir():
        return HOOKS_DIR
    return REELS_FACTORY


def _read_hooks_list(name):
    path = _hooks_dir() / name
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    return data if isinstance(data, list) else []


def _write_hooks_list(name, rows):
    save_json_shared(_hooks_dir() / name, rows)


def hooks_snapshot(owner):
    approved = _read_hooks_list('approved_hooks.json')
    candidates = _read_hooks_list('candidate_hooks.json')
    rejected = _read_hooks_list('rejected_hooks.json')
    free_sm = sum(1 for r in approved if r.get('mode') == 'СМЫСЛЫ' and not r.get('used') and not validate_hook_fields(r))
    free_tech = sum(1 for r in approved if r.get('mode') == 'ТЕХНИЧКА' and not r.get('used') and not validate_hook_fields(r))
    jobs = coordinator.list_hook_jobs(owner) if os.environ.get('PULT_QUEUE_DIR') else []
    batch_jobs = coordinator.list_batch_jobs(owner) if os.environ.get('PULT_QUEUE_DIR') else []
    return {
        'rules': RULES,
        'stats': {
            'approved_free_smysly': free_sm,
            'approved_free_technichka': free_tech,
            'approved_total_free': free_sm + free_tech,
            'candidates_count': len(candidates),
            'rejected_count': len(rejected),
        },
        'candidates': candidates,
        'jobs': jobs,
        'batch_jobs': batch_jobs,
    }


def build_batch_request(owner, request):
    preset = str(request.get('preset') or '').strip()
    presets = {
        'smysly_7': ('7 СМЫСЛЫ', [{'mode': 'СМЫСЛЫ', 'count': 7}]),
        'technichka_7': ('7 ТЕХНИЧКА', [{'mode': 'ТЕХНИЧКА', 'count': 7}]),
        'mix_15': ('15 (10 СМЫСЛЫ + 5 ТЕХНИЧКА)', [{'mode': 'СМЫСЛЫ', 'count': 10}, {'mode': 'ТЕХНИЧКА', 'count': 5}]),
    }
    if preset:
        if preset not in presets:
            raise ValueError('Неизвестный пресет сборки.')
        label, spec = presets[preset]
    else:
        mode = str(request.get('mode') or '').strip().upper()
        if mode not in ('СМЫСЛЫ', 'ТЕХНИЧКА'):
            raise ValueError('Укажи preset или корректный mode (СМЫСЛЫ / ТЕХНИЧКА).')
        try:
            count = int(request.get('count'))
        except (TypeError, ValueError):
            raise ValueError('Некорректное количество роликов (count).')
        if not 1 <= count <= 50:
            raise ValueError('Количество роликов должно быть от 1 до 50.')
        preset = ('smysly_' if mode == 'СМЫСЛЫ' else 'technichka_') + str(count)
        label = f'{count} {mode}'
        spec = [{'mode': mode, 'count': count}]

    with hooks_lock(_hooks_dir()):
        approved = _read_hooks_list('approved_hooks.json')
    free_sm = sum(1 for r in approved if r.get('mode') == 'СМЫСЛЫ' and not r.get('used') and not validate_hook_fields(r))
    free_tech = sum(1 for r in approved if r.get('mode') == 'ТЕХНИЧКА' and not r.get('used') and not validate_hook_fields(r))
    avail = {'СМЫСЛЫ': free_sm, 'ТЕХНИЧКА': free_tech}

    short = [f'нужно {s["count"]} {s["mode"]}, свободно {avail[s["mode"]]}' for s in spec if avail[s['mode']] < s['count']]
    if short:
        raise ValueError('Недостаточно свободных хуков: ' + '; '.join(short) + '. Одобрите или импортируйте хуки.')

    job_id = uuid.uuid4().hex
    job = coordinator.enqueue_batch_job(owner, job_id, preset, label, spec)
    return {'job': job, **hooks_snapshot(owner)}


def approve_candidate(owner, cid, hook_text, highlight_text, cta_text=''):
    hook_text = str(hook_text or '').strip()
    highlight_text = str(highlight_text or '').strip()
    cta_text = str(cta_text or DEFAULT_CTA_SCREEN).strip() or DEFAULT_CTA_SCREEN
    words = len(hook_text.split())
    if not HOOK_MIN <= words <= HOOK_MAX:
        raise ValueError(f'Длина hook_screen: {HOOK_MIN}–{HOOK_MAX} слов (сейчас {words}).')
    if not highlight_text:
        raise ValueError('Заполни поле highlight (2–4 слова).')
    if hook_text.count(highlight_text) != 1:
        raise ValueError('highlight должен входить в текст хука ровно 1 раз.')
    if hook_text.startswith(highlight_text):
        raise ValueError('highlight не должен стоять в самом начале предложения.')
    if re.match(r"^[.,!?:;—\-«»\"'\s]|[.,!?:;—\-«»\"'\s]$", highlight_text):
        raise ValueError('highlight не должен содержать знаков препинания по краям.')
    hw = len(highlight_text.split())
    if not RULES["highlight_min_words"] <= hw <= RULES["highlight_max_words"]:
        raise ValueError(f'highlight должен быть 2–4 слова (сейчас {hw}).')
    if HIGHLIGHT_BANNED_RE.search(highlight_text):
        raise ValueError('Запрещено подсвечивать безликие штампы вроде «первые оплаты» или «начать с нуля».')
    cta_err = validate_cta_screen(cta_text)
    if cta_err:
        raise ValueError(cta_err)

    standard_errors = validate_hook_fields({'hook_screen': hook_text, 'highlight': highlight_text, 'cta_screen': cta_text})
    if standard_errors:
        raise ValueError('; '.join(standard_errors))

    with hooks_lock(_hooks_dir()):
        candidates = _read_hooks_list('candidate_hooks.json')
        idx = next((i for i, r in enumerate(candidates) if int(r.get('id', -1)) == cid), None)
        if idx is None:
            return None
        cand = candidates.pop(idx)
        approved = _read_hooks_list('approved_hooks.json')
        next_id = max((int(r.get('id', 0)) for r in approved), default=0) + 1
        row = {
            'id': next_id,
            'candidate_id': cid,
            'mode': str(cand.get('mode') or 'СМЫСЛЫ'),
            'hook_screen': hook_text,
            'hook': hook_text,
            'highlight': highlight_text,
            'cta_screen': cta_text,
            'used': False,
        }
        for opt in ('angle', 'stream'):
            if isinstance(cand.get(opt), str) and cand[opt].strip():
                row[opt] = cand[opt].strip()
        approved.append(row)
        _write_hooks_list('approved_hooks.json', approved)
        _write_hooks_list('candidate_hooks.json', candidates)
    return {'approved_id': next_id, **hooks_snapshot(owner)}


def reject_candidate(owner, cid, hook_text=None, highlight_text=None):
    with hooks_lock(_hooks_dir()):
        candidates = _read_hooks_list('candidate_hooks.json')
        idx = next((i for i, r in enumerate(candidates) if int(r.get('id', -1)) == cid), None)
        if idx is None:
            return None
        cand = candidates.pop(idx)
        rejected = _read_hooks_list('rejected_hooks.json')
        rejected.append({
            'id': cand.get('id'),
            'mode': cand.get('mode', 'СМЫСЛЫ'),
            'hook': str(hook_text if hook_text is not None else cand.get('hook', '')).strip(),
            'highlight': str(highlight_text if highlight_text is not None else cand.get('highlight', '')).strip(),
            'created_at': cand.get('created_at', ''),
            'rejected_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        })
        _write_hooks_list('rejected_hooks.json', rejected)
        _write_hooks_list('candidate_hooks.json', candidates)
    return {'rejected_id': cid, **hooks_snapshot(owner)}


def audio_bytes(audio_id):
    path = Path(os.environ['REVIEW_MEDIA_DIR']) / (audio_id + '.mp3')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_AUDIO:
            raise OSError('Invalid review file')
        data = file.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO or hashlib.sha256(data).hexdigest() != audio_id:
        raise OSError('Review file changed')
    return data


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, content=b'', typ='text/plain'):
        self.send_response(code)
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Type', typ if typ == 'audio/mpeg' else typ + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def reply_error(self, code, message):
        body = json.dumps({'error': message}, ensure_ascii=False).encode()
        return self.reply(code, body, 'application/json')

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == '/':
            return self.reply(200, (HERE / 'index.html').read_bytes(), 'text/html')
        if parsed.path == '/api/hooks':
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            auth = self.headers.get('X-Telegram-Init-Data', '')
            if not auth:
                ah = self.headers.get('Authorization', '')
                if ah.lower().startswith('tma '):
                    auth = ah[4:].strip()
            if not auth and 'initData' in qs:
                auth = qs['initData'][0]
            if not allowed(auth):
                return self.reply(403)
            try:
                return self.reply(200, json.dumps(hooks_snapshot(OWNER), ensure_ascii=False).encode(), 'application/json')
            except (OSError, ValueError, sqlite3.Error):
                return self.reply(503)
        if parsed.path == '/api/questions':
            if not os.environ.get('PULT_QUEUE_DIR'):
                return self.reply(503)
            qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            auth = self.headers.get('X-Telegram-Init-Data', '')
            if not auth:
                ah = self.headers.get('Authorization', '')
                if ah.lower().startswith('tma '):
                    auth = ah[4:].strip()
            if not auth and 'initData' in qs:
                auth = qs['initData'][0]
            if not allowed(auth):
                return self.reply(403)
            task_id = (qs.get('task') or [''])[0]
            if not task_id or not coordinator.TASK_ID.fullmatch(task_id):
                return self.reply(400)
            try:
                if not any(t['id'] == task_id for t in tasks()):
                    return self.reply(404)
                result = coordinator.list_questions(OWNER, task_id)
            except ValueError:
                return self.reply(400)
            except (OSError, sqlite3.Error, KeyError, TypeError):
                return self.reply(503)
            return self.reply(200, json.dumps(result, ensure_ascii=False).encode(), 'application/json')
        return self.reply(404)

    def do_POST(self):
        if self.path not in (*HOOKS_POST_PATHS, HOOKS_IMPORT_PATH, '/api/overview', '/api/audio', '/api/review',
                             '/api/questions', '/api/question', '/api/actions'):
            return self.reply(404)
        length = self.headers.get('Content-Length', '')
        limit = MAX_HOOKS_IMPORT if self.path == HOOKS_IMPORT_PATH else 16384
        if not length.isascii() or not length.isdecimal() or len(length) > len(str(limit)) or not 1 <= int(length) <= limit:
            if self.path == HOOKS_IMPORT_PATH:
                return self.reply_error(400, 'Нужен JSON-массив размером до 1 МБ.')
            return self.reply(400)
        body = self.rfile.read(int(length))
        if self.path == HOOKS_IMPORT_PATH:
            return self.handle_hooks_import(body)
        raw = body.decode('utf8', 'replace')
        if self.path in HOOKS_POST_PATHS:
            return self.handle_hooks_post(raw)
        if self.path in ('/api/questions', '/api/question', '/api/actions'):
            return self.handle_queue_post(raw)
        if self.path == '/api/overview':
            if not allowed(raw):
                return self.reply(403)
            try:
                result = json.dumps(dict(tasks=overview_tasks(), disk=disk())).encode()
            except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
                return self.reply(503)
            return self.reply(200, result, 'application/json')

        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                return self.reply(400)
        except (ValueError, TypeError):
            return self.reply(400)
        auth = request.get('initData')
        if not isinstance(auth, str) or not allowed(auth):
            return self.reply(403)
        task_id = request.get('task')
        if not isinstance(task_id, str):
            return self.reply(400)
        try:
            task = next((t for t in tasks() if t['id'] == task_id), None)
        except (OSError, ValueError, KeyError, TypeError):
            return self.reply(503)
        if task is None:
            return self.reply(404)

        audio_id = request.get('audio')
        if self.path == '/api/audio':
            if not isinstance(audio_id, str) or 'audio' not in task or task['audio']['sha256'] != audio_id:
                return self.reply(409)
            try:
                return self.reply(200, audio_bytes(audio_id), 'audio/mpeg')
            except OSError:
                return self.reply(404)

        # POST /api/review -> works for any existing task (audio optional)
        if not os.environ.get('PULT_QUEUE_DIR'):
            return self.reply(503)
        decision = request.get('decision')
        comment = request.get('comment', '')
        action_id = request.get('id', '')
        if (
            decision not in coordinator.DECISIONS
            or not isinstance(comment, str)
            or len(comment) > 2000
            or (decision == 'revise' and not comment.strip())
            or not isinstance(action_id, str)
        ):
            return self.reply_error(400, 'Некорректные параметры действия.')

        engine = ''
        reels_params = None
        if decision in coordinator.PILOT_DECISIONS:
            if not is_pilot_task(task):
                return self.reply_error(400, 'Запуск ролей доступен только для Reels-карточки.')
            raw_engine = request.get('engine', coordinator.PILOT_ENGINE)
            if not isinstance(raw_engine, str) or raw_engine.strip().lower() not in coordinator.PILOT_ENGINES:
                return self.reply_error(400, 'Недопустимый движок. Используй codex или hermes.')
            engine = raw_engine.strip().lower()
            reels_params = coordinator.extract_reels_params(task, request)
            val_err = coordinator.validate_reels_params(reels_params)
            if val_err:
                return self.reply_error(400, val_err)

        if audio_id is not None:
            if not isinstance(audio_id, str) or 'audio' not in task or task['audio']['sha256'] != audio_id:
                return self.reply(409)
            try:
                audio_bytes(audio_id)
            except OSError:
                return self.reply(409)
            if decision in ('approve', 'revise'):
                try:
                    record_review(task_id, audio_id, decision, comment.strip())
                except (sqlite3.Error, OSError, KeyError):
                    return self.reply(503)

        try:
            queued = coordinator.enqueue_action(
                OWNER, task_id, action_id, decision, comment, audio_id or '',
                engine=engine, params=reels_params,
            )
            if queued is None:
                return self.reply(409)
        except ValueError as exc:
            return self.reply_error(400, str(exc))
        except (sqlite3.Error, OSError, KeyError):
            return self.reply(503)
        return self.reply(200, json.dumps(queued, ensure_ascii=False).encode(), 'application/json')

    def handle_hooks_import(self, body):
        try:
            payload = json.loads(body.decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError, RecursionError):
            return self.reply_error(400, 'Некорректный JSON.')
        auth = self.headers.get('X-Telegram-Init-Data', '')
        default_mode = 'СМЫСЛЫ'
        if isinstance(payload, dict):
            auth = payload.get('initData') if isinstance(payload.get('initData'), str) else auth
            if isinstance(payload.get('mode'), str) and payload['mode'].strip().upper() in ('СМЫСЛЫ', 'ТЕХНИЧКА'):
                default_mode = payload['mode'].strip().upper()
            items = payload.get('items') if isinstance(payload.get('items'), list) else payload.get('hooks')
        elif isinstance(payload, list):
            items = payload
        else:
            items = None
        if not isinstance(auth, str) or not allowed(auth):
            return self.reply(403)
        if not isinstance(items, list) or not items:
            return self.reply_error(400, 'Ожидается непустой JSON-массив кандидатов.')
        norm_items = []
        for it in items:
            if isinstance(it, dict):
                row = dict(it)
                if not row.get('mode'):
                    row['mode'] = default_mode
                if 'hook_screen' not in row:
                    row['hook_screen'] = row.get('hook') or row.get('text', '')
                if 'hook' not in row:
                    row['hook'] = row['hook_screen']
                if 'highlight' not in row and 'accent' in row:
                    row['highlight'] = row['accent']
                norm_items.append(row)
            else:
                norm_items.append(it)
        try:
            added = import_candidates(_hooks_dir(), norm_items)
            snap = hooks_snapshot(OWNER)
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            return self.reply_error(503, 'Не удалось обновить очередь хуков. Повтори запрос.')
        result = {'added': len(added), 'skipped': len(norm_items) - len(added), **snap}
        return self.reply(200, json.dumps(result, ensure_ascii=False).encode(), 'application/json')

    def handle_hooks_post(self, raw):
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                return self.reply(400)
        except (ValueError, TypeError):
            return self.reply(400)
        auth = request.get('initData')
        if not isinstance(auth, str) or not allowed(auth):
            return self.reply(403)
        if self.path == '/api/hooks':
            try:
                return self.reply(200, json.dumps(hooks_snapshot(OWNER), ensure_ascii=False).encode(), 'application/json')
            except (OSError, ValueError, sqlite3.Error):
                return self.reply(503)
        if self.path == '/api/hooks/generate':
            return self.reply_error(410, 'ИИ-генерация хуков на сервере отключена. Используйте импорт JSON.')
        if self.path == '/api/hooks/build-batch':
            if not os.environ.get('PULT_QUEUE_DIR'):
                return self.reply(503)
            try:
                res = build_batch_request(OWNER, request)
                return self.reply(200, json.dumps(res, ensure_ascii=False).encode(), 'application/json')
            except ValueError as exc:
                return self.reply_error(400, str(exc))
            except (OSError, sqlite3.Error):
                return self.reply(503)
        try:
            cid = int(request.get('id'))
        except (TypeError, ValueError):
            return self.reply_error(400, 'Некорректный id кандидата.')
        if self.path == '/api/hooks/approve':
            try:
                res = approve_candidate(OWNER, cid, request.get('hook_screen') or request.get('hook', ''), request.get('highlight', ''), request.get('cta_screen', ''))
                if res is None:
                    return self.reply(409)
                return self.reply(200, json.dumps(res, ensure_ascii=False).encode(), 'application/json')
            except ValueError as exc:
                return self.reply_error(400, str(exc))
            except (OSError, sqlite3.Error):
                return self.reply(503)
        if self.path == '/api/hooks/reject':
            try:
                res = reject_candidate(OWNER, cid, request.get('hook'), request.get('highlight'))
                if res is None:
                    return self.reply(409)
                return self.reply(200, json.dumps(res, ensure_ascii=False).encode(), 'application/json')
            except (OSError, sqlite3.Error):
                return self.reply(503)
        return self.reply(404)

    def handle_queue_post(self, raw):
        if not os.environ.get('PULT_QUEUE_DIR'):
            return self.reply(503)
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                return self.reply(400)
        except (ValueError, TypeError):
            return self.reply(400)
        auth = request.get('initData')
        if not isinstance(auth, str) or not allowed(auth):
            return self.reply(403)
        task_id = request.get('task')
        if not isinstance(task_id, str):
            return self.reply(400)
        try:
            if not any(task['id'] == task_id for task in tasks()):
                return self.reply(404)
            if self.path == '/api/questions':
                result = coordinator.list_questions(OWNER, task_id)
            elif self.path == '/api/actions':
                result = coordinator.list_actions(OWNER, task_id)
            else:
                result = coordinator.enqueue(
                    OWNER, task_id, request.get('id'), request.get('engine'), request.get('question')
                )
                if result is None:
                    return self.reply(409)
        except ValueError:
            return self.reply(400)
        except (OSError, sqlite3.Error, KeyError, TypeError):
            return self.reply(503)
        return self.reply(200, json.dumps(result, ensure_ascii=False).encode(), 'application/json')


def telegram_call(method, payload, failure):
    req = urllib.request.Request(
        'https://api.telegram.org/bot' + TOKEN + '/' + method,
        data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as result:
            response = json.load(result)
            if not response.get('ok'):
                raise ValueError()
            return response.get('result')
    except (OSError, ValueError):
        raise SystemExit(failure) from None


def send(text, task=None):
    url = BASE + ('?' + urllib.parse.urlencode({'task': task}) if task else '')
    button = {'text': 'Открыть задачу' if task else 'Открыть пульт', 'web_app': {'url': url}}
    telegram_call(
        'sendMessage',
        {'chat_id': OWNER, 'text': text, 'reply_markup': {'inline_keyboard': [[button]]}},
        'Доставка не подтверждена. Проверить чат перед повтором.',
    )


def check_bot():
    bot = telegram_call('getMe', {}, 'Telegram не подтвердил токен бота.')
    if not isinstance(bot, dict) or bot.get('username', '').lower() != EXPECTED_BOT:
        raise SystemExit('Токен должен принадлежать @' + EXPECTED_BOT + '.')


def set_menu():
    check_bot()
    telegram_call(
        'setChatMenuButton',
        {'chat_id': OWNER, 'menu_button': {
            'type': 'web_app', 'text': 'Открыть пульт', 'web_app': {'url': BASE},
        }},
        'Telegram не подтвердил настройку. Проверить меню бота.',
    )


def check_disk():
    import fcntl
    d = disk()
    stage = 2 if d['pct'] >= 90 or d['free'] < 8 else 1 if d['pct'] >= 85 else 0
    f = Path(os.environ['STATE_DIR']) / 'disk-level'
    with f.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prev = int(f.read_text()) if f.exists() else 0
        if stage == prev or (prev and not stage and (d['pct'] >= 82 or d['free'] < 9)):
            return
        if stage > prev or not stage:
            label = ['Место снова в норме', 'Мало места', 'Критически мало места'][stage]
            send(f"{label} · Ubuntu\nДиск занят на {d['pct']}%. Свободно {d['free']} ГиБ.")
        tmp = f.with_suffix('.tmp')
        tmp.write_text(str(stage))
        tmp.replace(f)


if __name__ == '__main__':
    cmd = sys.argv[1:]
    if cmd == ['serve']:
        ThreadingHTTPServer(('127.0.0.1', 19131), Handler).serve_forever()
    elif cmd == ['disk']:
        check_disk()
    elif cmd == ['questions-run-once']:
        coordinator.run_once(OWNER)
    elif cmd == ['reviews-export']:
        print(json.dumps(review_export(), ensure_ascii=False))
    elif cmd == ['open']:
        send('Smagin Lab · Личный пульт')
    elif cmd == ['menu']:
        set_menu()
    elif cmd == ['check-bot']:
        check_bot()
        print('@' + EXPECTED_BOT)
    elif len(cmd) == 2 and cmd[0] == 'notify':
        t = next((x for x in tasks() if x['id'] == cmd[1]), None)
        if not t:
            raise SystemExit('Задача не найдена')
        label = {'review': 'Нужна проверка', 'failed': 'Ошибка', 'blocked': 'Задача заблокирована', 'done': 'Задача завершена'}.get(t['status'], 'Статус изменился')
        send(label + ' · ' + t['name'][:180], t['id'])
    else:
        raise SystemExit('serve | disk | open | check-bot | menu | notify ID | reviews-export | questions-run-once')
