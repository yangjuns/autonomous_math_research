import unittest
from pathlib import Path

import cloud_trial
from tools import vm_replay


class OfflineSessionReplay(unittest.TestCase):
    def test_decisions_and_exhaustive_control(self):
        check = vm_replay.check()
        self.assertEqual((check["groups"], check["cases"]), (10, 60))
        self.assertEqual([sum(row.values()) for row in check["splits"].values()],
                         [399, 2684, 773, 390])
        scores = check["fixed_rules"]
        self.assertEqual((len(scores), min(scores), scores.index(min(scores))), (12, 344, 10))

    def test_matches_archived_results_when_present(self):
        archive = Path(__file__).resolve().parents[1] / ".lab/cloud-trial"
        for path in archive.glob("d8efb7bb523c*/result.json"):
            self.assertEqual(cloud_trial.read(path)["reports"], list(vm_replay.replay()))
