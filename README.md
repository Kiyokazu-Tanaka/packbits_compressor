# packbits_compressor / Parabola Compressor

PackBits Compressor by Python 3.0

## PackBitsアルゴリズムを用いた連長圧縮プログラム
任意の文字列をPackBitsアルゴリズムを用いて、圧縮あるいは圧縮文字列を展開することができます。
(`compressor.py` — 文字列版のオリジナル実装)

---

# Parabola Compressor

Claude や ChatGPT などの LLM で画像・動画の特徴量分析を行う際に、
大量のデータを高速処理できるコンパクトな形式 (`.pbz`) へ変換する圧縮プログラムです。

## 仕組み

```
入力 (画像 / 動画)
  │
  ├─ フレーム抽出        動画は frame_step ごとにキーフレームをサンプリング
  ├─ リサイズ            長辺 max_size px までアスペクト比を保って縮小
  ├─ パラボラ量子化      放物線 (二次関数) カーブで 256 階調 → levels 階調へ
  ├─ PackBits 圧縮       バイトレベル連長圧縮 (Apple PackBits 準拠)
  └─ .pbz コンテナ       JSON + base64。特徴量メタデータ同梱
```

### パラボラ量子化とは

画素値をそのまま等間隔に量子化する代わりに、平方根カーブでエンコードし
放物線カーブでデコードします。

- エンコード: `q = round((L-1) × √(x/255))`
- デコード: `x = 255 × (q/(L-1))²` ← 復元曲線が放物線 (Parabola)

暗部に多くの階調を割り当てつつレベル数を削減するため、同一値のランが
増えて後段の PackBits (連長圧縮) の圧縮率が大幅に向上します。

### 特徴量メタデータ

各フレームには以下の特徴量が JSON として同梱されます。
**ペイロードを展開しなくても、LLM がテキストとして直接読んで分析できます。**

| 特徴量 | 説明 |
|---|---|
| `brightness_mean` / `brightness_std` | 輝度の平均・標準偏差 |
| `contrast` | 輝度レンジ (max - min) |
| `edge_density` | 勾配ベースのエッジ密度 (構図の複雑さ) |
| `histogram` | 16 ビン正規化輝度ヒストグラム |
| `ahash` | 8×8 平均ハッシュ (フレーム間の知覚的類似度比較用) |
| `mean_rgb` | 平均 RGB (カラー圧縮時のみ) |

## インストール

GitHub から直接インストールできます (誰でも利用可能・MIT ライセンス)。

```bash
# リポジトリから直接インストール (parabola コマンドが使えるようになる)
pip install "git+https://github.com/Kiyokazu-Tanaka/packbits_compressor.git"

# 動画 (mp4 / avi / mov 等) も扱う場合
pip install "parabola-compressor[video] @ git+https://github.com/Kiyokazu-Tanaka/packbits_compressor.git"
```

ソースを clone して使う場合:

```bash
git clone https://github.com/Kiyokazu-Tanaka/packbits_compressor.git
cd packbits_compressor
pip install .            # または: pip install -r requirements.txt
```

インストール後は `parabola` コマンド、または `python -m parabola` で実行できます。

## 使い方 (CLI)

```bash
# 画像を圧縮 (既定: グレースケール, 32 階調, 長辺 256px)
python -m parabola compress photo.jpg -o photo.pbz

# カラーのまま高階調で圧縮
python -m parabola compress photo.jpg --color --levels 64 --max-size 512

# 動画を 30 フレームごとにサンプリングして圧縮 (GIF は追加ライブラリ不要)
python -m parabola compress movie.mp4 -o movie.pbz --frame-step 30 --max-frames 60

# フォルダを一括圧縮 (サブディレクトリ込み・4 並列)
# 出力先を省略すると ./compressed/ に、入力の階層構造を保って出力される
python -m parabola compress photos/ --recursive --jobs 4

# 特徴量 JSON だけを出力 (LLM へそのまま貼り付け可能)
python -m parabola features photo.jpg

# .pbz のメタデータ確認
python -m parabola info photo.pbz

# .pbz からフレームを PNG に復元
python -m parabola decompress photo.pbz -o restored/
```

