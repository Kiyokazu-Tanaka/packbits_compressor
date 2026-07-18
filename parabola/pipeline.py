"""圧縮パイプラインと .pbz コンテナフォーマット。

.pbz は JSON テキストのコンテナで、各フレームは
「パラボラ量子化 -> PackBits -> base64」で圧縮したペイロードと、
展開せずに読める特徴量メタデータを持つ。

JSON テキストなので LLM (Claude / ChatGPT) へそのまま添付・貼り付けでき、
特徴量部分は展開処理なしで直接分析に使える。
"""

from __future__ import annotations

import base64
import json
import os

import numpy as np

from concurrent.futures import ProcessPoolExecutor

from parabola.features import extract_features
from parabola.media import (
    find_media_files,
    is_video,
    iter_video_frames,
    load_image,
    resize_frame,
)
from parabola.packbits import packbits_decode, packbits_encode
from parabola.quantize import parabola_dequantize, parabola_quantize

FORMAT_NAME = "parabola-compressor"
FORMAT_VERSION = 1
ENCODING = "parabola-quantize+packbits+base64"


def _encode_frame(frame: np.ndarray, levels: int) -> dict:
    """1 フレームを圧縮してペイロード辞書を作る。"""
    quantized = parabola_quantize(frame, levels)
    raw = quantized.tobytes()
    packed = packbits_encode(raw)
    return {
        "shape": list(frame.shape),
        "encoding": ENCODING,
        "raw_bytes": len(raw),
        "packed_bytes": len(packed),
        "features": extract_features(frame),
        "data": base64.b64encode(packed).decode("ascii"),
    }


def _decode_frame(frame_entry: dict, levels: int) -> np.ndarray:
    """ペイロード辞書から画素配列を復元する。"""
    packed = base64.b64decode(frame_entry["data"])
    raw = packbits_decode(packed)
    shape = tuple(frame_entry["shape"])
    quantized = np.frombuffer(raw, dtype=np.uint8).reshape(shape)
    return parabola_dequantize(quantized, levels)


def _make_container(source_path: str, kind: str, settings: dict, frames: list[dict]) -> dict:
    raw_total = sum(f["raw_bytes"] for f in frames)
    packed_total = sum(f["packed_bytes"] for f in frames)
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "source": {
            "path": os.path.basename(source_path),
            "kind": kind,
            "original_bytes": os.path.getsize(source_path) if os.path.exists(source_path) else None,
        },
        "settings": settings,
        "stats": {
            "frame_count": len(frames),
            "raw_bytes": raw_total,
            "packed_bytes": packed_total,
            "packbits_ratio": round(packed_total / raw_total, 4) if raw_total else None,
        },
        "frames": frames,
    }


def compress_image(
    path: str,
    levels: int = 32,
    max_size: int = 256,
    grayscale: bool = True,
) -> dict:
    """静止画を .pbz コンテナ (辞書) に圧縮する。"""
    frame = load_image(path, grayscale=grayscale)
    frame = resize_frame(frame, max_size)
    entry = _encode_frame(frame, levels)
    entry["index"] = 0
    entry["timestamp"] = 0.0
    settings = {"levels": levels, "max_size": max_size, "grayscale": grayscale}
    return _make_container(path, "image", settings, [entry])


def compress_video(
    path: str,
    levels: int = 32,
    max_size: int = 256,
    grayscale: bool = True,
    frame_step: int = 30,
    max_frames: int | None = 60,
) -> dict:
    """動画をフレームサンプリングして .pbz コンテナ (辞書) に圧縮する。"""
    frames = []
    for index, timestamp, frame in iter_video_frames(
        path, frame_step=frame_step, max_frames=max_frames, grayscale=grayscale
    ):
        frame = resize_frame(frame, max_size)
        entry = _encode_frame(frame, levels)
        entry["index"] = index
        entry["timestamp"] = timestamp
        frames.append(entry)
    if not frames:
        raise ValueError(f"フレームを 1 枚も読み込めませんでした: {path}")
    settings = {
        "levels": levels,
        "max_size": max_size,
        "grayscale": grayscale,
        "frame_step": frame_step,
        "max_frames": max_frames,
    }
    return _make_container(path, "video", settings, frames)


def compress_path(path: str, **kwargs) -> dict:
    """拡張子から画像 / 動画を自動判別して圧縮する。"""
    if is_video(path):
        return compress_video(path, **kwargs)
    kwargs.pop("frame_step", None)
    kwargs.pop("max_frames", None)
    return compress_image(path, **kwargs)


def _compress_one_to_file(task: tuple[str, str, dict]) -> dict:
    """1 ファイルを圧縮して .pbz に保存する (ワーカープロセスからも呼ばれる)。"""
    source, destination, kwargs = task
    try:
        container = compress_path(source, **kwargs)
        os.makedirs(os.path.dirname(destination) or ".", exist_ok=True)
        save_pbz(container, destination)
        return {
            "source": source,
            "output": destination,
            "ok": True,
            "frame_count": container["stats"]["frame_count"],
            "original_bytes": container["source"]["original_bytes"],
            "pbz_bytes": os.path.getsize(destination),
        }
    except Exception as exc:  # ワーカー越しに原因を返すため捕捉する
        return {"source": source, "output": destination, "ok": False, "error": str(exc)}


def compress_directory(
    input_dir: str,
    output_dir: str | None = None,
    recursive: bool = False,
    jobs: int = 1,
    **kwargs,
) -> list[dict]:
    """ディレクトリ内の全メディアファイルを一括で .pbz へ圧縮する。

    Args:
        input_dir: 入力ディレクトリ。
        output_dir: 出力先 (省略時は `<input_dir>_pbz`)。入力の階層構造を保つ。
        recursive: サブディレクトリも走査する。
        jobs: 並列プロセス数 (1 で逐次実行)。
        **kwargs: compress_path へ渡す圧縮設定 (levels, max_size など)。

    Returns:
        ファイルごとの結果辞書のリスト (ok / error, サイズ, フレーム数)。
    """
    files = find_media_files(input_dir, recursive=recursive)
    if not files:
        raise FileNotFoundError(f"対応メディアファイルが見つかりません: {input_dir}")
    output_dir = output_dir or input_dir.rstrip("/\\") + "_pbz"

    tasks = []
    for source in files:
        relative = os.path.relpath(source, input_dir)
        destination = os.path.join(output_dir, os.path.splitext(relative)[0] + ".pbz")
        tasks.append((source, destination, kwargs))

    if jobs <= 1:
        return [_compress_one_to_file(task) for task in tasks]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_compress_one_to_file, tasks))


def decompress(container: dict) -> list[np.ndarray]:
    """コンテナから全フレームの画素配列を復元する。"""
    if container.get("format") != FORMAT_NAME:
        raise ValueError("parabola-compressor 形式のコンテナではありません")
    levels = container["settings"]["levels"]
    return [_decode_frame(entry, levels) for entry in container["frames"]]


def save_pbz(container: dict, path: str) -> None:
    """コンテナを .pbz (JSON) ファイルとして保存する。"""
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(container, fp, ensure_ascii=False, separators=(",", ":"))


def load_pbz(path: str) -> dict:
    """.pbz ファイルを読み込む。"""
    with open(path, "r", encoding="utf-8") as fp:
        return json.load(fp)
