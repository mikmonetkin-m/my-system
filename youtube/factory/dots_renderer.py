"""Единый покадровый рендерер стандарта CONTRACT v4.0 (hermes-01, субпиксельный Pillow LANCZOS)."""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from audio_mixer import ClipAudio, render_mixed_audio
from compile_timeline import TRANSITIONS, VIDEO_EXTS, ffprobe_info, generate_contact_sheet

log = logging.getLogger("dots_renderer")


def ffprobe_duration(path: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip())


def ffprobe_nb_frames(path: Path) -> int:
    cmd = [
        "ffprobe", "-v", "error", "-count_frames",
        "-select_streams", "v:0",
        "-show_entries", "stream=nb_read_frames",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return int(res.stdout.strip())


def _build_crop_filter(scene: dict[str, Any]) -> str | None:
    rect = scene.get("crop_rect")
    if not rect or len(rect) != 4:
        return None
    x, y, w, h = [float(v) for v in rect]
    return f"crop=trunc(iw*{w:.6f}/2)*2:trunc(ih*{h:.6f}/2)*2:trunc(iw*{x:.6f}):trunc(ih*{y:.6f})"


def _build_grade_filter(grade: str) -> str:
    grades = {
        "none": "vignette=PI/6",
        "moody_desat": "eq=saturation=0.72:contrast=1.08:brightness=-0.04,vignette=PI/4.5",
        "warm_sepia": "colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131,eq=brightness=-0.05:contrast=1.06,vignette=PI/5",
        "archival_bw": "hue=s=0,eq=contrast=1.10:brightness=-0.02,vignette=PI/4.5",
    }
    return grades.get(grade or "none", "vignette=PI/6")


def _ass_escape(text: str) -> str:
    return " ".join(str(text).translate(str.maketrans("", "", "{}\\")).split())


def _build_ass_overlay(
    scene: dict[str, Any],
    out_ass: Path,
    dur_frames: int,
    fps: int,
    width: int,
    height: int,
) -> Path | None:
    """Генерация .ass слоя строго в стиле #F9F4E9 / #FFC36D без чёрных коробок box=1."""
    gfx = scene.get("graphics")
    if not isinstance(gfx, dict):
        return None
    g_type = gfx.get("type", "subtle_caption")
    text = _ass_escape(gfx.get("text", ""))
    pos = gfx.get("position", "lower_third_clean")
    if not text:
        return None

    dur_sec = max(0.5, dur_frames / float(fps))
    show_sec = min(dur_sec, 4.5)

    def fmt_t(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = t % 60
        return f"{h}:{m:02d}:{s:05.2f}"

    margin_lr = int(width * 0.06)
    margin_v = int(height * 0.06)
    f_main = max(24, int(round(height * 0.044)))
    f_sub = max(20, int(round(height * 0.032)))

    if g_type in ("date_badge", "metric_counter", "chapter_tag"):
        colour = "&H006DC3FF"
        fontsize = f_main
        bold = -1
    else:
        colour = "&H00E9F4F9"
        fontsize = f_sub
        bold = 0

    alignment = 7 if pos == "top_left_minimal" else 1
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Clean,DejaVu Sans,{fontsize},{colour},&H00E9F4F9,&H90000000,&H00000000,{bold},0,0,0,100,100,0,0,1,2.5,1,{alignment},{margin_lr},{margin_lr},{margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 1,0:00:00.00,{fmt_t(show_sec)},Clean,,0,0,0,,{{\\fad(250,250)}}{text}",
    ]
    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_ass


def _source_dimensions(asset_path: Path, crop_rect: list[float] | None) -> tuple[int, int]:
    info = ffprobe_info(asset_path)
    vs = next(s for s in info["streams"] if s.get("codec_type") == "video")
    iw, ih = int(vs["width"]), int(vs["height"])
    if crop_rect and len(crop_rect) == 4:
        iw = max(2, int(iw * float(crop_rect[2])) // 2 * 2)
        ih = max(2, int(ih * float(crop_rect[3])) // 2 * 2)
    return iw, ih


def _prepare_pil_canvas(
    asset_path: Path,
    scene: dict[str, Any],
    width: int,
    height: int,
) -> Image.Image:
    """Готовит RGB-изображение в Pillow с точным соотношением сторон width:height (crop + evidence pillarbox)."""
    img = ImageOps.exif_transpose(Image.open(asset_path)).convert("RGB")
    crop_rect = scene.get("crop_rect")
    if crop_rect and len(crop_rect) == 4:
        x, y, w, h = [float(v) for v in crop_rect]
        iw, ih = img.size
        left = max(0, min(iw - 2, int(round(x * iw))))
        top = max(0, min(ih - 2, int(round(y * ih))))
        right = max(left + 2, min(iw, int(round((x + w) * iw))))
        bottom = max(top + 2, min(ih, int(round((y + h) * ih))))
        img = img.crop((left, top, right, bottom))

    iw, ih = img.size
    aspect = iw / float(max(1, ih))
    target_aspect = width / float(height)
    role = scene.get("role", "atmosphere")
    evidence_pillarbox = (role == "evidence") and (aspect < 1.4 or aspect > 2.1)

    if evidence_pillarbox:
        cw = max(width * 2, iw)
        ch = max(height * 2, int(round(cw / target_aspect)))
        cw = int(round(ch * target_aspect))
        # Cover background -> GaussianBlur + dim
        bg_scale = max(cw / float(iw), ch / float(ih))
        bg_w, bg_h = max(cw, int(round(iw * bg_scale))), max(ch, int(round(ih * bg_scale)))
        bg = img.resize((bg_w, bg_h), Image.Resampling.LANCZOS)
        bx0 = (bg_w - cw) // 2
        by0 = (bg_h - ch) // 2
        bg = bg.crop((bx0, by0, bx0 + cw, by0 + ch))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(16, cw // 80)))
        bg = ImageEnhance.Brightness(bg).enhance(0.68)

        fg_scale = min(cw / float(iw), ch / float(ih))
        fg_w, fg_h = max(1, int(round(iw * fg_scale))), max(1, int(round(ih * fg_scale)))
        fg = img.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
        bg.paste(fg, ((cw - fg_w) // 2, (ch - fg_h) // 2))
        return bg

    # Standard cover fit preserving full source resolution where possible
    if aspect > target_aspect:
        new_w = iw
        crop_w = int(round(ih * target_aspect))
        x0 = (iw - crop_w) // 2
        img = img.crop((x0, 0, x0 + crop_w, ih))
    elif aspect < target_aspect:
        crop_h = int(round(iw / target_aspect))
        y0 = (ih - crop_h) // 2
        img = img.crop((0, y0, iw, y0 + crop_h))

    # Ensure canvas is at least 1.5x output width so LANCZOS box sampling has plenty of detail
    min_w = int(round(width * 1.5))
    if img.width < min_w:
        min_h = int(round(min_w / target_aspect))
        img = img.resize((min_w, min_h), Image.Resampling.LANCZOS)
    return img


def _render_subpixel_pillow(
    asset_path: Path,
    out_clip: Path,
    scene: dict[str, Any],
    *,
    width: int,
    height: int,
    fps: int,
    preset: str,
    crf: int,
    threads: int,
    profile_v: str | None,
    grade_f: str,
    ass_path: Path | None,
) -> None:
    """Субпиксельный рендер движений zoom_in/zoom_out/pan_* через Pillow LANCZOS + rawvideo pipe."""
    render_frames = int(scene["render_frames"])
    motion = scene["motion"]
    canvas = _prepare_pil_canvas(asset_path, scene, width, height)
    bw, bh = float(canvas.width), float(canvas.height)

    vf_parts = [grade_f]
    if ass_path is not None:
        vf_parts.append(f"ass='{ass_path.as_posix()}'")
    vf_parts.append("setsar=1,format=yuv420p")

    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-f", "rawvideo", "-pixel_format", "rgb24",
        "-video_size", f"{width}x{height}",
        "-framerate", str(fps),
        "-i", "-",
        "-vf", ",".join(vf_parts),
        "-frames:v", str(render_frames),
        "-r", str(fps),
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        *(["-profile:v", profile_v] if profile_v else []),
        "-pix_fmt", "yuv420p",
        *(["-threads", str(threads)] if threads > 0 else []),
        str(out_clip),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    denom = float(max(1, render_frames - 1))

    try:
        for i in range(render_frames):
            t = i / denom
            s = t * t * (3.0 - 2.0 * t)
            if motion == "zoom_in":
                z = 1.0 + 0.09 * s
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * 0.5, (bh - box_h) * 0.5
            elif motion == "zoom_out":
                z = 1.09 - 0.09 * s
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * 0.5, (bh - box_h) * 0.5
            elif motion == "pan_lr":
                z = 1.10
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * s, (bh - box_h) * 0.5
            elif motion == "pan_rl":
                z = 1.10
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * (1.0 - s), (bh - box_h) * 0.5
            elif motion == "pan_tb":
                z = 1.12
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * 0.5, (bh - box_h) * s
            elif motion == "pan_bt":
                z = 1.12
                box_w, box_h = bw / z, bh / z
                x0, y0 = (bw - box_w) * 0.5, (bh - box_h) * (1.0 - s)
            else:
                box_w, box_h = bw, bh
                x0, y0 = 0.0, 0.0

            frame = canvas.resize((width, height), Image.Resampling.LANCZOS, box=(x0, y0, x0 + box_w, y0 + box_h))
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    stderr_out = ""
    if proc.stderr:
        stderr_out = proc.stderr.read().decode("utf-8", errors="replace")
        proc.stderr.close()
    ret = proc.wait()
    if ret != 0:
        raise subprocess.CalledProcessError(ret, cmd, stderr=stderr_out)


def _render_scene_clip(
    asset_path: Path,
    out_clip: Path,
    scene: dict[str, Any],
    *,
    width: int,
    height: int,
    fps: int,
    preset: str,
    crf: int,
    threads: int,
    profile_v: str | None,
    tmp_dir: Path,
) -> None:
    render_frames = int(scene["render_frames"])
    dur_frames = int(scene["dur_frames"])
    motion = scene["motion"]
    role = scene["role"]
    is_video = asset_path.suffix.lower() in VIDEO_EXTS
    up_w, up_h = width * 2, height * 2

    crop_f = _build_crop_filter(scene)
    grade_f = _build_grade_filter(scene.get("grade", "none"))
    ass_path = _build_ass_overlay(scene, tmp_dir / f"{out_clip.stem}.ass", dur_frames, fps, width, height)

    # Subpixel Pillow LANCZOS pipeline for still images with zoom/pan motions
    if not is_video and motion in ("zoom_in", "zoom_out", "pan_lr", "pan_rl", "pan_tb", "pan_bt"):
        _render_subpixel_pillow(
            asset_path, out_clip, scene,
            width=width, height=height, fps=fps,
            preset=preset, crf=crf, threads=threads, profile_v=profile_v,
            grade_f=grade_f, ass_path=ass_path,
        )
        return

    iw, ih = _source_dimensions(asset_path, scene.get("crop_rect"))
    aspect = iw / float(max(1, ih))
    evidence_pillarbox = (role == "evidence") and (motion != "pan_lr_wide") and (aspect < 1.4 or aspect > 2.1)

    def _fit_filter(tw: int, th: int) -> str:
        if evidence_pillarbox:
            return (
                f"split[bg][fg];"
                f"[bg]scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={tw}:{th},boxblur=25:5,eq=brightness=-0.25[bgb];"
                f"[fg]scale={tw}:{th}:force_original_aspect_ratio=decrease:flags=lanczos[fgb];"
                f"[bgb][fgb]overlay=(W-w)/2:(H-h)/2"
            )
        return f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,crop={tw}:{th}"

    if is_video:
        trim_start = float(scene.get("trim_start_sec", 0))
        trim_end = scene.get("trim_end_sec")
        speed = float(scene.get("video_speed", 1))
        # Preserve source timestamps across coarse seeking. Cut before retiming,
        # and use a fine time base so slow motion does not quantize source PTS.
        trim = f"trim=start={trim_start:.9f}"
        if trim_end is not None:
            trim += f":end={float(trim_end):.9f}"
        pre_chain = [trim, "settb=AVTB", f"setpts=(PTS-STARTPTS)/{speed:.9f}",
                     f"fps={fps}:eof_action=pass"]
        if crop_f:
            pre_chain.append(crop_f)
        pre_chain.append(_fit_filter(width, height))
        pre_chain.append(grade_f)
        # Only fill a missing tail. render_frames includes the outgoing xfade
        # handle, while dur_frames remains the exact length on the timeline.
        pre_chain.extend([f"tpad=stop_mode=clone:stop={render_frames}",
                          f"trim=end_frame={render_frames}", f"setpts=N/({fps}*TB)"])
        if ass_path is not None:
            pre_chain.append(f"ass='{ass_path.as_posix()}'")
        pre_chain.append("setsar=1,format=yuv420p")
        cmd = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-copyts", "-start_at_zero", "-ss", f"{max(0, trim_start - 1):.9f}", "-i", str(asset_path),
            "-an", "-vf", ",".join(pre_chain),
            "-frames:v", str(render_frames),
            "-r", str(fps),
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            *(["-profile:v", profile_v] if profile_v else []),
            "-pix_fmt", "yuv420p",
            *(["-threads", str(threads)] if threads > 0 else []),
            str(out_clip),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return

    # Still image: hold or pan_lr_wide
    n_denom = max(1, render_frames - 1)
    parts: list[str] = []
    if crop_f:
        parts.append(crop_f)
    if motion == "pan_lr_wide":
        parts.append(
            f"scale=-2:{up_h}:flags=lanczos,"
            f"pad=max(iw\\,{up_w}):{up_h}:(ow-iw)/2:0:black,"
            f"crop={up_w}:{up_h}:'max(0,(iw-{up_w})*n/{n_denom})':0,"
            f"scale={width}:{height}:flags=lanczos"
        )
    else:
        parts.append(_fit_filter(width, height))
    parts.append(grade_f)
    if ass_path is not None:
        parts.append(f"ass='{ass_path.as_posix()}'")
    parts.append("setsar=1,format=yuv420p")

    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-loop", "1", "-framerate", str(fps), "-i", str(asset_path),
        "-vf", ",".join(parts),
        "-frames:v", str(render_frames),
        "-r", str(fps),
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        *(["-profile:v", profile_v] if profile_v else []),
        "-pix_fmt", "yuv420p",
        *(["-threads", str(threads)] if threads > 0 else []),
        str(out_clip),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def _merge_xfade_batch(
    items: list[tuple[Path, dict[str, Any]]],
    td_frames: int,
    fps: int,
    out_path: Path,
    preset: str,
    crf: int,
    threads: int,
    profile_v: str | None = None,
) -> Path:
    if len(items) == 1:
        return items[0][0]

    inputs: list[str] = []
    for path, _ in items:
        inputs.extend(["-i", str(path)])

    td_sec = td_frames / float(fps)
    fc_parts: list[str] = []
    prev_lbl = "[0:v]"
    batch_start_frame = int(items[0][1]["start_frame"])

    for i in range(1, len(items)):
        sc = items[i][1]
        tr = sc["transition"]
        ff_tr = tr if tr in TRANSITIONS - {"cut"} else "fade"
        offset_frames = int(sc["start_frame"]) - batch_start_frame
        offset_sec = max(0.0, offset_frames / float(fps))
        out_lbl = "[vout]" if i == len(items) - 1 else f"[v{i}]"
        fc_parts.append(
            f"{prev_lbl}[{i}:v]xfade=transition={ff_tr}:duration={td_sec:.6f}:offset={offset_sec:.6f}{out_lbl}"
        )
        prev_lbl = out_lbl

    cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        *inputs,
        "-filter_complex", ";".join(fc_parts),
        "-map", "[vout]",
        "-r", str(fps),
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        *(["-profile:v", profile_v] if profile_v else []),
        "-pix_fmt", "yuv420p",
        *(["-threads", str(threads)] if threads > 0 else []),
        str(out_path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return out_path


def _stitch_timeline(
    clip_items: list[tuple[Path, dict[str, Any]]],
    td_frames: int,
    fps: int,
    out_video: Path,
    preset: str,
    crf: int,
    threads: int,
    profile_v: str | None,
    tmp_dir: Path,
) -> Path:
    """Группирует сцены по cut, внутри xfade-блока строит независимое дерево батчей <= 10 (в 3-4x быстрее)."""
    blocks: list[list[tuple[Path, dict[str, Any]]]] = []
    for item in clip_items:
        _, sc = item
        if not blocks or sc["transition"] == "cut":
            blocks.append([item])
        else:
            blocks[-1].append(item)

    block_files: list[Path] = []
    for b_idx, block in enumerate(blocks):
        level = 0
        current = block
        while len(current) > 1:
            next_level: list[tuple[Path, dict[str, Any]]] = []
            for s_idx, pos in enumerate(range(0, len(current), 10)):
                chunk = current[pos:pos + 10]
                if len(chunk) == 1:
                    next_level.append(chunk[0])
                    continue
                out_b = tmp_dir / f"block_{b_idx:03d}_l{level}_{s_idx:02d}.mp4"
                _merge_xfade_batch(chunk, td_frames, fps, out_b, preset, crf, threads, profile_v)
                meta = dict(chunk[0][1])
                # Transition into the next chunk comes from chunk[0]'s transition; internal transitions already merged
                next_level.append((out_b, meta))
            current = next_level
            level += 1
        block_files.append(current[0][0])

    if len(block_files) == 1:
        if block_files[0] != out_video:
            shutil.copy2(block_files[0], out_video)
        return out_video

    cuts_txt = tmp_dir / "concat_blocks.txt"
    cuts_txt.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in block_files) + "\n", encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-f", "concat", "-safe", "0", "-i", str(cuts_txt),
            "-c:v", "copy",
            str(out_video),
        ],
        check=True, capture_output=True, text=True,
    )
    return out_video


def verify_output(out_mp4: Path, expected_frames: int, expected_audio_sec: float) -> None:
    subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", str(out_mp4)],
        check=True, capture_output=True, text=True,
    )
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(out_mp4), "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    )
    actual_frames = ffprobe_nb_frames(out_mp4)
    if abs(actual_frames - expected_frames) > 1:
        raise RuntimeError(
            f"Расхождение кадров после склейки: ожидалось {expected_frames}, получено {actual_frames}"
        )
    actual_dur = ffprobe_duration(out_mp4)
    if abs(actual_dur - expected_audio_sec) > 1.2:
        raise RuntimeError(
            f"Длительность итогового файла ({actual_dur:.2f}с) не совпадает с аудио ({expected_audio_sec:.2f}с)"
        )


def _normalize_legacy_scene(sc: dict[str, Any], idx: int) -> dict[str, Any]:
    """Обратная совместимость со старым timeline.json (без id/motion/role/dur_frames)."""
    if "render_frames" in sc and "id" in sc and "motion" in sc:
        return sc
    st = int(sc["start_frame"])
    en = int(sc["end_frame"])
    dur = max(1, en - st)
    return {
        **sc,
        "id": sc.get("id", f"S{idx + 1:02d}"),
        "role": sc.get("role", "evidence"),
        "dur_frames": dur,
        "render_frames": dur,
        "motion": sc.get("motion", "zoom_in"),
        "transition": sc.get("transition", "cut"),
        "crop_rect": sc.get("crop_rect"),
        "grade": sc.get("grade", "none"),
        "graphics": sc.get("graphics"),
        "sfx": sc.get("sfx", "none"),
    }


def render_dots_project(work_dir: Path, voice_path: Path, out_mp4: Path) -> tuple[Path, Path]:
    work_dir = Path(work_dir)
    tl_path = work_dir / "timeline.json"
    if not tl_path.is_file():
        raise FileNotFoundError(f"Не найден timeline.json в {work_dir}")
    tl = json.loads(tl_path.read_text(encoding="utf-8"))

    width = int(tl.get("width", 1280))
    height = int(tl.get("height", 720))
    fps = int(tl.get("fps", 30))
    preset = str(tl.get("preset", "veryfast"))
    crf = int(tl.get("crf", 21))
    threads = int(tl.get("threads", 0))
    td_frames = int(tl.get("td_frames", 12))
    two_pass_ln = bool(tl.get("two_pass_loudnorm", False))
    music_mode = str(tl.get("music_mode", "dark_ambient"))
    mode = str(tl.get("mode", "draft"))
    profile_v = "high" if mode == "prod" else None
    raw_scenes = tl.get("scenes", [])
    if not raw_scenes:
        raise ValueError("timeline.json не содержит сцен")
    scenes = [_normalize_legacy_scene(sc, i) for i, sc in enumerate(raw_scenes)]

    tmp_dir = work_dir / "tmp_clips"
    tmp_dir.mkdir(exist_ok=True)

    clip_items: list[tuple[Path, dict[str, Any]]] = []
    for idx, sc in enumerate(scenes):
        asset_path = work_dir / sc["asset"]
        if not asset_path.is_file():
            raise FileNotFoundError(f"Ассет не найден: {asset_path}")
        sig_payload = json.dumps({
            "renderer": "video_trim_v3" if asset_path.suffix.lower() in VIDEO_EXTS else "subpixel_v2",
            "sc": sc, "w": width, "h": height, "fps": fps, "mode": mode,
            "mtime": asset_path.stat().st_mtime_ns,
        }, sort_keys=True)
        sig = hashlib.md5(sig_payload.encode("utf-8")).hexdigest()[:10]
        clip_path = tmp_dir / f"{idx + 1:03d}_{sc['id']}_{sig}.mp4"
        if not clip_path.is_file():
            log.info("Рендер %s (%s, %s, %d кадра)...", sc["id"], sc["motion"], asset_path.name, sc["render_frames"])
            _render_scene_clip(
                asset_path, clip_path, sc,
                width=width, height=height, fps=fps,
                preset=preset, crf=crf, threads=threads, profile_v=profile_v, tmp_dir=tmp_dir,
            )
        clip_items.append((clip_path, sc))

    video_only = tmp_dir / f"video_only_{mode}.mp4"
    _stitch_timeline(clip_items, td_frames, fps, video_only, preset, crf, threads, profile_v, tmp_dir)

    audio_dur = ffprobe_duration(voice_path)
    whoosh_times: list[float] = []
    impact_times: list[float] = []
    clip_audio: list[ClipAudio] = []
    for sc in scenes:
        t_sec = sc["start_frame"] / float(fps)
        sfx = sc.get("sfx", "none")
        if sfx in ("whoosh", "whoosh_and_impact"):
            whoosh_times.append(t_sec)
        if sfx in ("impact", "whoosh_and_impact"):
            impact_times.append(t_sec)
        asset_path = work_dir / sc["asset"]
        if (sc.get("video_muted", True) is False and asset_path.suffix.lower() in VIDEO_EXTS
                and any(stream["codec_type"] == "audio" for stream in ffprobe_info(asset_path)["streams"])):
            clip_audio.append(ClipAudio(
                asset_path, sc.get("trim_start_sec", 0), sc.get("trim_end_sec"),
                sc.get("video_speed", 1), t_sec, sc["dur_frames"] / fps,
            ))

    mixed_audio = tmp_dir / f"mixed_audio_{mode}.m4a"
    render_mixed_audio(
        voice_path, mixed_audio, audio_dur,
        whoosh_times=whoosh_times,
        impact_times=impact_times,
        music_mode=music_mode,
        project_music=work_dir / tl["music_file"] if tl.get("music_file") else None,
        clip_audio=clip_audio,
        two_pass=two_pass_ln,
    )

    mux_cmd = [
        "ffmpeg", "-nostdin", "-y", "-v", "error",
        "-i", str(video_only),
        "-i", str(mixed_audio),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "copy",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    subprocess.run(mux_cmd, check=True, capture_output=True, text=True)

    expected_frames = int(scenes[-1]["end_frame"])
    verify_output(out_mp4, expected_frames, audio_dur)

    sheet_path = work_dir / "draft_contact_sheet.jpg"
    if not sheet_path.is_file() and "start_ms" in scenes[0]:
        generate_contact_sheet(work_dir, scenes, sheet_path)
    elif not sheet_path.is_file():
        # Legacy fallback contact sheet
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(out_mp4),
             "-vf", "scale=480:270,tile=4x3", "-frames:v", "1", str(sheet_path)],
            check=True, capture_output=True, text=True,
        )

    return out_mp4, sheet_path