## 使い方 (Python API)

```python
from parabola import compress_path, decompress, save_pbz, load_pbz
from parabola.pipeline import compress_directory

# フォルダ一括圧縮 (結果はファイルごとの成否・サイズのリスト)
results = compress_directory("photos/", output_dir="compressed/",
                             recursive=True, jobs=4, levels=32)

# 画像・動画を自動判別して圧縮
container = compress_path("movie.gif", levels=32, max_size=256,
                          frame_step=10, max_frames=30)
save_pbz(container, "movie.pbz")

# 特徴量だけを取り出して LLM プロンプトに使う
for frame in container["frames"]:
    print(frame["timestamp"], frame["features"])

# 画素データを復元 (numpy uint8 配列のリスト)
frames = decompress(load_pbz("movie.pbz"))
```

## .pbz フォーマット

JSON テキストのコンテナです。LLM への添付・貼り付けがそのまま可能です。

```jsonc
{
  "format": "parabola-compressor",
  "version": 1,
  "source": {"path": "photo.jpg", "kind": "image", "original_bytes": 53718},
  "settings": {"levels": 32, "max_size": 256, "grayscale": true},
  "stats": {"frame_count": 1, "raw_bytes": 49152,
            "packed_bytes": 10149, "packbits_ratio": 0.2065},
  "frames": [
    {
      "index": 0,
      "timestamp": 0.0,
      "shape": [192, 256],
      "encoding": "parabola-quantize+packbits+base64",
      "features": { /* 上記の特徴量 */ },
      "data": "<base64 でエンコードされた PackBits 圧縮ペイロード>"
    }
  ]
}
```

## 分析サンプル (examples/)

`.pbz` の特徴量メタデータを使った LLM 分析ワークフローのサンプルです。

```bash
# ① ローカル分析(APIキー不要): シーン変化検出・代表フレーム抽出
python examples/analyze_features.py movie.pbz

# ② Claude API 分析: 特徴量 JSON を Claude に渡し注目フレームを提案させる
pip install "parabola-compressor[llm] @ git+https://github.com/Kiyokazu-Tanaka/packbits_compressor.git"
export ANTHROPIC_API_KEY=...          # または `ant auth login` 済みプロファイル
python examples/analyze_with_claude.py movie.pbz
```

いずれも**圧縮ペイロードを展開せず**、同梱の特徴量だけで動作します。
「まず特徴量で全フレームを絞り込み → 選抜フレームだけ画像で精査」という
二段構えの一次段階に使えます。

## テスト

```bash
python -m unittest discover -s tests -v
```

## PyPI への公開

このリポジトリには GitHub Release で PyPI へ自動公開するワークフロー
([.github/workflows/publish.yml](.github/workflows/publish.yml))を同梱しています。
API トークン不要の [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/) 方式です。

1. [PyPI の Trusted Publisher 設定](https://pypi.org/manage/account/publishing/) で以下を登録
   - PyPI Project: `parabola-compressor` / Owner: `Kiyokazu-Tanaka` / Repo: `packbits_compressor`
   - Workflow: `publish.yml` / Environment: `pypi`
2. GitHub でタグ付き Release(例 `v1.0.0`)を作成 → ワークフローが自動でビルド・公開

公開後は誰でも次のコマンドで利用できます:

```bash
pip install parabola-compressor
```

手動で公開する場合:

```bash
python -m build            # dist/ に sdist と wheel を生成
python -m twine upload dist/*
```

## 使い方スライド

使い方を解説したスライド (PowerPoint) を同梱しています。誰でもダウンロードできます。

- [docs/Parabola_Compressor_Usage_Guide.pptx](docs/Parabola_Compressor_Usage_Guide.pptx)
  （リンク先の **Download** ボタン、または「View raw」から取得できます）

## ライセンス

MIT License — 誰でも自由に利用・改変・再配布できます。詳細は [LICENSE](LICENSE) を参照してください。
