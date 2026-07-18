"""HTML レポート生成。

外部ライブラリを使わず、CSS のみで資産配分バーを描画した
自己完結型の HTML ファイルを出力する。
"""

import datetime
import html

_PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2",
            "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac"]

_CSS = """
body { font-family: 'Hiragino Sans', 'Noto Sans JP', Meiryo, sans-serif;
       margin: 2rem auto; max-width: 960px; padding: 0 1rem; color: #222; }
h1 { border-bottom: 3px solid #4e79a7; padding-bottom: .3rem; }
h2 { margin-top: 2rem; color: #33506e; }
table { border-collapse: collapse; width: 100%; margin-top: .5rem; }
th, td { border: 1px solid #ccc; padding: .4rem .6rem; font-size: .92rem; }
th { background: #eef2f7; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
.gain { color: #1a7f37; } .loss { color: #c62828; }
.cards { display: flex; flex-wrap: wrap; gap: .8rem; margin-top: 1rem; }
.card { flex: 1 1 160px; background: #f6f8fa; border-radius: 8px; padding: .8rem 1rem; }
.card .label { font-size: .8rem; color: #666; }
.card .value { font-size: 1.25rem; font-weight: 600; margin-top: .2rem; }
.bar { display: flex; height: 26px; border-radius: 6px; overflow: hidden; margin: .8rem 0 .4rem; }
.legend { display: flex; flex-wrap: wrap; gap: .4rem 1.2rem; font-size: .88rem; }
.swatch { display: inline-block; width: .8em; height: .8em; border-radius: 3px; margin-right: .35em; }
footer { margin-top: 2.5rem; font-size: .8rem; color: #888; }
"""


def _fmt(value, digits=2):
    if value is None:
        return "-"
    if float(value) == int(value):
        return f"{int(value):,}"
    return f"{value:,.{digits}f}"


def _pnl_cell(value, pct=None):
    if value is None:
        return '<td class="num">-</td>'
    cls = "gain" if value >= 0 else "loss"
    text = f"{value:+,.0f}" if float(value) == int(value) else f"{value:+,.2f}"
    if pct is not None:
        text += f" ({pct:+.2f}%)"
    return f'<td class="num {cls}">{text}</td>'


