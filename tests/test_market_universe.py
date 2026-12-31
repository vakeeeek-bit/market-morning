import ast
import importlib
import types
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]


def load_symbols():
    tree = ast.parse((ROOT / "scripts" / "update_market.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "SYMBOLS" for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("SYMBOLS定義が見つかりません")


class MarketUniverseTests(unittest.TestCase):
    def test_midday_japan_close_is_not_published(self):
        module = importlib.import_module("scripts.update_market")
        hist = pd.DataFrame({"Close": [100, 120]}, index=pd.to_datetime(["2026-10-02", "2026-10-05"]))
        now = datetime(2026, 10, 5, 12, 50, tzinfo=ZoneInfo("Asia/Tokyo"))
        self.assertEqual(1, len(module.completed_daily_history(hist, "^N225", now)))

    def test_us_completed_session_is_kept_at_japan_morning(self):
        module = importlib.import_module("scripts.update_market")
        hist = pd.DataFrame({"Close": [100, 120]}, index=pd.to_datetime(["2026-10-01", "2026-10-02"]))
        now = datetime(2026, 10, 3, 6, 20, tzinfo=ZoneInfo("Asia/Tokyo"))
        self.assertEqual(2, len(module.completed_daily_history(hist, "^GSPC", now)))

    def test_crypto_current_daily_bar_is_excluded(self):
        module = importlib.import_module("scripts.update_market")
        hist = pd.DataFrame({"Close": [100, 120]}, index=pd.to_datetime(["2026-10-04", "2026-10-05"], utc=True))
        now = datetime(2026, 10, 5, 12, 50, tzinfo=ZoneInfo("Asia/Tokyo"))
        self.assertEqual(1, len(module.completed_daily_history(hist, "BTC-USD", now)))
    @classmethod
    def setUpClass(cls):
        cls.symbols = load_symbols()

    def test_required_us_indices_and_commodities_are_configured(self):
        required = {"nasdaq100", "sox", "wti", "brent", "copper"}
        self.assertTrue(required.issubset(self.symbols))

    def test_all_eleven_us_sector_proxies_are_configured(self):
        expected = {
            "sector_xlc",
            "sector_xly",
            "sector_xlp",
            "sector_xle",
            "sector_xlf",
            "sector_xlv",
            "sector_xli",
            "sector_xlb",
            "sector_xlre",
            "sector_xlk",
            "sector_xlu",
        }
        self.assertEqual(expected, {key for key in self.symbols if key.startswith("sector_")})

    def test_saved_close_fills_missing_intermediate_market_day(self):
        module = importlib.import_module("scripts.update_market")
        history = pd.DataFrame(
            {"Close": [100.0, 120.0]},
            index=pd.to_datetime(["2026-09-21", "2026-09-23"]),
        )
        original_yf = module.yf
        module.yf = types.SimpleNamespace(
            Ticker=lambda ticker: types.SimpleNamespace(history=lambda **kwargs: history)
        )
        try:
            result = module.get_market_data(
                {"name": "Test", "ticker": "TEST"},
                {
                    "name": "Test",
                    "ticker": "TEST",
                    "price": 110.0,
                    "status": "取得成功",
                    "market_date": "2026-09-22",
                },
            )
        finally:
            module.yf = original_yf

        self.assertEqual("2026-09-22", result["previous_market_date"])
        self.assertEqual(110.0, result["previous"])
        self.assertEqual(9.09, result["change_pct"])

    def test_closed_futures_same_date_keeps_validated_snapshot(self):
        module = importlib.import_module("scripts.update_market")
        history = pd.DataFrame(
            {"Close": [106.6, 97.44]},
            index=pd.to_datetime(["2026-09-24", "2026-09-25"]),
        )
        prior = {
            "name": "Brent",
            "ticker": "BZ=F",
            "price": 104.32,
            "previous": 106.6,
            "change": -2.28,
            "change_pct": -2.14,
            "status": "取得成功",
            "market_date": "2026-09-25",
            "previous_market_date": "2026-09-24",
        }
        original_yf = module.yf
        module.yf = types.SimpleNamespace(
            Ticker=lambda ticker: types.SimpleNamespace(history=lambda **kwargs: history)
        )
        try:
            result = module.get_market_data(
                {"name": "Brent", "ticker": "BZ=F"}, [prior]
            )
        finally:
            module.yf = original_yf

        self.assertEqual(104.32, result["price"])
        self.assertEqual(-2.14, result["change_pct"])
        self.assertIn("検証済み", result["stability_note"])

    def test_fred_publication_lag_is_explicit(self):
        module = importlib.import_module("scripts.update_market")
        markets = {
            "sp500": {"market_date": "2026-09-23"},
            "us2y": {"market_date": "2026-09-22", "status": "取得成功"},
        }
        module.mark_fred_publication_lag(markets)
        self.assertIn("FRED DGS2", markets["us2y"]["stale_reason"])

    def test_2s10s_uses_same_fred_market_date(self):
        module = importlib.import_module("scripts.update_market")
        curve = module.calculate_2s10s(
            {"price": 4.77, "previous": 4.82, "market_date": "2026-10-15", "previous_market_date": "2026-10-14"},
            {"price": 5.10, "previous": 5.19, "market_date": "2026-10-15", "previous_market_date": "2026-10-14"},
        )
        self.assertEqual("計算成功", curve["status"])
        self.assertEqual("2026-10-15", curve["market_date"])
        self.assertEqual(33.0, curve["value_bp"])

    def test_2s10s_refuses_mixed_dates(self):
        module = importlib.import_module("scripts.update_market")
        curve = module.calculate_2s10s(
            {"price": 4.77, "previous": 4.82, "market_date": "2026-10-15", "previous_market_date": "2026-10-14"},
            {"price": 5.10, "previous": 5.19, "market_date": "2026-10-16", "previous_market_date": "2026-10-15"},
        )
        self.assertEqual("基準日不一致", curve["status"])
        self.assertIsNone(curve["value_bp"])


class ExchangeFreshnessTests(unittest.TestCase):
    def test_holiday_boundaries_and_continuous_markets(self):
        from scripts.update_market import session_limit
        now = datetime.fromisoformat("2027-01-04T06:45:00+09:00")
        self.assertEqual(str(session_limit("^N225", now)), "2026-12-30")
        self.assertEqual(str(session_limit("XLF", now)), "2026-12-31")
        self.assertIsNone(session_limit("BTC-USD", now))
        self.assertIsNone(session_limit("^TNX", now))
        shortened = datetime.fromisoformat("2026-12-24T13:01:00-05:00")
        self.assertEqual(str(session_limit("^GSPC", shortened)), "2026-12-24")

    def test_stale_quote_requires_an_annotation_unless_retry_confirms_expected_session(self):
        from unittest.mock import patch
        from scripts import update_market as m
        now = datetime.fromisoformat("2026-12-31T09:17:58+09:00")
        info = m.SYMBOLS['nikkei225']
        old = dict(info, market_date='2026-12-29', status='取得成功', price=100)
        fresh = dict(old, market_date='2026-12-30', previous_market_date='2026-12-29', price=105)
        with patch.object(m,'chart_fallback',return_value=fresh) as retry:
            self.assertEqual(fresh,m.check_cash_close(info,old,now))
            self.assertEqual(fresh,m.check_cash_close(info,fresh,now))
            retry.assert_called_once()
        with patch.object(m,'chart_fallback',side_effect=ValueError('missing')):
            saved = m.check_cash_close(info,old,now)
            self.assertEqual(old['market_date'],saved['market_date'])
            self.assertIn('更新待ち',saved['display_note'])
            quality = m.build_data_quality({'nikkei225':saved})
            self.assertEqual('QUALIFIED',quality['publication_status'])
            self.assertEqual(1,quality['success_count'])


if __name__ == "__main__":
    unittest.main()
