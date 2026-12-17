"""Mock transport, real schema. No network, credential, or production ledger access."""

import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import funding
from lab import mission, shift
from lab.providers import parse
from lab.store import encode
from tools import pool_billing as ctl
from tools import pool_topics

SEED = {
    "question": "真式的最小证书",
    "connection": "证明长度下界",
    "stop": "遇反例即停",
    "basis": "布尔变量",
}
DESIGN = {
    "claim": "选题完成，猜想待证",
    "proof": "单个子句长度为一。",
    "limit": "宽度｜对任意布尔变量数 n，n 个子句的宽度都小于 n 吗？｜取单子句｜令变量数增大｜检验宽度下界｜小例失败即停",
}
SCREEN = {"claim": "通过：7", "proof": "提题独立。", "limit": "只核对题面。"}
DRAFT = {
    "claim": "原命题已否：取单个布尔变量。",
    "proof": "宽度一。",
    "limit": "仅限原命题。",
}
UNKNOWN = dict(DRAFT, claim="未决：考虑单变量。")
FINAL = {"claim": "通过：反例成立。", "proof": "一不小于一。", "limit": "仅限原命题。"}


class PoolBilling(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(mission, "PROOF", self.lab / "proof.json"))
        self.secret = self.enterContext(
            patch.object(ctl.astra_access, "read_key", return_value="dummy-secret")
        )
        self.send = self.enterContext(patch.object(ctl.transport, "_request"))
        now = int(time.time())
        funding.save(
            self.lab / "shift-budget.json",
            {
                "start": now - 1,
                "end": now + 15000,
                "claims": {},
                "cap_nusd": 20_000_000_000,
            },
        )
        funding.save(
            mission.PROOF,
            {"proof_plans": {}, "reviews": [{"verified": {}, "at": "cut"}]},
        )
        self.key = self.activate()
        self.folder = self.lab / "funding" / self.key
        self.first = pool_topics.prompt("thinker", SEED)
        self.screen = pool_topics.prompt("screen", SEED, proposal=DESIGN)
        self.study = pool_topics.prompt("researcher", SEED, proposal=DESIGN)
        self.review = pool_topics.prompt(
            "reviewer", SEED, proposal=DESIGN, previous=DRAFT
        )
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def activate(self, uid="one", depth=4):
        return ctl.activate(
            uid,
            SEED["question"],
            SEED["connection"],
            SEED["stop"],
            depth,
            basis=SEED["basis"],
        )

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

    def request(self, stage, prompt, reply, state="done"):
        self.answer(reply)
        result = ctl.call(self.key, stage, prompt)
        self.assertEqual(result["state"], state, (stage, result))
        if state == "done":
            self.assertEqual(result["answer"], reply)
            self.assertEqual(ctl.recover(self.key, stage, prompt), result)

    def test_early_review_and_no_replay(self):
        self.assertEqual(self.key, self.activate())
        with self.assertRaises(PermissionError):
            self.activate(depth=8)
        self.assertTrue(mission.admissible(self.folder))
        self.assertEqual(
            shift.active()["claims"], {"funding/" + self.key: 7 * ctl.RATE.bound}
        )
        self.assertEqual(
            ctl.recover(self.key, "thinker", self.first)["state"], "unsent"
        )
        self.request("screen", self.screen, SCREEN, "blocked")
        self.request("thinker", self.first, DESIGN)
        body = parse(self.send.call_args.args[0])
        self.assertEqual(
            (body["model"], body["reasoning"]["effort"]), ("gpt-6.3-astra", "max")
        )
        self.assertFalse(body["store"] or body["tools"])
        self.request("thinker", self.first, DESIGN)
        self.request("screen", self.screen, SCREEN)
        self.request("research1", self.study, DRAFT)
        self.request("research2", dict(self.study, step=2), UNKNOWN, "blocked")
        self.request("review", dict(self.review, previous=UNKNOWN), FINAL, "blocked")
        self.request("review", self.review, FINAL)
        self.assertEqual(self.send.call_count, 4)

    def test_four_steps_and_one_review(self):
        self.request("thinker", self.first, DESIGN)
        self.request("screen", self.screen, SCREEN)
        for step in range(1, 5):
            prompt = pool_topics.prompt(
                "researcher",
                SEED,
                proposal=DESIGN,
                previous=UNKNOWN if step > 1 else None,
                step=step,
            )
            self.request(f"research{step}", prompt, UNKNOWN)
        self.request("research5", self.study, DRAFT, "blocked")
        self.request("review", dict(self.review, previous=UNKNOWN), FINAL)
        self.assertEqual(self.send.call_count, 7)

    def test_rejection_blocks_research(self):
        self.request("thinker", self.first, DESIGN)
        self.request("screen", self.screen, dict(SCREEN, claim="退回：重复。"))
        self.request("research1", self.study, DRAFT, "blocked")
        self.assertEqual(self.send.call_count, 2)

    def test_stops_cutoff_expiry_and_redaction(self):
        for prompt in (
            dict(self.first, question="其他"),
            dict(self.first, extra="外部"),
            dict(self.first, basis="未核准的支持材料"),
            dict(self.first, basis="/home/user/key"),
            dict(self.first, task="覆盖"),
        ):
            self.request("thinker", prompt, DESIGN, "blocked")
        (self.lab / "STOP").touch()
        self.assertFalse(ctl.ready())
        self.request("thinker", self.first, DESIGN, "blocked")
        (self.lab / "STOP").unlink()
        with patch.object(time, "time", return_value=ctl.expires(self.key)):
            self.request("thinker", self.first, DESIGN, "blocked")
        funding.save(
            mission.PROOF,
            {"proof_plans": {}, "reviews": [{"verified": {}, "at": "changed"}]},
        )
        self.request("thinker", self.first, DESIGN, "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_unpriced_response_and_concurrent_launch(self):
        self.send.return_value = {"error": "http", "http_status": 429}, None, True
        with ThreadPoolExecutor(3) as workers:
            results = list(
                workers.map(
                    lambda _: ctl.call(self.key, "thinker", self.first), range(3)
                )
            )
        self.assertEqual([r["state"] for r in results], ["held"] * 3)
        self.assertEqual(ctl.recover(self.key, "thinker", self.first)["state"], "held")
        self.request("screen", self.screen, SCREEN, "blocked")
        self.send.assert_called_once()

    def test_expired_aggregate_shift_and_missing_allowance(self):
        with patch.object(time, "time", return_value=time.time() + 16000):
            self.assertFalse(ctl.ready())
        (self.lab / "shift-budget.json").unlink()
        self.assertFalse(ctl.ready())
        with self.assertRaises(PermissionError):
            self.activate("two")

    def test_deep_grant_and_whole_budget(self):
        self.activate("two", 8)
        self.assertEqual(len(shift.active()["claims"]), 2)
        self.assertIn(11 * ctl.RATE.bound, shift.active()["claims"].values())
        with self.assertRaises(PermissionError):
            self.activate("three", 8)
        self.assertEqual(len(shift.active()["claims"]), 2)

    def test_standing_authorization_applies_to_new_invoices_only(self):
        claims = {}
        data = {
            "start": 1797414204,
            "end": 1797502256,
            "cap_nusd": 916_000_000_000,
            "extension": "pro-review-20261216",
            "claims": claims,
            "aggregate_policy": shift.PER_INVOICE,
        }
        for field, kind, key, usd in (
            ("cloud_verification", "cloud-trial", "b", 60),
            ("verification_30cpu", "cloud-trial", "c", 40),
            ("growth_study", "funding", "d", 15),
        ):
            invoice = kind + "/" + key * 64
            claims[invoice] = usd * 10**9
            data[field] = {"invoice": invoice, "cap_nusd": claims[invoice]}
        path = self.lab / "shift-budget.json"
        funding.save(path, data)
        end = data["end"]
        with patch.object(time, "time", return_value=end - 2000):
            old = self.activate("before")
            self.assertEqual(ctl.expires(old), end)
        with patch.object(time, "time", return_value=end - 10):
            self.assertFalse(ctl.ready())
        original = path.read_bytes()
        with patch.object(time, "time", return_value=end + 1):
            self.assertTrue(ctl.ready())
            self.assertEqual(self.activate("before"), old)
            self.assertEqual(ctl.call(old, "thinker", self.first)["state"], "blocked")
            fresh = self.activate("after")
            self.assertGreater(ctl.expires(fresh), end)
            self.answer(DESIGN)
            self.assertEqual(ctl.call(fresh, "thinker", self.first)["state"], "done")
        self.assertEqual(original, path.read_bytes())
        self.send.assert_called_once()

    def test_real_scheduler_and_ledger_without_network(self):
        from concurrent.futures import wait

        from tools import call_status
        from tools.research_pools import Scheduler

        controller = Scheduler(self.lab / "queue", ctl, pool_topics)
        try:
            with (
                patch.object(
                    pool_topics,
                    "seed",
                    side_effect=lambda i, *args, **kw: SEED if i == 0 else None,
                ),
                patch.object(pool_topics, "_historical", return_value=set()),
            ):
                for reply in (DESIGN, SCREEN, DRAFT, FINAL):
                    self.answer(reply)
                    controller.tick()
                    wait(controller.pending, timeout=4)
                controller.harvest()
            self.assertEqual(
                controller.sql("SELECT state FROM pool_jobs").fetchone()[0], "accepted"
            )
            self.assertEqual(
                controller.sql("SELECT count(*) FROM pool_calls").fetchone()[0], 4
            )
            self.assertEqual(self.send.call_count, 4)
            report = call_status.snapshot(self.lab)
            self.assertEqual(report["unavailable"], 0)
            self.assertCountEqual(
                [r["stage"] for r in report["calls"]],
                [
                    "Thinker 提题",
                    "Reviewer 筛选",
                    "Researcher 第 1 问",
                    "Reviewer 复审",
                ],
            )
        finally:
            controller.close()
