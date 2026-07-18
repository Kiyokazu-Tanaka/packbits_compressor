"""ポートフォリオ管理のコアロジック。

平均取得単価・実現損益は移動平均法(日本の特定口座と同じ方式)で計算する:
    買付: 取得原価 += 数量 × 単価 + 手数料
    売却: 実現損益 = 売却額 - 手数料 - 売却数量 × 平均取得単価
"""

import datetime
from dataclasses import dataclass


class PortfolioError(Exception):
    """業務エラー(未登録銘柄・保有数量超過の売却など)。"""


def _today():
    return datetime.date.today().isoformat()


def _validate_date(date_str):
    try:
        datetime.date.fromisoformat(date_str)
    except ValueError:
        raise PortfolioError(f"日付は YYYY-MM-DD 形式で指定してください: {date_str}")
    return date_str


@dataclass
class Holding:
    """1 銘柄の保有状況(取引履歴を再生して算出)。"""

    code: str
    name: str
    asset_class: str
    currency: str
    quantity: float = 0.0
    total_cost: float = 0.0        # 現在保有分の取得原価(手数料込み)
    realized_pnl: float = 0.0      # 売却による実現損益(手数料控除後)
    dividend_total: float = 0.0    # 受取配当の累計
    current_price: float = None
    price_updated_at: str = None

    @property
    def average_cost(self):
        """平均取得単価(移動平均法)。保有ゼロなら None。"""
        if self.quantity <= 0:
            return None
        return self.total_cost / self.quantity

    @property
    def market_value(self):
        """評価額。現在値未設定なら None。"""
        if self.current_price is None or self.quantity <= 0:
            return None
        return self.current_price * self.quantity

    @property
    def unrealized_pnl(self):
        """評価損益。現在値未設定なら None。"""
        if self.market_value is None:
            return None
        return self.market_value - self.total_cost

    @property
    def unrealized_pnl_pct(self):
        """評価損益率(%)。"""
        if self.unrealized_pnl is None or self.total_cost == 0:
            return None
        return self.unrealized_pnl / self.total_cost * 100


