#!/usr/bin/env python3
"""Offline, explicit-mode artifact acceptance. Not an identity/security boundary."""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


def require(ok, why):
    if not ok:
        raise ValueError(why)


def inventory(manifest):
    """Only local, absolute, canonical files. URLs are deliberately unsupported."""
    mp = Path(manifest)
    require(mp.is_absolute(), 'absolute manifest required')
    posts = load(mp)
    require(isinstance(posts, list) and bool(posts), 'nonempty batch required')
    paths = {str(mp.resolve())}
    for p in posts:
        require(isinstance(p, dict), 'invalid post')
        require(set(p) <= {'type', 'video', 'images', 'text', 'date'}, 'unknown fields/links')
        kind = p.get('type', 'reel')
        require(kind in ('reel', 'carousel'), 'invalid type')
        media = p.get('images') if kind == 'carousel' else [p.get('video')]
        require(isinstance(media, list) and bool(media), 'missing media')
        require(not (kind == 'reel' and 'images' in p) and not (kind == 'carousel' and 'video' in p), 'ambiguous media')
        for raw in [p.get('text'), *media]:
            require(isinstance(raw, str) and raw.startswith('/') and '://' not in raw, 'local absolute file required; URL rejected')
            f = Path(raw)
            require(f.is_file() and str(f.resolve()) == raw, 'missing or noncanonical file')
            paths.add(raw)
    return {p: sha(p) for p in sorted(paths)}


def check(task, scope, manifest, verdict, purpose='ready', permission=None, destination=None):
    files = inventory(manifest)
    v = load(verdict)
    require(v.get('schema') == 1 and v.get('task_id') == task and v.get('scope') == scope, 'wrong verdict task/scope/schema')
    require(v.get('verdict') == 'accepted', 'no accepted verdict')
    require(v.get('stage') in ('preview', 'ready'), 'invalid stage')
    require(purpose == 'preview' or v['stage'] == 'ready', 'preview cannot become ready')
    require(v.get('reviewer_role') == 'kontrolyor' and bool(v.get('reviewer')) and bool(v.get('executor')) and v['reviewer'] != v['executor'], 'independent reviewer required')
    require(isinstance(v.get('evidence'), str) and bool(v['evidence'].strip()), 'review evidence required')
    require(v.get('files') == files, 'file scope/hash mismatch')
    if purpose == 'delivery':
        require(permission is not None and bool(destination), 'separate delivery permission required')
        a = load(permission)
        require(a.get('task_id') == task and a.get('scope') == scope and a.get('verdict_sha256') == sha(verdict), 'permission not bound to verdict')
        require(a.get('action') == 'deliver' and a.get('authorized_by') == 'mikhail' and a.get('destination') == destination and bool(a.get('source_event')), 'delivery authorization/destination missing')
    return v


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--task', required=True); p.add_argument('--scope', required=True)
    p.add_argument('--manifest', required=True); p.add_argument('--verdict', required=True)
    p.add_argument('--purpose', choices=['preview', 'ready', 'delivery'], default='ready')
    p.add_argument('--permission'); p.add_argument('--destination')
    a = p.parse_args()
    try:
        v = check(a.task, a.scope, a.manifest, a.verdict, a.purpose, a.permission, a.destination)
        print(json.dumps({'task_id': a.task, 'scope': a.scope, 'stage': v['stage'], 'verdict': v['verdict']}))
    except (ValueError, OSError, KeyError, TypeError) as e:
        p.exit(2, 'GATE DENIED: ' + str(e) + '\n')


if __name__ == '__main__':
    main()
