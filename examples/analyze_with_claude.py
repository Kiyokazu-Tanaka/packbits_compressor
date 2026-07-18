"""Claude API を使った .pbz 分析サンプル。

.pbz に同梱された特徴量メタデータ(輝度・ヒストグラム・エッジ密度・
知覚ハッシュ)を JSON として Claude に渡し、圧縮ペイロードを展開せずに
「どのフレームに注目すべきか」を分析させる二段構えワークフローの一次段階。

    1) 全フレームの特徴量 JSON を Claude に渡す(← ここは軽量・高速)
    2) Claude が選んだ注目フレームだけを、必要に応じて画像として詳細分析

必要なもの:
    pip install "parabola-compressor[llm] @ git+https://github.com/Kiyokazu-Tanaka/packbits_compressor.git"
    export ANTHROPIC_API_KEY=...   # または `ant auth login` 済みのプロファイル

使い方:
    python -m parabola compress movie.gif -o movie.pbz --frame-step 2
    python examples/analyze_with_claude.py movie.pbz
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parabola.pipeline import load_pbz

MODEL = "claude-opus-4-8"

SYSTEM_PROMPT = (
    "あなたは画像・動画の特徴量アナリストです。"
    "入力は Parabola Compressor が抽出したフレームごとの特徴量 JSON で、"
    "各フレームは brightness_mean/brightness_std(輝度)、contrast(コントラスト)、"
    "edge_density(エッジ密度=構図の複雑さ)、histogram(16ビン正規化輝度ヒストグラム)、"
    "ahash(8x8 平均知覚ハッシュ)を持ちます。"
    "画素そのものは渡されないため、これらの数値だけから推論してください。"
    "輝度やエッジ密度の推移、ヒストグラムの形、ahash の変化から、"
    "シーンの変化・明暗の転換・構図の複雑なフレームを読み取り、"
    "『詳細に画像を見るべき注目フレーム』を根拠つきで数枚に絞って提案してください。"
)


def build_feature_digest(container: dict) -> list[dict]:
    """Claude に渡す軽量な特徴量ダイジェストを組み立てる(ペイロードは除外)。"""
    return [
        {
            "index": f["index"],
            "timestamp": f["timestamp"],
            "features": f["features"],
        }
        for f in container["frames"]
    ]


def analyze_with_claude(container: dict, max_tokens: int = 4096) -> str:
    """特徴量ダイジェストを Claude に渡して分析テキストを得る。"""
    try:
        import anthropic
    except ImportError as exc:
        raise RuntimeError(
            "anthropic SDK が必要です: pip install anthropic"
        ) from exc

    digest = build_feature_digest(container)
    source = container["source"]

    user_content = (
        f"ソース: {source['path']}({source['kind']}, "
        f"{container['stats']['frame_count']} フレーム)\n"
        f"以下は各フレームの特徴量 JSON です。分析して注目フレームを提案してください。\n\n"
        f"```json\n{json.dumps(digest, ensure_ascii=False)}\n```"
    )

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY または ant プロファイルを自動解決
    response = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=SYSTEM_PROMPT,
        thinking={"type": "adaptive"},
        messages=[{"role": "user", "content": user_content}],
    )
    return "".join(block.text for block in response.content if block.type == "text")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Claude API で .pbz の特徴量を分析し注目フレームを提案する")
    parser.add_argument("pbz", help="入力 .pbz ファイル")
    parser.add_argument("--max-tokens", type=int, default=4096,
                        help="Claude の最大出力トークン数 (既定 4096)")
    args = parser.parse_args(argv)

    container = load_pbz(args.pbz)
    try:
        print(analyze_with_claude(container, max_tokens=args.max_tokens))
    except Exception as exc:  # 認証・ネットワーク等をユーザ向けに要約
        print(f"分析に失敗しました: {exc}", file=sys.stderr)
        print("ANTHROPIC_API_KEY を設定するか `ant auth login` を実行してください。",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
