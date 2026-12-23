"""Генератор 3 концептов обложек (thumb_A.jpg, thumb_B.jpg, thumb_C.jpg) в эталонном стиле 50/50."""
from __future__ import annotations

import subprocess
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _three_layer_lines(title: str) -> tuple[str, str, str]:
    words = [w.strip(".,!?:;«»\"'") for w in title.replace("_", " ").split() if w.strip()]
    if len(words) <= 2:
        top = "ТАЙНА"
        mid = " ".join(words).upper() if words else "ВРЕМЕНИ"
        bot = "ЧТО СКРЫТО ОТ НАС"
    elif len(words) <= 4:
        top = words[0].upper()
        mid = " ".join(words[1:3]).upper()
        bot = " ".join(words[3:]).upper() or "ТЁМНАЯ СТОРОНА СМЫСЛА"
    else:
        top = " ".join(words[:2]).upper()
        mid = " ".join(words[2:5]).upper()
        bot = " ".join(words[5:8]).upper() or "ТЁМНАЯ СТОРОНА СМЫСЛА"
    return top, mid, bot


def generate_thumbnails(
    work_dir: Path,
    title: str,
    media_files: list[Path],
    font_path: str,
) -> list[Path]:
    """Генерирует thumb_A.jpg, thumb_B.jpg, thumb_C.jpg (1280x720) в композиции 50/50."""
    images = [p for p in media_files if p.suffix.lower() in IMAGE_EXTS and p.is_file()]
    if not images:
        return []

    top_txt, mid_txt, bot_txt = _three_layer_lines(title)
    top_f = work_dir / "_th_top.txt"
    mid_f = work_dir / "_th_mid.txt"
    bot_f = work_dir / "_th_bot.txt"
    top_f.write_text(top_txt, encoding="utf-8")
    mid_f.write_text(mid_txt, encoding="utf-8")
    bot_f.write_text(bot_txt, encoding="utf-8")

    variants = [
        ("thumb_A.jpg", images[0], "0x0B0F19", "#FFD600"),
        ("thumb_B.jpg", images[min(1, len(images) - 1)], "0x110C0A", "#FFD600"),
        ("thumb_C.jpg", images[min(2, len(images) - 1)], "0x091018", "#FFD600"),
    ]

    generated: list[Path] = []
    for fname, img_path, bg_hex, yellow_hex in variants:
        out_jpg = work_dir / fname
        vf = (
            f"scale=1280:720:force_original_aspect_ratio=increase,"
            f"crop=1280:720,"
            f"eq=contrast=1.20:saturation=1.18:brightness=-0.02,"
            f"drawbox=x=0:y=0:w=640:h=720:color={bg_hex}@0.92:t=fill,"
            f"drawbox=x=636:y=0:w=6:h=720:color={yellow_hex}@0.90:t=fill,"
            f"drawtext=fontfile={font_path}:textfile={top_f}:fontsize=42:fontcolor=white:x=48:y=190:shadowcolor=black@0.8:shadowx=2:shadowy=2,"
            f"drawtext=fontfile={font_path}:textfile={mid_f}:fontsize=76:fontcolor={yellow_hex}:x=48:y=260:shadowcolor=black@0.9:shadowx=3:shadowy=3,"
            f"drawtext=fontfile={font_path}:textfile={bot_f}:fontsize=30:fontcolor=#E5E7EB:x=48:y=380:shadowcolor=black@0.8:shadowx=2:shadowy=2"
        )
        cmd = [
            "ffmpeg", "-y", "-i", str(img_path),
            "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_jpg),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and out_jpg.is_file():
            generated.append(out_jpg)
    return generated
