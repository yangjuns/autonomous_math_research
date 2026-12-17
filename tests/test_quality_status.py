import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import quality_status as qs
from tools.office_quality import ident


def row(key, owner, start, end=None, state=None):
    return {
        "id": "resident/" + key + "/" + owner,
        "department": "验证审计部",
        "subject": "private raw label",
        "start": start,
        "end": end,
        "state": state or ("running" if end is None else "done"),
    }


class Status(unittest.TestCase):
    def test_retired_only_when_final_ledger_matches_closed_instance(self):
        with TemporaryDirectory() as d:
            folder = Path(d)
            final = {"at": 40, "sessions": [row(next(iter(qs.FIRST)), qs.POSTS[0], 5, 30)]}
            marker = {"at": 40, "active": 0, "receipts": 1, "instance": "test", "model": "Qwen3-4B"}
            (folder / "archive.json").write_text(json.dumps(final))
            job = {"started": 1, "expires": 200, "instance_id": "test"}
            with patch("cloud_office.lease", return_value=(folder, {}, job)):
                for change in ({"instance": "wrong"}, {"at": 35}, {"active": 1}, {"receipts": 2}):
                    (folder / "retired-qwen.json").write_text(json.dumps(dict(marker, **change)))
                    self.assertIsNone(qs.retired(50))
                (folder / "retired-qwen.json").write_text(json.dumps(marker))
                self.assertEqual(qs.retired(50)["closed"], 40)
                final["sessions"][0].update(state="running", end=None)
                (folder / "archive.json").write_text(json.dumps(final))
                self.assertIsNone(qs.retired(50))

    def test_count_only_started_once_with_distinct_roles_and_nonoverlapping_phase_boundary(self):
        seeds = [row(k, qs.POSTS[i], 1, 10) for i, k in enumerate(qs.FIRST)]
        added = row(ident("extra"), qs.POSTS[0], 10, 20)
        rows = [*seeds, added, added, row(ident("another"), qs.POSTS[1], 11)]
        status = qs.measure(rows[::-1], 0, 22)
        self.assertEqual(
            status,
            {"peak": 10, "started": 12, "submitted": 11, "failed": 0, "refilled": 2, "last": 11},
        )
        self.assertNotIn("private", json.dumps(status))

    def test_reject_unknown_or_stale_rows_and_never_count_interruption_as_delivery(self):
        bad = row(ident("bad"), qs.POSTS[0], 2)
        rows = [
            bad,
            dict(bad, start=1999, state="queued"),
            dict(bad, start=2001),
            dict(bad, start=1, end=2, state="done"),
            dict(bad, start=1999, end=2001, state="done"),
            dict(bad, start=1999, department="其他"),
            row("next-qc-1", qs.POSTS[0], 1999),
            row(ident("bad"), "other", 1999),
            row("next-qc-1234567890abcdef/attempt", qs.POSTS[1], 1999),
        ]
        self.assertIsNone(qs.measure(rows, 2, 2000))
        for i, state in enumerate(("interrupted", "failed")):
            rows.append(row(ident(str(i)), qs.POSTS[0], 1990, 1999, state))
        self.assertEqual(
            qs.measure(rows, 2, 2000),
            {"peak": 1, "started": 2, "submitted": 0, "failed": 2, "refilled": 0, "last": None},
        )
