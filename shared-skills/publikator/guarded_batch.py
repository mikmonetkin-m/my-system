#!/usr/bin/env python3
"""Strict batch preflight, immutable-by-convention private staging, legacy transport."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'auto-task-router'))
from artifact_gate import check, inventory, sha, require


def main():
    p = argparse.ArgumentParser()
    p.add_argument('manifest'); p.add_argument('--task', required=True); p.add_argument('--scope', required=True)
    p.add_argument('--verdict', required=True); p.add_argument('--permission', required=True)
    p.add_argument('--check-only', action='store_true')
    a = p.parse_args()
    try:
        env = dict(os.environ)
        chat = env.get('TELEGRAM_PUBLIKATOR_CHAT', '')
        if not chat:
            cfg = json.loads(Path(env.get('PUBLIKATOR_CONFIG', '/root/.config/publikator.json')).read_text())
            chat = str(cfg.get('chat_id', ''))
        require(bool(chat), 'destination missing')
        destination = 'telegram:' + chat
        check(a.task, a.scope, a.manifest, a.verdict, 'delivery', a.permission, destination)
        hashes = inventory(a.manifest)
        with tempfile.TemporaryDirectory(prefix='publikator-accepted-') as tmp:
            mapping = {}
            for i, (src, expected) in enumerate(hashes.items()):
                dst = Path(tmp) / (str(i) + Path(src).suffix)
                shutil.copyfile(src, dst)
                require(sha(dst) == expected, 'file changed during staging')
                mapping[src] = str(dst)
            posts = json.loads(Path(mapping[str(Path(a.manifest).resolve())]).read_text())
            for post in posts:
                post['text'] = mapping[post['text']]
                if post.get('type', 'reel') == 'carousel':
                    post['images'] = [mapping[x] for x in post['images']]
                else:
                    post['video'] = mapping[post['video']]
            staged = Path(tmp) / 'batch.json'
            staged.write_text(json.dumps(posts))
            # Recheck permission/verdict and original hashes immediately before transport.
            check(a.task, a.scope, a.manifest, a.verdict, 'delivery', a.permission, destination)
            if a.check_only:
                print('PASS: strict delivery preflight and staged bytes; no send')
                return
            env['TELEGRAM_PUBLIKATOR_CHAT'] = chat
            subprocess.run(['bash', str(Path(__file__).with_name('publikator.sh')), 'batch', str(staged)], env=env, check=True)
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as e:
        p.exit(2, 'GATE DENIED: ' + str(e) + '\n')


if __name__ == '__main__':
    main()
