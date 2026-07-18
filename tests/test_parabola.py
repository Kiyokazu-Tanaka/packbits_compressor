"""Parabola Compressor のユニットテスト (unittest / 標準ライブラリのみで実行可)。"""

import json
import os
import random
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parabola.features import extract_features, hamming_distance
from parabola.packbits import packbits_decode, packbits_encode
from parabola.media import find_media_files
from parabola.pipeline import (
    compress_directory,
    compress_image,
    compress_path,
    compress_video,
    decompress,
    load_pbz,
    save_pbz,
)
from parabola.quantize import parabola_dequantize, parabola_quantize


class TestPackBits(unittest.TestCase):
    def test_roundtrip_simple(self):
        data = b"AAAABBBCD" * 3
        self.assertEqual(packbits_decode(packbits_encode(data)), data)

    def test_roundtrip_empty(self):
        self.assertEqual(packbits_encode(b""), b"")
        self.assertEqual(packbits_decode(b""), b"")

    def test_roundtrip_random(self):
        rng = random.Random(42)
        for _ in range(50):
            length = rng.randint(1, 2000)
            data = bytes(rng.randint(0, 255) for _ in range(length))
            self.assertEqual(packbits_decode(packbits_encode(data)), data)

    def test_roundtrip_long_runs(self):
        data = b"\x00" * 1000 + b"\xff" * 300 + b"\x01"
        encoded = packbits_encode(data)
        self.assertLess(len(encoded), 30)
        self.assertEqual(packbits_decode(encoded), data)

    def test_run_compression_effective(self):
        data = b"\x07" * 500
        self.assertLess(len(packbits_encode(data)), len(data) // 50)

    def test_truncated_stream_raises(self):
        with self.assertRaises(ValueError):
            packbits_decode(b"\x05AB")  # リテラル 6 バイト宣言に対し 2 バイトしかない
        with self.assertRaises(ValueError):
            packbits_decode(b"\xfe")  # ラン宣言のみで反復バイトがない


class TestQuantize(unittest.TestCase):
    def test_range_and_dtype(self):
        arr = np.arange(256, dtype=np.uint8)
        q = parabola_quantize(arr, levels=32)
        self.assertEqual(q.dtype, np.uint8)
        self.assertLessEqual(int(q.max()), 31)
        self.assertEqual(int(q.min()), 0)

    def test_monotonic(self):
        arr = np.arange(256, dtype=np.uint8)
        q = parabola_quantize(arr, levels=64)
        self.assertTrue(np.all(np.diff(q.astype(int)) >= 0))

    def test_endpoints_preserved(self):
        arr = np.array([0, 255], dtype=np.uint8)
        restored = parabola_dequantize(parabola_quantize(arr, 32), 32)
        self.assertEqual(int(restored[0]), 0)
        self.assertEqual(int(restored[1]), 255)

    def test_reconstruction_error_bounded(self):
        arr = np.arange(256, dtype=np.uint8)
        restored = parabola_dequantize(parabola_quantize(arr, 64), 64)
        error = np.abs(restored.astype(int) - arr.astype(int))
        self.assertLess(float(error.mean()), 4.0)

    def test_invalid_levels(self):
        arr = np.zeros(4, dtype=np.uint8)
        with self.assertRaises(ValueError):
            parabola_quantize(arr, levels=1)
        with self.assertRaises(ValueError):
            parabola_dequantize(arr, levels=300)


class TestFeatures(unittest.TestCase):
    def test_grayscale_features(self):
        frame = np.full((32, 32), 128, dtype=np.uint8)
        features = extract_features(frame)
        self.assertAlmostEqual(features["brightness_mean"], 128.0)
        self.assertEqual(features["edge_density"], 0.0)
        self.assertEqual(len(features["histogram"]), 16)
        self.assertNotIn("mean_rgb", features)

    def test_color_features(self):
        frame = np.zeros((16, 16, 3), dtype=np.uint8)
        frame[..., 0] = 200
        features = extract_features(frame)
        self.assertEqual(features["mean_rgb"], [200.0, 0.0, 0.0])

    def test_ahash_similarity(self):
        rng = np.random.default_rng(0)
        frame = rng.integers(0, 256, (64, 64), dtype=np.uint8)
        h1 = extract_features(frame)["ahash"]
        h2 = extract_features(frame.copy())["ahash"]
        self.assertEqual(hamming_distance(h1, h2), 0)
        inverted = (255 - frame).astype(np.uint8)
        h3 = extract_features(inverted)["ahash"]
        self.assertGreater(hamming_distance(h1, h3), 20)

    def test_features_json_serializable(self):
        frame = np.random.default_rng(1).integers(0, 256, (32, 32, 3), dtype=np.uint8)
        json.dumps(extract_features(frame))


class TestPipeline(unittest.TestCase):
    def _make_test_image(self, path, size=(120, 80)):
        # 単純なグラデーション + 矩形: ランが多く圧縮が効きやすい図形
        arr = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        arr[..., 0] = np.linspace(0, 255, size[0], dtype=np.uint8)[None, :]
        arr[20:60, 30:90] = [255, 255, 255]
        Image.fromarray(arr).save(path)
        return arr

    def test_image_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "test.png")
            self._make_test_image(src)
            container = compress_image(src, levels=32, max_size=256, grayscale=True)
            self.assertEqual(container["stats"]["frame_count"], 1)
            frames = decompress(container)
            self.assertEqual(len(frames), 1)
            self.assertEqual(frames[0].shape, (80, 120))
            self.assertEqual(frames[0].dtype, np.uint8)

    def test_compression_reduces_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "test.png")
            self._make_test_image(src)
            container = compress_image(src, levels=16)
            stats = container["stats"]
            self.assertLess(stats["packed_bytes"], stats["raw_bytes"])

    def test_save_load_pbz(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "test.png")
            dst = os.path.join(tmp, "test.pbz")
            self._make_test_image(src)
            container = compress_image(src)
            save_pbz(container, dst)
            loaded = load_pbz(dst)
            self.assertEqual(loaded["format"], "parabola-compressor")
            np.testing.assert_array_equal(decompress(loaded)[0], decompress(container)[0])

    def test_gif_video_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "anim.gif")
            frames = []
            for shift in range(6):
                arr = np.zeros((40, 40), dtype=np.uint8)
                arr[:, shift * 6:(shift * 6) + 8] = 255
                frames.append(Image.fromarray(arr))
            frames[0].save(src, save_all=True, append_images=frames[1:], duration=100)
            container = compress_video(src, frame_step=2, max_frames=10, levels=16)
            self.assertEqual(container["source"]["kind"], "video")
            self.assertEqual(container["stats"]["frame_count"], 3)
            restored = decompress(container)
            self.assertEqual(restored[0].shape, (40, 40))
            timestamps = [f["timestamp"] for f in container["frames"]]
            self.assertEqual(timestamps, sorted(timestamps))

    def test_compress_path_dispatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "test.png")
            self._make_test_image(src)
            container = compress_path(src, frame_step=5, max_frames=3)
            self.assertEqual(container["source"]["kind"], "image")

    def test_color_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "test.png")
            original = self._make_test_image(src)
            container = compress_image(src, levels=64, grayscale=False)
            restored = decompress(container)[0]
            self.assertEqual(restored.shape, original.shape)
            error = np.abs(restored.astype(int) - original.astype(int))
            self.assertLess(float(error.mean()), 10.0)


