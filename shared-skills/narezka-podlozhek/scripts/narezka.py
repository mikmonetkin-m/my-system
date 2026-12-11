#!/usr/bin/env python3
"""Нарезалка подложек (с лицом или без): N исходников -> 100+ уникальных роликов по 5 с.

Параметры по умолчанию — в ../config.json (единственное место). Флаги ниже
перекрывают их только на этот прогон.

Каждый вариант: своё окно по времени (шаг 0,5 с по всему исходнику), свой
статичный кроп со сдвигом кадра (без наезда — правило Михаила), лёгкая правка
скорости/цвета/шума, без звука и метаданных. Короткий исходник (< 5 с)
замедляется до 5 с (3 с -> 0,6x).

  python3 narezka.py --yandex                     # из «Подложки/входящие» -> «Подложки/готовые/<серия>»
  python3 narezka.py папка_или_файлы... --upload  # локальные исходники
  python3 narezka.py --yandex --limit 6 --no-upload   # пробный прогон

Имена: BG-ГГГГ-ММ-ДД-СЕРИЯ-S01-V01.mp4 (дата по Москве, S — исходник, V — вариант).
"""
import argparse, json, math, random, shutil, subprocess, sys, urllib.parse, urllib.request, uuid, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SKILL = Path(__file__).resolve().parent.parent
CFG = json.loads((SKILL / 'config.json').read_text())
YA = CFG['yandex']
RCLONE = YA['rclone']
VIDEO_EXT = {'.mp4', '.mov', '.m4v', '.mkv', '.webm', '.avi'}


def ya(path):
    return f"{YA['remote']}:{YA['root']}/{path}"


def ya_link(path):
    return 'https://disk.yandex.ru/client/disk/' + urllib.parse.quote(f"{YA['root']}/{path}")


def probe_duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                       capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def collect(inputs):
    files = []
    for p in map(Path, inputs):
        if p.is_dir():
            files += sorted(f for f in p.rglob('*') if f.suffix.lower() in VIDEO_EXT)
        elif p.suffix.lower() in VIDEO_EXT:
            files.append(p)
    return files


def is_ai(path):
    """ИИ-ролик (Veo/Gemini и др.): в файле есть C2PA-метка «trainedAlgorithmicMedia». У записей с телефона её нет."""
    size = path.stat().st_size
    with open(path, 'rb') as f:
        head = f.read(8_000_000)
        f.seek(max(0, size - 8_000_000))
        tail = f.read()
    return any(m in (head + tail).lower() for m in [m.lower().encode() for m in CFG['watermark']['markers']])


def spread_starts(dur, length, n, step):
    """n стартов окна длиной length, равномерно по всему исходнику, кратно step."""
    last = math.floor(max(0.0, dur - length) / step + 1e-6)
    if last == 0:
        return [0.0] * n
    idx = [round(i * last / max(1, n - 1)) for i in range(n)] if n <= last + 1 else [i % (last + 1) for i in range(n)]
    return [i * step for i in idx]


def uni(rng, pair, nd=4):
    return round(rng.uniform(*pair), nd)


def eye_profiles(files, out_json):
    """Профиль закрытия глаз по кадрам для каждого исходника (glaza.py через uv + mediapipe)."""
    e = CFG['eyes']
    cmd = ['uv', 'run', '--no-project', '--python', '3.12', '--with', 'mediapipe', '--with', 'opencv-python-headless',
           'python', str(SKILL / 'scripts' / 'glaza.py'), '--model', e['model'], '--out', str(out_json)] + [str(f) for f in files]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print('  ВНИМАНИЕ: проверка глаз не запустилась, режу без неё:', r.stderr.strip().splitlines()[-1:], flush=True)
        return {}
    return json.loads(Path(out_json).read_text())


