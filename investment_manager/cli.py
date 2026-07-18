"""コマンドラインインターフェース。

使い方例:
    python -m investment_manager add-asset 7203 "トヨタ自動車"
    python -m investment_manager buy 7203 --qty 100 --price 2500 --fee 275
    python -m investment_manager price 7203 2650
    python -m investment_manager holdings
    python -m investment_manager report -o report.html
"""

import argparse
import sys

from . import database, quotes
from .portfolio import Portfolio, PortfolioError
from .report import generate_report


def _fmt(value, digits=2):
    """数値を桁区切りで整形。None は '-'。"""
    if value is None:
        return "-"
    if float(value) == int(value):
        return f"{int(value):,}"
    return f"{value:,.{digits}f}"


def _print_table(headers, rows):
    """全角文字幅を考慮した簡易テーブル表示。"""

    def width(s):
        return sum(2 if ord(c) > 0x2E7F else 1 for c in str(s))

    def pad(s, w, right=False):
        s = str(s)
        space = " " * (w - width(s))
        return space + s if right else s + space

    numeric = [
        all(_is_numeric_cell(row[i]) for row in rows) if rows else False
        for i in range(len(headers))
    ]
    widths = [
        max(width(headers[i]), *(width(row[i]) for row in rows)) if rows else width(headers[i])
        for i in range(len(headers))
    ]
    print("  ".join(pad(h, widths[i], numeric[i]) for i, h in enumerate(headers)))
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(pad(c, widths[i], numeric[i]) for i, c in enumerate(row)))


def _is_numeric_cell(cell):
    return str(cell).replace(",", "").replace(".", "").replace("-", "").replace("%", "").replace("+", "").isdigit() or cell == "-"


# ----------------------------------------------------------------------
# サブコマンド実装
# ----------------------------------------------------------------------

def cmd_add_asset(pf, args):
    pf.add_asset(args.code, args.name, args.asset_class, args.currency)
    print(f"銘柄を登録しました: {args.code} {args.name} ({args.asset_class}, {args.currency})")


def cmd_remove_asset(pf, args):
    pf.remove_asset(args.code)
    print(f"銘柄と関連する取引履歴を削除しました: {args.code}")


def cmd_list(pf, args):
    assets = pf.list_assets()
    if not assets:
        print("登録銘柄はありません。add-asset で登録してください。")
        return
    _print_table(
        ["コード", "銘柄名", "資産クラス", "通貨", "現在値", "価格更新日", "取得シンボル"],
        [
            [a["code"], a["name"], a["asset_class"], a["currency"],
             _fmt(a["current_price"]), a["price_updated_at"] or "-",
             quotes.resolve_symbol(a["code"], a["yahoo_symbol"])]
            for a in assets
        ],
    )


def cmd_buy(pf, args):
    pf.record_trade(args.code, "buy", args.qty, args.price, args.fee, args.date, args.memo)
    print(f"買付を記録しました: {args.code} {_fmt(args.qty)} 口 @ {_fmt(args.price)}")


def cmd_sell(pf, args):
    pf.record_trade(args.code, "sell", args.qty, args.price, args.fee, args.date, args.memo)
    print(f"売却を記録しました: {args.code} {_fmt(args.qty)} 口 @ {_fmt(args.price)}")


def cmd_dividend(pf, args):
    pf.record_dividend(args.code, args.amount, args.date, args.memo)
    print(f"配当を記録しました: {args.code} {_fmt(args.amount)}")


def cmd_price(pf, args):
    pf.update_price(args.code, args.price, args.date)
    print(f"現在値を更新しました: {args.code} = {_fmt(args.price)}")