class Portfolio:
    """SQLite 接続を受け取り、記帳と集計を提供する。"""

    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # 銘柄マスタ
    # ------------------------------------------------------------------

    def add_asset(self, code, name, asset_class="stock", currency="JPY"):
        try:
            with self.conn:
                cur = self.conn.execute(
                    "INSERT INTO assets (code, name, asset_class, currency) VALUES (?, ?, ?, ?)",
                    (code, name, asset_class, currency),
                )
            return cur.lastrowid
        except Exception as exc:
            if "UNIQUE" in str(exc):
                raise PortfolioError(f"銘柄コード '{code}' は既に登録されています")
            raise

    def get_asset(self, code):
        row = self.conn.execute("SELECT * FROM assets WHERE code = ?", (code,)).fetchone()
        if row is None:
            raise PortfolioError(
                f"銘柄コード '{code}' は未登録です(add-asset で先に登録してください)"
            )
        return row

    def list_assets(self):
        return self.conn.execute("SELECT * FROM assets ORDER BY code").fetchall()

    def remove_asset(self, code):
        asset = self.get_asset(code)
        with self.conn:
            self.conn.execute("DELETE FROM assets WHERE id = ?", (asset["id"],))

    def set_yahoo_symbol(self, code, symbol):
        """Yahoo Finance のシンボルを設定する(空文字で解除)。"""
        asset = self.get_asset(code)
        with self.conn:
            self.conn.execute(
                "UPDATE assets SET yahoo_symbol = ? WHERE id = ?",
                (symbol or None, asset["id"]),
            )

    def update_price(self, code, price, date=None):
        if price < 0:
            raise PortfolioError("価格は 0 以上で指定してください")
        asset = self.get_asset(code)
        with self.conn:
            self.conn.execute(
                "UPDATE assets SET current_price = ?, price_updated_at = ? WHERE id = ?",
                (price, _validate_date(date) if date else _today(), asset["id"]),
            )

    # ------------------------------------------------------------------
    # 記帳
    # ------------------------------------------------------------------

    def record_trade(self, code, side, quantity, price, fee=0.0, date=None, memo=""):
        if side not in ("buy", "sell"):
            raise PortfolioError(f"side は buy か sell を指定してください: {side}")
        if quantity <= 0:
            raise PortfolioError("数量は正の値で指定してください")
        if price < 0 or fee < 0:
            raise PortfolioError("単価・手数料は 0 以上で指定してください")
        asset = self.get_asset(code)
        date = _validate_date(date) if date else _today()

        if side == "sell":
            held = self._quantity_as_of(asset["id"], date)
            if quantity > held + 1e-9:
                raise PortfolioError(
                    f"売却数量 {quantity:g} が {date} 時点の保有数量 {held:g} を超えています"
                )

        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO transactions (asset_id, date, side, quantity, price, fee, memo)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (asset["id"], date, side, quantity, price, fee, memo),
            )
        return cur.lastrowid

    def record_dividend(self, code, amount, date=None, memo=""):
        if amount <= 0:
            raise PortfolioError("配当金額は正の値で指定してください")
        asset = self.get_asset(code)
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO dividends (asset_id, date, amount, memo) VALUES (?, ?, ?, ?)",
                (asset["id"], _validate_date(date) if date else _today(), amount, memo),
            )
        return cur.lastrowid

    def list_transactions(self, code=None):
        sql = (
            "SELECT t.*, a.code, a.name FROM transactions t"
            " JOIN assets a ON a.id = t.asset_id"
        )
        params = ()
        if code:
            sql += " WHERE a.code = ?"
            params = (self.get_asset(code)["code"],)
        sql += " ORDER BY t.date, t.id"
        return self.conn.execute(sql, params).fetchall()

    def list_dividends(self, code=None):
        sql = (
            "SELECT d.*, a.code, a.name FROM dividends d"
            " JOIN assets a ON a.id = d.asset_id"
        )
        params = ()
        if code:
            sql += " WHERE a.code = ?"
            params = (self.get_asset(code)["code"],)
        sql += " ORDER BY d.date, d.id"
        return self.conn.execute(sql, params).fetchall()

    # ------------------------------------------------------------------
    # 集計
    # ------------------------------------------------------------------

    def holdings(self, include_closed=False):
        """全銘柄の保有状況を Holding のリストで返す。

        include_closed=True で保有ゼロの銘柄(売却済み等)も含める。
        """
        result = []
        for asset in self.list_assets():
            holding = self._build_holding(asset)
            if holding.quantity > 1e-9 or include_closed:
                result.append(holding)
        return result

    def _build_holding(self, asset):
        holding = Holding(
            code=asset["code"],
            name=asset["name"],
            asset_class=asset["asset_class"],
            currency=asset["currency"],
            current_price=asset["current_price"],
            price_updated_at=asset["price_updated_at"],
        )
        rows = self.conn.execute(
            "SELECT * FROM transactions WHERE asset_id = ? ORDER BY date, id",
            (asset["id"],),
        ).fetchall()
        for row in rows:
            if row["side"] == "buy":
                holding.total_cost += row["quantity"] * row["price"] + row["fee"]
                holding.quantity += row["quantity"]
            else:
                avg = holding.total_cost / holding.quantity if holding.quantity else 0.0
                holding.realized_pnl += (
                    row["quantity"] * row["price"] - row["fee"] - row["quantity"] * avg
                )
                holding.total_cost -= row["quantity"] * avg
                holding.quantity -= row["quantity"]
                if holding.quantity <= 1e-9:
                    holding.quantity = 0.0
                    holding.total_cost = 0.0
        row = self.conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM dividends WHERE asset_id = ?",
            (asset["id"],),
        ).fetchone()
        holding.dividend_total = row["total"]
        return holding

    def _quantity_as_of(self, asset_id, date):
        """指定日時点(同日を含む)の保有数量。"""
        row = self.conn.execute(
            "SELECT COALESCE(SUM(CASE side WHEN 'buy' THEN quantity ELSE -quantity END), 0)"
            " AS qty FROM transactions WHERE asset_id = ? AND date <= ?",
            (asset_id, date),
        ).fetchone()
        return row["qty"]

    def summary(self):
        """ポートフォリオ全体のサマリーを dict で返す。"""
        holdings = self.holdings(include_closed=True)
        open_holdings = [h for h in holdings if h.quantity > 1e-9]
        priced = [h for h in open_holdings if h.market_value is not None]
        return {
            "holdings": open_holdings,
            "closed": [h for h in holdings if h.quantity <= 1e-9],
            "total_cost": sum(h.total_cost for h in open_holdings),
            "total_market_value": sum(h.market_value for h in priced),
            "total_unrealized_pnl": sum(h.unrealized_pnl for h in priced),
            "total_realized_pnl": sum(h.realized_pnl for h in holdings),
            "total_dividends": sum(h.dividend_total for h in holdings),
            "unpriced_codes": [h.code for h in open_holdings if h.market_value is None],
        }

    def allocation(self):
        """資産クラス別の評価額と構成比率のリスト(評価額の降順)。"""
        totals = {}
        for h in self.holdings():
            if h.market_value is not None:
                totals[h.asset_class] = totals.get(h.asset_class, 0.0) + h.market_value
        grand = sum(totals.values())
        return sorted(
            (
                {"asset_class": k, "market_value": v, "ratio": v / grand * 100 if grand else 0.0}
                for k, v in totals.items()
            ),
            key=lambda x: -x["market_value"],
        )
