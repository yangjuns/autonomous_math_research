import hashlib
import json
import unittest
from pathlib import Path

import monitor
from tools import new_directions as checks
from tools.proposal_lower import communication
from tools.strategy_proposal import strategy


class ResearchQuestions(unittest.TestCase):
    def test_next_claim_and_evidence(self):
        data = json.loads((monitor.BASE / "dashboard/directions.json").read_text())
        for key, row in data.items():
            with self.subTest(key=key):
                for field in ("question", "result", "next", "stop", "missing"):
                    self.assertTrue(row[field].strip())
                self.assertTrue((monitor.BASE / "docs" / monitor.NOTES[row["note"]]).is_file())

    def test_exact_counts(self):
        self.assertEqual(checks.projection()["clauses"], [1, 4, 13, 40, 121, 364])
        self.assertEqual([r["least_rank"] for r in checks.isolation()], [2, 2, 3, 3, 4, 4])
        self.assertEqual(strategy()["one_free_max"], [0, 16, 16, 8, 4])

    def test_distinct_negative_controls(self):
        self.assertEqual(len(checks.matching()["obstruction"]), 8)
        self.assertEqual(checks.algebra()["refutes"][0][:2], [False, True])
        self.assertEqual([r["sat"] for r in communication()["exhaustive"]], [3, 9, 27])

    def test_published_release(self):
        root = Path(monitor.BASE, "milestones")
        for line in (root / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split()
            self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), digest)
        page = monitor.dashboard_page("/results").decode()
        repo = "https://github.com/yangjuns/lean-complexity-notes"
        for anchor in ("preview", "diagonal", "projection", "width", "sat", "matching", "subset", "reveal", "affine"):
            with self.subTest(anchor=anchor):
                article = f'<article id="{anchor}" class="publication">'
                self.assertEqual(page.count(article), 1)
                section = page.split(article, 1)[1].split("</article>", 1)[0]
                source = f"v1.6.0/{anchor}"
                if anchor == "preview":
                    # The extension keeps the original article and its first release.
                    self.assertIn(f'href="{repo}/tree/{source}"', section)
                    source = "v1.7.0/masks"
                for filename in ("paper.md", "Main.lean", "AUDIT.md"):
                    self.assertIn(f'href="{repo}/blob/{source}/{filename}"', section)
