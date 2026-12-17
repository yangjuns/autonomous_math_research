"""Keep the read-only research overview aligned with runnable experiments."""
import re
import unittest
from pathlib import Path

import monitor
import research_tracks
from tools import audit_scale_run


class ResearchOverview(unittest.TestCase):
    def setUp(self):
        self.html = monitor.dashboard_page("/research").decode()
        self.tree = self.html.split('id="branch-tree"', 1)[1].split('<article', 1)[0]

    def test_tree_matches_local_driver(self):
        keys = re.findall(r'<button id="([^"]+)"', self.tree)
        expected = {"direct-sat", "direct-width", "direct-circuit", *research_tracks.CHECKS}
        self.assertCountEqual(keys, expected)
        self.assertIn(f'<strong>{len(keys)}</strong> 条研究方向', self.html)
        self.assertEqual(self.tree.count('aria-pressed="true"'), 1)

    def test_extrapolation_controls(self):
        for key in ("tail-cost", "growth-samples"):
            self.assertTrue((monitor.BASE / "docs" / monitor.NOTES[key]).is_file())
        tail = research_tracks.CHECKS["tail-cost"]()["rows"]
        self.assertEqual(len(tail), 12)
        self.assertEqual(tail[-1], dict(n=12, mean="8191/4096", maximum=4096,
                                        second_moment="16781311/4096"))
        growth = research_tracks.CHECKS["growth-samples"]()
        self.assertEqual(growth["prefixes_checked"], 32)
        self.assertIn(dict(matched=10, linear_next=11, delayed_next=2059), growth["examples"])

    def test_cloud_history_is_collapsed_and_approvals_use_shared_navigation(self):
        self.assertNotIn('id="branch-cloud"', self.html)
        self.assertNotIn('href="/#budget"', self.html)
        self.assertIn('id="budgetBadge"', self.html)
        self.assertIn('href="/#ledger"', self.html)
        report = re.search(r'<details[^>]*id="cloud-report"[^>]*>', self.html)[0]
        self.assertNotRegex(report, r'\bopen\b')

    def test_dated_numbers(self):
        table = self.html.split('id="cloud-report"', 1)[1].split('</table>', 1)[0]
        entries = re.findall(r'<tr><th scope="row"><a href="#([\w-]+)">.*?</th>(.*?)</tr>', table)
        rows = {key.removeprefix('direct-'): list(map(int, re.findall(r'<td>(\d+)</td>', cells)))
                for key, cells in entries}
        self.assertEqual(len(rows), 6)
        totals = [sum(column) for column in zip(*rows.values(), strict=True)]
        self.assertEqual(totals, [100, 85, 19, 18, 9])
        self.assertIn(''.join(f'<td>{n}</td>' for n in totals), table.split('<tfoot>')[1])
        for row in rows.values():
            self.assertEqual(row, sorted(row, reverse=True))
        # A clean checkout does not include the private trial archive.
        prefix = re.search(r'data-batch="([0-9a-f]{12})"', table)[1]
        folders = list((Path(monitor.BASE) / '.lab/funding').glob(prefix + '*/summary.json'))
        if folders:
            self.assertEqual(len(folders), 1)
            report = audit_scale_run.audit(folders[0].parent.name)
            self.assertEqual(report['peak'], 100)
            self.assertEqual(rows, {key: list(values.values()) for key, values in report['groups'].items()})
