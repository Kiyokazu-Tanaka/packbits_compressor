"""パラボラ量子化 (Parabola Quantization)。

画素値 [0, 255] を放物線 (二次関数) ベースのコンパンディング曲線で
少数レベルへ量子化する。

    エンコード: q = round((L - 1) * sqrt(x / 255))
    デコード  : x = 255 * (q / (L - 1)) ** 2      <- デコード曲線が放物線

平方根エンコードにより暗部へ多くのレベルが割り当てられ (人間の視覚特性・
多くの特徴量抽出が暗部の階調に敏感なことに対応)、同時にレベル数削減で
同一値のランが増えるため、後段の PackBits 圧縮率が大幅に向上する。
"""

from __future__ import annotations

import numpy as np


def parabola_quantize(array: np.ndarray, levels: int = 32) -> np.ndarray:
    """uint8 配列をパラボラ曲線で `levels` 段階に量子化する。

    Args:
        array: 画素値配列 (uint8, 0-255)。
        levels: 量子化レベル数 (2-256)。

    Returns:
        量子化された uint8 配列 (値域 0 .. levels-1)。
    """
    if not 2 <= levels <= 256:
        raise ValueError(f"levels must be in [2, 256], got {levels}")
    x = np.asarray(array, dtype=np.float64) / 255.0
    q = np.round((levels - 1) * np.sqrt(x))
    return q.astype(np.uint8)


def parabola_dequantize(array: np.ndarray, levels: int = 32) -> np.ndarray:
    """量子化配列を放物線カーブで [0, 255] へ復元する。"""
    if not 2 <= levels <= 256:
        raise ValueError(f"levels must be in [2, 256], got {levels}")
    q = np.asarray(array, dtype=np.float64) / (levels - 1)
    x = np.round(255.0 * q * q)
    return np.clip(x, 0, 255).astype(np.uint8)