class Eyes:
    """Где в исходнике глаза закрыты (моргание/веки). Порог относительный: выше обычного уровня ролика."""

    def __init__(self, prof):
        e = CFG['eyes']
        self.t, c = prof['t'], prof['closed']
        face = sorted(x for x in c if x >= 0)
        base = face[len(face) // 2] if face else 0
        thr = max(e['blink_min'], base + e['blink_over_median']) - e['start_margin']  # запас: веки должны успеть открыться
        self.bad = [x >= thr for x in c]

    def clean(self, start, span):
        pre = CFG['eyes']['pre_roll_sec']  # не стартовать сразу после моргания, пока веки открываются
        return not any(b for t, b in zip(self.t, self.bad) if start - pre <= t <= start + span)

    def frames(self):
        return self.t


def fix_start(eyes, start, take, speed, dur, L):
    """Сдвинуть старт к ближайшему моменту, где первые доли секунды глаза открыты.
    Возвращает (start, take, speed, ok). Длина на выходе остаётся L: при нехватке хвоста ролик чуть замедляется."""
    e = CFG['eyes']
    span = e['start_window_sec'] * speed
    if eyes.clean(start, span):
        return start, take, speed, True
    want = take  # сколько исходника хотели взять
    cands = sorted((t for t in eyes.frames() if abs(t - start) <= e['max_shift_sec']), key=lambda t: abs(t - start))
    for s2 in cands:
        t2 = min(want, dur - s2)
        sp2 = t2 / L if L else speed
        if L and sp2 < e['min_speed']:
            continue
        if eyes.clean(s2, e['start_window_sec'] * sp2):
            return s2, t2, sp2, True
    return start, take, speed, False


def plan(sources, per, length, seed, flip, eyes=None, ai=()):
    c = CFG['color']
    eyes = eyes or {}
    jobs = []
    for s, (src, dur) in enumerate(sources):
        fixed = length != 'src'
        L = float(length) if fixed else None
        starts = spread_starts(dur, L, per, CFG['window_step_sec']) if fixed else None
        for v in range(per):
            rng = random.Random(f'{seed}-{s}-{v}')
            if fixed:
                if dur < L:                       # короткий: замедлить до L
                    speed, start, take = dur / L, 0.0, dur
                else:
                    speed = uni(rng, CFG['speed_jitter'], 3)
                    start = starts[v]
                    take = min(L * speed, dur - start)
                    speed = take / L               # ровно L секунд на выходе
                out_len = L
            else:                                  # по исходнику, срез 0–1,5 с с краёв
                head, tail = rng.choice([0, .5, 1, 1.5]), rng.choice([0, .5, 1, 1.5])
                if dur - head - tail < 2:
                    head = tail = 0
                start, take, speed = head, dur - head - tail, uni(rng, CFG['speed_jitter'], 3)
                out_len = round(take / speed, 3)
            eyes_ok, shifted = True, 0.0
            if str(src) in eyes:
                s0 = start
                start, take, speed, eyes_ok = fix_start(eyes[str(src)], start, take, speed, dur, L if fixed else None)
                if not fixed:
                    take = min(take, dur - tail - start) if start > s0 else take
                    out_len = round(take / speed, 3)
                shifted = round(start - s0, 3)
            jobs.append({
                's': s, 'v': v, 'src': str(src), 'start': round(start, 3), 'take': round(take, 3),
                'speed': round(speed, 4), 'out_len': out_len, 'eyes_ok': eyes_ok, 'eyes_shift': shifted,
                'zoom': uni(rng, CFG['crop_zoom']),       # статичный кроп, не наезд
                # у ИИ-роликов кроп смещён вверх-влево, чтобы угол с водяным знаком уходил за край
                'x': round(uni(rng, [0, 1], 3) * (CFG['watermark']['ai_max_x'] if str(src) in ai else 1), 3),
                'y': round(uni(rng, [0, 1], 3) * (CFG['watermark']['ai_max_y'] if str(src) in ai else 1), 3),
                'ai': str(src) in ai,
                'hflip': flip and rng.random() < 0.5,
                'brightness': uni(rng, c['brightness']), 'contrast': uni(rng, c['contrast']),
                'saturation': uni(rng, c['saturation']), 'gamma': uni(rng, c['gamma']),
                'hue': uni(rng, c['hue_deg'], 2),
                'noise': rng.randint(*c['noise']), 'crf': rng.randint(*c['crf']),
            })
    return jobs


def render(job, dst, w, h):
    z = job['zoom']
    vf = [f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"]
    if job.get('wm_mask'):                                 # закрасить звёздочки генератора строго по маске
        vf.append(f"removelogo=f={job['wm_mask']}")
    vf += [
        f"crop=iw/{z}:ih/{z}:(iw-iw/{z})*{job['x']}:(ih-ih/{z})*{job['y']}",
        f"scale={w}:{h}:flags=lanczos",
    ]
    if job['hflip']:
        vf.append('hflip')
    vf += [
        f"setpts=(PTS-STARTPTS)/{job['speed']}",
        f"eq=brightness={job['brightness']}:contrast={job['contrast']}:saturation={job['saturation']}:gamma={job['gamma']}",
        f"hue=h={job['hue']}",
        f"noise=alls={job['noise']}:allf=t",
        f"fps={CFG['fps']}", 'format=yuv420p',
    ]
    cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', str(job['start']), '-t', str(job['take'] + 0.2), '-i', job['src'],
           '-map', '0:v:0', '-vf', ','.join(vf), '-t', str(job['out_len']),
           '-map_metadata', '-1', '-map_chapters', '-1', '-dn', '-sn',
           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(job['crf']), '-threads', '2',
           '-bsf:v', 'filter_units=remove_types=6', '-fflags', '+bitexact', '-flags:v', '+bitexact',
           '-metadata', 'creation_time=', '-metadata:s', 'handler_name=', '-metadata:s:v', 'encoder=',
           '-movflags', '+faststart']
    cmd += ['-an'] if not CFG['audio'] else ['-map', '0:a:0?', '-af', f"atempo={job['speed']}", '-c:a', 'aac']
    subprocess.run(cmd + [str(dst)], check=True)
    return dst


def contact_sheet(files, out, cols=12):
    """Лист-превью: кадр с середины каждого варианта, 90 px шириной."""
    tmp = out.parent / '_frames'
    tmp.mkdir(exist_ok=True)
    for i, f in enumerate(files):
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '2', '-i', str(f), '-frames:v', '1',
                        '-vf', 'scale=90:160', str(tmp / f'{i:04d}.jpg')], check=True)
    rows = math.ceil(len(files) / cols)
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-framerate', '1', '-i', str(tmp / '%04d.jpg'),
                    '-vf', f'tile={cols}x{rows}:padding=4:color=white', '-frames:v', '1', str(out)], check=True)
    shutil.rmtree(tmp)


