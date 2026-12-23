"""Модуль авто-сведения звука для YouTube-завода (CONTRACT v4.0).

Правила:
- whooshes/ на переходах (-16 dB относительно голоса);
- impacts/ на старте / акцентах (-14 dB);
- music/ эмбиент-луп (-23 dB) с автодакингом (-5 dB под речью), fade-in 1.5с и fade-out 2.0с;
- финальная нормализация loudnorm=I=-14:TP=-1.5:LRA=11 (1 pass для draft, 2 pass для prod).
"""
from __future__ import annotations

import json
import math
import random
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

AUDIO_ASSETS_DIR = Path("/root/Claude/youtube/assets/audio")
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}


@dataclass(frozen=True)
class ClipAudio:
    path: Path
    trim_start: float
    trim_end: float | None
    speed: float
    timeline_start: float
    timeline_duration: float


def _list_sfx(subdir: str) -> list[Path]:
    d = AUDIO_ASSETS_DIR / subdir
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS)


def build_audio_mix(
    voice_idx: int,
    next_input_idx: int,
    audio_dur: float,
    xfade_times: list[float],
    impact_times: list[float],
    project_music: Path | None = None,
    music_mode: str = "dark_ambient",
    ducking: bool = True,
    clip_audio: list[ClipAudio] | None = None,
) -> tuple[list[str], list[str], str]:
    """Возвращает (extra_ffmpeg_inputs, filter_parts, audio_map_label) без финального loudnorm/с loudnorm."""
    extra_inputs: list[str] = []
    filter_parts: list[str] = []
    mix_labels: list[str] = []
    cur_idx = next_input_idx

    music_file = project_music
    if music_file is None and music_mode != "none":
        music_pool = _list_sfx("music")
        if music_pool:
            music_file = random.choice(music_pool)

    use_music = music_file is not None and music_file.is_file()

    # 1. Голос (опорная дорожка; при дакинге дублируем поток для sidechaincompress)
    if use_music and ducking:
        filter_parts.append(
            f"[{voice_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[va][vsc]"
        )
    else:
        filter_parts.append(
            f"[{voice_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo[va]"
        )
    mix_labels.append("[va]")

    # 2. Фоновая музыка (-23 dB, автодакинг под голосом, fade-in 1.5с, fade-out 2.0с)
    if use_music and music_file is not None:
        extra_inputs.extend(["-stream_loop", "-1", "-i", str(music_file)])
        fade_out_start = max(0.0, audio_dur - 2.0)
        base_music = (
            f"[{cur_idx}:a]atrim=0:{audio_dur:.3f},asetpts=PTS-STARTPTS,"
            f"aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=1.5,"
            f"afade=t=out:st={fade_out_start:.3f}:d=2.0"
        )
        if ducking:
            # Sidechain ducking (~-5 dB when speech is active), then -23 dB base level
            filter_parts.append(f"{base_music}[mpre]")
            filter_parts.append(
                f"[mpre][vsc]sidechaincompress=threshold=0.015:ratio=3.5:attack=80:release=450:makeup=1[mduck]"
            )
            filter_parts.append(f"[mduck]volume=-23dB[ma]")
        else:
            filter_parts.append(f"{base_music},volume=-23dB[ma]")
        mix_labels.append("[ma]")
        cur_idx += 1

    # 3. Вуши (-16 dB)
    whooshes = _list_sfx("whooshes")
    if whooshes and xfade_times:
        for w_i, t_sec in enumerate(xfade_times):
            sfx = random.choice(whooshes)
            delay_ms = max(0, int(round(t_sec * 1000)))
            extra_inputs.extend(["-i", str(sfx)])
            lbl = f"wh{w_i}"
            filter_parts.append(
                f"[{cur_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume=-16dB,adelay={delay_ms}|{delay_ms}[{lbl}]"
            )
            mix_labels.append(f"[{lbl}]")
            cur_idx += 1

    # 4. Импакты (-14 dB)
    impacts = _list_sfx("impacts")
    if impacts and impact_times:
        for i_idx, t_sec in enumerate(impact_times):
            sfx = random.choice(impacts)
            delay_ms = max(0, int(round(t_sec * 1000)))
            extra_inputs.extend(["-i", str(sfx)])
            lbl = f"imp{i_idx}"
            filter_parts.append(
                f"[{cur_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"volume=-14dB,adelay={delay_ms}|{delay_ms}[{lbl}]"
            )
            mix_labels.append(f"[{lbl}]")
            cur_idx += 1

    for index, clip in enumerate(clip_audio or []):
        extra_inputs.extend(["-ss", f"{clip.trim_start:.9f}", "-i", str(clip.path)])
        trim = f"atrim=duration={clip.trim_end - clip.trim_start:.9f}," if clip.trim_end is not None else ""
        rate = math.sqrt(clip.speed)
        delay_ms = round(clip.timeline_start * 1000)
        label = f"clip{index}"
        filter_parts.append(
            f"[{cur_idx}:a:0]{trim}asetpts=PTS-STARTPTS,"
            f"atempo={rate:.9f},atempo={rate:.9f},atrim=duration={clip.timeline_duration:.9f},"
            f"aformat=sample_rates=48000:channel_layouts=stereo,volume=-12dB,adelay={delay_ms}:all=1[{label}]"
        )
        mix_labels.append(f"[{label}]")
        cur_idx += 1

    # 5. Микс + обрезка ровно по длительности голоса + базовая нормализация
    if len(mix_labels) == 1:
        filter_parts.append(
            f"{mix_labels[0]}atrim=0:{audio_dur:.3f},asetpts=PTS-STARTPTS,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
    else:
        joined = "".join(mix_labels)
        filter_parts.append(
            f"{joined}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=2:normalize=0,"
            f"atrim=0:{audio_dur:.3f},asetpts=PTS-STARTPTS,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )

    return extra_inputs, filter_parts, "[aout]"


def _build_pre_loudnorm_mix(
    voice_idx: int,
    next_input_idx: int,
    audio_dur: float,
    xfade_times: list[float],
    impact_times: list[float],
    project_music: Path | None,
    music_mode: str,
    clip_audio: list[ClipAudio] | None,
) -> tuple[list[str], list[str], str]:
    extra_inputs, filter_parts, _ = build_audio_mix(
        voice_idx=voice_idx,
        next_input_idx=next_input_idx,
        audio_dur=audio_dur,
        xfade_times=xfade_times,
        impact_times=impact_times,
        project_music=project_music,
        music_mode=music_mode,
        ducking=True,
        clip_audio=clip_audio,
    )
    # Replace final loudnorm with raw [apre] so two-pass loudnorm can measure & normalize cleanly
    last = filter_parts[-1]
    filter_parts[-1] = last.replace(",loudnorm=I=-14:TP=-1.5:LRA=11[aout]", "[apre]").replace(
        "loudnorm=I=-14:TP=-1.5:LRA=11[aout]", "[apre]"
    )
    return extra_inputs, filter_parts, "[apre]"


def render_mixed_audio(
    voice_path: Path,
    out_audio_path: Path,
    audio_dur: float,
    whoosh_times: list[float],
    impact_times: list[float],
    *,
    music_mode: str = "dark_ambient",
    project_music: Path | None = None,
    clip_audio: list[ClipAudio] | None = None,
    two_pass: bool = False,
) -> Path:
    """Рендерит итоговую аудиодорожку (.m4a) через FFmpeg (1-pass для draft, 2-pass для prod)."""
    rng_music = project_music
    if music_mode != "none" and rng_music is None:
        pool = _list_sfx("music")
        if pool:
            rng_music = random.choice(pool)

    if not two_pass:
        extra_inputs, filter_parts, amap = build_audio_mix(
            voice_idx=0,
            next_input_idx=1,
            audio_dur=audio_dur,
            xfade_times=whoosh_times,
            impact_times=impact_times,
            project_music=rng_music,
            music_mode=music_mode,
            ducking=True,
            clip_audio=clip_audio,
        )
        cmd = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-i", str(voice_path),
            *extra_inputs,
            "-filter_complex", ";\n".join(filter_parts),
            "-map", amap,
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            str(out_audio_path),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return out_audio_path

    # Two-pass loudnorm (prod): first render pre-normalized WAV mix, measure stats, then apply linear loudnorm
    raw_mix_wav = out_audio_path.with_suffix(".premix.wav")
    extra_inputs, filter_parts, apre = _build_pre_loudnorm_mix(
        voice_idx=0,
        next_input_idx=1,
        audio_dur=audio_dur,
        xfade_times=whoosh_times,
        impact_times=impact_times,
        project_music=rng_music,
        music_mode=music_mode,
        clip_audio=clip_audio,
    )
    cmd_pre = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-i", str(voice_path),
        *extra_inputs,
        "-filter_complex", ";\n".join(filter_parts),
        "-map", apre,
        "-c:a", "pcm_s16le", "-ar", "48000",
        str(raw_mix_wav),
    ]
    subprocess.run(cmd_pre, check=True, capture_output=True, text=True)

    try:
        measure_cmd = [
            "ffmpeg", "-nostdin", "-hide_banner", "-i", str(raw_mix_wav),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ]
        m_res = subprocess.run(measure_cmd, check=True, capture_output=True, text=True)
        m_match = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", m_res.stderr, flags=re.S)
        if not m_match:
            ln_filter = "loudnorm=I=-14:TP=-1.5:LRA=11"
        else:
            stats: dict[str, Any] = json.loads(m_match[-1])
            ln_filter = (
                f"loudnorm=I=-14:TP=-1.5:LRA=11:linear=true:"
                f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
                f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
                f"offset={stats['target_offset']}"
            )
        cmd_pass2 = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-i", str(raw_mix_wav),
            "-af", ln_filter,
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            str(out_audio_path),
        ]
        subprocess.run(cmd_pass2, check=True, capture_output=True, text=True)
    finally:
        raw_mix_wav.unlink(missing_ok=True)
    return out_audio_path
