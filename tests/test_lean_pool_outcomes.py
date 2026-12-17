"""The knowledge reader has no dispatch, publishing, or proof-credit path."""

import json
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from lab.store import digest
from tools import lean_knowledge as knowledge
from tools import research_outcomes as outcomes
from tools import thinker_evidence


def result(uid, *, counterexample=False):
    return {
        "uid": uid,
        "goal": "对每个布尔子句，是否有相同宽度？",
        "claim": "原命题已否：两个子句宽度不同。"
        if counterexample
        else "原命题已证：常宽条件下成立。",
        "scope": {
            "goal": "P vs NP",
            "question": "测试有界宽度的子句。",
            "connection": "仍缺一般下界。",
            "stop": "出现反例停止。",
            "hidden": "private metadata",
        },
        "evidence": "c" * 64,
        "verified_at": 123.5,
        "source": "theorem "
        + ("negWidth" if counterexample else "fixedWidth")
        + " : True := by trivial\n",
    }


class ProviderBoundary(unittest.TestCase):
    def test_no_database_no_launch_and_one_read_per_snapshot(self):
        from tools.lean_pool import SCHEMA

        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(knowledge.shift, "LAB", root))
        provider = SimpleNamespace(verified=Mock(return_value=[result("a" * 64)]))
        self.enterContext(patch.dict(sys.modules, {"tools.lean_pool": provider}))
        self.assertFalse(knowledge.search()["items"])
        self.assertFalse((root / knowledge.NAME).exists())
        folder = root / knowledge.NAME
        folder.mkdir()
        self.assertTrue(knowledge.search()["incomplete"])
        provider.verified.assert_not_called()

        with closing(sqlite3.connect(folder / "lab.db", isolation_level=None)) as db:
            db.executescript(SCHEMA)
            db.execute(
                "INSERT INTO lean_jobs(uid,original,stage,state,evidence,changed) VALUES(?,?,'audit','verified',?,123.5)",
                ("a" * 64, "original", "c" * 64),
            )
            db.execute(
                "INSERT INTO lean_calls VALUES(?,'audit','{}',?,123.5)",
                (
                    "a" * 64,
                    json.dumps({"answer": {"proof": "已核对", "limit": "范围一致"}}),
                ),
            )
        summary = outcomes.search(trust=knowledge.TRUST)
        self.assertEqual(summary["counts"]["lean_theorem"], 1)
        provider.verified.assert_called_once_with()


class LeanResults(unittest.TestCase):
    def setUp(self):
        self.one = result("a" * 64)
        self.two = result("ab" + "2" * 62, counterexample=True)
        self.rows = self.enterContext(
            patch.object(knowledge, "_verified", return_value=[self.one, self.two])
        )
        self.enterContext(
            patch("socket.create_connection", side_effect=AssertionError("network"))
        )
        self.enterContext(
            patch("subprocess.Popen", side_effect=AssertionError("external verifier"))
        )
        self.enterContext(patch("funding.save", side_effect=AssertionError("writes")))

    def test_search_lean_source_show_exact_input(self):
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(knowledge.main(["子句", "FIXEDwidth", "--json"]), 0)
        data = json.loads(stream.getvalue())
        self.assertFalse(data["proof_credit"])
        (row,) = data["items"]
        self.assertEqual(row["kind"], "lean_theorem")
        self.assertNotIn("source", row)
        self.assertNotIn("private", str(data))
        self.assertEqual(row["source_sha256"], digest(self.one["source"].encode()))
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(knowledge.main(["--show", "ab2", "--json"]), 0)
        (detail,) = json.loads(stream.getvalue())["items"]
        self.assertEqual(detail["source"], self.two["source"])
        self.assertEqual(detail["evidence"], self.two["evidence"])
        self.assertEqual(detail["kind"], "lean_counterexample")
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            knowledge.main(["--show", "a"])
        for wrong in ["", "c", "../../../", "a" * 65]:
            with self.assertRaises(ValueError):
                knowledge.search(show=wrong)

    def test_outcomes_and_automatic_evidence_reader(self):
        with (
            patch.object(outcomes, "_directions", return_value=[]),
            patch.object(outcomes, "_hypotheses", return_value=[]),
        ):
            result = outcomes.search(["子句", "一般下界"])
            self.assertEqual(result["counts"]["lean_theorem"], 1)
            self.assertEqual(result["counts"]["lean_counterexample"], 1)
            self.assertEqual(result["counts"]["refutation"], 0)
            self.assertFalse(result["proof_credit"])
            self.assertNotIn("fixedWidth", str(result))
            self.assertNotIn("private metadata", str(result))
            self.assertFalse(outcomes.search(["c" * 12])["items"])
            info, rows = thinker_evidence._lookup(
                thinker_evidence._outcomes, ["子句"], 3
            )
            self.assertEqual(info["hits"], {"子句": 2})
            self.assertEqual(
                {r.trust for _, r in rows},
                {"lean_verified/lean_theorem", "lean_verified/lean_counterexample"},
            )
            self.assertIn(
                "lean-pool#" + self.two["uid"], {item.ref for _, item in rows}
            )
        with (
            patch.object(outcomes, "_directions", side_effect=AssertionError),
            patch.object(outcomes, "_hypotheses", side_effect=AssertionError),
        ):
            found = outcomes.search(trust="lean_verified", direction=self.two["uid"])
            self.assertEqual(
                found["counts"], {"lean_theorem": 0, "lean_counterexample": 1}
            )
            self.assertEqual(
                found["items"][0]["source"]["sha256"], self.two["evidence"]
            )
            self.assertEqual(found, outcomes.search(kind="lean_counterexample"))

    def test_rejected_metadata_and_ambiguous_records(self):
        for change in (
            {"claim": "未决：有待复核"},
            {"uid": "../"},
            {"evidence": ""},
            {"goal": "凭证 /home/example"},
            {"verified_at": float("nan")},
            {"scope": dict(self.two["scope"], goal="other")},
            {"source": ""},
        ):
            with self.subTest(change=change):
                self.rows.return_value = [self.one, dict(self.two, **change)]
                data = knowledge.search()
                self.assertTrue(data["incomplete"])
                self.assertEqual([r["uid"] for r in data["items"]], [self.one["uid"]])
        self.rows.return_value = [self.one, self.one]
        self.assertFalse(knowledge.search()["items"])

    def test_old_filters_and_unavailable_empty_distinguished(self):
        self.rows.side_effect = OSError()
        with patch.object(outcomes, "_hypotheses", return_value=[]):
            self.assertFalse(outcomes.search(kind="refutation")["incomplete"])
            self.rows.assert_not_called()
        self.assertEqual(
            outcomes.search(trust="lean_verified")["incomplete"], ["lean-pool"]
        )
        self.rows.side_effect = None
        self.rows.return_value = []
        self.assertFalse(knowledge.search()["incomplete"])
        self.assertFalse(knowledge.search()["items"])


class ScopeGuard(unittest.TestCase):
    def test_conclusion_copied_or_explicit_contradiction(self):
        source = "theorem result (x : Nat) (h : x = 1) : x = 1 := h"
        answer = {"proof": "定义和公理均一致", "limit": "范围对应"}
        self.assertFalse(knowledge._scope_guard(source, answer))
        nontrivial = "theorem result (x : Nat) (h : x = 1) : 1 = x := h.symm"
        self.assertTrue(knowledge._scope_guard(nontrivial, answer))
        for conflict in ("结论被直接写在了假设中", "只覆盖一个截然不同的特殊情况"):
            self.assertFalse(
                knowledge._scope_guard(nontrivial, dict(answer, proof=conflict))
            )
