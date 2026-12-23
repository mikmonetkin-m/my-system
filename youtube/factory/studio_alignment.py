"""Studio-only alignment proposals with a shared cache of word timestamps."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

from align_draft import MIN_ANCHOR_SCORE, _match, _norm_tokens
from compile_timeline import ffprobe_duration_ms
from studio_bridge import write_json
from map_prerender import heavy_render_lock

CACHE = Path(__file__).resolve().parents[1] / "generators/cache/whisper"


def word_timestamps(audio: Path, *, transcribe=None) -> list[dict]:
    from factory_worker import run_whisper_timestamps

    with audio.open("rb") as stream:
        digest = hashlib.file_digest(stream, lambda: hashlib.md5(usedforsecurity=False)).hexdigest()
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{digest}.json"
    def read_cache():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached["model"] == "small" and cached.get("language") == "ru" and isinstance(cached["words"], list):
                return cached["words"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    cached = read_cache()
    if cached is not None:
        return cached
    with heavy_render_lock():
        cached = read_cache()
        if cached is not None:
            return cached
        words = transcribe(audio) if transcribe else run_whisper_timestamps(audio, language="ru", model="small", lock_held=True)
        write_json(path, {"audio_md5": digest, "model": "small", "language": "ru", "words": words})
        return words


def suggest_timings(scenes: list[dict], words: list[dict], audio_ms: int, transition_ms: int) -> list[dict]:
    tokens = []
    for index, word in enumerate(words):
        start, end = word.get("start"), word.get("end")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            continue
        if not math.isfinite(start) or not math.isfinite(end) or not 0 <= start <= end:
            continue
        tokens.extend((token, (round(start * 1000), round(end * 1000), index))
                      for token in _norm_tokens(str(word.get("word", ""))))

    offsets = [0]
    for i, scene in enumerate(scenes):
        fade_in = i > 0 and scene.get("transition", "cut") != "cut"
        fade_out = i + 1 < len(scenes) and scenes[i+1].get("transition", "cut") != "cut"
        # Studio can export a subsecond cut; keep enough room for a complete xfade and a frame.
        minimum = transition_ms + 34 if fade_in or fade_out else 34
        offsets.append(offsets[-1] + minimum)
    slack = audio_ms - offsets[-1]
    if slack < 0:
        raise ValueError("Озвучка слишком короткая для всех слайдов и переходов.")

    fixed = {0: 0, len(scenes): slack}
    quality = []
    cursor, last = 0, 0
    for i, scene in enumerate(scenes):
        query = _norm_tokens(scene.get("word_anchor", ""))[:8] or _norm_tokens(scene.get("replica", ""))[:4]
        # Carry the source word index so a token split within one word cannot create a false pause.
        match, score = _match(tokens, query, cursor)
        if not tokens or score < MIN_ANCHOR_SCORE:
            quality.append((score, False))
            continue
        start, _, word_index = tokens[match][1]
        if i == 0:
            accepted = True
        else:
            before = match - 1
            while before >= 0 and tokens[before][1][2] == word_index:
                before -= 1
            previous_end = min(start, tokens[before][1][1] if before >= 0 else 0)
            pause = start - previous_end
            boundary = start - 180 if pause > 400 else previous_end + pause // 2
            position = boundary - offsets[i]
            accepted = last <= position <= slack
            if accepted:
                fixed[i] = last = position
        if accepted:
            cursor = match + 1
            while cursor < len(tokens) and tokens[cursor][1][2] == word_index:
                cursor += 1
        quality.append((score if accepted else min(score, MIN_ANCHOR_SCORE - .01), accepted))

    cuts = [0] * (len(scenes) + 1)
    anchors = sorted(fixed)
    for left, right in zip(anchors, anchors[1:]):
        step = (fixed[right] - fixed[left]) / (right - left)
        for i in range(left, right + 1):
            cuts[i] = offsets[i] + fixed[left] + round(step * (i - left))

    result = []
    for i, scene in enumerate(scenes):
        start, end = cuts[i], cuts[i + 1]
        confidence, accepted = quality[i]
        result.append({"id": scene["id"], "start_ms": start, "end_ms": end,
                       "duration": (end - start) / 1000, "confidence": round(confidence, 3),
                       "flag": "CHECK" if not accepted or end - start > 15000 else ""})
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("audio", type=Path)
    parser.add_argument("metadata", type=Path)
    args = parser.parse_args()
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    try:
        audio_ms = ffprobe_duration_ms(args.audio)
        if not 0 < audio_ms <= 2 * 60 * 60 * 1000:
            raise ValueError("Длительность озвучки должна быть от 1 мс до двух часов.")
        words = word_timestamps(args.audio)
        proposal = suggest_timings(metadata["scenes"], words, audio_ms, metadata["transition_ms"])
        print(json.dumps({"status": "done", "scenes": proposal, "audio_ms": audio_ms}, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)[-500:]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

