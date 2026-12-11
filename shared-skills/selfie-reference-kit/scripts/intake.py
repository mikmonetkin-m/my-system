#!/usr/bin/env python3
"""Catalogue photos from files, directories or ZIPs; never generate or retouch people."""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import stat
import sys
import time
import warnings
import zipfile

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.tif', '.tiff', '.bmp', '.heic', '.heif', '.avif'}
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024


def wait_for_zip(path, timeout=30, poll=1):
    """Wait for a complete, stable ZIP before intake creates its output directory."""
    deadline = time.monotonic() + timeout
    previous = None
    while True:
        info = path.stat()
        current = (info.st_size, info.st_mtime_ns)
        if current == previous and zipfile.is_zipfile(path):
            return
        if time.monotonic() >= deadline:
            raise ValueError(f'ZIP is not complete and stable yet, or is damaged: {path}')
        previous = current
        time.sleep(min(poll, max(0, deadline - time.monotonic())))


def candidates(source):
    """Yield label, bytes, or an explicit error, without extracting ZIP paths."""
    if source.is_dir():
        for path in sorted(source.rglob('*')):
            if path.is_symlink():
                yield str(path), None, 'symbolic link skipped'
            elif path.is_file() and path.suffix.lower() in EXTENSIONS:
                yield from candidates(path)
    elif source.is_file() and source.suffix.lower() == '.zip':
        try:
            with zipfile.ZipFile(source) as archive:
                total = 0
                for item in archive.infolist():
                    if item.is_dir():
                        continue
                    name = PurePosixPath(item.filename.replace('\\', '/'))
                    if name.is_absolute() or '..' in name.parts or stat.S_ISLNK(item.external_attr >> 16):
                        yield f'{source.name}::{item.filename}', None, 'unsafe archive entry rejected'
                        continue
                    if name.suffix.lower() not in EXTENSIONS:
                        continue
                    label = f'{source.name}::{item.filename}'
                    total += item.file_size
                    if item.file_size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
                        yield label, None, 'archive size limit exceeded'
                        continue
                    try:
                        yield label, archive.read(item), None
                    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                        yield label, None, str(exc)
        except (OSError, zipfile.BadZipFile) as exc:
            yield str(source), None, str(exc)
    elif source.is_file() and source.suffix.lower() in EXTENSIONS:
        try:
            if source.stat().st_size > MAX_FILE_BYTES:
                yield str(source), None, 'file size limit exceeded'
            else:
                yield str(source), source.read_bytes(), None
        except OSError as exc:
            yield str(source), None, str(exc)
    else:
        yield str(source), None, 'missing input or unsupported format'


def prepare(sources, output):
    if output.exists():
        raise ValueError('Output already exists; choose a new intake directory.')
    for source in sources:
        if source.is_dir() and (output == source or source in output.parents):
            raise ValueError('Output must be outside every input directory.')
    output.mkdir(parents=True)
    originals = output / 'originals'
    thumbs = output / 'thumbnails'
    originals.mkdir()
    thumbs.mkdir()
    manifest = {
        'schema_version': 1,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'status': 'awaiting_visual_review',
        'images': [], 'duplicates': [], 'errors': [],
        'scope': 'technical_intake_only_no_identity_or_body_inference',
    }
    seen = {}
    total_bytes = 0
    for source in sources:
        for label, data, error in candidates(source):
            if error:
                manifest['errors'].append({'source': label, 'error': error})
                continue
            total_bytes += len(data)
            if total_bytes > MAX_TOTAL_BYTES:
                manifest['errors'].append({'source': label, 'error': 'total intake size limit exceeded'})
                continue
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                manifest['duplicates'].append({'source': label, 'same_as': seen[digest], 'sha256': digest})
                continue
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('error', Image.DecompressionBombWarning)
                    with Image.open(io.BytesIO(data)) as opened:
                        opened.load()
                        image_format = opened.format
                        orientation = opened.getexif().get(274, 1)
                        image = ImageOps.exif_transpose(opened).convert('RGB')
                        width, height = image.size
                        image.thumbnail((216, 216), Image.Resampling.LANCZOS)
                image_id = f'img_{len(manifest["images"]) + 1:03d}'
                suffix = Path(label).suffix.lower()
                target = originals / f'{image_id}{suffix}'
                target.write_bytes(data)
                thumb = thumbs / f'{image_id}.jpg'
                image.save(thumb, quality=88)
                manifest['images'].append({
                    'id': image_id, 'source': label, 'sha256': digest,
                    'original': str(target.relative_to(output)),
                    'thumbnail': str(thumb.relative_to(output)),
                    'format': image_format, 'width': width, 'height': height,
                    'exif_orientation': orientation,
                    'visual_review': None,
                })
                seen[digest] = image_id
            except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError,
                    Image.DecompressionBombWarning) as exc:
                manifest['errors'].append({'source': label, 'error': str(exc)})
    if manifest['images']:
        count = len(manifest['images'])
        columns = min(5, count)
        sheet = Image.new('RGB', (columns * 240, math.ceil(count / columns) * 260), 'white')
        draw = ImageDraw.Draw(sheet)
        for index, record in enumerate(manifest['images']):
            x, y = (index % columns) * 240, (index // columns) * 260
            with Image.open(output / record['thumbnail']) as thumb:
                sheet.paste(thumb, (x + (240 - thumb.width) // 2, y + (224 - thumb.height) // 2))
            draw.text((x + 12, y + 230), record['id'], fill='black')
        sheet.save(output / 'sources-preview.jpg', quality=88)
        manifest['preview'] = 'sources-preview.jpg'
    else:
        manifest['errors'].append({'source': None, 'error': 'no readable images'})
    manifest['counts'] = {key: len(manifest[key]) for key in ['images', 'duplicates', 'errors']}
    if manifest['errors']:
        manifest['status'] = 'incomplete_intake'
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', nargs='+', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    try:
        sources = [p.expanduser().resolve() for p in args.sources]
        for source in sources:
            if source.is_file() and source.suffix.lower() == '.zip':
                wait_for_zip(source)
        manifest = prepare(sources, args.out.expanduser().resolve())
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')
    print(json.dumps({'output': str(args.out.resolve()), 'status': manifest['status'], **manifest['counts']}, ensure_ascii=False))
    return 2 if manifest['errors'] else 0


if __name__ == '__main__':
    sys.exit(main())
