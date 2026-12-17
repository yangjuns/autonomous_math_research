import unittest
from unittest.mock import patch

from tools import director_checks as checks
from tools import recheck_truncated as replay


class OfflineControls(unittest.TestCase):
    def test_small_examples(self):
        self.assertEqual(checks.three_state(), 2728)
        self.assertEqual(checks.rank([[1, 1], [1, 1]], 3), 1)
        self.assertEqual(checks.tensor_support()['matrices'], 20230)
        self.assertEqual(checks.marginals()['local_configurations'], [36, 28])
        self.assertEqual(checks.boundary_rank()['cuts_and_queries'], 1536)

    def test_only_raise_limit_for_truncated_search_and_restore_it(self):
        work = replay.work
        before = work.MAX_LABELS
        observed = []

        def trial(edges):
            observed.append(work.MAX_LABELS)
            return 'limit' if work.MAX_LABELS == before else 'full'

        with patch.object(work, 'investigate', side_effect=trial):
            self.assertEqual(replay.classify((26, 66, [])), (26, 66, 'limit', 'full'))
        self.assertEqual(observed, [before, before * 4])
        self.assertEqual(work.MAX_LABELS, before)
        with patch.object(work, 'investigate', return_value='full') as trial:
            self.assertEqual(replay.classify((28, 4, [])), (28, 4, 'full', 'full'))
            trial.assert_called_once()
