"""Strict validator and timeline compiler for CONTRACT v4.0 (hermes-01)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from dataclasses import dataclass
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS

ROOT_REQUIRED = {"schema_version", "project_id", "mode", "audio_file", "scenes"}
ROOT_ALLOWED = ROOT_REQUIRED | {"music_file", "music_mode", "transition_ms", "audio_tolerance_ms", "alignment_mode"}

SCENE_REQUIRED = {"id", "start_ms", "end_ms", "file", "role", "motion", "transition"}
SCENE_ALLOWED = SCENE_REQUIRED | {
    "crop", "grade", "graphics", "sfx", "fallback",
    "act", "word_anchor", "replica", "note",
    "trim_start_sec", "trim_end_sec", "video_speed", "video_muted",
}

ROLES = {"evidence", "atmosphere"}
MOTIONS = {"hold", "zoom_in", "zoom_out", "pan_lr", "pan_rl", "pan_tb", "pan_bt", "pan_lr_wide"}
TRANSITIONS = {"cut", "fade", "smoothleft", "smoothright", "wiperight", "zoomin", "dissolve"}
GRADES = {"none", "moody_desat", "warm_sepia", "archival_bw"}
GRAPHICS_TYPES = {"date_badge", "chapter_tag", "metric_counter", "subtle_caption"}
GRAPHICS_POSITIONS = {"lower_third_clean", "top_left_minimal"}
SFX_VALUES = {"none", "whoosh", "impact", "whoosh_and_impact"}
MUSIC_MODES = {"dark_ambient", "none"}

CROP_PRESETS: dict[str, tuple[float, float, float, float] | None] = {
    "auto": None,
    "none": None,
    "watermark_90": (0.0, 0.0, 0.90, 0.90),
    "letterbox_and_star": (0.03, 0.08, 0.88, 0.82),
    "quad_tl": (0.01, 0.01, 0.48, 0.48),
    "quad_tr": (0.51, 0.01, 0.48, 0.48),
    "quad_bl": (0.01, 0.51, 0.48, 0.48),
    "quad_br": (0.51, 0.51, 0.48, 0.48),
    "right_beads": (0.34, 0.03, 0.64, 0.94),
    "heads_center": (0.19, 0.18, 0.62, 0.62),
    "disc_and_mammoth": (0.20, 0.22, 0.52, 0.52),
    "femur_bl": (0.0, 0.45, 0.55, 0.55),
}

PROFILES = {
    "draft": {
        "width": 1280,
        "height": 720,
        "fps": 30,
        "zoompan_scale": "2560:1440",
        "preset": "veryfast",
        "crf": 21,
        "threads": 0,
        "two_pass_loudnorm": False,
    },
    "prod": {
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "zoompan_scale": "3840:2160",
        "preset": "medium",
        "crf": 18,
        "threads": 3,
        "two_pass_loudnorm": True,
    },
}


@dataclass
class CompileResult:
    ok: bool
    status: str  # "OK" | "VALIDATION_FAILED"
    errors: list[str]
    warnings: list[str]
    timeline: dict[str, Any] | None
    timeline_path: Path | None
    contact_sheet_path: Path | None


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _fmt_ms(ms: int) -> str:
    sign = "-" if ms < 0 else ""
    ms = abs(int(ms))
    total_s, rem_ms = divmod(ms, 1000)
    m, s = divmod(total_s, 60)
    tenths = rem_ms // 100
    return f"{sign}{m}:{s:02d}.{tenths}"


def ffprobe_info(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,duration",
        "-of", "json", str(path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


def ffprobe_duration_ms(path: Path) -> int:
    info = ffprobe_info(path)
    dur = float(info["format"]["duration"])
    return int(round(dur * 1000))


def _safe_media_path(work_dir: Path, filename: str) -> Path | None:
    if not filename or not isinstance(filename, str):
        return None
    if "\n" in filename or "\r" in filename or filename.strip() != filename:
        return None
    p = Path(filename)
    if p.is_absolute() or p.name != filename or filename in {".", ".."}:
        return None
    root_resolved = work_dir.resolve()
    for base in (work_dir, work_dir / "scenes"):
        cand = base / filename
        try:
            if cand.is_file() and cand.resolve().is_relative_to(root_resolved):
                return cand
        except OSError:
            continue
    return None


def _norm_tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold().replace("ё", "е"))


def _resolve_crop_spec(crop: Any, role: str) -> dict[str, Any]:
    if crop is None or crop == "auto":
        if role == "atmosphere":
            return {"mode": "preset", "name": "watermark_90", "rect": CROP_PRESETS["watermark_90"]}
        return {"mode": "none", "name": "none", "rect": None}
    if isinstance(crop, str):
        rect = CROP_PRESETS.get(crop)
        if rect is None:
            return {"mode": "none", "name": "none", "rect": None}
        return {"mode": "preset", "name": crop, "rect": rect}
    if isinstance(crop, list) and len(crop) == 4:
        return {"mode": "rect", "name": "custom", "rect": tuple(float(v) for v in crop)}
    return {"mode": "none", "name": "none", "rect": None}


def _extract_mid_frame_pil(asset: Path, crop_rect: tuple[float, float, float, float] | None,
                           scene: dict[str, Any]) -> Image.Image:
    if asset.suffix.lower() in VIDEO_EXTS:
        dur_ms = ffprobe_duration_ms(asset)
        source_duration = dur_ms / 1000
        start = scene.get("trim_start_sec", 0)
        end = min(scene.get("trim_end_sec") or source_duration, source_duration)
        if "video_speed" in scene:
            source_play_time = (scene["end_ms"] - scene["start_ms"]) / 1000 * scene["video_speed"]
            end = min(end, start + source_play_time)
        mid_sec = (start + end) / 2
        raw = subprocess.check_output(
            ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{mid_sec:.3f}",
             "-i", str(asset), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
            timeout=30,
        )
        img = Image.open(BytesIO(raw)).convert("RGB")
    else:
        img = Image.open(asset).convert("RGB")
    if crop_rect is not None:
        x, y, w, h = crop_rect
        iw, ih = img.size
        left = max(0, min(iw - 1, int(round(x * iw))))
        top = max(0, min(ih - 1, int(round(y * ih))))
        right = max(left + 1, min(iw, int(round((x + w) * iw))))
        bottom = max(top + 1, min(ih, int(round((y + h) * ih))))
        img = img.crop((left, top, right, bottom))
    return img


def generate_contact_sheet(work_dir: Path, compiled_scenes: list[dict[str, Any]], out_path: Path) -> Path:
    cell_w, cell_h = 480, 270
    cols = 4 if len(compiled_scenes) <= 16 else 5
    rows = max(1, math.ceil(len(compiled_scenes) / cols))
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (16, 19, 25))
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font = ImageFont.truetype(font_path, 16) if Path(font_path).is_file() else ImageFont.load_default()
    draw = ImageDraw.Draw(sheet)

    for idx, sc in enumerate(compiled_scenes):
        r, c = divmod(idx, cols)
        ox, oy = c * cell_w, r * cell_h
        asset_path = work_dir / sc["asset"]
        crop_rect = sc.get("crop_rect")
        if isinstance(crop_rect, list):
            crop_rect = tuple(crop_rect)
        try:
            img = _extract_mid_frame_pil(asset_path, crop_rect, sc)
            scale = min(cell_w / img.width, cell_h / img.height)
            nw, nh = max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale)))
            resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
            px = ox + (cell_w - nw) // 2
            py = oy + (cell_h - nh) // 2
            sheet.paste(resized, (px, py))
        except Exception:
            draw.rectangle([ox + 2, oy + 2, ox + cell_w - 2, oy + cell_h - 2], fill=(45, 20, 20))

        fname = Path(sc["asset"]).name
        if len(fname) > 26:
            fname = fname[:23] + "..."
        label = f"{sc['id']} | {_fmt_ms(sc['start_ms'])}-{_fmt_ms(sc['end_ms'])} | {fname}"
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.rectangle([ox + 6, oy + 6, ox + 14 + tw, oy + 12 + th], fill=(10, 12, 16))
        draw.text((ox + 10, oy + 8), label, font=font, fill=(255, 214, 109))

    sheet.save(out_path, format="JPEG", quality=88)
    return out_path


def _audit_whisper(
    work_dir: Path,
    audio_path: Path,
    scenes: list[dict[str, Any]],
    transcribe_fn: Callable[[Path], list[dict[str, Any]]] | None = None,
) -> list[str]:
    warnings: list[str] = []
    cache_path = work_dir / "whisper_words.json"
    audio_hash = hashlib.sha256(audio_path.read_bytes()).hexdigest()
    words: list[dict[str, Any]] | None = None

    if cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cache, dict) and cache.get("audio_sha256") == audio_hash and isinstance(cache.get("words"), list):
                words = cache["words"]
        except Exception:
            words = None

    if words is None and transcribe_fn is not None:
        try:
            words = transcribe_fn(audio_path)
            cache_path.write_text(
                json.dumps({"audio_sha256": audio_hash, "words": words}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            warnings.append(f"WHISPER | audit | Не удалось выполнить Whisper-аудит: {exc}")
            return warnings

    if not words:
        return warnings

    tokens: list[tuple[str, float]] = []
    for w in words:
        for tok in _norm_tokens(str(w.get("word", ""))):
            tokens.append((tok, float(w.get("start", 0.0))))
    if not tokens:
        return warnings

    cursor = 0
    for sc in scenes:
        anchor = (sc.get("word_anchor") or "").strip()
        if not anchor:
            continue
        q = _norm_tokens(anchor)
        if not q:
            continue
        q_str = " ".join(q)
        n = len(q)
        best_idx = None
        best_score = 0.0
        for idx in range(cursor, len(tokens)):
            for span in (n, max(1, n - 1), n + 1):
                if idx + span > len(tokens):
                    continue
                cand = " ".join(t[0] for t in tokens[idx:idx + span])
                score = SequenceMatcher(None, q_str, cand).ratio()
                if score > best_score + 1e-6:
                    best_score = score
                    best_idx = idx
            if best_score >= 0.96 and idx > cursor:
                break

        if best_idx is None or best_score < 0.70:
            warnings.append(f"{sc['id']} | word_anchor | Якорь «{anchor}» не найден в Whisper (score={best_score:.2f})")
            continue

        found_ms = int(round(tokens[best_idx][1] * 1000))
        diff_ms = found_ms - int(sc["start_ms"])
        if abs(diff_ms) > 1500:
            warnings.append(
                f"{sc['id']} | word_anchor | «{anchor}» по Whisper на {_fmt_ms(found_ms)}, "
                f"по плану на {_fmt_ms(sc['start_ms'])} (разница {diff_ms:+d} мс)"
            )
        cursor = best_idx + 1

    return warnings


def compile_project(
    work_dir: Path,
    *,
    transcribe_fn: Callable[[Path], list[dict[str, Any]]] | None = None,
    generate_sheet: bool = True,
    submit_check: bool = False,
) -> CompileResult:
    work_dir = Path(work_dir)
    sb_path = work_dir / "storyboard.json"
    err_path = work_dir / "validation_errors.txt"
    tl_path = work_dir / "timeline.json"

    errors: list[str] = []
    warnings: list[str] = []

    if not sb_path.is_file():
        errors.append("ROOT | storyboard.json | файл не найден")
        err_path.write_text("\n".join(errors) + "\n", encoding="utf-8")
        tl_path.unlink(missing_ok=True)
        return CompileResult(False, "VALIDATION_FAILED", errors, warnings, None, None, None)

    try:
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"ROOT | storyboard.json | некорректный JSON: {exc}")
        err_path.write_text("\n".join(errors) + "\n", encoding="utf-8")
        tl_path.unlink(missing_ok=True)
        return CompileResult(False, "VALIDATION_FAILED", errors, warnings, None, None, None)

    if not isinstance(sb, dict):
        errors.append("ROOT | storyboard.json | корень должен быть JSON-объектом")
        err_path.write_text("\n".join(errors) + "\n", encoding="utf-8")
        tl_path.unlink(missing_ok=True)
        return CompileResult(False, "VALIDATION_FAILED", errors, warnings, None, None, None)

    for key in sorted(set(sb.keys()) - ROOT_ALLOWED):
        errors.append(f"ROOT | {key} | неизвестное поле вне CONTRACT v4.0")
    for key in sorted(ROOT_REQUIRED):
        if key not in sb:
            errors.append(f"ROOT | {key} | отсутствует обязательное поле")

    if "schema_version" in sb and sb["schema_version"] != "4.0":
        errors.append(f"ROOT | schema_version | ожидалось '4.0', получено {sb['schema_version']!r}")

    pid = sb.get("project_id")
    if "project_id" in sb and (not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", pid)):
        errors.append(f"ROOT | project_id | должен быть непустым ASCII/slug, получено {pid!r}")

    mode = sb.get("mode")
    if "mode" in sb and mode not in PROFILES:
        errors.append(f"ROOT | mode | допустимо 'draft' или 'prod', получено {mode!r}")

    alignment_mode = sb.get("alignment_mode", "manual")
    if alignment_mode not in ("manual", "auto_whisper"):
        errors.append("ROOT | alignment_mode | допустимо 'manual' или 'auto_whisper'")
    pending_alignment = submit_check and alignment_mode == "auto_whisper"

    music_mode = sb.get("music_mode", "dark_ambient")
    if music_mode not in MUSIC_MODES:
        errors.append(f"ROOT | music_mode | допустимо 'dark_ambient' или 'none', получено {music_mode!r}")

    music_file = sb.get("music_file")
    music_path = None
    if music_file is not None:
        music_path = _safe_media_path(work_dir, music_file)
        if music_path is None:
            errors.append("ROOT | music_file | требуется имя аудиофайла из пакета")
        else:
            try:
                if not any(s.get("codec_type") == "audio" for s in ffprobe_info(music_path)["streams"]):
                    errors.append("ROOT | music_file | отсутствует аудиопоток")
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                errors.append("ROOT | music_file | файл не читается")

    transition_ms = sb.get("transition_ms", 400)
    if not _is_int(transition_ms) or transition_ms not in (400, 500):
        errors.append(f"ROOT | transition_ms | допустимо только 400 или 500, получено {transition_ms!r}")
        transition_ms = 400

    audio_tolerance_ms = sb.get("audio_tolerance_ms", 1000)
    if not _is_int(audio_tolerance_ms) or audio_tolerance_ms < 0:
        errors.append(f"ROOT | audio_tolerance_ms | должно быть целым >= 0, получено {audio_tolerance_ms!r}")
        audio_tolerance_ms = 1000

    audio_file = sb.get("audio_file")
    audio_path: Path | None = None
    audio_ms: int | None = None
    if "audio_file" in sb:
        if not isinstance(audio_file, str) or not audio_file.strip():
            errors.append("AUDIO | audio_file | пустое или некорректное имя аудиофайла")
        else:
            cand_audio = work_dir / audio_file
            if Path(audio_file).name != audio_file or not cand_audio.is_file():
                errors.append(f"AUDIO | {audio_file} | файл не найден")
            else:
                try:
                    audio_ms = ffprobe_duration_ms(cand_audio)
                    audio_path = cand_audio
                except Exception as exc:
                    errors.append(f"AUDIO | {audio_file} | не читается ffprobe ({exc})")

    scenes = sb.get("scenes")
    if "scenes" in sb and (not isinstance(scenes, list) or len(scenes) == 0):
        errors.append("ROOT | scenes | должен быть непустым массивом")
        scenes = []
    elif not isinstance(scenes, list):
        scenes = []

    seen_ids: set[str] = set()
    resolved_scenes: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes):
        if not isinstance(sc, dict):
            errors.append(f"SCENE[{idx}] | scene | элемент должен быть объектом")
            continue

        sid = sc.get("id")
        sid_label = sid if isinstance(sid, str) and sid.strip() else f"SCENE[{idx}]"

        for k in sorted(set(sc.keys()) - SCENE_ALLOWED):
            errors.append(f"{sid_label} | {k} | неизвестное поле вне CONTRACT v4.0")
        for k in sorted(SCENE_REQUIRED):
            if k not in sc:
                errors.append(f"{sid_label} | {k} | отсутствует обязательное поле")

        if "id" in sc:
            if not isinstance(sid, str) or not sid.strip() or any(c in sid for c in ("/", "\\", "\x00")):
                errors.append(f"{sid_label} | id | должна быть непустая строка без разделителей пути")
            elif sid in seen_ids:
                errors.append(f"{sid_label} | id | дублирующийся id сцены")
            else:
                seen_ids.add(sid)

        for opt_str in ("act", "word_anchor", "replica", "note"):
            if opt_str in sc and sc[opt_str] is not None and not isinstance(sc[opt_str], str):
                errors.append(f"{sid_label} | {opt_str} | должно быть строкой")

        start_ms = sc.get("start_ms")
        end_ms = sc.get("end_ms")
        start_ok = _is_int(start_ms) and start_ms >= 0
        end_ok = _is_int(end_ms) and end_ms >= 0
        if "start_ms" in sc and not start_ok:
            errors.append(f"{sid_label} | start_ms | должно быть целым >= 0, получено {start_ms!r}")
        if "end_ms" in sc and not end_ok:
            errors.append(f"{sid_label} | end_ms | должно быть целым >= 0, получено {end_ms!r}")
        if not pending_alignment and start_ok and end_ok and end_ms <= start_ms:
            errors.append(f"{sid_label} | end_ms | должно быть > start_ms ({start_ms} >= {end_ms})")

        if not pending_alignment and idx == 0 and start_ok and start_ms != 0:
            errors.append(f"{sid_label} | start_ms | у первой сцены должно быть 0, получено {start_ms}")
        if not pending_alignment and idx > 0 and start_ok and isinstance(scenes[idx - 1], dict) and _is_int(scenes[idx - 1].get("end_ms")):
            prev_end = scenes[idx - 1]["end_ms"]
            if start_ms != prev_end:
                diff = start_ms - prev_end
                errors.append(
                    f"{sid_label} | start_ms | разрыв/нахлёст со сценой {scenes[idx - 1].get('id', idx - 1)}: "
                    f"ожидалось {prev_end}, получено {start_ms} ({diff:+d} мс)"
                )

        role = sc.get("role")
        if "role" in sc and role not in ROLES:
            errors.append(f"{sid_label} | role | допустимо 'evidence' или 'atmosphere', получено {role!r}")

        motion = sc.get("motion")
        if "motion" in sc and motion not in MOTIONS:
            errors.append(f"{sid_label} | motion | недопустимое движение {motion!r}")

        transition = sc.get("transition")
        if "transition" in sc:
            if transition not in TRANSITIONS:
                errors.append(f"{sid_label} | transition | недопустимый переход {transition!r}")
            elif idx == 0 and transition != "cut":
                errors.append(f"{sid_label} | transition | у первой сцены обязан быть 'cut', получено {transition!r}")

        crop_val = sc.get("crop", "auto")
        if isinstance(crop_val, str):
            if crop_val not in CROP_PRESETS:
                errors.append(f"{sid_label} | crop | неизвестный пресет {crop_val!r}")
        elif isinstance(crop_val, list):
            if len(crop_val) != 4 or not all(_is_num(v) for v in crop_val):
                errors.append(f"{sid_label} | crop | массив должен содержать ровно 4 числа [x, y, w, h]")
            else:
                cx, cy, cw, ch = [float(v) for v in crop_val]
                if cx < 0 or cy < 0 or cw <= 0 or ch <= 0 or cx + cw > 1.0 + 1e-6 or cy + ch > 1.0 + 1e-6:
                    errors.append(f"{sid_label} | crop | координаты [x,y,w,h] выходят за пределы 0.0..1.0: {crop_val}")
        else:
            errors.append(f"{sid_label} | crop | должно быть строкой-пресетом или массивом [x,y,w,h]")

        grade = sc.get("grade", "none")
        if grade not in GRADES:
            errors.append(f"{sid_label} | grade | недопустимая цветокоррекция {grade!r}")

        graphics = sc.get("graphics")
        if graphics is not None:
            if not isinstance(graphics, dict):
                errors.append(f"{sid_label} | graphics | должно быть null или объектом")
            else:
                g_keys = set(graphics.keys())
                if g_keys != {"type", "text", "position"}:
                    errors.append(f"{sid_label} | graphics | допустимы строго поля type, text, position; получено {sorted(g_keys)}")
                if graphics.get("type") not in GRAPHICS_TYPES:
                    errors.append(f"{sid_label} | graphics.type | недопустимый тип {graphics.get('type')!r}")
                if not isinstance(graphics.get("text"), str) or not graphics.get("text", "").strip():
                    errors.append(f"{sid_label} | graphics.text | должно быть непустой строкой")
                if graphics.get("position") not in GRAPHICS_POSITIONS:
                    errors.append(f"{sid_label} | graphics.position | недопустимая позиция {graphics.get('position')!r}")

        sfx = sc.get("sfx", "none")
        if sfx not in SFX_VALUES:
            errors.append(f"{sid_label} | sfx | недопустимый звук {sfx!r}")

        fb = sc.get("fallback")
        if fb is not None:
            if not isinstance(fb, str) or not fb.strip() or Path(fb).name != fb or Path(fb).suffix.lower() not in MEDIA_EXTS:
                errors.append(f"{sid_label} | fallback | должно быть null или точным именем медиафайла, получено {fb!r}")

        fn = sc.get("file")
        chosen_path: Path | None = None
        if "file" in sc:
            if not isinstance(fn, str) or not fn.strip():
                errors.append(f"{sid_label} | file | пустое имя файла")
            else:
                primary = _safe_media_path(work_dir, fn)
                if primary is not None:
                    chosen_path = primary
                elif isinstance(fb, str) and fb.strip():
                    fb_path = _safe_media_path(work_dir, fb)
                    if fb_path is not None:
                        chosen_path = fb_path
                        warnings.append(f"{sid_label} | использован fallback: {fb}")
                    else:
                        errors.append(f"{sid_label} | {fn} | файл не найден (fallback '{fb}' тоже не найден)")
                else:
                    errors.append(f"{sid_label} | {fn} | файл не найден (fallback отсутствует)")

        video_opts = {key: sc[key] for key in ("trim_start_sec", "trim_end_sec", "video_speed", "video_muted")
                      if key in sc}
        trim_start = video_opts.get("trim_start_sec", 0)
        trim_end = video_opts.get("trim_end_sec")
        speed = video_opts.get("video_speed", 1)
        start_valid = _is_num(trim_start) and trim_start >= 0
        end_valid = trim_end is None or (_is_num(trim_end) and trim_end > 0)
        if not start_valid:
            errors.append(f"{sid_label} | trim_start_sec | требуется число >= 0")
        if not end_valid or (start_valid and trim_end is not None and end_valid and trim_end <= trim_start):
            errors.append(f"{sid_label} | trim_end_sec | требуется число больше trim_start_sec или null")
        if not _is_num(speed) or not 0.25 <= speed <= 4:
            errors.append(f"{sid_label} | video_speed | диапазон от 0.25 до 4")
        if not isinstance(video_opts.get("video_muted", True), bool):
            errors.append(f"{sid_label} | video_muted | требуется true или false")

        media_aspect: float | None = None
        if chosen_path is not None:
            try:
                info = ffprobe_info(chosen_path)
                v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
                if chosen_path.suffix.lower() in VIDEO_EXTS and video_opts and v_stream is not None:
                    duration = v_stream.get("duration") or info.get("format", {}).get("duration")
                    if duration and duration != "N/A":
                        duration = float(duration)
                        if start_valid and trim_start >= duration:
                            errors.append(f"{sid_label} | trim_start_sec | начало за пределами клипа")
                        if end_valid and trim_end is not None and trim_end > duration + 0.05:
                            errors.append(f"{sid_label} | trim_end_sec | конец за пределами клипа")
                if v_stream and v_stream.get("width") and v_stream.get("height"):
                    media_aspect = float(v_stream["width"]) / float(v_stream["height"])
                else:
                    errors.append(f"{sid_label} | {chosen_path.name} | не найден видео/графический поток")
            except Exception as exc:
                errors.append(f"{sid_label} | {chosen_path.name} | не читается ffprobe ({exc})")

        resolved_scenes.append({
            "raw": sc,
            "id": sid_label,
            "asset": chosen_path.relative_to(work_dir).as_posix() if chosen_path else "",
            "aspect": media_aspect,
            "video": video_opts if chosen_path and chosen_path.suffix.lower() in VIDEO_EXTS else {},
        })

    for idx in range(0 if pending_alignment else len(scenes) - 1):
        sc_cur = scenes[idx]
        sc_nxt = scenes[idx + 1]
        if not isinstance(sc_cur, dict) or not isinstance(sc_nxt, dict):
            continue
        nxt_tr = sc_nxt.get("transition")
        if isinstance(nxt_tr, str) and nxt_tr in TRANSITIONS - {"cut"}:
            if _is_int(sc_cur.get("start_ms")) and _is_int(sc_cur.get("end_ms")) and (sc_cur["end_ms"] - sc_cur["start_ms"]) <= transition_ms:
                errors.append(f"{sc_cur.get('id', idx)} | transition | длительность сцены ({sc_cur['end_ms'] - sc_cur['start_ms']} мс) <= transition_ms ({transition_ms} мс)")
            if _is_int(sc_nxt.get("start_ms")) and _is_int(sc_nxt.get("end_ms")) and (sc_nxt["end_ms"] - sc_nxt["start_ms"]) <= transition_ms:
                errors.append(f"{sc_nxt.get('id', idx + 1)} | transition | длительность сцены ({sc_nxt['end_ms'] - sc_nxt['start_ms']} мс) <= transition_ms ({transition_ms} мс)")

    if not pending_alignment and audio_ms is not None and scenes and isinstance(scenes[-1], dict) and _is_int(scenes[-1].get("end_ms")):
        plan_end_ms = int(scenes[-1]["end_ms"])
        diff_ms = plan_end_ms - audio_ms
        if abs(diff_ms) > audio_tolerance_ms:
            errors.append(
                f"TIMING | {audio_file} | План: {_fmt_ms(plan_end_ms)} | Аудио: {_fmt_ms(audio_ms)} | "
                f"Разница: {_fmt_ms(diff_ms)} ({diff_ms:+d} мс > {audio_tolerance_ms} мс)"
            )

    if errors:
        err_path.write_text("\n".join(errors) + "\n", encoding="utf-8")
        tl_path.unlink(missing_ok=True)
        return CompileResult(False, "VALIDATION_FAILED", errors, warnings, None, None, None)

    err_path.unlink(missing_ok=True)

    if submit_check:
        return CompileResult(True, "OK", errors, warnings, None, None, None)

    profile = PROFILES[mode]
    fps = int(profile["fps"])
    td_frames = int(round(transition_ms * fps / 1000.0))

    timeline_scenes: list[dict[str, Any]] = []
    for idx, item in enumerate(resolved_scenes):
        sc = item["raw"]
        start_ms = int(sc["start_ms"])
        end_ms = int(sc["end_ms"])
        start_frame = int(round(start_ms * fps / 1000.0))
        end_frame = int(round(end_ms * fps / 1000.0))
        dur_frames = max(1, end_frame - start_frame)
        next_xfade = (idx + 1 < len(resolved_scenes)) and (resolved_scenes[idx + 1]["raw"]["transition"] != "cut")
        render_frames = dur_frames + td_frames if next_xfade else dur_frames

        crop_spec = _resolve_crop_spec(sc.get("crop", "auto"), sc["role"])
        timeline_scenes.append({
            "id": sc["id"],
            "act": sc.get("act"),
            "asset": item["asset"],
            "role": sc["role"],
            "start_ms": start_ms,
            "end_ms": end_ms,
            "start_frame": start_frame,
            "end_frame": end_frame,
            "dur_frames": dur_frames,
            "render_frames": render_frames,
            "motion": sc["motion"],
            "transition": sc["transition"],
            **item["video"],
            "crop_mode": crop_spec["mode"],
            "crop_name": crop_spec["name"],
            "crop_rect": list(crop_spec["rect"]) if crop_spec["rect"] else None,
            "grade": sc.get("grade", "none"),
            "graphics": sc.get("graphics"),
            "sfx": sc.get("sfx", "none"),
            "word_anchor": sc.get("word_anchor"),
            "replica": sc.get("replica"),
        })

    timeline = {
        "schema_version": "4.0",
        "mode": mode,
        "project_id": pid,
        "width": profile["width"],
        "height": profile["height"],
        "fps": fps,
        "zoompan_scale": profile["zoompan_scale"],
        "preset": profile["preset"],
        "crf": profile["crf"],
        "threads": profile["threads"],
        "two_pass_loudnorm": profile["two_pass_loudnorm"],
        "music_mode": music_mode,
        **({"music_file": music_path.relative_to(work_dir).as_posix()} if music_path else {}),
        "transition_ms": transition_ms,
        "td_frames": td_frames,
        "source_audio": audio_path.relative_to(work_dir).as_posix(),
        "audio_ms": audio_ms,
        "scenes": timeline_scenes,
    }

    hook_starts = sum(1 for sc in timeline_scenes if sc["start_ms"] < 15000)
    if hook_starts - 1 < 3:
        warnings.append(f"RHYTHM | hook | В первые 15 сек только {max(0, hook_starts - 1)} смен кадров (рекомендуется >= 3)")
    for sc in timeline_scenes:
        dur_ms = sc["end_ms"] - sc["start_ms"]
        if dur_ms > 10000 and sc["motion"] not in {"pan_lr_wide", "hold"}:
            warnings.append(f"{sc['id']} | rhythm | Длительность {dur_ms / 1000:.1f}с > 10с при motion={sc['motion']}")

    if audio_path is not None and any(sc.get("word_anchor") for sc in scenes):
        warnings.extend(_audit_whisper(work_dir, audio_path, scenes, transcribe_fn=transcribe_fn))

    tl_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    sheet_path: Path | None = None
    if generate_sheet:
        sheet_path = generate_contact_sheet(work_dir, timeline_scenes, work_dir / "draft_contact_sheet.jpg")

    return CompileResult(True, "OK", errors, warnings, timeline, tl_path, sheet_path)


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Validate storyboard.json v4.0 and compile timeline.json")
    parser.add_argument("project_dir", help="Project directory containing storyboard.json")
    parser.add_argument("--no-sheet", action="store_true", help="Skip contact sheet generation")
    parser.add_argument("--submit-check", action="store_true", help="Validate inputs before queueing a Studio ZIP")
    args = parser.parse_args()

    res = compile_project(Path(args.project_dir), generate_sheet=not args.no_sheet, submit_check=args.submit_check)
    if not res.ok:
        print("VALIDATION_FAILED")
        for err in res.errors:
            print(err)
        sys.exit(1)

    print("VALIDATION_OK")
    for w in res.warnings:
        print(f"WARNING: {w}")
    print(f"timeline: {res.timeline_path}")
    if res.contact_sheet_path:
        print(f"contact_sheet: {res.contact_sheet_path}")
