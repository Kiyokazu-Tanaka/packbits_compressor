"""特徴量ベースのローカル分析サンプル(APIキー不要)。

.pbz コンテナに同梱された特徴量メタデータ「だけ」を使って、
圧縮ペイロードを展開せずに以下を高速に行う:

  - 輝度の時系列サマリ
  - 知覚ハッシュ(aHash)によるシーン変化検出
  - 代表フレーム(重複を間引いた注目フレーム)の抽出

この結果はそのまま LLM への一次入力(どのフレームを詳しく見るか)に使える。

使い方:
    python -m parabola compress movie.gif -o movie.pbz --frame-step 2
    python examples/analyze_features.py movie.pbz
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parabola.features import hamming_distance
from parabola.pipeline import load_pbz


def detect_scene_changes(frames: list[dict], threshold: int = 10) -> list[dict]:
    """連続フレーム間の aHash ハミング距離がしきい値を超えた点を検出する。"""
    changes = []
    for prev, curr in zip(frames, frames[1:]):
        distance = hamming_distance(prev["features"]["ahash"], curr["features"]["ahash"])
        if distance > threshold:
            changes.append({
                "index": curr["index"],
                "timestamp": curr["timestamp"],
                "distance": distance,
            })
    return changes


def select_key_frames(frames: list[dict], threshold: int = 10) -> list[dict]:
    """既出フレームと知覚的に十分異なるフレームだけを貪欲に選ぶ(重複間引き)。"""
    selected: list[dict] = []
    for frame in frames:
        ahash = frame["features"]["ahash"]
        if all(hamming_distance(ahash, s["features"]["ahash"]) > threshold for s in selected):
            selected.append(frame)
    return selected


def brightness_timeline(frames: list[dict]) -> dict:
    """輝度平均の時系列統計。"""
    values = [f["features"]["brightness_mean"] for f in frames]
    darkest = min(frames, key=lambda f: f["features"]["brightness_mean"])
    brightest = max(frames, key=lambda f: f["features"]["brightness_mean"])
    return {
        "mean": round(sum(values) / len(values), 2),
        "min": darkest["features"]["brightness_mean"],
        "min_at": {"index": darkest["index"], "timestamp": darkest["timestamp"]},
        "max": brightest["features"]["brightness_mean"],
        "max_at": {"index": brightest["index"], "timestamp": brightest["timestamp"]},
    }


def analyze(container: dict, threshold: int = 10) -> dict:
    """コンテナ全体を分析してレポート辞書を返す。"""
    frames = container["frames"]
    return {
        "source": container["source"],
        "frame_count": len(frames),
        "brightness": brightness_timeline(frames),
        "scene_changes": detect_scene_changes(frames, threshold),
        "key_frames": [
            {"index": f["index"], "timestamp": f["timestamp"]}
            for f in select_key_frames(frames, threshold)
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="特徴量だけで .pbz を分析する(ペイロード展開なし)")
    parser.add_argument("pbz", help="入力 .pbz ファイル")
    parser.add_argument("--threshold", type=int, default=10,
                        help="シーン変化・重複判定の aHash ハミング距離しきい値 (既定 10)")
    args = parser.parse_args(argv)

    report = analyze(load_pbz(args.pbz), threshold=args.threshold)
    src = report["source"]
    b = report["brightness"]

    print(f"== {src['path']} ({src['kind']}) ==")
    print(f"フレーム数     : {report['frame_count']}")
    print(f"輝度 平均      : {b['mean']}")
    print(f"  最暗         : {b['min']} @ frame {b['min_at']['index']} "
          f"({b['min_at']['timestamp']}s)")
    print(f"  最明         : {b['max']} @ frame {b['max_at']['index']} "
          f"({b['max_at']['timestamp']}s)")
    print(f"シーン変化     : {len(report['scene_changes'])} 箇所")
    for c in report["scene_changes"]:
        print(f"  frame {c['index']:>5} ({c['timestamp']}s)  距離 {c['distance']}")
    print(f"代表フレーム   : {len(report['key_frames'])} 枚 "
          f"(全 {report['frame_count']} 枚から間引き)")
    print("  " + ", ".join(
        f"#{f['index']}({f['timestamp']}s)" for f in report["key_frames"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
