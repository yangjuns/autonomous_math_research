"""Exercise the signed English exchange against isolated ledgers and fake transports."""

import time
import unittest
from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import funding
from lab import mission, shift
from lab.providers import parse
from lab.store import encode
from tests import test_lean_pool_content as legacy
from tests.test_english_lean import AUDIT, FORM
from tests.test_english_topics import PARTIAL, PROPOSAL, RESEARCH, REVIEW, SCREEN, SEED
from tools import (
    astra_access,
    english_lean,
    english_topics,
    lean_pool_billing,
    lean_pool_content,
    pool_billing,
    pool_papers,
    research_dispatch,
    screen_billing,
)


class EnglishExchange(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(mission, "PROOF", lab / "proof.json"))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.key = self.enterContext(
            patch.object(astra_access, "read_key", return_value="dummy-secret")
        )
        now = int(time.time())
        funding.save(
            lab / "shift-budget.json",
            {
                "start": now - 1,
                "end": now + 16000,
                "cap_nusd": 20_000_000_000,
                "claims": {},
            },
        )
        funding.save(
            mission.PROOF,
            {"proof_plans": {}, "reviews": [{"verified": {}, "at": "cut"}]},
        )
        self.enterContext(
            patch.object(english_topics, "_historical", return_value=set())
        )
        self.enterContext(
            patch.object(
                english_topics,
                "seed",
                side_effect=lambda i, *a, **kw: SEED if i == 0 else None,
            )
        )
        self.wire = []
        for transport in (
            pool_billing.transport,
            screen_billing.mini_transport,
            lean_pool_billing.transport,
        ):
            self.enterContext(
                patch.object(transport, "_request", side_effect=self.respond)
            )

    def respond(self, body, *args, **kwargs):
        request = parse(body)
        self.wire.append(request)
        price = self.rate.input_nusd
        return (
            {
                "model": self.rate.model,
                "usage": {
                    "cost_nusd": price,
                    "input_tokens": 1,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "cache_write_tokens": 0,
                },
                "text": encode(self.answer).decode(),
            },
            price,
            False,
        )

    def assert_request(self, task, system, effort):
        body = self.wire[-1]
        self.assertEqual(body["instructions"], system)
        self.assertIn("English", body["instructions"])
        self.assertEqual(parse(body["input"]), dict(task, format="JSON"))
        self.assertNotRegex(str(body), r"[\u3400-\u9fff]|dummy-secret|never forwarded")
        self.assertNotRegex(str(parse(body["input"])), r"[\u3400-\u9fff]")
        self.assertEqual(body["model"], self.rate.model)
        self.assertEqual(body["reasoning"], {"effort": effort})
        self.assertFalse(body["tools"] or body["store"])

    def test_mixed_language_reply_is_settled_once_and_stops(self):
        self.rate = pool_billing.RATE
        self.answer = dict(PROPOSAL, proof="旧样例")
        scheduler = research_dispatch.Scheduler(
            research_dispatch.home(), screen_billing, english_topics
        )
        self.addCleanup(scheduler.close)
        scheduler.tick()
        self.assertFalse(wait(scheduler.pending, timeout=4).not_done)
        scheduler.harvest()
        row = scheduler.sql("SELECT grant_key, stage, state FROM pool_jobs").fetchone()
        self.assertEqual((row["stage"], row["state"]), ("thinker", "failed"))
        prompt = english_topics.prompt("thinker", SEED)
        receipt = screen_billing.recover(row["grant_key"], "thinker", prompt)
        self.assertEqual(receipt["state"], "failed")
        self.assertIsNone(receipt["answer"])
        self.assertEqual(
            screen_billing.call(row["grant_key"], "thinker", prompt), receipt
        )
        self.assertEqual(len(self.wire), 1)

    def research_dossier(self):
        scheduler = research_dispatch.Scheduler(
            research_dispatch.home(), screen_billing, english_topics
        )
        self.addCleanup(scheduler.close)
        # An old Chinese goal remains in the local duplicate check only.
        scheduler.sql("""INSERT INTO pool_jobs(uid,seed,depth,stage,state,changed,goal)
                       VALUES ('old','{}',4,'screen','rejected',1,'旧题面')""")
        replies = [
            ("thinker", PROPOSAL),
            ("screen", SCREEN),
            ("research1", PARTIAL),
            ("research2", RESEARCH),
            ("review", REVIEW),
        ]
        for number, (stage, reply) in enumerate(replies, 1):
            self.answer = reply
            self.rate = (
                screen_billing.SCREEN if stage == "screen" else pool_billing.RATE
            )
            scheduler.tick()
            self.assertFalse(wait(scheduler.pending, timeout=4).not_done)
            scheduler.harvest()
            job = scheduler.sql("SELECT * FROM pool_jobs WHERE uid!='old'").fetchone()
            self.assertEqual(
                len(self.wire), number, (stage, job["state"], job["reason"])
            )
            record = scheduler.sql(
                "SELECT request,result FROM pool_calls WHERE uid=? AND operation_stage=?",
                (job["uid"], stage),
            ).fetchone()
            self.assertIsNotNone(record, (stage, job["state"], job["reason"]))
            request, receipt = map(parse, record)
            self.assert_request(
                request, english_topics.SYSTEM, "high" if stage == "screen" else "max"
            )
            self.assertEqual(receipt["answer"], reply)
            key = job["grant_key"]
            self.assertEqual(screen_billing.recover(key, stage, request), receipt)
            self.assertEqual(screen_billing.call(key, stage, request), receipt)
            self.assertEqual(len(self.wire), number)
        self.assertEqual(job["state"], "accepted")
        uid = job["uid"]
        dossier = pool_papers.dossier(uid)
        self.assertEqual(
            [r["answer"] for r in dossier["research"]], [PARTIAL, RESEARCH]
        )
        self.assertEqual(dossier["review"]["answer"], REVIEW)
        self.assertEqual(dossier["scope"]["question"], SEED["question"])
        self.rate = lean_pool_billing.RATE
        return dossier, lean_pool_billing.activate(uid, dossier)

    def test_legacy_formalization_cannot_satisfy_an_english_grant(self):
        dossier, key = self.research_dossier()
        self.answer = legacy.FORM
        request = lean_pool_content.prompt("formalize", dossier)
        count = len(self.wire)
        receipt = lean_pool_billing.call(key, "formalize", request)
        self.assertEqual(receipt["state"], "failed")
        self.assertEqual(lean_pool_billing.recover(key, "formalize", request), receipt)
        self.assertEqual(lean_pool_billing.call(key, "formalize", request), receipt)
        self.assertEqual(len(self.wire), count + 1)

    def test_english_chain_dossier_and_lean_recovery(self):
        dossier, key = self.research_dossier()
        count = len(self.wire)
        source = english_lean.source(FORM)
        for stage, reply in (("formalize", FORM), ("audit", AUDIT)):
            self.answer = reply
            text = source if stage == "audit" else None
            request = lean_pool_content.prompt(stage, dossier, source=text)
            self.assertEqual(request, english_lean.prompt(stage, dossier, source=text))
            self.assertEqual(request["research"], RESEARCH)
            receipt = lean_pool_billing.call(key, stage, request)
            self.assertEqual(receipt["answer"], reply)
            self.assert_request(request, english_lean.SYSTEM, "max")
            self.assertEqual(lean_pool_billing.recover(key, stage, request), receipt)
            self.assertEqual(lean_pool_billing.call(key, stage, request), receipt)
        self.assertTrue(english_lean.audit(receipt["answer"]))
        self.assertEqual(pool_papers.dossier(dossier["uid"]), dossier)
        self.assertEqual(len(shift.active()["claims"]), 2)
        self.assertEqual(len(self.wire), count + 2)
        self.assertEqual(self.key.call_count, len(self.wire))
