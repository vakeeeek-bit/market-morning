import unittest
from datetime import date

from scripts.preserve_reviewed_market import preserve_component


class PreserveReviewedMarketTests(unittest.TestCase):
    def test_only_same_day_timestamp_matched_approved_component_is_preserved(self):
        now = date(2026, 12, 25)
        approved = {"status": "QUALIFIED", "updated_at": "2026-12-25T06:45:27+09:00"}
        evidence = {
            "report_date": "2026-12-25",
            "publication_decision": {
                "components": {"market": approved, "japan_stocks": {**approved, "status": "BLOCK"}}
            },
        }
        snapshot = {"updated_at": "2026-12-25 06:45:27 JST"}
        self.assertTrue(preserve_component(evidence, snapshot, "market", now))
        self.assertFalse(preserve_component(evidence, snapshot, "japan_stocks", now))
        self.assertFalse(preserve_component(evidence, snapshot, "market", date(2026, 12, 26)))
        self.assertFalse(preserve_component(evidence, {}, "market", now))
        self.assertFalse(preserve_component(evidence, {"updated_at": "2026-12-25 06:55:01"}, "market", now))
