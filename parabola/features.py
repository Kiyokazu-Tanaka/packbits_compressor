"""フレーム特徴量抽出。

LLM (Claude / ChatGPT) がテキストとして直接読める軽量な特徴量を
1 フレームの画素配列から計算する。ペイロード (圧縮画素データ) を
展開しなくても、この特徴量だけで概要分析・類似検索・フレーム選別が可能。
"""

from __future__ import annotations

import numpy as np

HIST_BINS = 16
HASH_SIZE = 8


def _to_grayscale(frame: np.ndarray) -> np.ndarray:
    """RGB / グレースケール配列を 2 次元グレースケール (float64) に揃える。"""
    arr = np.asarray(frame, dtype=np.float64)
    if arr.ndim == 3:
        # ITU-R BT.601 輝度係数
        arr = arr[..., 0] * 0.299 + arr[..., 1] * 0.587 + arr[..., 2] * 0.114
    return arr


def _average_hash(gray: np.ndarray, size: int = HASH_SIZE) -> str:
    """平均ハッシュ (aHash)。フレーム間の知覚的類似度比較に使う。"""
    h, w = gray.shape
    ys = (np.arange(size) * h // size).clip(0, h - 1)
    xs = (np.arange(size) * w // size).clip(0, w - 1)
    small = gray[np.ix_(ys, xs)]
    bits = (small > small.mean()).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:0{size * size // 4}x}"


def _edge_density(gray: np.ndarray, threshold: float = 24.0) -> float:
    """簡易勾配ベースのエッジ密度 (0-1)。構図の複雑さの指標。"""
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    edges = (gx[:-1, :] > threshold) | (gy[:, :-1] > threshold)
    return float(edges.mean()) if edges.size else 0.0


def extract_features(frame: np.ndarray) -> dict:
    """1 フレームから特徴量辞書を抽出する。

    Args:
        frame: uint8 の画素配列。(H, W) または (H, W, 3)。

    Returns:
        JSON 直列化可能な特徴量辞書。
    """
    gray = _to_grayscale(frame)

    hist, _ = np.histogram(gray, bins=HIST_BINS, range=(0, 256))
    total = max(int(hist.sum()), 1)
    hist_norm = [round(float(v) / total, 4) for v in hist]

    features = {
        "brightness_mean": round(float(gray.mean()), 2),
        "brightness_std": round(float(gray.std()), 2),
        "contrast": round(float(gray.max() - gray.min()), 2),
        "edge_density": round(_edge_density(gray), 4),
        "histogram": hist_norm,
        "ahash": _average_hash(gray),
    }

    arr = np.asarray(frame)
    if arr.ndim == 3 and arr.shape[2] >= 3:
        features["mean_rgb"] = [round(float(arr[..., c].mean()), 2) for c in range(3)]

    return features


def hamming_distance(hash_a: str, hash_b: str) -> int:
    """aHash 同士のハミング距離。値が小さいほど知覚的に類似。"""
    return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")