def germes(text, photo=None):
    """Сообщение в чат Гермеса в Telegram (бот из ~/.hermes/.env) — Михаилу на телефон."""
    env = dict(l.split('=', 1) for l in Path(CFG['germes_env']).read_text().splitlines()
               if '=' in l and not l.lstrip().startswith('#'))
    token = env['TELEGRAM_BOT_TOKEN'].strip().strip('"')
    chat = env.get('TELEGRAM_HOME_CHANNEL', '').strip().strip('"') or env['TELEGRAM_ALLOWED_USERS'].split(',')[0].strip()
    if photo:
        subprocess.run(['curl', '-s', '-o', '/dev/null', f'https://api.telegram.org/bot{token}/sendPhoto',
                        '--form-string', f'chat_id={chat}', '--form-string', f'caption={text}', '-F', f'photo=@{photo}'],
                       check=True)
    else:
        data = urllib.parse.urlencode({'chat_id': chat, 'text': text, 'disable_web_page_preview': 'true'}).encode()
        urllib.request.urlopen(f'https://api.telegram.org/bot{token}/sendMessage', data, timeout=30).read()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('inputs', nargs='*', help='файлы или папки с исходниками')
    ap.add_argument('--yandex', nargs='?', const=YA['inbox'], help=f"папка исходников внутри {YA['root']} (по умолчанию «{YA['inbox']}»)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--per', type=int, help='вариантов на исходник')
    g.add_argument('--total', type=int, default=CFG['total'], help=f"сколько подложек всего ({CFG['total']})")
    ap.add_argument('--len', default=str(CFG['length_sec']), help="длина в секундах или 'src' — по исходнику с подрезкой")
    ap.add_argument('--size', default=CFG['size'])
    ap.add_argument('--step', type=float, help=f"шаг сдвига окна, с ({CFG['window_step_sec']}); для коротких растянутых исходников 0.1–0.2")
    ap.add_argument('--flip', action=argparse.BooleanOptionalAction, default=CFG['flip'], help='зеркалить половину вариантов')
    ap.add_argument('--jobs', type=int, default=CFG['jobs'])
    ap.add_argument('--limit', type=int, help='сделать только первые N вариантов (пробный прогон)')
    ap.add_argument('--upload', action=argparse.BooleanOptionalAction, default=None,
                    help=f"залить на Диск в {YA['root']}/{YA['done']}/<серия>/ (по умолчанию да при --yandex)")
    ap.add_argument('--zip', action=argparse.BooleanOptionalAction, default=CFG['zip'])
    ap.add_argument('--germes', action=argparse.BooleanOptionalAction, default=CFG['notify_germes'],
                    help='итог в чат Гермеса (только вместе с заливкой)')
    ap.add_argument('--eyes', action=argparse.BooleanOptionalAction, default=CFG['eyes']['check'],
                    help='не начинать ролик с моргания/закрытых век (сдвиг старта)')
    ap.add_argument('--out', default=CFG['work_dir'])
    a = ap.parse_args()
    if a.step:
        CFG['window_step_sec'] = a.step
    upload = a.upload if a.upload is not None else bool(a.yandex)

    now = datetime.now(ZoneInfo('Europe/Moscow'))
    series = f"BG-{now:%Y-%m-%d}-{uuid.uuid4().hex[:12].upper()}"
    work = Path(a.out) / series
    clips_dir = work / 'clips'
    clips_dir.mkdir(parents=True)

    inputs = list(a.inputs)
    if a.yandex:
        src_dir = work / 'исходники'
        subprocess.run(RCLONE + ['copy', ya(a.yandex), str(src_dir), '--max-depth', '1',
                                 '--include', '*.{mp4,MP4,mov,MOV,m4v,M4V,mkv,webm}'], check=True)
        inputs.append(str(src_dir))
    files = collect(inputs)
    if not files:
        sys.exit('Нет исходных видео.')
    sources = [(f, probe_duration(f)) for f in files]
    per = a.per or math.ceil(a.total / len(files))
    w, h = map(int, a.size.lower().split('x'))
    eyes = {}
    if a.eyes:
        print('  проверяю глаза в исходниках…', flush=True)
        eyes = {k: Eyes(p) for k, p in eye_profiles(files, work / 'eyes.json').items()}
    ai = {str(f) for f in files if is_ai(f)}
    if ai:
        print(f'  ИИ-роликов (замажу водяной знак): {len(ai)} из {len(files)}', flush=True)
    jobs = plan(sources, per, a.len, series, a.flip, eyes, ai)
    if ai and CFG['watermark']['enabled']:
        mask = work / f'wm_mask_{w}x{h}.png'           # маска нарисована для 1080×1920 — подогнать под размер
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(SKILL / CFG['watermark']['mask']),
                        '-vf', f'scale={w}:{h}:flags=neighbor,format=gray', str(mask)], check=True)
        for j in jobs:
            if j['ai']:
                j['wm_mask'] = str(mask)
    if a.limit:
        jobs = jobs[:a.limit]
    short = [f.name for f, d in sources if a.len != 'src' and d < float(a.len) * 0.6]
    print(f'{series}: {len(files)} исходников × {per} = {len(jobs)} подложек', flush=True)
    if eyes:
        moved = sum(1 for j in jobs if j['eyes_shift'])
        stuck = [f"S{j['s']+1:02d}-V{j['v']+1:02d}" for j in jobs if not j['eyes_ok']]
        print(f'  глаза: старт сдвинут у {moved}, не нашёл чистого старта у {len(stuck)}'
              + (f" ({', '.join(stuck)})" if stuck else ''), flush=True)
    if short:
        print(f'  внимание: замедлятся сильнее 0,6x: {", ".join(short)}', flush=True)

    done = []
    with ThreadPoolExecutor(a.jobs) as pool:
        futs = [pool.submit(render, j, clips_dir / f"{series}-S{j['s']+1:02d}-V{j['v']+1:02d}.mp4", w, h) for j in jobs]
        for i, fut in enumerate(as_completed(futs), 1):
            done.append(fut.result())
            if i % 10 == 0 or i == len(jobs):
                print(f'  готово {i}/{len(jobs)}', flush=True)
    done.sort()

    bad = []
    for j, f in zip(sorted(jobs, key=lambda j: (j['s'], j['v'])), done):
        d = probe_duration(f)
        if abs(d - j['out_len']) > 0.15:
            bad.append((f.name, d))
    assert len({f.name for f in done}) == len(done), 'имена не уникальны'

    if a.zip:
        zpath = work / f'{series}.zip'
        with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_STORED) as z:
            for f in done:
                z.write(f, f.name)
        assert zipfile.ZipFile(zpath).testzip() is None
    contact_sheet(done, work / 'лист.jpg')
    (work / 'manifest.json').write_text(json.dumps(
        {'series': series, 'sources': [{'file': str(f), 'duration': d} for f, d in sources], 'per': per,
         'size': a.size, 'len': a.len, 'variants': jobs, 'bad_duration': bad}, ensure_ascii=False, indent=2))

    mb = sum(f.stat().st_size for f in done) / 1e6
    print(f'Готово: {len(done)} роликов, {mb:.0f} МБ. Папка: {work}')
    if bad:
        print('ВНИМАНИЕ, длина не совпала:', bad)

    if upload:
        target = f"{YA['done']}/{series}"
        subprocess.run(RCLONE + ['copy', str(clips_dir), ya(target), '--transfers', '4'], check=True)
        subprocess.run(RCLONE + ['copy', str(work / 'лист.jpg'), ya(target)], check=True)
        r = subprocess.run(RCLONE + ['lsf', ya(target), '--files-only', '--include', '*.mp4'], capture_output=True, text=True, check=True)
        n = len([l for l in r.stdout.splitlines() if l.strip()])
        print(f"Залито: {YA['root']}/{target}/ — {n} из {len(done)} роликов + лист.jpg")
        print(f'Ссылка: {ya_link(target)}')
        if n == len(done):
            shutil.rmtree(clips_dir)  # на сервере не копим: оригиналы на Диске
            # Исходники отработаны: из «входящих» — в папку серии (Михаил 23.11: «старые убирай после отработки»).
            # Только скачанные в этот прогон файлы; пробный прогон (--limit) исходники не трогает.
            if a.yandex and not a.limit and CFG.get('move_sources_after', True):
                names = work / '_moved.txt'
                names.write_text('\n'.join(f.name for f in files) + '\n')
                subprocess.run(RCLONE + ['move', ya(a.yandex), ya(f'{target}/исходники'), '--files-from', str(names)], check=True)
                names.unlink()
                subprocess.run(RCLONE + ['mkdir', ya(a.yandex)], check=True)  # Яндекс сносит опустевшую папку — вернуть
                shutil.rmtree(work / 'исходники', ignore_errors=True)
                print(f"Исходники перенесены: «{a.yandex}» → {target}/исходники/")
        else:
            print('ВНИМАНИЕ: на Диске не все ролики, локальные копии и исходники оставлены — повтори заливку.')
        if a.germes:
            germes(f'Нарезка готова: {n} подложек по {a.len} с.\n{ya_link(target)}', photo=work / 'лист.jpg')


if __name__ == '__main__':
    main()
