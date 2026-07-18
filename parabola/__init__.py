"""Parabola Compressor.

画像・動画を LLM (Claude / ChatGPT) での特徴量分析向けに、
高速処理可能なコンパクト・フォーマット (.pbz) へ変換する圧縮ライブラリ。

パイプライン:
    入力メディア -> フレーム抽出 -> リサイズ -> パラボラ量子化
                -> PackBits (バイトレベル RLE) -> JSON コンテナ (.pbz)

各フレームには特徴量 (ヒストグラム / エッジ密度 / 知覚ハッシュ 等) が
メタデータとして同梱されるため、ペイロードを展開しなくても
LLM がテキストとして直接読める。
"""

from parabola.packbits import packbits_encode, packbits_decode
from parabola.quantize import parabola_quantize, parabola_dequantize
from parabola.features import extract_features
from parabola.pipeline import (
    compress_image,
    compress_video,
    compress_path,
    decompress,
    load_pbz,
    save_pbz,
)

__version__ = "1.0.0"

__all__ = [
    "packbits_encode",
    "packbits_decode",
    "parabola_quantize",
    "parabola_dequantize",
    "extract_features",
    "compress_image",
    "compress_video",
    "compress_path",
    "decompress",
    "load_pbz",
    "save_pbz",
    "__version__",
]
