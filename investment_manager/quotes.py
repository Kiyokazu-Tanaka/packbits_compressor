"""株価の自動取得(Yahoo Finance チャート API)。

外部ライブラリを使わず urllib のみで取得する。
銘柄コードから Yahoo Finance のシンボルへは次の規則で変換する:

    1. 銘柄に yahoo_symbol が設定されていればそれを使う
    2. 4 桁の数字(東証の証券コード)なら「.T」を付ける(例: 7203 → 7203.T)
    3. それ以外はコードをそのまま使う(例: VTI, AAPL)

投資信託など Yahoo Finance にないものは yahoo_symbol を設定するか、
従来どおり price コマンドで手動更新する。
"""

import datetime
import json
import re
import urllib.error
import urllib.parse
import urllib.request

_API_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1d&interval=1d"
_USER_AGENT = "Mozilla/5.0 (investment_manager)"
_TSE_CODE = re.compile(r"^[0-9]{4}$")


class QuoteError(Exception):
    """株価取得の失敗(通信エラー・未知のシンボルなど)。"""


def resolve_symbol(code, yahoo_symbol=None):
    """銘柄コードを Yahoo Finance のシンボルへ変換する。"""
    if yahoo_symbol:
        return yahoo_symbol
    if _TSE_CODE.match(code):
        return f"{code}.T"
    return code


def _http_get(url, timeout):
    """URL を GET して本文(bytes)を返す。テストではここを差し替える。"""
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_quote(symbol, timeout=10):
    """シンボルの現在値を取得し、(価格, 基準日 'YYYY-MM-DD') を返す。"""
    url = _API_URL.format(symbol=urllib.parse.quote(symbol))
    try:
        body = _http_get(url, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise QuoteError(f"シンボル '{symbol}' が見つかりません")
        raise QuoteError(f"'{symbol}' の取得に失敗しました (HTTP {exc.code})")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise QuoteError(f"'{symbol}' の取得に失敗しました(通信エラー: {exc})")

    try:
        data = json.loads(body)
        result = data["chart"]["result"][0]
        meta = result["meta"]
        price = meta["regularMarketPrice"]
        market_time = meta.get("regularMarketTime")
    except (ValueError, KeyError, IndexError, TypeError):
        raise QuoteError(f"'{symbol}' の応答を解釈できませんでした")
    if price is None:
        raise QuoteError(f"'{symbol}' の価格が応答に含まれていません")

    if market_time:
        date = datetime.date.fromtimestamp(market_time).isoformat()
    else:
        date = datetime.date.today().isoformat()
    return float(price), date


def fetch_prices(pf, codes=None, timeout=10):
    """複数銘柄の株価を取得して Portfolio に反映する。

    codes を省略すると登録済みの全銘柄を対象にする。
    1 銘柄ずつ処理し、結果を dict のリストで返す:
        {"code", "symbol", "ok", "price", "date", "error"}
    """
    if codes:
        assets = [pf.get_asset(code) for code in codes]
    else:
        assets = pf.list_assets()

    results = []
    for asset in assets:
        symbol = resolve_symbol(asset["code"], asset["yahoo_symbol"])
        entry = {"code": asset["code"], "symbol": symbol, "ok": False,
                 "price": None, "date": None, "error": None}
        try:
            price, date = fetch_quote(symbol, timeout=timeout)
            pf.update_price(asset["code"], price, date)
            entry.update(ok=True, price=price, date=date)
        except QuoteError as exc:
            entry["error"] = str(exc)
        results.append(entry)
    return results
