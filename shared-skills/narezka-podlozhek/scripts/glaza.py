#!/usr/bin/env python3
"""Профиль закрытия глаз по кадрам: моргания и опущенные веки.

Запускается из narezka.py через uv (mediapipe ставится изолированно):
  uv run --no-project --python 3.12 --with mediapipe --with opencv-python-headless \
      python glaza.py --model face_landmarker.task --out profile.json видео...

На выходе {путь: {"fps": .., "t": [..], "closed": [..]}}; closed — max(eyeBlinkLeft, eyeBlinkRight)
из blendshapes mediapipe, 0 — открыты, 1 — закрыты; -1 — лица в кадре нет.
"""
import argparse, json
import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision


def profile(path, landmarker):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    t, closed, i = [], [], 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (480, int(480 * h / w)))
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(small, cv2.COLOR_BGR2RGB))
        res = landmarker.detect_for_video(img, int(i * 1000 / fps))
        if res.face_blendshapes:
            bs = {c.category_name: c.score for c in res.face_blendshapes[0]}
            closed.append(round(max(bs['eyeBlinkLeft'], bs['eyeBlinkRight']), 3))
        else:
            closed.append(-1)
        t.append(round(i / fps, 3))
        i += 1
    cap.release()
    return {'fps': fps, 't': t, 'closed': closed}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('videos', nargs='+')
    ap.add_argument('--model', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    out = {}
    for v in a.videos:
        opts = vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=a.model),
                                            running_mode=vision.RunningMode.VIDEO,
                                            output_face_blendshapes=True, num_faces=1)
        with vision.FaceLandmarker.create_from_options(opts) as lm:
            out[v] = profile(v, lm)
    json.dump(out, open(a.out, 'w'))


if __name__ == '__main__':
    main()
