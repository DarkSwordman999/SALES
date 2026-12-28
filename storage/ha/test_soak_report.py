"""Regression checks for reproducible evidence, using committed CI reports."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from xml.etree import ElementTree

from soak_report import plot, summarize

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT / "ha" / "soak-run-52366453393.json"
ANALYTICS = ROOT / "docs" / "analytics-soak-run-52367947943.json"


class ReportTests(unittest.TestCase):
    def load(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def test_two_site_ci_evidence(self):
        for run in ("52368728845", "52372126226"):
            with self.subTest(run=run):
                data = self.load(ROOT / "geo" / f"run-{run}.json")
                self.assertIs(data["different_kernels"], True)
                self.assertIs(data["online_replay"], True)
                self.assertEqual(
                    data["matched_rows"], data["base_rows"] + data["wal_sales"]
                )
                self.assertEqual(data["refunds"], 1)
                self.assertEqual(data["stock_after_new_sale"], 4999)
                self.assertGreater(data["stop_to_checked_sale_s"], 0)

    def test_completed_ci_artifacts_and_svg(self):
        for path in (CHECKOUT, ANALYTICS):
            with self.subTest(path=path):
                data = self.load(path)
                caption = summarize(data)
                self.assertIn(str(data["minutes"]), caption)
                self.assertTrue(
                    ElementTree.fromstring(plot(data, caption)).tag.endswith("svg")
                )

    def test_reject_incomplete_or_unreconciled_checkout(self):
        data = self.load(CHECKOUT)
        for field in ("committed", "final_stock", "attempts"):
            with self.subTest(field=field):
                invalid = deepcopy(data)
                invalid[field] += 1
                with self.assertRaises(ValueError):
                    summarize(invalid)
        invalid = deepcopy(data)
        invalid["windows"].pop()
        with self.assertRaises(ValueError):
            summarize(invalid)
        invalid = deepcopy(data)
        invalid["windows"][0]["backends"] = ["api1"]
        with self.assertRaises(ValueError):
            summarize(invalid)

    def test_reject_invalid_analytics_values(self):
        data = self.load(ANALYTICS)
        for field in ("queries", "rows"):
            with self.subTest(field=field):
                invalid = deepcopy(data)
                invalid[field] += 1
                with self.assertRaises(ValueError):
                    summarize(invalid)
        invalid = deepcopy(data)
        invalid["windows"][0]["p95_ms"] = float("nan")
        with self.assertRaises(ValueError):
            summarize(invalid)


if __name__ == "__main__":
    unittest.main()
