"""investment_manager のユニットテスト。

実行方法:
    python -m unittest discover tests
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from investment_manager import database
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


if __name__ == "__main__":
    unittest.main()
