import json
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from prepare_publish import prepare  # noqa: E402
from scripts.validate_data import run as structural_run


class PreparePublishTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "repo"
        shutil.copytree(ROOT / "data", self.root / "data")
        shutil.copytree(ROOT / "schemas", self.root / "schemas")
        self.source = Path(self.temporary.name) / "candidate"
        self.source.mkdir()
        for name in ("report.json", "japan-stocks.json", "research-evidence.json"):
            shutil.copy2(ROOT / "data" / name, self.source / name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_valid_bundle_is_published(self):
        report = json.loads((self.source / "report.json").read_text(encoding="utf-8"))
        report["title"] = "公開テスト"
        (self.source / "report.json").write_text(
            json.dumps(report, ensure_ascii=False), encoding="utf-8"
        )

        # These two tests isolate atomic copying; publication admission is tested separately.
        with patch('prepare_publish.run', side_effect=lambda root, **kwargs: structural_run(root)):
            prepare(self.source, self.root)

        published = json.loads((self.root / "data" / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(published["title"], "公開テスト")

    def test_report_does_not_install_unvalidated_japan_snapshot(self):
        shutil.copy2(ROOT / "data" / "japan-market.json", self.source / "japan-market.json")
        payload = json.loads((self.source / "japan-market.json").read_text(encoding="utf-8"))
        payload["updated_at"] = "2026-09-28 07:25 JST"
        (self.source / "japan-market.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

        with patch('prepare_publish.run', side_effect=lambda root, **kwargs: structural_run(root)):
            prepare(self.source, self.root)

        published = json.loads((self.root / "data" / "japan-market.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((ROOT / "data/japan-market.json").read_text()), published)

    def test_stale_review_bundle_is_not_publishable(self):
        before = (self.root / 'data/report.json').read_bytes()
        for name in ("report.json", "japan-stocks.json", "research-evidence.json"):
            path = self.source / name
            value = json.loads(path.read_text(encoding="utf-8"))
            value["report_date"] = "2026-10-05"
            path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, '本日版|公開候補'):
            prepare(self.source, self.root)
        self.assertEqual(before, (self.root / 'data/report.json').read_bytes())


    def test_mismatched_bundle_does_not_modify_data(self):
        before = (self.root / "data" / "report.json").read_bytes()
        japan = json.loads((self.source / "japan-stocks.json").read_text(encoding="utf-8"))
        japan["report_date"] = "2000-01-01"
        (self.source / "japan-stocks.json").write_text(
            json.dumps(japan, ensure_ascii=False), encoding="utf-8"
        )

        with self.assertRaises(ValueError):
            prepare(self.source, self.root)

        self.assertEqual((self.root / "data" / "report.json").read_bytes(), before)

    def test_missing_required_file_is_rejected(self):
        (self.source / "japan-stocks.json").unlink()
        with self.assertRaises(ValueError):
            prepare(self.source, self.root)

    def test_missing_research_evidence_is_rejected(self):
        (self.source / "research-evidence.json").unlink()
        with self.assertRaisesRegex(ValueError, "research-evidence.json"):
            prepare(self.source, self.root)

    def test_failed_quality_gate_does_not_modify_data(self):
        before = (self.root / "data" / "report.json").read_bytes()
        evidence_path = self.source / "research-evidence.json"
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        evidence["quality_gates"]["counter_evidence_audit"] = "FAIL"
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")

        with self.assertRaises(ValueError):
            prepare(self.source, self.root)
        self.assertEqual((self.root / "data" / "report.json").read_bytes(), before)


    def test_real_mixed_publication_and_dry_run(self):
        from prepare_publish import prepare_units, _auto_components
        from validate_news import validate_display_config
        from sync_publication import sync
        for name in ('market.json', 'status.json', 'japan-market.json', 'news.json'):
            shutil.copy2(ROOT / 'data' / name, self.source / name)
        (self.source / 'report.json').write_text('{')
        (self.source / 'japan-market.json').write_text('[]')
        feed = json.loads((self.source / 'news.json').read_text())
        good = dict(feed['articles'][0], id='independent-article')
        feed['articles'] = [good, dict(good), dict(good, id=[], verification=None), None]
        (self.source / 'news.json').write_text(json.dumps(feed))
        original = {name: (self.root / 'data' / name).read_bytes() for name in (
            'report.json','news.json','japan-market.json','news-display.json')}
        units = _auto_components(self.source)
        for dry in (True, False):
            result = prepare_units(self.source, self.root, units, dry)
            self.assertEqual({k:v.status for k,v in result.items()},
                             {'market':'PASS' if not result['market'].warnings else 'QUALIFIED',
                              'japan-market':'BLOCK','report':'BLOCK','news':'QUALIFIED'})
            for name, value in original.items():
                if dry or not name.startswith('news'):
                    self.assertEqual(value, (self.root / 'data' / name).read_bytes())
        published = json.loads((self.root / 'data/news.json').read_text())
        self.assertEqual([good], published['articles'])
        self.assertEqual(3, len(published['excluded_articles']))
        self.assertEqual([], validate_display_config(published, json.loads((self.root / 'data/news-display.json').read_text())))
        entries = sync(self.root)
        self.assertTrue(next(e for e in entries if e['date']==feed['report_date'])['has_news'])

    def test_partial_candidates_are_reported_and_market_status_is_checked(self):
        from prepare_publish import prepare_units, _auto_components
        (self.source / 'research-evidence.json').unlink()
        for name in ('market.json','status.json','japan-market.json'):
            shutil.copy2(ROOT / 'data' / name, self.source / name)
        path = self.source / 'status.json'
        status = json.loads(path.read_text())
        status['component_updated_at'] = '2000-01-01'
        path.write_text(json.dumps(status))
        result = prepare_units(self.source, self.root, _auto_components(self.source))
        self.assertEqual('BLOCK', result['report'].status)
        self.assertEqual('BLOCK', result['market'].status)
        self.assertIn(result['japan-market'].status, ('PASS','QUALIFIED'))

    def test_stale_analysis_cannot_be_scored_against_new_close(self):
        from update_japan_market import scenario_review
        report = {'report_date':'2026-12-25','japan_quick_view':{'focus_sectors':['銀行']}}
        review = scenario_review(report,[{'name':'銀行','status':'取得成功','change_pct':2}],'2026-12-30')
        self.assertEqual('判定対象外',review['status'])
        self.assertTrue(review['checks'])
        self.assertNotIn('上位3', str(review['checks']))

    def test_market_refresh_cannot_rewrite_previous_edition_with_news(self):
        from normalize_japan_content import normalize
        news = json.loads((ROOT / 'data/news.json').read_text())
        with patch('normalize_japan_content.story_from_article') as convert:
            result = normalize({'report_date':'2001-01-01'}, news)
            convert.assert_not_called()
            self.assertEqual('未調査', result['analyst_rating_changes']['coverage_status'])
            self.assertEqual([],result['analyst_rating_changes']['source_review'])


if __name__ == "__main__":
    unittest.main()