def cmd_fetch(pf, args):
    results = quotes.fetch_prices(pf, args.codes or None, timeout=args.timeout)
    if not results:
        print("登録銘柄はありません。add-asset で登録してください。")
        return
    failed = 0
    for r in results:
        if r["ok"]:
            print(f"更新: {r['code']} ({r['symbol']}) = {_fmt(r['price'])} [{r['date']}]")
        else:
            failed += 1
            print(f"失敗: {r['code']} ({r['symbol']}) - {r['error']}")
    print()
    print(f"{len(results) - failed}/{len(results)} 銘柄の価格を更新しました。")
    if failed:
        print("※ 失敗した銘柄は set-symbol でシンボルを設定するか、price で手動更新してください。")


def cmd_set_symbol(pf, args):
    pf.set_yahoo_symbol(args.code, args.symbol)
    if args.symbol:
        print(f"Yahoo Finance シンボルを設定しました: {args.code} → {args.symbol}")
    else:
        print(f"Yahoo Finance シンボルを解除しました: {args.code}")


def cmd_history(pf, args):
    rows = pf.list_transactions(args.code)
    if not rows:
        print("取引履歴はありません。")
        return
    _print_table(
        ["日付", "コード", "銘柄名", "売買", "数量", "単価", "手数料", "メモ"],
        [
            [r["date"], r["code"], r["name"], "買付" if r["side"] == "buy" else "売却",
             _fmt(r["quantity"]), _fmt(r["price"]), _fmt(r["fee"]), r["memo"]]
            for r in rows
        ],
    )
    dividends = pf.list_dividends(args.code)
    if dividends:
        print()
        print("[配当履歴]")
        _print_table(
            ["日付", "コード", "銘柄名", "金額", "メモ"],
            [[r["date"], r["code"], r["name"], _fmt(r["amount"]), r["memo"]] for r in dividends],
        )


def cmd_holdings(pf, args):
    summary = pf.summary()
    if not summary["holdings"]:
        print("保有銘柄はありません。")
        return
    _print_table(
        ["コード", "銘柄名", "数量", "平均取得単価", "現在値", "評価額", "評価損益", "損益率"],
        [
            [h.code, h.name, _fmt(h.quantity), _fmt(h.average_cost), _fmt(h.current_price),
             _fmt(h.market_value), _fmt(h.unrealized_pnl),
             "-" if h.unrealized_pnl_pct is None else f"{h.unrealized_pnl_pct:+.2f}%"]
            for h in summary["holdings"]
        ],
    )
    print()
    print(f"取得原価合計 : {_fmt(summary['total_cost'])}")
    print(f"評価額合計   : {_fmt(summary['total_market_value'])}")
    print(f"評価損益合計 : {_fmt(summary['total_unrealized_pnl'])}")
    print(f"実現損益合計 : {_fmt(summary['total_realized_pnl'])}")
    print(f"受取配当合計 : {_fmt(summary['total_dividends'])}")
    if summary["unpriced_codes"]:
        print(f"※ 現在値未設定の銘柄(評価額に未反映): {', '.join(summary['unpriced_codes'])}")

    allocation = pf.allocation()
    if allocation:
        print()
        print("[資産配分]")
        _print_table(
            ["資産クラス", "評価額", "構成比"],
            [[a["asset_class"], _fmt(a["market_value"]), f"{a['ratio']:.1f}%"] for a in allocation],
        )


def cmd_realized(pf, args):
    holdings = pf.holdings(include_closed=True)
    rows = [h for h in holdings if h.realized_pnl != 0 or h.dividend_total != 0]
    if not rows:
        print("実現損益・配当はまだありません。")
        return
    _print_table(
        ["コード", "銘柄名", "実現損益", "受取配当", "合計"],
        [
            [h.code, h.name, _fmt(h.realized_pnl), _fmt(h.dividend_total),
             _fmt(h.realized_pnl + h.dividend_total)]
            for h in rows
        ],
    )
    total = sum(h.realized_pnl + h.dividend_total for h in rows)
    print()
    print(f"実現損益+配当の合計: {_fmt(total)}")


