"""Propose Whisper-based scene boundaries for a v4 storyboard."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable

from compile_timeline import ffprobe_duration_ms
from studio_bridge import write_json

MIN_ANCHOR_SCORE = 0.85


def _norm_tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold().replace("ё", "е"))


def _load_or_run_whisper(work_dir: Path, audio_path: Path, transcribe_fn) -> list[dict[str, Any]]:
    cache_path = work_dir / "whisper_words.json"
    with audio_path.open("rb") as source:
        audio_hash = hashlib.file_digest(source, "sha256").hexdigest()
    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if cache.get("audio_sha256") == audio_hash and isinstance(cache.get("words"), list):
                return cache["words"]
        except (OSError, ValueError, AttributeError):
            pass
    if transcribe_fn is None:
        from factory_worker import run_whisper_timestamps
        transcribe_fn = run_whisper_timestamps
    words = transcribe_fn(audio_path)
    write_json(cache_path, {"audio_sha256": audio_hash, "words": words})
    return words


def _match(tokens, query: list[str], cursor: int) -> tuple[int, float]:
    if not query:
        return cursor, 0.0
    query_text = " ".join(query)
    size = len(query)
    best_idx, best_score = cursor, 0.0
    for pos in range(cursor, len(tokens)):
        for span in {max(1, size - 1), size, size + 1}:
            if pos + span > len(tokens):
                continue
            sample = " ".join(token for token, _ in tokens[pos:pos + span])
            score = SequenceMatcher(None, query_text, sample).ratio()
            if score > best_score:
                best_idx, best_score = pos, score
        if best_score >= 0.96:
            break
    return best_idx, best_score


def propose_alignment(
    work_dir: Path, storyboard_path: Path | None = None, *,
    transcribe_fn: Callable[[Path], list[dict[str, Any]]] | None = None,
) -> tuple[Path, Path]:
    work_dir = work_dir.resolve()
    raw = json.loads((storyboard_path or work_dir / "storyboard.json").read_text(encoding="utf-8"))
    audio_name = raw["audio_file"]
    if not isinstance(audio_name, str) or Path(audio_name).name != audio_name:
        raise ValueError("Недопустимое имя файла озвучки.")
    audio_path = work_dir / audio_name
    audio_ms = ffprobe_duration_ms(audio_path)
    scenes = raw["scenes"]
    if not scenes:
        raise ValueError("Нет сцен для выравнивания.")
    transition = raw.get("transition_ms", 400)
    offsets = [0]
    for index, scene in enumerate(scenes):
        xfade = scene.get("transition") in ("fade", "smoothleft") or (
            index + 1 < len(scenes) and scenes[index + 1].get("transition") in ("fade", "smoothleft")
        )
        offsets.append(offsets[-1] + (transition + 1 if xfade else 1))
    if audio_ms < offsets[-1]:
        raise ValueError("Озвучка слишком короткая для положительных длительностей сцен и переходов.")

    words = _load_or_run_whisper(work_dir, audio_path, transcribe_fn)
    tokens = []
    for word in words:
        start = float(word.get("start", 0.0))
        if math.isfinite(start):
            tokens.extend((token, round(start * 1000)) for token in _norm_tokens(str(word.get("word", ""))))

    # Interpolate in the time left after reserving each scene's minimum duration.
    # A bound anchor cannot leave a following scene with zero time or a broken transition.
    slack = audio_ms - offsets[-1]
    anchors = {0: 0, len(scenes): slack}
    annotations = [(1.0, "начало озвучки")]
    cursor, previous = 0, 0
    for index, scene in enumerate(scenes[1:], 1):
        query = _norm_tokens(scene.get("word_anchor") or "") or _norm_tokens(scene.get("replica") or "")[:4]
        matched, score = _match(tokens, query, cursor)
        position = tokens[matched][1] - offsets[index] if score >= MIN_ANCHOR_SCORE else -1
        if previous <= position <= slack:
            anchors[index] = previous = position
            cursor = matched + 1
            note = "Whisper"
        else:
            note = "интерполяция"
        annotations.append((score, note))

    remaining = [0] * (len(scenes) + 1)
    indices = sorted(anchors)
    for left, right in zip(indices, indices[1:]):
        for index in range(left, right + 1):
            remaining[index] = anchors[left] + round((anchors[right] - anchors[left]) * (index - left) / (right - left))

    lines = [
        f"# Выравнивание {raw.get('project_id', work_dir.name)}",
        "",
        f"Аудио: `{audio_name}`, {audio_ms} мс",
        "",
        "| Сцена | Начало, мс | Конец, мс | Score | Источник |",
        "|---|---:|---:|---:|---|",
    ]
    for index, scene in enumerate(scenes):
        start = remaining[index] + offsets[index]
        end = remaining[index + 1] + offsets[index + 1]
        scene.update(start_ms=start, end_ms=end)
        score, note = annotations[index]
        lines.append(f"| {scene['id']} | {start} | {end} | {score:.2f} | {note} |")

    output = work_dir / "storyboard.proposed.json"
    report = work_dir / "align_report.md"
    write_json(output, raw)
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output, report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Propose Whisper timing without changing storyboard.json")
    parser.add_argument("project_dir")
    parser.add_argument("--storyboard")
    args = parser.parse_args()
    proposal, report = propose_alignment(Path(args.project_dir), Path(args.storyboard) if args.storyboard else None)
    print(proposal)
    print(report)
