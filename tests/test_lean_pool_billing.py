"""Temporary ledgers only, no cloud or API access."""

import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import funding
from lab import mission, shift
from lab.providers import parse
from lab.store import digest, encode
from tests.test_pool_billing import DESIGN, DRAFT, FINAL, SCREEN, SEED
from tools import lean_pool_billing as ctl
from tools import lean_pool_content as content

UID = "a" * 64
SOURCE = (
    "set_option autoImplicit false\nnamespace Pool\n"
    "theorem result : ∀ n : Nat, n + 0 = n := by\n  intro n\n  rfl\nend Pool\n"
)
FORM = {"claim": "形式化完成", "proof": SOURCE, "limit": "仅核对原命题。"}
AUDIT = {"claim": "退回：题意不符。", "proof": "未包含子句。", "limit": "只审语义。"}


def _record(reply):
    return {
        "state": "done",
        "answer": reply,
        "operation": digest(encode(reply)),
        "usd": 0.000008,
    }


class LeanBilling(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(mission, "PROOF", self.lab / "proof.json"))
        self.secret = self.enterContext(
            patch.object(ctl.astra_access, "read_key", return_value="dummy-secret")
        )
        self.send = self.enterContext(patch.object(ctl.transport, "_request"))
        self.dossier = {
            "uid": UID,
            "evidence_sha256": "b" * 64,
            "baseline": SEED["basis"],
            "scope": dict(SEED, goal=mission.GOAL, reviewed_at="cut"),
            "proposal": _record(DESIGN),
            "screen": _record(SCREEN),
            "research": [_record(DRAFT)],
            "review": _record(FINAL),
        }
        self.original = self.enterContext(
            patch.object(ctl.pool_papers, "dossier", return_value=self.dossier)
        )
        now = int(time.time())
        funding.save(
            self.lab / "shift-budget.json",
            {
                "start": now - 1,
                "end": now + 16000,
                "claims": {},
                "cap_nusd": 2 * ctl.CAP,
            },
        )
        funding.save(
            mission.PROOF,
            {"proof_plans": {}, "reviews": [{"verified": {}, "at": "cut"}]},
        )
        self.key = ctl.activate(UID, self.dossier)
        self.folder = self.lab / "funding" / self.key
        self.first = content.prompt("formalize", self.dossier)
        self.second = content.prompt("audit", self.dossier, source=SOURCE)
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def answer(self, reply):
        self.send.return_value = (
            {
                "model": ctl.RATE.model,
                "usage": {
                    "cost_nusd": 8000,
                    "input_tokens": 1,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "cache_write_tokens": 0,
                },
                "text": encode(reply).decode(),
            },
            8000,
            False,
        )

    def test_bound_requests_recover_after_expiry(self):
        self.assertEqual(ctl.activate(UID, self.dossier), self.key)
        self.assertTrue(mission.admissible(self.folder))
        self.assertEqual(
            shift.active()["claims"], {"funding/" + self.key: 2 * ctl.RATE.bound}
        )
        self.assertEqual(
            ctl.recover(self.key, "formalize", self.first)["state"], "unsent"
        )
        self.assertEqual(ctl.call(self.key, "audit", self.second)["state"], "blocked")
        self.answer(FORM)
        reply = ctl.call(self.key, "formalize", self.first)
        self.assertEqual(reply["state"], "done")
        body = parse(self.send.call_args.args[0])
        self.assertEqual(
            (body["model"], body["reasoning"]["effort"]), ("gpt-6.3-astra", "max")
        )
        self.assertFalse(body["store"] or body["tools"])
        self.assertNotIn(UID, body["input"])
        different = content.prompt(
            "audit", self.dossier, source=SOURCE.replace("intro n", "intro k")
        )
        self.assertEqual(ctl.call(self.key, "audit", different)["state"], "blocked")
        self.answer(AUDIT)
        audit = ctl.call(self.key, "audit", self.second)
        self.assertEqual(audit["answer"], AUDIT)
        with (
            patch.object(time, "time", return_value=ctl.expires(self.key) + 1),
            patch.object(ctl, "LOADED", None),
        ):
            self.assertEqual(ctl.recover(self.key, "formalize", self.first), reply)
            self.assertEqual(ctl.recover(self.key, "audit", self.second), audit)
            self.assertEqual(
                ctl.recover(self.key, "audit", different)["state"], "blocked"
            )
            self.assertEqual(ctl.call(self.key, "audit", self.second), audit)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.secret.call_count, 2)

    def test_interrupted_held_once(self):
        self.send.return_value = {"error": "http", "http_status": 429}, None, True
        with ThreadPoolExecutor(3) as workers:
            rows = list(
                workers.map(
                    lambda _: ctl.call(self.key, "formalize", self.first), range(3)
                )
            )
        self.assertEqual([r["state"] for r in rows], ["held"] * 3)
        self.assertEqual(
            ctl.recover(self.key, "formalize", self.first)["state"], "held"
        )
        self.assertEqual(ctl.call(self.key, "audit", self.second)["state"], "blocked")
        self.send.assert_called_once()

    def test_unsafe_source_never_audited(self):
        self.answer(dict(FORM, proof=SOURCE.replace("rfl", "sorry")))
        self.assertEqual(ctl.call(self.key, "formalize", self.first)["state"], "failed")
        self.assertEqual(ctl.call(self.key, "audit", self.second)["state"], "blocked")
        self.send.assert_called_once()

    def test_binds_inputs_stops_and_review(self):
        for variant in (
            dict(self.first, task="换题"),
            dict(self.first, path="/home/secret"),
        ):
            self.assertEqual(
                ctl.call(self.key, "formalize", variant)["state"], "blocked"
            )
        self.original.return_value = dict(self.dossier, baseline="改动前提")
        self.assertEqual(
            ctl.call(self.key, "formalize", self.first)["state"], "blocked"
        )
        self.original.return_value = self.dossier
        (self.lab / "STOP").touch()
        self.assertFalse(ctl.ready())
        self.assertEqual(
            ctl.call(self.key, "formalize", self.first)["state"], "blocked"
        )
        (self.lab / "STOP").unlink()
        funding.save(
            mission.PROOF,
            {"proof_plans": {}, "reviews": [{"verified": {}, "at": "changed"}]},
        )
        self.assertEqual(
            ctl.call(self.key, "formalize", self.first)["state"], "blocked"
        )
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_isolated_metering(self):
        self.assertIsNot(ctl.pool.transport, ctl.transport)
        self.assertEqual(ctl.pool.transport.RATE.input_limit, 8192)
        self.assertEqual(ctl.transport.RATE.input_limit, 16384)
        self.assertEqual(ctl.CAP, 1_638_400_000)

    def test_tampered_receipt_never_counts(self):
        self.answer(FORM)
        first = ctl.call(self.key, "formalize", self.first)
        self.assertEqual(first["state"], "done")
        decision = self.folder / "decision.json"
        original = funding.read(decision)
        funding.save(decision, dict(original, cap=ctl.CAP + 1))
        self.assertEqual(
            ctl.recover(self.key, "formalize", self.first)["state"], "blocked"
        )
        funding.save(decision, original)
        from contextlib import closing

        from lab.store import Store

        store = Store(self.folder / "trial")
        with closing(store.db):
            store.sql("UPDATE history SET evidence=NULL WHERE outcome='success'")
        self.assertEqual(
            ctl.recover(self.key, "formalize", self.first)["state"], "blocked"
        )
        self.assertEqual(ctl.call(self.key, "audit", self.second)["state"], "blocked")
        self.send.assert_called_once()