def cmd_report(pf, args):
    path = generate_report(pf, args.output)
    print(f"HTML レポートを出力しました: {path}")


# ----------------------------------------------------------------------
# パーサ構築
# ----------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="investment_manager",
        description="個人用投資管理プログラム(SQLite・移動平均法)",
    )
    parser.add_argument(
        "--db", default=database.DEFAULT_DB_PATH,
        help=f"データベースファイルのパス(既定: {database.DEFAULT_DB_PATH})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-asset", help="銘柄を登録する")
    p.add_argument("code", help="銘柄コード(例: 7203, VTI)")
    p.add_argument("name", help="銘柄名")
    p.add_argument("--asset-class", default="stock",
                   help="資産クラス(stock/fund/bond/reit/crypto/cash など。既定: stock)")
    p.add_argument("--currency", default="JPY", help="通貨(既定: JPY)")
    p.set_defaults(func=cmd_add_asset)

    p = sub.add_parser("remove-asset", help="銘柄と関連履歴を削除する")
    p.add_argument("code")
    p.set_defaults(func=cmd_remove_asset)

    p = sub.add_parser("list", help="登録銘柄の一覧を表示する")
    p.set_defaults(func=cmd_list)

    for side, label in (("buy", "買付"), ("sell", "売却")):
        p = sub.add_parser(side, help=f"{label}を記録する")
        p.add_argument("code")
        p.add_argument("--qty", type=float, required=True, help="数量(株数・口数)")
        p.add_argument("--price", type=float, required=True, help="約定単価")
        p.add_argument("--fee", type=float, default=0.0, help="手数料(既定: 0)")
        p.add_argument("--date", help="約定日 YYYY-MM-DD(既定: 今日)")
        p.add_argument("--memo", default="", help="メモ")
        p.set_defaults(func=cmd_buy if side == "buy" else cmd_sell)

    p = sub.add_parser("dividend", help="配当・分配金を記録する")
    p.add_argument("code")
    p.add_argument("--amount", type=float, required=True, help="受取金額(税引後)")
    p.add_argument("--date", help="受取日 YYYY-MM-DD(既定: 今日)")
    p.add_argument("--memo", default="", help="メモ")
    p.set_defaults(func=cmd_dividend)

    p = sub.add_parser("price", help="現在値を更新する")
    p.add_argument("code")
    p.add_argument("price", type=float)
    p.add_argument("--date", help="基準日 YYYY-MM-DD(既定: 今日)")
    p.set_defaults(func=cmd_price)

    p = sub.add_parser("fetch", help="Yahoo Finance から株価を自動取得して現在値を更新する")
    p.add_argument("codes", nargs="*", help="銘柄コード(省略時は全銘柄)")
    p.add_argument("--timeout", type=float, default=10.0,
                   help="1 銘柄あたりの通信タイムアウト秒(既定: 10)")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("set-symbol", help="Yahoo Finance のシンボルを設定する(例: 投信・海外市場)")
    p.add_argument("code", help="銘柄コード")
    p.add_argument("symbol", help="Yahoo Finance のシンボル(空文字 '' で解除)")
    p.set_defaults(func=cmd_set_symbol)

    p = sub.add_parser("history", help="取引・配当の履歴を表示する")
    p.add_argument("code", nargs="?", help="銘柄コード(省略時は全銘柄)")
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("holdings", help="保有状況・評価損益・資産配分を表示する")
    p.set_defaults(func=cmd_holdings)

    p = sub.add_parser("realized", help="実現損益と受取配当を表示する")
    p.set_defaults(func=cmd_realized)

    p = sub.add_parser("report", help="HTML レポートを出力する")
    p.add_argument("-o", "--output", default="portfolio_report.html",
                   help="出力ファイル名(既定: portfolio_report.html)")
    p.set_defaults(func=cmd_report)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    conn = database.connect(args.db)
    try:
        args.func(Portfolio(conn), args)
    except PortfolioError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
