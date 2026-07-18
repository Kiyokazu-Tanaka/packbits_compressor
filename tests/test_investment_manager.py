"""investment_manager のユニットテスト。

実行方法:
    python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from investment_manager import database, quotes
from investment_manager.portfolio import Portfolio, PortfolioError
from investment_manager.report import generate_report


class PortfolioTestCase(unittest.TestCase):
    def setUp(self):
        self.conn = database.connect(":memory:")
        self.pf = Portfolio(self.conn)
        self.pf.add_asset("7203", "トヨタ自動車")

    def tearDown(self):
        self.conn.close()

    def test_add_asset_duplicate(self):
        with self.assertRaises(PortfolioError):
            self.pf.add_asset("7203", "重複")

    def test_unknown_asset(self):
        with self.assertRaises(PortfolioError):
            self.pf.record_trade("9999", "buy", 100, 1000)

    def test_average_cost_moving_average(self):
        # 100株@2000(手数料500)+ 100株@2500(手数料500)
        self.pf.record_trade("7203", "buy", 100, 2000, fee=500, date="2026-01-05")
        self.pf.record_trade("7203", "buy", 100, 2500, fee=500, date="2026-02-05")
        h = self.pf.holdings()[0]
        self.assertEqual(h.quantity, 200)
        self.assertEqual(h.total_cost, 100 * 2000 + 100 * 2500 + 1000)
        self.assertAlmostEqual(h.average_cost, 451000 / 200)

    def test_realized_pnl(self):
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.record_trade("7203", "buy", 100, 3000, date="2026-02-05")
        # 平均取得単価 2500 で 100株を 2800 で売却(手数料300)
        self.pf.record_trade("7203", "sell", 100, 2800, fee=300, date="2026-03-05")
        h = self.pf.holdings()[0]
        self.assertAlmostEqual(h.realized_pnl, 100 * (2800 - 2500) - 300)
        self.assertEqual(h.quantity, 100)
        self.assertAlmostEqual(h.total_cost, 100 * 2500)

    def test_sell_all_resets_cost(self):
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.record_trade("7203", "sell", 100, 2100, date="2026-02-05")
        holdings = self.pf.holdings(include_closed=True)
        self.assertEqual(holdings[0].quantity, 0)
        self.assertEqual(holdings[0].total_cost, 0)
        self.assertEqual(self.pf.holdings(), [])  # 保有ゼロは既定で非表示

    def test_oversell_rejected(self):
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        with self.assertRaises(PortfolioError):
            self.pf.record_trade("7203", "sell", 150, 2100, date="2026-02-05")

    def test_oversell_rejected_by_date(self):
        # 保有前の日付での売却は拒否される
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-03-01")
        with self.assertRaises(PortfolioError):
            self.pf.record_trade("7203", "sell", 100, 2100, date="2026-02-01")

    def test_invalid_inputs(self):
        with self.assertRaises(PortfolioError):
            self.pf.record_trade("7203", "buy", -10, 2000)
        with self.assertRaises(PortfolioError):
            self.pf.record_trade("7203", "buy", 10, 2000, date="2026/01/05")
        with self.assertRaises(PortfolioError):
            self.pf.record_dividend("7203", 0)

    def test_unrealized_pnl_and_summary(self):
        self.pf.add_asset("VTI", "米国ETF", asset_class="fund", currency="USD")
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.record_trade("VTI", "buy", 10, 200, date="2026-01-05")
        self.pf.update_price("7203", 2200)
        self.pf.record_dividend("7203", 3000, date="2026-03-31")

        summary = self.pf.summary()
        self.assertEqual(summary["total_cost"], 202000)
        self.assertEqual(summary["total_market_value"], 220000)  # 価格未設定のVTIは除外
        self.assertEqual(summary["total_unrealized_pnl"], 20000)
        self.assertEqual(summary["total_dividends"], 3000)
        self.assertEqual(summary["unpriced_codes"], ["VTI"])

        toyota = next(h for h in summary["holdings"] if h.code == "7203")
        self.assertAlmostEqual(toyota.unrealized_pnl_pct, 10.0)

    def test_allocation(self):
        self.pf.add_asset("VTI", "米国ETF", asset_class="fund")
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.record_trade("VTI", "buy", 100, 2000, date="2026-01-05")
        self.pf.update_price("7203", 3000)
        self.pf.update_price("VTI", 1000)
        allocation = self.pf.allocation()
        self.assertEqual([a["asset_class"] for a in allocation], ["stock", "fund"])
        self.assertAlmostEqual(allocation[0]["ratio"], 75.0)
        self.assertAlmostEqual(allocation[1]["ratio"], 25.0)

    def test_remove_asset_cascades(self):
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.remove_asset("7203")
        self.assertEqual(self.pf.list_assets(), [])
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"], 0
        )

    def test_report_generation(self):
        self.pf.record_trade("7203", "buy", 100, 2000, date="2026-01-05")
        self.pf.update_price("7203", 2200)
        self.pf.record_dividend("7203", 3000, date="2026-03-31")
        with tempfile.TemporaryDirectory() as tmp:
            path = generate_report(self.pf, os.path.join(tmp, "report.html"))
            with open(path, encoding="utf-8") as f:
                content = f.read()
        self.assertIn("トヨタ自動車", content)
        self.assertIn("投資ポートフォリオレポート", content)
        self.assertIn("資産配分", content)


class QuotesTestCase(unittest.TestCase):
    """quotes モジュールのテスト(HTTP はモックし、実通信しない)。"""

    def setUp(self):
        self.conn = database.connect(":memory:")
        self.pf = Portfolio(self.conn)
        self._orig_http_get = quotes._http_get

    def tearDown(self):
        quotes._http_get = self._orig_http_get
        self.conn.close()

    @staticmethod
    def _yahoo_body(price, market_time=1774800000):
        import json
        return json.dumps({
            "chart": {"result": [{"meta": {
                "regularMarketPrice": price,
                "regularMarketTime": market_time,
            }}]}
        }).encode()

    def test_resolve_symbol(self):
        self.assertEqual(quotes.resolve_symbol("7203"), "7203.T")       # 東証4桁
        self.assertEqual(quotes.resolve_symbol("VTI"), "VTI")           # 米国ティッカー
        self.assertEqual(quotes.resolve_symbol("7203", "7203.F"), "7203.F")  # 明示指定が優先

    def test_fetch_quote_parses_response(self):
        quotes._http_get = lambda url, timeout: self._yahoo_body(2900.5)
        price, date = quotes.fetch_quote("7203.T")
        self.assertEqual(price, 2900.5)
        self.assertRegex(date, r"^\d{4}-\d{2}-\d{2}$")

    def test_fetch_quote_bad_response(self):
        quotes._http_get = lambda url, timeout: b"not json"
        with self.assertRaises(quotes.QuoteError):
            quotes.fetch_quote("7203.T")

    def test_fetch_quote_network_error(self):
        def boom(url, timeout):
            raise OSError("connection refused")
        quotes._http_get = boom
        with self.assertRaises(quotes.QuoteError):
            quotes.fetch_quote("7203.T")

    def test_fetch_prices_updates_portfolio(self):
        self.pf.add_asset("7203", "トヨタ自動車")
        self.pf.add_asset("BAD", "取得失敗する銘柄")
        prices = {"7203.T": self._yahoo_body(2900.0)}

        def fake_get(url, timeout):
            for symbol, body in prices.items():
                if symbol in url:
                    return body
            raise OSError("unknown symbol")

        quotes._http_get = fake_get
        results = quotes.fetch_prices(self.pf)
        by_code = {r["code"]: r for r in results}
        self.assertTrue(by_code["7203"]["ok"])
        self.assertFalse(by_code["BAD"]["ok"])
        self.assertIn("BAD", by_code["BAD"]["error"] or "BAD")
        self.assertEqual(self.pf.get_asset("7203")["current_price"], 2900.0)
        self.assertIsNone(self.pf.get_asset("BAD")["current_price"])

    def test_fetch_prices_uses_custom_symbol(self):
        self.pf.add_asset("emaxis", "eMAXIS Slim 米国株式", asset_class="fund")
        self.pf.set_yahoo_symbol("emaxis", "0331418A.T")
        seen = []

        def fake_get(url, timeout):
            seen.append(url)
            return self._yahoo_body(31000.0)

        quotes._http_get = fake_get
        results = quotes.fetch_prices(self.pf, ["emaxis"])
        self.assertTrue(results[0]["ok"])
        self.assertIn("0331418A.T", seen[0])
        self.assertEqual(self.pf.get_asset("emaxis")["current_price"], 31000.0)


class MigrationTestCase(unittest.TestCase):
    def test_yahoo_symbol_added_to_old_db(self):
        # yahoo_symbol 列のない旧スキーマの DB を connect() が自動移行する
        import sqlite3
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            old = sqlite3.connect(path)
            old.execute(
                "CREATE TABLE assets (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                " code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,"
                " asset_class TEXT NOT NULL DEFAULT 'stock',"
                " currency TEXT NOT NULL DEFAULT 'JPY',"
                " current_price REAL, price_updated_at TEXT)"
            )
            old.execute("INSERT INTO assets (code, name) VALUES ('7203', 'トヨタ自動車')")
            old.commit()
            old.close()

            conn = database.connect(path)
            row = conn.execute("SELECT * FROM assets WHERE code = '7203'").fetchone()
            self.assertIsNone(row["yahoo_symbol"])
            conn.close()
        finally:
            os.unlink(path)


class CliTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)

    def tearDown(self):
        os.unlink(self.db_path)

    def _run(self, *argv):
        from investment_manager.cli import main
        return main(["--db", self.db_path, *argv])

    def test_end_to_end(self):
        self.assertEqual(self._run("add-asset", "7203", "トヨタ自動車"), 0)
        self.assertEqual(
            self._run("buy", "7203", "--qty", "100", "--price", "2500",
                      "--fee", "275", "--date", "2026-01-05"), 0)
        self.assertEqual(self._run("price", "7203", "2650"), 0)
        self.assertEqual(self._run("holdings"), 0)
        self.assertEqual(self._run("history"), 0)
        self.assertEqual(self._run("realized"), 0)

    def test_error_returns_nonzero(self):
        self.assertEqual(self._run("buy", "9999", "--qty", "1", "--price", "100"), 1)

    def test_fetch_command(self):
        self._run("add-asset", "7203", "トヨタ自動車")
        orig = quotes._http_get
        quotes._http_get = lambda url, timeout: QuotesTestCase._yahoo_body(2900.0)
        try:
            self.assertEqual(self._run("fetch"), 0)
        finally:
            quotes._http_get = orig
        conn = database.connect(self.db_path)
        self.assertEqual(
            conn.execute("SELECT current_price FROM assets WHERE code = '7203'")
            .fetchone()["current_price"], 2900.0)
        conn.close()

    def test_set_symbol_command(self):
        self._run("add-asset", "emaxis", "eMAXIS Slim 米国株式")
        self.assertEqual(self._run("set-symbol", "emaxis", "0331418A.T"), 0)
        conn = database.connect(self.db_path)
        self.assertEqual(
            conn.execute("SELECT yahoo_symbol FROM assets WHERE code = 'emaxis'")
            .fetchone()["yahoo_symbol"], "0331418A.T")
        conn.close()


if __name__ == "__main__":
    unittest.main()
