"""Parabola Compressor CLI。

使用例:
    python -m parabola compress photo.jpg -o photo.pbz
    python -m parabola compress movie.mp4 -o movie.pbz --frame-step 30
    python -m parabola compress photos/ -o compressed/ --recursive --jobs 4
    python -m parabola features photo.jpg
    python -m parabola info photo.pbz
    python -m parabola decompress photo.pbz -o restored/
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from PIL import Image

from parabola import __version__
from parabola.pipeline import (
    compress_directory,
    compress_path,
    decompress,
    load_pbz,
    save_pbz,
)


def _add_compress_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--levels", type=int, default=32,
                        help="パラボラ量子化レベル数 (2-256, 既定 32)")
    parser.add_argument("--max-size", type=int, default=256,
                        help="長辺の最大ピクセル数 (既定 256)")
    parser.add_argument("--color", action="store_true",
                        help="カラー (RGB) のまま圧縮する (既定はグレースケール)")
    parser.add_argument("--frame-step", type=int, default=30,
                        help="動画のフレームサンプリング間隔 (既定 30)")
    parser.add_argument("--max-frames", type=int, default=60,
                        help="動画から取り出す最大フレーム数 (既定 60)")


def _compress_kwargs(args: argparse.Namespace) -> dict:
    return {
        "levels": args.levels,
        "max_size": args.max_size,
        "grayscale": not args.color,
        "frame_step": args.frame_step,
        "max_frames": args.max_frames,
    }


def _compress_directory(args: argparse.Namespace) -> int:
    results = compress_directory(
        args.input,
        output_dir=args.output,
        recursive=args.recursive,
        jobs=args.jobs,
        **_compress_kwargs(args),
    )
    succeeded = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    for result in succeeded:
        print(f"OK  : {result['source']} -> {result['output']} "
              f"({result['original_bytes']} -> {result['pbz_bytes']} bytes, "
              f"{result['frame_count']} frames)")
    for result in failed:
        print(f"NG  : {result['source']} ({result['error']})", file=sys.stderr)
    original_total = sum(r["original_bytes"] or 0 for r in succeeded)
    pbz_total = sum(r["pbz_bytes"] for r in succeeded)
    print(f"合計: {len(succeeded)} 件成功 / {len(failed)} 件失敗, "
          f"{original_total:,} -> {pbz_total:,} bytes")
    return 1 if failed else 0


def cmd_compress(args: argparse.Namespace) -> int:
    if os.path.isdir(args.input):
        return _compress_directory(args)
    container = compress_path(args.input, **_compress_kwargs(args))
    output = args.output or os.path.splitext(args.input)[0] + ".pbz"
    save_pbz(container, output)
    stats = container["stats"]
    source = container["source"]
    print(f"入力       : {args.input} ({source['original_bytes']} bytes)")
    print(f"出力       : {output} ({os.path.getsize(output)} bytes)")
    print(f"フレーム数 : {stats['frame_count']}")
    print(f"PackBits   : {stats['raw_bytes']} -> {stats['packed_bytes']} bytes "
          f"(ratio {stats['packbits_ratio']})")
    return 0


def cmd_decompress(args: argparse.Namespace) -> int:
    container = load_pbz(args.input)
    frames = decompress(container)
    output_dir = args.output or os.path.splitext(args.input)[0] + "_restored"
    os.makedirs(output_dir, exist_ok=True)
    base = os.path.splitext(os.path.basename(args.input))[0]
    for entry, frame in zip(container["frames"], frames):
        path = os.path.join(output_dir, f"{base}_frame{entry['index']:05d}.png")
        Image.fromarray(frame).save(path)
        print(f"復元: {path} shape={frame.shape}")
    return 0


def cmd_features(args: argparse.Namespace) -> int:
    container = compress_path(args.input, **_compress_kwargs(args))
    report = {
        "source": container["source"],
        "settings": container["settings"],
        "frames": [
            {
                "index": entry["index"],
                "timestamp": entry["timestamp"],
                "features": entry["features"],
            }
            for entry in container["frames"]
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    container = load_pbz(args.input)
    summary = {key: container[key] for key in ("format", "version", "source", "settings", "stats")}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="parabola",
        description="Parabola Compressor: 画像・動画を LLM 分析向け .pbz 形式へ圧縮",
    )
    parser.add_argument("--version", action="version", version=f"parabola {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_compress = subparsers.add_parser(
        "compress", help="画像 / 動画 / フォルダを .pbz に圧縮")
    p_compress.add_argument("input", help="入力ファイルまたはディレクトリ")
    p_compress.add_argument("-o", "--output",
                            help="出力 .pbz パス (フォルダ入力時は出力ディレクトリ, "
                                 "既定 ./compressed)")
    p_compress.add_argument("-r", "--recursive", action="store_true",
                            help="フォルダ入力時にサブディレクトリも走査する")
    p_compress.add_argument("-j", "--jobs", type=int, default=1,
                            help="フォルダ入力時の並列プロセス数 (既定 1)")
    _add_compress_options(p_compress)
    p_compress.set_defaults(func=cmd_compress)

    p_decompress = subparsers.add_parser("decompress", help=".pbz からフレームを PNG 復元")
    p_decompress.add_argument("input")
    p_decompress.add_argument("-o", "--output", help="出力ディレクトリ")
    p_decompress.set_defaults(func=cmd_decompress)

    p_features = subparsers.add_parser("features", help="特徴量 JSON のみを標準出力へ")
    p_features.add_argument("input")
    _add_compress_options(p_features)
    p_features.set_defaults(func=cmd_features)

    p_info = subparsers.add_parser("info", help=".pbz のメタデータ表示")
    p_info.add_argument("input")
    p_info.set_defaults(func=cmd_info)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
