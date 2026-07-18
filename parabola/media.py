"""メディア入出力。画像・動画からフレーム (numpy 配列) を取り出す。

静止画・アニメーション GIF は Pillow で読み込む。
mp4 等の動画コンテナは OpenCV (cv2) が導入されている場合のみ対応する。
"""

from __future__ import annotations

import os
from typing import Iterator

import numpy as np
from PIL import Image, ImageSequence

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
ANIMATED_EXTENSIONS = {".gif"}
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}


SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | ANIMATED_EXTENSIONS | VIDEO_EXTENSIONS


def is_video(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    return ext in VIDEO_EXTENSIONS or ext in ANIMATED_EXTENSIONS


def is_supported_media(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in SUPPORTED_EXTENSIONS


def find_media_files(root: str, recursive: bool = False) -> list[str]:
    """ディレクトリ内の対応メディアファイルをソート済みパスのリストで返す。"""
    if not os.path.isdir(root):
        raise NotADirectoryError(f"ディレクトリではありません: {root}")
    found = []
    if recursive:
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                path = os.path.join(dirpath, name)
                if is_supported_media(path):
                    found.append(path)
    else:
        for name in os.listdir(root):
            path = os.path.join(root, name)
            if os.path.isfile(path) and is_supported_media(path):
                found.append(path)
    return sorted(found)


def resize_frame(frame: np.ndarray, max_size: int) -> np.ndarray:
    """長辺が max_size 以下になるようアスペクト比を保って縮小する。"""
    h, w = frame.shape[:2]
    longest = max(h, w)
    if longest <= max_size:
        return frame
    scale = max_size / longest
    new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
    image = Image.fromarray(frame)
    return np.asarray(image.resize(new_size, Image.LANCZOS))


def load_image(path: str, grayscale: bool = False) -> np.ndarray:
    """静止画を uint8 配列として読み込む。"""
    with Image.open(path) as image:
        image = image.convert("L" if grayscale else "RGB")
        return np.asarray(image)


def iter_video_frames(
    path: str,
    frame_step: int = 1,
    max_frames: int | None = None,
    grayscale: bool = False,
) -> Iterator[tuple[int, float, np.ndarray]]:
    """動画から (フレーム番号, タイムスタンプ秒, 画素配列) を順に返す。

    frame_step ごとに 1 フレームをサンプリングする。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in ANIMATED_EXTENSIONS:
        yield from _iter_gif_frames(path, frame_step, max_frames, grayscale)
        return

    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            f"'{ext}' 形式の動画読み込みには OpenCV が必要です: pip install opencv-python-headless"
        ) from exc

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise IOError(f"動画を開けません: {path}")
    fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    emitted = 0
    index = 0
    try:
        while True:
            ok, frame_bgr = capture.read()
            if not ok:
                break
            if index % frame_step == 0:
                if grayscale:
                    frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
                else:
                    frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                yield index, round(index / fps, 3), frame
                emitted += 1
                if max_frames is not None and emitted >= max_frames:
                    break
            index += 1
    finally:
        capture.release()


def _iter_gif_frames(
    path: str,
    frame_step: int,
    max_frames: int | None,
    grayscale: bool,
) -> Iterator[tuple[int, float, np.ndarray]]:
    with Image.open(path) as image:
        timestamp = 0.0
        emitted = 0
        for index, frame in enumerate(ImageSequence.Iterator(image)):
            duration = frame.info.get("duration", 100) / 1000.0
            if index % frame_step == 0:
                converted = frame.convert("L" if grayscale else "RGB")
                yield index, round(timestamp, 3), np.asarray(converted)
                emitted += 1
                if max_frames is not None and emitted >= max_frames:
                    return
            timestamp += duration