class TestBatchCompress(unittest.TestCase):
    def _make_image(self, path):
        arr = np.zeros((40, 60, 3), dtype=np.uint8)
        arr[..., 1] = np.linspace(0, 255, 60, dtype=np.uint8)[None, :]
        Image.fromarray(arr).save(path)

    def _make_media_tree(self, root):
        os.makedirs(os.path.join(root, "sub"), exist_ok=True)
        self._make_image(os.path.join(root, "a.png"))
        self._make_image(os.path.join(root, "b.jpg"))
        self._make_image(os.path.join(root, "sub", "c.png"))
        with open(os.path.join(root, "notes.txt"), "w") as fp:
            fp.write("not media")

    def test_find_media_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._make_media_tree(tmp)
            flat = find_media_files(tmp)
            self.assertEqual([os.path.basename(p) for p in flat], ["a.png", "b.jpg"])
            deep = find_media_files(tmp, recursive=True)
            self.assertEqual(len(deep), 3)

    def test_find_media_files_not_a_directory(self):
        with self.assertRaises(NotADirectoryError):
            find_media_files("/no/such/directory")

    def test_compress_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "photos")
            self._make_media_tree(src)
            out = os.path.join(tmp, "out")
            results = compress_directory(src, output_dir=out, levels=16)
            self.assertEqual(len(results), 2)
            self.assertTrue(all(r["ok"] for r in results))
            for name in ("a.pbz", "b.pbz"):
                loaded = load_pbz(os.path.join(out, name))
                self.assertEqual(loaded["format"], "parabola-compressor")

    def test_compress_directory_recursive_keeps_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "photos")
            self._make_media_tree(src)
            out = os.path.join(tmp, "out")
            results = compress_directory(src, output_dir=out, recursive=True)
            self.assertEqual(len(results), 3)
            self.assertTrue(os.path.exists(os.path.join(out, "sub", "c.pbz")))

    def test_compress_directory_default_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "photos")
            self._make_media_tree(src)
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                compress_directory(src)
            finally:
                os.chdir(cwd)
            self.assertTrue(os.path.exists(os.path.join(tmp, "compressed", "a.pbz")))

    def test_compress_directory_reports_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "photos")
            os.makedirs(src)
            self._make_image(os.path.join(src, "good.png"))
            with open(os.path.join(src, "broken.png"), "wb") as fp:
                fp.write(b"this is not a png")
            results = compress_directory(src, output_dir=os.path.join(tmp, "out"))
            by_name = {os.path.basename(r["source"]): r for r in results}
            self.assertFalse(by_name["broken.png"]["ok"])
            self.assertIn("error", by_name["broken.png"])
            self.assertTrue(by_name["good.png"]["ok"])

    def test_compress_directory_empty_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                compress_directory(tmp)

    def test_compress_directory_parallel(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "photos")
            self._make_media_tree(src)
            results = compress_directory(
                src, output_dir=os.path.join(tmp, "out"), recursive=True, jobs=2)
            self.assertEqual(len(results), 3)
            self.assertTrue(all(r["ok"] for r in results))


if __name__ == "__main__":
    unittest.main()
