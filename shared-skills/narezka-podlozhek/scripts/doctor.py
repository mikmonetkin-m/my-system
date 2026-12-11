#!/usr/bin/env python3
"""Проверка: всё ли есть, чтобы нарезать подложки. Отвечает словами, что сломается и как чинить."""
import json, shutil, subprocess
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
CFG = json.loads((SKILL / 'config.json').read_text())
YA = CFG['yandex']
res = []


def check(name, ok, detail, fix=''):
    res.append((ok, name, detail, fix))


for tool in ('ffmpeg', 'ffprobe'):
    p = shutil.which(tool)
    check(tool, bool(p), p or 'не найден', 'без него нарезки нет: поставить ffmpeg')

rc = Path(YA['rclone'][0])
check('rclone', rc.exists(), str(rc), 'без него нет Яндекс.Диска: путь в config.json → yandex.rclone')
if rc.exists():
    r = subprocess.run(YA['rclone'] + ['lsf', f"{YA['remote']}:{YA['root']}", '--dirs-only'], capture_output=True, text=True, timeout=60)
    dirs = r.stdout.split()
    check('Яндекс.Диск', r.returncode == 0, f"{YA['root']}: {' '.join(dirs) or 'пусто'}", 'токен rclone истёк или папки нет')
    if r.returncode == 0:
        inbox = subprocess.run(YA['rclone'] + ['lsf', f"{YA['remote']}:{YA['root']}/{YA['inbox']}"], capture_output=True, text=True, timeout=60)
        vids = [l for l in inbox.stdout.split('\n') if l.lower().endswith(('.mp4', '.mov', '.m4v', '.mkv', '.webm'))]
        check('Исходники во «входящих»', True, f'{len(vids)} видео')

env = Path(CFG['germes_env'])
has_tok = env.exists() and 'TELEGRAM_BOT_TOKEN=' in env.read_text()
check('Чат Гермеса', has_tok, str(env) if has_tok else 'нет токена', 'итог не придёт в Telegram; нарезка работает и без этого')

m = Path(CFG['eyes']['model'])
check('Проверка глаз', m.exists() and bool(shutil.which('uv')), f"модель {'есть' if m.exists() else 'нет'}, uv {'есть' if shutil.which('uv') else 'нет'}",
      'без неё ролики могут начинаться с моргания: скачать face_landmarker.task (mediapipe) в путь из config.json → eyes.model')

wd = Path(CFG['work_dir'])
wd.mkdir(parents=True, exist_ok=True)
free = shutil.disk_usage(wd).free / 1e9
check('Место на диске', free > 3, f'{free:.0f} ГБ свободно', '120 роликов ≈ 0,5 ГБ на время работы; почистить старые серии в work_dir')

for ok, name, detail, fix in res:
    print(('✓ ' if ok else '✗ ') + f'{name}: {detail}' + ('' if ok else f'  → {fix}'))
raise SystemExit(0 if all(r[0] for r in res if r[1] != 'Чат Гермеса') else 1)
