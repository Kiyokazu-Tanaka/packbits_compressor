"""バイトレベル PackBits (連長圧縮) コーデック。

Apple PackBits 形式に準拠したエンコーダ / デコーダ。
既存の compressor.py (文字列版) をバイナリデータ対応に発展させたもの。

エンコード規則 (ヘッダバイト n):
    0 <= n <= 127   : 続く (n + 1) バイトをそのままコピー (リテラル)
    129 <= n <= 255 : 次の 1 バイトを (257 - n) 回繰り返す (ラン)
    n == 128        : 未使用 (スキップ)
"""

from __future__ import annotations

MAX_RUN = 128
MAX_LITERAL = 128


def packbits_encode(data: bytes) -> bytes:
    """バイト列を PackBits 形式で圧縮する。"""
    if not data:
        return b""

    out = bytearray()
    i = 0
    n = len(data)

    while i < n:
        # ランの長さを数える
        run_len = 1
        while i + run_len < n and run_len < MAX_RUN and data[i + run_len] == data[i]:
            run_len += 1

        if run_len >= 2:
            out.append(257 - run_len)
            out.append(data[i])
            i += run_len
            continue

        # リテラル区間: 次のラン (2 バイト以上の反復) が始まるまで
        literal_start = i
        i += 1
        while i < n and (i - literal_start) < MAX_LITERAL:
            if i + 1 < n and data[i] == data[i + 1]:
                break
            i += 1
        length = i - literal_start
        out.append(length - 1)
        out.extend(data[literal_start:i])

    return bytes(out)


def packbits_decode(data: bytes) -> bytes:
    """PackBits 形式のバイト列を展開する。"""
    out = bytearray()
    i = 0
    n = len(data)

    while i < n:
        header = data[i]
        i += 1
        if header == 128:
            continue
        if header < 128:
            count = header + 1
            if i + count > n:
                raise ValueError("PackBits stream is truncated (literal)")
            out.extend(data[i:i + count])
            i += count
        else:
            count = 257 - header
            if i >= n:
                raise ValueError("PackBits stream is truncated (run)")
            out.extend(data[i:i + 1] * count)
            i += 1

    return bytes(out)