def generate_report(pf, output_path="portfolio_report.html"):
    """Portfolio からレポートを生成しファイルに書き出す。パスを返す。"""
    summary = pf.summary()
    allocation = pf.allocation()
    today = datetime.date.today().isoformat()

    parts = [f"<style>{_CSS}</style>", "<h1>投資ポートフォリオレポート</h1>",
             f"<p>作成日: {today}</p>"]

    # サマリーカード
    total_pnl = summary["total_unrealized_pnl"]
    pnl_cls = "gain" if total_pnl >= 0 else "loss"
    parts.append('<div class="cards">')
    for label, value, cls in (
        ("評価額合計", _fmt(summary["total_market_value"]), ""),
        ("取得原価合計", _fmt(summary["total_cost"]), ""),
        ("評価損益", f"{total_pnl:+,.0f}", pnl_cls),
        ("実現損益", f"{summary['total_realized_pnl']:+,.0f}",
         "gain" if summary["total_realized_pnl"] >= 0 else "loss"),
        ("受取配当", _fmt(summary["total_dividends"]), ""),
    ):
        parts.append(
            f'<div class="card"><div class="label">{label}</div>'
            f'<div class="value {cls}">{value}</div></div>'
        )
    parts.append("</div>")

    # 保有銘柄
    parts.append("<h2>保有銘柄</h2>")
    if summary["holdings"]:
        parts.append(
            "<table><tr><th>コード</th><th>銘柄名</th><th>資産クラス</th><th>数量</th>"
            "<th>平均取得単価</th><th>現在値</th><th>評価額</th><th>評価損益</th></tr>"
        )
        for h in summary["holdings"]:
            parts.append(
                f"<tr><td>{html.escape(h.code)}</td><td>{html.escape(h.name)}</td>"
                f"<td>{html.escape(h.asset_class)}</td>"
                f'<td class="num">{_fmt(h.quantity)}</td>'
                f'<td class="num">{_fmt(h.average_cost)}</td>'
                f'<td class="num">{_fmt(h.current_price)}</td>'
                f'<td class="num">{_fmt(h.market_value)}</td>'
                f"{_pnl_cell(h.unrealized_pnl, h.unrealized_pnl_pct)}</tr>"
            )
        parts.append("</table>")
        if summary["unpriced_codes"]:
            codes = ", ".join(html.escape(c) for c in summary["unpriced_codes"])
            parts.append(f"<p>※ 現在値未設定の銘柄(評価額に未反映): {codes}</p>")
    else:
        parts.append("<p>保有銘柄はありません。</p>")

    # 資産配分
    if allocation:
        parts.append("<h2>資産配分</h2>")
        parts.append('<div class="bar">')
        for i, a in enumerate(allocation):
            color = _PALETTE[i % len(_PALETTE)]
            parts.append(
                f'<div style="width:{a["ratio"]:.2f}%;background:{color}" '
                f'title="{html.escape(a["asset_class"])} {a["ratio"]:.1f}%"></div>'
            )
        parts.append("</div>")
        parts.append('<div class="legend">')
        for i, a in enumerate(allocation):
            color = _PALETTE[i % len(_PALETTE)]
            parts.append(
                f'<span><span class="swatch" style="background:{color}"></span>'
                f'{html.escape(a["asset_class"])}: {_fmt(a["market_value"])} '
                f'({a["ratio"]:.1f}%)</span>'
            )
        parts.append("</div>")

    # 実現損益・配当
    closed = [h for h in summary["holdings"] + summary["closed"]
              if h.realized_pnl != 0 or h.dividend_total != 0]
    if closed:
        parts.append("<h2>実現損益・受取配当</h2>")
        parts.append(
            "<table><tr><th>コード</th><th>銘柄名</th><th>実現損益</th>"
            "<th>受取配当</th><th>合計</th></tr>"
        )
        for h in closed:
            parts.append(
                f"<tr><td>{html.escape(h.code)}</td><td>{html.escape(h.name)}</td>"
                f"{_pnl_cell(h.realized_pnl)}"
                f'<td class="num">{_fmt(h.dividend_total)}</td>'
                f"{_pnl_cell(h.realized_pnl + h.dividend_total)}</tr>"
            )
        parts.append("</table>")

    # 直近の取引履歴
    transactions = pf.list_transactions()
    if transactions:
        parts.append("<h2>取引履歴(直近 20 件)</h2>")
        parts.append(
            "<table><tr><th>日付</th><th>コード</th><th>銘柄名</th><th>売買</th>"
            "<th>数量</th><th>単価</th><th>手数料</th><th>メモ</th></tr>"
        )
        for r in transactions[-20:]:
            side = "買付" if r["side"] == "buy" else "売却"
            parts.append(
                f'<tr><td>{r["date"]}</td><td>{html.escape(r["code"])}</td>'
                f'<td>{html.escape(r["name"])}</td><td>{side}</td>'
                f'<td class="num">{_fmt(r["quantity"])}</td>'
                f'<td class="num">{_fmt(r["price"])}</td>'
                f'<td class="num">{_fmt(r["fee"])}</td>'
                f'<td>{html.escape(r["memo"])}</td></tr>'
            )
        parts.append("</table>")

    parts.append("<footer>investment_manager により自動生成</footer>")

    document = (
        "<!DOCTYPE html><html lang='ja'><head><meta charset='utf-8'>"
        "<title>投資ポートフォリオレポート</title></head><body>"
        + "".join(parts) + "</body></html>"
    )
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(document)
    return output_path
