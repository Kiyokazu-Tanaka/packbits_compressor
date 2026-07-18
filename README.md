# packbits_compressor
PackBits Compressor by Python 3.0

# PackBitsアルゴリズムを用いた連長圧縮プログラム
任意の文字列をPackBitsアルゴリズムを用いて、圧縮あるいは圧縮文字列を展開することができます。

---

# investment_manager — 個人用投資管理プログラム

自分だけの投資管理を行うための CLI プログラムです。**外部ライブラリ不要**(Python 3 標準ライブラリのみ)で動作し、データはローカルの SQLite ファイルに保存されます。

## 機能

- 銘柄の登録(株式・投資信託・債券など資産クラス・通貨を自由に設定可能)
- 買付・売却・手数料・配当の記録
- **株価の自動取得**(Yahoo Finance、東証・米国株対応)
- **移動平均法**(特定口座と同じ方式)による平均取得単価・実現損益の計算
- 保有状況・評価損益・資産クラス別の資産配分の表示
- 自己完結型の **HTML レポート**の出力

## 使い方

```bash
# 銘柄の登録
python3 -m investment_manager add-asset 7203 "トヨタ自動車"
python3 -m investment_manager add-asset eMAXIS-SP500 "eMAXIS Slim 米国株式" --asset-class fund

# 取引の記録
python3 -m investment_manager buy 7203 --qty 100 --price 2500 --fee 275 --date 2026-01-05
python3 -m investment_manager sell 7203 --qty 50 --price 2800 --fee 150
python3 -m investment_manager dividend 7203 --amount 3500

# 現在値の更新(自動取得)
python3 -m investment_manager fetch          # 全銘柄をまとめて更新
python3 -m investment_manager fetch 7203     # 指定銘柄のみ更新

# 現在値の更新(手動)
python3 -m investment_manager price 7203 2900

# 確認
python3 -m investment_manager holdings   # 保有状況・評価損益・資産配分
python3 -m investment_manager realized   # 実現損益・受取配当
python3 -m investment_manager history    # 取引・配当の履歴
python3 -m investment_manager list       # 登録銘柄の一覧

# HTML レポートの出力
python3 -m investment_manager report -o report.html
```

## 株価の自動取得について

`fetch` コマンドは Yahoo Finance の公開チャート API から現在値を取得します(API キー不要・標準ライブラリのみ)。銘柄コードは次の規則でシンボルに変換されます。

| 銘柄コード | 使われるシンボル | 例 |
|---|---|---|
| 4 桁の数字(東証) | `コード.T` | `7203` → `7203.T` |
| それ以外 | そのまま | `VTI`, `AAPL` |
| `set-symbol` で明示指定した銘柄 | 指定したシンボル | 投資信託: `set-symbol emaxis 0331418A.T` |

```bash
# 投資信託など自動変換できない銘柄はシンボルを一度設定すれば fetch 対象になる
python3 -m investment_manager set-symbol eMAXIS-SP500 0331418A.T
python3 -m investment_manager fetch
```

取得に失敗した銘柄はスキップして続行し、従来どおり `price` コマンドで手動更新できます。

データは既定で `~/.investment_manager.db` に保存されます。`--db パス` で任意のファイルに変更できます(バックアップはこのファイルをコピーするだけです)。

## テスト

```bash
python3 -m unittest discover tests
```

