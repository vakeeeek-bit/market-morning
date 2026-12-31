import ast
import importlib.util
import json
import sys
import types
import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class JapanMarketDesignTests(unittest.TestCase):
    def test_universe_uses_seventeen_sector_etfs_and_two_stocks_each(self):
        data = json.loads((ROOT / "data" / "japan-universe.json").read_text(encoding="utf-8"))
        self.assertEqual(17, len(data["sectors"]))
        self.assertTrue(all(len(sector["stocks"]) == 2 for sector in data["sectors"]))
        self.assertEqual(34, sum(len(sector["stocks"]) for sector in data["sectors"]))

    def test_updater_uses_one_batched_download(self):
        source = (ROOT / "scripts" / "update_japan_market.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "download"]
        self.assertEqual(1, len(calls))
        self.assertIn('period="35d"', source)
        self.assertIn("meets_quality_gate", source)
        self.assertIn("既存データを維持します", source)
        self.assertIn('"取引中暫定" if session_in_progress', source)
        self.assertIn('result["status"] = "大引け待ち"', source)
        self.assertIn('"データ異常・検証保留" if blocked_reason', source)
        self.assertIn('"休場" if holiday and not blocked_reason', source)
        self.assertIn('result["status"] = "判定保留"', source)
        self.assertIn('sector_date == stock_date == expected_market_date', source)
        self.assertIn("aligned_fallback_snapshot", source)
        self.assertIn("取得日不一致のため、整合済みの", source)
        self.assertIn("MARKET_PATH", source)
        self.assertIn("enrich_investor_view", source)

    def test_published_data_does_not_claim_review_when_dates_differ(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        alignment = data.get("data_quality", {}).get("date_alignment")
        if alignment and not alignment.get("aligned"):
            self.assertNotEqual("判定可能", data.get("scenario_review", {}).get("status"))

    def test_quality_metadata_matches_report_target_date(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        report = json.loads((ROOT / "data" / "report.json").read_text(encoding="utf-8"))
        alignment = data["data_quality"]["date_alignment"]
        if alignment.get("aligned"):
            self.assertEqual(alignment["expected_market_date"], alignment["sector_market_date"])
            self.assertEqual(alignment["expected_market_date"], alignment["stock_market_date"])
        self.assertEqual(report["target_market_date"], alignment["report_target_market_date"])

    def test_aligned_history_can_be_used_as_fallback(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        spec = importlib.util.spec_from_file_location("update_japan_market_test", ROOT / "scripts" / "update_japan_market.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        snapshot = json.loads((ROOT / "data" / "history" / "2026-09-15" / "japan-market.json").read_text(encoding="utf-8"))
        fallback = module.aligned_fallback_snapshot(snapshot, "2026-09-15")
        self.assertIsNotNone(fallback)
        self.assertTrue(fallback["data_quality"]["date_alignment"]["aligned"])

    def test_market_view_does_not_use_thirty_four_stock_breadth(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        view = json.dumps(data["market_regime"], ensure_ascii=False)
        self.assertEqual(2, len(data["market_regime"]["scoreboard"]))
        self.assertNotIn("Breadth", view)
        self.assertNotIn("上昇・下落の広がり", view)

    def test_rotation_is_labeled_as_price_action_estimate(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        self.assertEqual("どちらが強い？", data["rotation_read"]["label"])
        self.assertIn("投資主体別", data["rotation_read"]["note"])
        self.assertEqual(["外需と内需"], [item["axis"] for item in data["rotation_read"]["items"]])

    def test_newer_overseas_drivers_are_marked_unpriced(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        for item in data["key_drivers"]:
            if item.get("market_date") and item["market_date"] > data["market_date"]:
                self.assertEqual("日本株現物に未反映", item["pricing_status"])

    def test_v2_selects_drivers_with_transparent_factors_without_fixed_slots(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        drivers = data["key_drivers"]
        self.assertGreaterEqual(len(drivers), 3)
        self.assertLessEqual(len(drivers), 5)
        self.assertTrue(all(item.get("selection_factors") for item in drivers))
        self.assertTrue(all(item.get("change_condition") for item in drivers))
        self.assertTrue(all("impact_score" not in item for item in drivers))
        self.assertTrue(all(item.get("category") for item in drivers))
        source = (ROOT / "scripts" / "update_japan_market.py").read_text(encoding="utf-8")
        self.assertIn("def selection_key(item):", source)

    def test_scheduled_boj_release_is_kept_as_selected_driver(self):
        module = importlib.import_module("scripts.update_japan_market")
        market = json.loads((ROOT / "data" / "market.json").read_text(encoding="utf-8"))
        report = {
            "report_date": "2026-09-28",
            "japan_quick_view": {"unpriced_materials": ["8時50分の日銀資料"]},
        }
        drivers = module.build_key_drivers(market, "2026-09-25", report)
        boj = next(item for item in drivers if item["driver"] == "日銀資料")
        self.assertEqual("scheduled", boj["status"])
        self.assertEqual("日本株現物に未反映", boj["pricing_status"])

    def test_sector_quality_uses_only_sector_etf_three_axes(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        for item in data["sector_quality"]:
            self.assertEqual({"momentum", "activity", "persistence"}, set(item["axes"]))
            self.assertNotIn("combat_power", item)
            self.assertTrue(all(axis.get("rule") for axis in item["axes"].values()))
            self.assertNotIn("2銘柄", json.dumps(item, ensure_ascii=False))
            self.assertIsInstance(item["relative_today_pct"], (int, float))
            self.assertIn("TOPIX", item["axes"]["momentum"]["label"])

    def test_scenario_review_revises_view_instead_of_scoring_prediction(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        review = data["scenario_review"]
        self.assertEqual("昨日のシナリオ検証 → 今日への修正", review["title"])
        for key in ("previous_condition", "condition_result", "market_reaction", "unexpected_gap", "gap_reason", "revision", "today_watch"):
            self.assertIn(key, review)
        self.assertNotIn("○×", json.dumps(review, ensure_ascii=False))

    def test_generated_scenario_review_does_not_trigger_scoring_guard(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        module = importlib.import_module("scripts.update_japan_market")
        review = module.scenario_review({}, [], "2026-09-24")
        serialized = json.dumps(review, ensure_ascii=False)
        self.assertNotIn("○×", serialized)
        self.assertIn("的中・外れを採点するものではありません", review["note"])

    def test_preopen_review_does_not_score_previous_session(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        module = importlib.import_module("scripts.update_japan_market")
        report = {
            "report_date": "2026-09-28",
            "japan_quick_view": {
                "focus_sectors": ["銀行"],
                "unpriced_materials": ["本日の原油初動"],
            },
        }
        sectors = [{"name": "銀行", "change_pct": 3.49, "status": "取得成功"}]
        review = module.scenario_review(report, sectors, "2026-09-25")
        self.assertEqual("寄り付き前・検証保留", review["status"])
        self.assertTrue(review["checks"])
        self.assertTrue(all("確認" in item["result"] for item in review["checks"]))
        self.assertIn("前営業日", review["note"])

    def test_intraday_review_waits_for_current_close(self):
        from scripts.update_japan_market import scenario_review
        report = {"report_date": "2026-11-19", "japan_quick_view": {"focus_sectors": ["銀行"]}}
        rows = [{"name": "銀行", "change_pct": -1.45, "status": "取得成功"}]
        review = scenario_review(report, rows, "2026-11-18", ready=False)
        self.assertEqual("大引け待ち", review["status"])
        self.assertIn("前営業日", review["condition_result"])
        self.assertNotIn("下位", str(review["checks"]))

    def test_market_regime_has_five_visible_dimensions(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        dimensions = data["market_regime"]["dimensions"]
        self.assertEqual(5, len(dimensions))
        self.assertEqual(
            {"大型株/小型株", "グロース/バリュー（代理）", "景気敏感/ディフェンシブ", "半導体/市場全体", "金融/市場全体"},
            {item["axis"] for item in dimensions},
        )

    def test_holiday_and_data_error_have_distinct_states(self):
        data = json.loads((ROOT / "data" / "japan-market.json").read_text(encoding="utf-8"))
        self.assertIn(data["data_state"]["kind"], {"normal", "holiday", "data_error"})
        if data["data_state"]["kind"] == "holiday":
            self.assertEqual("休場", data["data_phase"])
        if data["data_state"]["kind"] == "data_error":
            self.assertIn("データ異常", data["data_phase"])

    def test_jpx_holiday_reason_uses_execution_date(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        spec = importlib.util.spec_from_file_location("update_japan_market_holiday_test", ROOT / "scripts" / "update_japan_market.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual("秋分の日", module.jpx_closure_name(date(2026, 9, 23)))
        self.assertIsNone(module.jpx_closure_name(date(2026, 9, 24)))

        snapshot = {
            "market_date": "2026-09-18",
            "data_quality": {},
            "sector_ranking": [],
            "sector_quality": [{"sector": "電機・精密", "persistence": "直近5日：TOPIXより強い"}],
        }
        refreshed = module.refresh_closed_day_snapshot(
            snapshot,
            datetime(2026, 9, 23, 12, 34, tzinfo=ZoneInfo("Asia/Tokyo")),
            {},
            {},
        )
        self.assertEqual("holiday", refreshed["data_state"]["kind"])
        self.assertEqual("2026-09-23は秋分の日で休場。2026-09-18の前営業日データを表示", refreshed["data_state"]["message"])
        self.assertEqual(snapshot["sector_quality"], refreshed["sector_quality"])

    def test_holiday_refresh_tracks_new_report_without_redating_observations(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        module = importlib.import_module("scripts.update_japan_market")
        alignment = {"sector_market_date": "2026-12-30", "report_target_market_date": "2026-12-24"}
        original = {"market_date": "2026-12-30", "data_quality": {"date_alignment": alignment}}
        now = datetime(2026, 12, 31, 12, tzinfo=ZoneInfo("Asia/Tokyo"))
        report = {"report_date": "2026-12-31", "target_market_date": "2026-12-30"}
        refreshed = module.refresh_closed_day_snapshot(original, now, {}, report)
        actual = refreshed["data_quality"]["date_alignment"]
        self.assertEqual("2026-12-30", actual["report_target_market_date"])
        self.assertEqual("2026-12-30", actual["sector_market_date"])
        self.assertEqual("2026-12-24", alignment["report_target_market_date"])
        self.assertEqual("休場・検証保留", refreshed["scenario_review"]["status"])

    def test_expected_jpx_date_uses_last_completed_cash_session(self):
        sys.modules.setdefault("yfinance", types.SimpleNamespace(download=None))
        module = importlib.import_module("scripts.update_japan_market")
        self.assertEqual(
            "2026-09-18",
            module.expected_jpx_market_date(
                datetime(2026, 9, 24, 14, 0, tzinfo=ZoneInfo("Asia/Tokyo"))
            ),
        )
        self.assertEqual(
            "2026-09-24",
            module.expected_jpx_market_date(
                datetime(2026, 9, 24, 15, 45, tzinfo=ZoneInfo("Asia/Tokyo"))
            ),
        )

    def test_closed_day_reuse_requires_latest_session(self):
        module = importlib.import_module("scripts.update_japan_market")
        holiday = datetime(2026, 11, 23, 6, 45, tzinfo=ZoneInfo("Asia/Tokyo"))
        self.assertTrue(
            module.can_reuse_closed_day_snapshot({"market_date": "2026-11-20"}, holiday)
        )
        self.assertFalse(
            module.can_reuse_closed_day_snapshot({"market_date": "2026-11-19"}, holiday)
        )

    def test_close_workflow_runs_after_tokyo_close(self):
        source = (ROOT / ".github" / "workflows" / "japan-market-close.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "45 6 * * 1-5"', source)
        self.assertIn("update_japan_market.py", source)

    def test_weekend_history_uses_its_target_market_date_snapshot(self):
        source = (ROOT / "japan-stocks.html").read_text(encoding="utf-8")
        self.assertIn("report.target_market_date", source)
        self.assertIn("data/history/${targetMarketDate}/japan-market.json", source)


if __name__ == "__main__":
    unittest.main()
