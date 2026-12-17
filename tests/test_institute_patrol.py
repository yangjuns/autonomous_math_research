"""Check patrols against public updates and synthetic workflow evidence only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import institute_patrol as patrol, institute_review as review


class Patrol(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.updates = self.root / "updates.json"
        self.enterContext(patch.object(patrol, "PUBLICATIONS", self.updates))
        self.enterContext(patch.object(review.shift, "LAB", self.root))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("tools.hypothesis_cycle.patrol", return_value=None))

    def test_verified_first_publications_only_across_day_boundaries(self):
        release = dict(kind="论文发布", at="1970-01-01T00:01:00Z", href="#paper",
                       independent=True, lean_verified=True, public_verified=True)
        items = [release, dict(release, kind="论文修订", at="1970-01-01T00:01:01Z"),
                 dict(release, href="#early", at="1970-01-01T00:00:30Z", result_id="same"),
                 dict(release, href="#new-name", result_id="same"),
                 dict(release, href="#partial", independent=False),
                 dict(release, href="#private", public_verified=False),
                 dict(release, href="#draft", lean_verified=False),
                 dict(release, href="#future", at="1970-01-01T00:02:01Z")]
        self.updates.write_text(json.dumps(items[::-1]))
        self.assertEqual(patrol.papers(60, 120), 1)
        self.assertEqual(patrol.papers(61, 120), 0)
        self.assertEqual(patrol.papers(0, 121), 3)

    def test_missing_or_ambiguous_date_is_unknown(self):
        self.assertIsNone(patrol.papers(0, 100))
        self.updates.write_text(json.dumps([dict(kind="论文发布", href="#paper", at="1970-01-01")]))
        self.assertIsNone(patrol.papers(0, 100))

    def test_active_sampling_survives_missing_historical_receipts(self):
        self.updates.write_text("[]")
        batch = dict(state="active", total=4, drafts=2, reviews=1, failed=0, active=1, held=0,
                     peak=2, first_sent=1900, at=1999, independent=True)
        current = dict(experiments=None, growth=None, cloud=None, separation=batch,
                       focus=dict(plans=0, blocker="待核", next="独立核对"))
        with patch("tools.workflow.snapshot", return_value=current), \
                patch("tools.preparation_watch.summary", return_value=None):
            result = review.refresh(self.root, {}, 2000)
        self.assertEqual(result["patrol"]["api"], 1)
        self.assertEqual(result["patrol"]["separation"]["reviews"], 1)
        self.assertEqual(result["latest"]["papers"], 0)
        self.assertTrue(result["latest"]["historical_unavailable"])
        self.assertIsNone(review.display(result, 2001)["integrity"]["verified"])
        self.assertIn("历史批次回执缺失", "".join(result["priorities"]))
