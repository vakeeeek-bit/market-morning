import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PageNavigationTests(unittest.TestCase):
    def test_saved_market_assumptions_are_not_labeled_as_current(self):
        source = self.read("japan-stocks.html")
        self.assertIn("保存時点の確認点", source)
        self.assertIn("当日版の新規材料は上の確認済みニュース", source)
        self.assertIn("保存時点の追い風", source)

    def read(self, name):
        return (ROOT / name).read_text(encoding="utf-8")

    def test_both_pages_have_world_and_japan_navigation(self):
        for page in ("index.html", "japan-stocks.html"):
            source = self.read(page)
            self.assertIn('aria-label="レポート画面の切り替え"', source)
            self.assertIn("🌐 世界市場", source)
            self.assertIn("🇯🇵 日本株", source)

    def test_exactly_one_active_page_per_document(self):
        for page in ("index.html", "japan-stocks.html"):
            source = self.read(page)
            active_links = re.findall(
                r'<a\b[^>]*aria-current="page"[^>]*>', source, re.IGNORECASE
            )
            self.assertEqual(len(active_links), 1)

    def test_japan_page_has_history_navigation(self):
        source = self.read("japan-stocks.html")
        for element_id in ("prev-day", "history-date", "next-day", "latest-day"):
            self.assertIn(f'id="{element_id}"', source)
        self.assertIn("has_japan_stocks", source)

    def test_selected_date_is_carried_between_pages(self):
        world = self.read("index.html")
        japan = self.read("japan-stocks.html")
        self.assertIn("japan-page-link", world)
        self.assertIn("world-page-link", japan)
        self.assertIn("encodeURIComponent(selectedHistoryDate)", world)
        self.assertIn("encodeURIComponent(selectedHistoryDate)", japan)

    def test_world_page_has_concise_company_news_preview_and_detail_link(self):
        world = self.read("index.html")
        japan = self.read("japan-stocks.html")
        self.assertIn('id="japan-equities-preview"', world)
        self.assertIn('id="japan-equities-section"', world)
        self.assertIn("日本株ページで根拠と全件を見る", world)
        self.assertNotIn("['重要材料 5件', preview.top_materials]", world)
        self.assertIn('id="morning-summary"', japan)
        self.assertIn('id="story-sections"', japan)

    def test_reader_facing_headings_are_localized(self):
        world = self.read("index.html")
        japan = self.read("japan-stocks.html")
        self.assertIn("朝3分の要点", world)
        self.assertIn("市場概況", world)
        self.assertIn("市場横断分析", world)
        self.assertNotIn(">QUICK VIEW<", japan)
        self.assertIn("直近取引日の日本株実績", japan)

    def test_copper_chart_identifies_instrument_and_unit(self):
        world = self.read("index.html")
        self.assertIn("銅先物（COMEX・HG=F）", world)
        self.assertIn("米ドル/ポンド", world)
        self.assertIn("LME現物価格ではありません", world)

    def test_mobile_pages_have_clear_section_navigation(self):
        world = self.read("index.html")
        japan = self.read("japan-stocks.html")
        self.assertIn('data-mm-group', world)
        self.assertIn('class="mobile-section-nav"', japan)
        self.assertIn('data-jp-target="company-news-section"', japan)

    def test_company_news_is_distinct_from_market_and_sector_materials(self):
        japan = self.read("japan-stocks.html")
        self.assertIn('id="company-news-section"', japan)
        self.assertIn("企業固有の重要材料だけを掲載", japan)
        self.assertIn("海外・為替・業種材料は上の主要材料に集約", japan)
        self.assertIn("individual_news_review", japan)

    def test_analyst_rating_changes_show_coverage_limits(self):
        japan = self.read("japan-stocks.html")
        self.assertIn('id="rating-section"', japan)

    def test_empty_states_and_regime_details_are_visible(self):
        world = self.read("index.html")
        japan = self.read("japan-stocks.html")
        self.assertIn("events_metadata", world)
        self.assertNotIn("未取得または該当なし", world)
        self.assertIn("調査状態は", world)
        self.assertIn('id="regime-dimensions"', japan)
        self.assertIn("市場レジームの詳細評価", japan)

    def test_rating_and_scenario_rows_render_their_actual_fields(self):
        japan = (ROOT / "japan-stocks.html").read_text(encoding="utf-8")
        self.assertIn("headline: item.headline || item.change", japan)
        self.assertIn("item.target_price ? `目標株価：${item.target_price}`", japan)
        self.assertIn("row.condition || row.label", japan)
        self.assertIn("renderRatingChanges", japan)
        self.assertIn("網羅できない日は「変更なし」と断定しません", japan)

    def test_home_shows_nine_research_analysis_gates(self):
        world = self.read("index.html")
        self.assertIn('id="research-quality-detail"', world)
        self.assertIn("loadResearchQuality", world)
        self.assertIn("全9項目 PASS", world)
        self.assertNotIn("appendText(holder, 'summary-main', allPass", world)
        self.assertIn("holder.appendChild(elementWithClass('div', 'summary-main'", world)

    def test_japan_market_enrichment_sections_are_present(self):
        japan = self.read("japan-stocks.html")
        for element_id in (
            "market-ranking-section", "stock-ranking-section", "liquidity-section",
            "scenario-review-section", "regime-section",
            "driver-section", "sector-quality-section"
        ):
            self.assertIn(f'id="{element_id}"', japan)
        self.assertIn("終値×出来高の概算値", japan)
        self.assertNotIn('id="rotation-section"', japan)
        self.assertNotIn('id="sector-stock-ranking"', japan)
        self.assertNotIn("セクター内・主要銘柄ランキングを開く", japan)
        self.assertNotIn('id="quick-view"', japan)
        self.assertIn("実測値と推定評価を分けて表示", japan)
        self.assertIn("保存時点の想定条件", japan)
        self.assertIn("今日の確認点", japan)
        self.assertIn("data/glossary.json", japan)
        self.assertIn("市場データ表示には影響しません", japan)

    def test_japan_v2_progressive_disclosure_and_plain_japanese(self):
        japan = self.read("japan-stocks.html")
        self.assertNotIn("数字で強弱を確認", japan)
        self.assertIn('id="market-scoreboard"', japan)
        self.assertIn("if (dates.aligned === false)", japan)
        self.assertIn("保存値は当日実績として表示しません", japan)
        self.assertIn("材料 → 伝達経路 → 影響業種", japan)
        self.assertIn("業種ETF自身の勢い・商い・継続力", japan)
        self.assertNotIn('id="internals-section"', japan)
        self.assertIn('className = \'term-help\'', japan)
        self.assertIn("保存シナリオと直近実績の比較", japan)
        self.assertIn("総合戦闘力は算出しません", japan)
        self.assertNotIn("朝シナリオの答え合わせ", japan)

    def test_latest_view_warns_when_market_and_report_dates_differ(self):
        world = self.read("index.html")
        self.assertIn('id="freshness-warning"', world)
        self.assertIn("function updateDataFreshness()", world)
        self.assertIn("最新のニュースと収集状況は上の独立欄で確認", world)
        self.assertIn("AIレポート：${reportLabel}（更新待ち）", world)

    def test_structured_policy_cards_are_not_rendered_as_raw_json(self):
        world = self.read("index.html")
        self.assertIn("return { title, ...content };", world)
        self.assertNotIn("typeof content === 'object' ? JSON.stringify(content)", world)

    def test_current_market_context_is_separate_from_daily_report(self):
        world = self.read("index.html")
        self.assertIn('id="market-context-section"', world)
        self.assertIn("/data/market-context.json", world)
        self.assertIn("半年の流れ＋日次更新", world)
        self.assertIn("当日レポートと確認済みニュースから更新しています", world)
        self.assertNotIn("market-context.json", self.read("japan-stocks.html"))

    def test_market_context_is_mobile_first_and_grouped_by_theme(self):
        world = self.read("index.html")
        self.assertIn("elementWithClass('div', 'context-theme-grid')", world)
        self.assertIn("当初の認識", world)
        self.assertIn("現在の認識", world)
        self.assertIn("日本株への影響", world)
        self.assertIn("context-timeline-item", world)
        self.assertIn("市場の変化：", world)
        self.assertIn("@media (max-width: 560px)", world)
        self.assertIn(".context-theme-grid { grid-template-columns: 1fr; }", world)

    def test_large_market_move_has_visible_causal_explanation(self):
        world = self.read("index.html")
        self.assertIn('id="market-move-explanation"', world)
        self.assertIn("直接のきっかけ", world)
        self.assertIn("renderMarketMoveExplanation(report)", world)
        report = json.loads(self.read("data/report.json"))
        explanation = report["market_move_explanation"]
        self.assertGreaterEqual(len(explanation["transmission_chain"]), 3)
        self.assertTrue(explanation["japan_impact"])
        self.assertTrue(explanation["confidence"])

    def test_glossary_uses_static_json_and_tap_dialog(self):
        world = self.read("index.html")
        self.assertIn("/data/glossary.json", world)
        self.assertIn('id="glossary-dialog"', world)
        self.assertIn("makeGlossaryButton", world)
        self.assertNotIn("glossaryApi", world)


if __name__ == "__main__":
    unittest.main()
