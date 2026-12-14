import json
import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from lab import (
    formal,
    library,
    model_calls,
    research,
    research_calls,
    research_sat,
    workflow,
)
from lab.providers import HTTPStatusError, Provider
from lab.store import Store

SAT = {"kind": "sat", "width": 4, "question": "How small a universal coefficient?"}
TARGET = {
    "kind": "formal",
    "statement": "Zero equals itself in the natural numbers.",
    "lean": "(0 : Nat) = 0",
}
GOOD = {"decision": "accept", "fault": None, "explanation": "Matches."}
OBJECTION = {"objection": "Look at a boundary."}
FAILURE = [[1, 2, 3, 4], [-1, 5, 6, 7]]
TEST = {**OBJECTION, "examples": [FAILURE]}
EASY = {**OBJECTION, "examples": [[[1, 2, 3, 4]]]}
BOUND = {"steps": ["unverified argument"], "p": 1, "q": 1}
TERM = {"steps": ["reflexivity"], "term": "rfl"}


def decision(action):
    return {
        "action": action,
        "rationale": "director-only",
        "test": "try it",
        "alternative": "another route",
        "question": "try equality",
    }


class CampaignFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.restart()
        self.agent = Provider(
            "gemini",
            "test",
            50,
            input_limit=100,
            output_limit=50,
            input_nusd=2,
            output_nusd=6,
        )
        self.budget(5000)
        self.requests = []
        self.replies = []

        def post(payload, key):
            self.assertEqual(key, "private-key")
            self.assertEqual(
                [m["role"] for m in payload["messages"]], ["system", "user"]
            )
            self.requests.append(json.loads(payload["messages"][1]["content"]))
            answer = self.replies.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return {
                "model": payload["model"],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 10,
                    "total_tokens": 30,
                },
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(answer)},
                    }
                ],
            }

        for mock in (
            patch.dict(os.environ, GEMINI_API_KEY="private-key"),
            patch.object(Provider, "post", side_effect=post),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def restart(self):
        self.s = Store(self.root)
        self.addCleanup(self.s.db.close)

    def budget(self, n):
        (self.root / "budget.json").write_text(
            json.dumps({"daily_nusd": n, "total_nusd": n, "per_job_nusd": n})
        )

    def plan(self, objective=SAT, cap=3000, rounds=2):
        return self.s.put(research.plan(self.s, objective, self.agent, rounds, cap))

    def dispatch(self, key, *answers, one=False):
        self.replies.extend(answers)
        return research.run(self.s, approve_plan=key, one=one)


class Campaign(CampaignFixture):
    def test_counterexample_then_repair(self):
        key = self.plan()
        method = {
            "rule": "use two paths",
            "obstacle": "cover",
            "limits": "signs",
            "hypotheses": [],
        }
        result = self.dispatch(
            key,
            decision("propose"),
            {**BOUND, "method": method},
            TEST,
            decision("repair"),
            {**BOUND, "p": 2},
            EASY,
            GOOD,
            decision("stop"),
        )
        self.assertEqual(result["stop"], "round limit")
        self.assertEqual(result["steps"], 8)
        self.assertEqual(result["spent_or_reserved_nusd"], 800)
        self.assertEqual(len(library.search(self.s)), 1)
        a, b = result["claims"].values()
        self.assertEqual(a["verdict"], "refuted")
        self.assertEqual(b["verdict"], "candidate proof")
        self.assertEqual(self.s.read(a["evidence"])["height"], 2)
        self.assertEqual(len(result["records"][5]["measurements"]), 2)
        self.assertNotIn("director-only", str(self.requests[2]))
        self.assertNotIn("method", self.requests[2]["submission"])
        self.assertTrue(self.requests[4]["prior"][-1]["refuted"])
        self.assertEqual(set(self.requests[6]), {"steps", "claim"})
        self.assertNotIn("director-only", str(self.requests[6]))
        self.assertIn("checked counterexample", (self.root / "note.md").read_text())
        self.assertEqual(self.dispatch(key)["steps"], 8)
        self.assertEqual(len(self.requests), 8)
        self.assertNotIn(
            b"private-key", b"".join(p.read_bytes() for p in self.s.objects.iterdir())
        )
        workflow.tick(self.s, True)
        self.assertEqual(
            self.s.read(self.s.sql("select report from evaluations").fetchone()[0])[
                "metrics"
            ]["verified"],
            1,
        )

    def test_repair_cannot_ignore_prior_witness(self):
        key = self.plan()
        result = self.dispatch(
            key,
            decision("propose"),
            BOUND,
            TEST,
            decision("pivot"),
            BOUND,
            EASY,
            decision("stop"),
        )
        self.assertEqual(
            [r["verdict"] for r in result["claims"].values()], ["refuted", "refuted"]
        )
        self.assertEqual(result["records"][4]["role"], "propose")

    def test_formal_repair_and_independence(self):
        key = self.plan(TARGET)
        r = self.dispatch(
            key,
            decision("propose"),
            {**TERM, "term": "True.intro"},
            OBJECTION,
            GOOD,
            decision("repair"),
            TERM,
            OBJECTION,
            GOOD,
        )
        self.assertEqual(r["stop"], "formal proof accepted")
        self.assertEqual(
            self.requests[3], {"claim": TARGET["statement"], "lean": TARGET["lean"]}
        )
        self.assertEqual(self.requests[7], self.requests[3])
        self.assertEqual(self.requests[4]["attempts"][-1]["lean"]["status"], "rejected")
        self.assertEqual(next(iter(r["claims"].values()))["verdict"], "formally proved")
        self.assertEqual(
            self.s.sql("SELECT count(*) FROM proof_checks").fetchone()[0], 2
        )

    def test_disputed_meaning(self):
        key = self.plan(TARGET)
        with patch.object(formal, "submit") as submit:
            result = self.dispatch(
                key,
                decision("propose"),
                TERM,
                OBJECTION,
                {**GOOD, "decision": "reject", "fault": "definition"},
            )
            submit.assert_not_called()
        self.assertEqual(result["stop"], "target meaning requires review")
        self.assertEqual(next(iter(result["claims"].values()))["verdict"], "open")

    def test_budgets_approval_and_pause(self):
        key = self.plan(cap=599)
        with self.assertRaises(PermissionError):
            self.dispatch(None)
        with (
            patch.object(workflow, "architecture", return_value="changed"),
            self.assertRaises(PermissionError),
        ):
            self.dispatch(key)
        self.s.pause(True)
        with self.assertRaises(PermissionError):
            self.dispatch(key)
        self.s.pause(False)
        self.budget(0)
        with self.assertRaises(PermissionError):
            self.dispatch(key)
        self.budget(5000)
        with self.assertRaisesRegex(PermissionError, "plan spending"):
            self.dispatch(key, decision("propose"))
        self.restart()
        with self.assertRaisesRegex(PermissionError, "plan spending"):
            self.dispatch(key)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 100)

    def test_settled_call_recovered(self):
        key = self.plan()
        with (
            patch.object(research, "_advance", side_effect=RuntimeError("crash")),
            self.assertRaisesRegex(RuntimeError, "crash"),
        ):
            self.dispatch(key, decision("propose"))
        self.restart()
        self.assertEqual(self.dispatch(key, one=True)["next"], "propose")
        self.assertEqual(len(self.requests), 1)
        self.dispatch(key, BOUND, one=True)
        self.restart()
        self.assertEqual(
            self.dispatch(key, TEST, decision("stop"))["stop"], "director stopped"
        )
        self.assertEqual(len(self.requests), 4)

    def test_untrusted_answers(self):
        for i, answer in enumerate(
            [
                {"p": True, "q": 1, "steps": ["yes"]},
                {**BOUND, "verdict": "formally proved"},
                {**BOUND, "term": "sorry"},
            ]
        ):
            result = self.dispatch(self.plan(cap=2000 + i), decision("propose"), answer)
            self.assertTrue(result["records"][-1]["failed"])
            self.assertEqual(result["claims"], {})
        result = self.dispatch(
            self.plan(),
            decision("propose"),
            BOUND,
            {**OBJECTION, "examples": [[[1, 2, 3, 4, 5]]]},
        )
        self.assertTrue(result["records"][-1]["failed"])
        self.assertEqual(next(iter(result["claims"].values()))["verdict"], "open")

    def test_timeout_never_retries(self):
        key = self.plan()
        self.assertTrue(self.dispatch(key, TimeoutError())["records"][-1]["failed"])
        self.restart()
        self.assertEqual(self.dispatch(key)["spent_or_reserved_nusd"], 500)
        self.assertEqual(len(self.requests), 1)

    def test_restart_between_challenge_and_replay(self):
        key = self.plan()
        with (
            patch.object(research.replay, "check", side_effect=RuntimeError("crash")),
            self.assertRaisesRegex(RuntimeError, "crash"),
        ):
            self.dispatch(key, decision("propose"), BOUND, TEST)
        self.assertEqual(self.s.sql("SELECT verdict FROM claims").fetchone()[0], "open")
        self.restart()
        result = self.dispatch(key, decision("stop"))
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(next(iter(result["claims"].values()))["verdict"], "refuted")
        self.assertEqual(
            self.s.sql(
                "SELECT count(*) FROM history WHERE verification='replayed witness'"
            ).fetchone()[0],
            1,
        )

    def test_no_local_or_unknown_scope(self):
        with self.assertRaises(ValueError):
            research.plan(
                self.s, SAT, Provider("local", "test", 50, port=9090), 1, 1000
            )
        with self.assertRaises(ValueError):
            self.plan({**SAT, "files": ["secret"]})

    def test_pinned_brief_and_call_limit(self):
        brief = decision("propose")
        key = self.s.put(
            research.plan(self.s, SAT, self.agent, 2, 3000, brief=brief, max_calls=2)
        )
        result = self.dispatch(key, BOUND, TEST)
        self.assertEqual(self.requests[0]["brief"], brief)
        self.assertNotIn("brief", self.requests[1])
        self.assertEqual(result["stop"], "call limit")
        self.assertEqual(self.dispatch(key)["steps"], 2)
        with self.assertRaises(ValueError):
            research.plan(self.s, SAT, self.agent, 1, 3000, brief=decision("stop"))

    def test_continue_with_pinned_successes(self):
        key = self.plan()
        self.dispatch(key, decision("propose"), BOUND, {"wrong": True})
        new = self.s.put(
            research.plan(
                self.s, SAT, self.agent, 2, 1000, max_calls=2, continue_from=key
            )
        )
        result = self.dispatch(new, TEST, decision("stop"))
        self.assertEqual(result["inherited"], 2)
        self.assertEqual(result["steps"], 2)
        self.assertEqual(result["spent_or_reserved_nusd"], 200)
        self.assertEqual(self.requests[-2], self.requests[-3])
        self.assertEqual(next(iter(result["claims"].values()))["verdict"], "refuted")
        with self.assertRaises(ValueError):
            research.plan(self.s, SAT, self.agent, 2, 1000, continue_from=new)

    def test_shared_carbon_context(self):
        p = Provider(
            "gemini",
            "gemini-4-carbon",
            4096,
            input_limit=1048576,
            output_limit=32768,
            input_nusd=4000,
            output_nusd=20000,
        )
        self.assertEqual(p.bound, 4718592000)
        self.assertEqual(p.bound, (1048576 - 32768) * 4000 + 32768 * 20000)
        self.assertEqual(self.agent.bound, 500)
        p = Provider(
            "gemini",
            "gemini-4-carbon",
            4096,
            input_limit=1048576,
            output_limit=32768,
            input_nusd=3,
            output_nusd=1,
        )
        self.assertEqual(p.bound, 1048576 * 3)
        self.budget(10000000)
        reply = {
            "model": p.model,
            "usage": {
                "prompt_tokens": 1048576,
                "completion_tokens": 1,
                "total_tokens": 1048577,
            },
        }
        with patch.object(Provider, "post", return_value=reply):
            result = model_calls.call(self.s, "oversized", p, {}, "private-key")
        self.assertEqual(result["error"], "failed")
        with self.assertRaisesRegex(PermissionError, "exceeded"):
            model_calls.admit(self.s, 500)


def response(answer=None, finish="stop", tokens=10):
    return {
        "model": "test",
        "usage": {
            "prompt_tokens": 20,
            "completion_tokens": tokens,
            "total_tokens": 20 + tokens,
        },
        "choices": [
            {"finish_reason": finish, "message": {"content": json.dumps(answer)}}
        ],
    }


SHORT = response("discard this unfinished draft", "length", 50)


class Recovery(CampaignFixture):
    def approved(self, objective=SAT, cap=4000, **options):
        return self.s.put(
            research.plan(
                self.s,
                objective,
                replace(self.agent, output_limit=100),
                2,
                cap,
                max_retries=options.pop("max_retries", 2),
                **options,
            )
        )

    def test_length_then_success_same_turn_across_restart(self):
        key = self.approved(
            brief=decision("propose"), role_tokens={"propose": 40}, max_calls=2
        )
        with patch.object(
            Provider, "post", side_effect=[SHORT, response(BOUND)]
        ) as post:
            first = self.dispatch(key, one=True)
            self.assertEqual(
                (first["steps"], first["calls"], first["pending"]), (0, 1, "retry")
            )
            self.assertIn("length retry", (self.root / "note.md").read_text())
            self.restart()
            self.s.pause(True)
            with self.assertRaises(PermissionError):
                self.dispatch(key)
            self.s.pause(False)
            with (
                patch.object(research, "_advance", side_effect=RuntimeError("crash")),
                self.assertRaises(RuntimeError),
            ):
                self.dispatch(key)
            self.restart()
            result = self.dispatch(key)
            self.assertEqual(
                [c.args[0]["max_tokens"] for c in post.call_args_list], [40, 80]
            )
            self.assertEqual(
                post.call_args_list[0].args[0]["messages"],
                post.call_args_list[1].args[0]["messages"],
            )
        self.assertEqual(result["stop"], "call limit")
        self.assertEqual(
            (result["calls"], result["steps"], len(result["claims"])), (2, 1, 1)
        )
        self.assertEqual(result["records"][0]["round"], 1)
        self.assertEqual(result["spent_or_reserved_nusd"], 440)
        a, b = result["attempts"]
        self.assertEqual(a["operation"], b["parent"])
        self.assertEqual((a["failure"], b["decision"]), ("length", "commit"))
        self.assertNotIn(
            b"unfinished draft",
            b"".join(f.read_bytes() for f in self.s.objects.iterdir()),
        )

    def test_bounded_retries(self):
        for i, (limit, retries, count) in enumerate([(1, 2, 1), (4, 0, 1), (4, 2, 2)]):
            key = self.approved(max_calls=limit, max_retries=retries, cap=3000 + i)
            with patch.object(Provider, "post", return_value=SHORT) as post:
                result = self.dispatch(key)
                self.assertEqual(post.call_count, count)
                self.assertEqual(result["steps"], 1)
                self.assertEqual(result["records"][0]["failure"], "length")
        key = self.approved(max_retries=1)
        with patch.object(
            Provider, "post", side_effect=[SHORT, response(decision("propose")), SHORT]
        ):
            result = self.dispatch(key)
        self.assertEqual((result["calls"], result["steps"]), (3, 2))
        self.assertEqual(result["attempts"][-1]["decision"], "stop")

    def test_sanitized_terminal_reasons(self):
        broken = response()
        broken["choices"][0]["message"]["content"] = "{"
        for i, (answer, code) in enumerate(
            [
                (TimeoutError("SECRET"), "timeout"),
                (HTTPStatusError(503), "http_error"),
                (response({}, "SECRET", 50), "incomplete"),
                (response({}, tokens=50), "schema_violation"),
                (broken, "malformed_json"),
                ({**SHORT, "usage": {}}, "unknown_charge"),
                (response({}, "length", 101), "provider_breach"),
            ]
        ):
            key = self.approved(cap=2800 + i)
            with patch.object(Provider, "post", side_effect=[answer]) as post:
                result = self.dispatch(key)
                self.assertEqual(post.call_count, 1)
                self.assertEqual(result["attempts"][0]["failure"], code)
                self.assertNotIn("SECRET", str(result))
        self.assertNotIn(
            b"SECRET", b"".join(f.read_bytes() for f in self.s.objects.iterdir())
        )

    def test_retry_shortfall_and_rollover(self):
        key = self.approved(cap=1139)
        with patch.object(Provider, "post", return_value=SHORT) as post:
            with self.assertRaisesRegex(PermissionError, "plan spending"):
                self.dispatch(key)
            self.assertEqual(post.call_count, 1)
        status = research.status(self.s, key)
        self.assertEqual(
            (status["calls"], status["steps"], status["pending"]), (1, 0, "retry")
        )
        self.assertEqual(status["last_refusal"]["budget"]["shortfall_nusd"], 1)
        self.assertIn("plan short by 1 nUSD", (self.root / "note.md").read_text())
        self.budget(1140)
        self.assertTrue(model_calls.headroom(self.s, 800)["fits"])
        self.assertEqual(model_calls.headroom(self.s, 801)["shortfall_nusd"], 1)
        now = self.s.clock()
        self.s.clock = lambda: now + 86400
        view = model_calls.headroom(self.s, 800)
        self.assertEqual(
            (view["available_nusd"]["daily"], view["available_nusd"]["total"]),
            (1140, 800),
        )

    def test_historical_preview_and_non_mutating_status(self):
        self.budget(5_000_000_000)
        carbon = Provider(
            "gemini",
            "gemini-4-carbon",
            4096,
            input_limit=1048576,
            output_limit=32768,
            input_nusd=4000,
            output_nusd=20000,
        )
        model_calls.reserve(self.s, "prior", self.s.put({}), carbon)
        self.assertEqual(
            model_calls.headroom(self.s, 500)["reserved_nusd"], carbon.bound
        )
        model_calls.settle(self.s, "prior", {}, 297_768_000)
        m = research.plan(self.s, SAT, carbon, 2, 5_000_000_000, max_retries=2)
        view = research_calls.preview(self.s, self.s.put(m), m)
        self.assertEqual(view["shortfall_nusd"], 16_360_000)
        self.assertTrue(view["partial_budget_warning"])
        self.assertEqual(m["recovery"]["reservations_nusd"]["repair"], [4718592000] * 2)
        m.pop("recovery")
        m["purpose"] = "autonomous mathematics research v1"
        old = self.s.put(m)
        self.assertEqual(research.status(self.s, old)["calls"], 0)
        with self.assertRaisesRegex(PermissionError, "read-only"):
            self.dispatch(old)

    def test_expired_length_cannot_retry(self):
        key = self.approved()
        now = self.s.clock()

        def late(*args):
            self.s.clock = lambda: now + 1000
            return SHORT

        with patch.object(Provider, "post", side_effect=late) as post:
            result = self.dispatch(key)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(result["attempts"][0]["failure"], "expired")

    def test_retry_does_not_change_continuation_prefix(self):
        key = self.approved()
        with patch.object(
            Provider,
            "post",
            side_effect=[
                SHORT,
                response(decision("propose")),
                response(BOUND),
                response({}),
            ],
        ):
            self.dispatch(key)
        with self.assertRaises(ValueError):
            self.approved(continue_from=key, local_search=True)
        new = self.approved(continue_from=key)
        result = self.dispatch(new, TEST, decision("stop"))
        self.assertEqual(
            (result["inherited"], result["steps"], result["calls"]), (2, 2, 2)
        )
        self.assertEqual(result["spent_or_reserved_nusd"], 200)
        self.assertEqual(result["root_balance"]["spent_nusd"], 840)
        self.assertEqual(result["records"][2]["round"], 1)

    def test_repair_retry_spends_two_calls_and_creates_one_revision(self):
        key = self.approved()
        with patch.object(
            Provider,
            "post",
            side_effect=[
                response(decision("propose")),
                response(BOUND),
                response(TEST),
                response(decision("repair")),
                SHORT,
                response({**BOUND, "p": 2}),
                response(EASY),
                response(GOOD),
                response(decision("stop")),
            ],
        ):
            result = self.dispatch(key)
        self.assertEqual(
            (result["steps"], result["calls"], len(result["claims"])), (8, 9, 2)
        )
        revision = result["records"][4]
        self.assertEqual(
            (revision["round"], revision["role"], revision["next"]),
            (2, "repair", "challenge"),
        )
        self.assertEqual(
            result["attempts"][5]["parent"], result["attempts"][4]["operation"]
        )
        self.assertEqual(result["spent_or_reserved_nusd"], 1140)

    def test_pending_reservation_and_payload_mismatch(self):
        key = self.approved()
        with (
            patch.object(Provider, "post", side_effect=KeyboardInterrupt()),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.dispatch(key)
        self.restart()
        with self.assertRaisesRegex(RuntimeError, "unresolved"):
            self.dispatch(key)
        state = research.status(self.s, key)
        self.assertEqual(state["pending"], "unresolved")
        self.assertEqual(state["calls"], 1)
        self.assertEqual(state["spent_or_reserved_nusd"], 800)
        with (
            patch.object(Provider, "request", return_value={}),
            self.assertRaisesRegex(ValueError, "inputs changed"),
        ):
            self.dispatch(key)
        self.assertEqual(self.requests, [])

    def test_reservation_rolls_back_and_policy_is_pinned(self):
        key = self.approved()
        with (
            patch.object(
                model_calls.history, "start", side_effect=RuntimeError("crash")
            ),
            self.assertRaises(RuntimeError),
        ):
            self.dispatch(key)
        self.assertEqual(research.status(self.s, key)["calls"], 0)
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 0)
        m = self.s.read(key)
        m["recovery"]["tokens"]["director"][1] = 80
        with self.assertRaises(PermissionError):
            self.dispatch(self.s.put(m))
        for tokens in ({"unknown": 1}, {"review": 51}, {"challenge": True}):
            with self.assertRaises(ValueError):
                self.approved(role_tokens=tokens)

    def test_reader_retry_and_crash_after_lean_receipt(self):
        key = self.approved(TARGET, role_tokens={"review": 30})
        for answer in (decision("propose"), TERM, OBJECTION):
            self.dispatch(key, answer, one=True)
        prove = research._prove

        def interrupted(*args):
            prove(*args)
            raise RuntimeError("receipt saved")

        with (
            patch.object(Provider, "post", side_effect=[SHORT, response(GOOD)]) as post,
            patch.object(research, "_prove", side_effect=interrupted),
            self.assertRaisesRegex(RuntimeError, "receipt saved"),
        ):
            self.dispatch(key)
        self.restart()
        result = self.dispatch(key)
        self.assertEqual(result["stop"], "formal proof accepted")
        self.assertEqual((result["calls"], result["steps"]), (5, 4))
        self.assertEqual(
            self.s.sql("SELECT count(*) FROM proof_checks").fetchone()[0], 1
        )
        for i, call in enumerate(post.call_args_list):
            payload = call.args[0]
            self.assertEqual(payload["max_tokens"], [30, 60][i])
            self.assertEqual(
                json.loads(payload["messages"][1]["content"]),
                {"claim": TARGET["statement"], "lean": TARGET["lean"]},
            )


class Evidence(CampaignFixture):
    def test_checked_examples_and_reader_scope(self):
        key = self.plan()
        bad = [[1, 2, 3, 4], [1, -2, 5, 6], [-1, 2, 7, 8], [-1, -2, 9, 10]]
        first = {**decision("propose"), "examples": [{"clauses": bad, "b": 5, "h": 3}]}
        item = self.dispatch(key, first, one=True)["records"][0]["measurements"][0]
        self.assertEqual((item["b"], item["h"]), (2, 2))
        self.assertEqual(item["discrepancies"], [{"b": 5, "h": 3}])
        proposal = {**BOUND, "p": 2, "examples": [item["id"], FAILURE]}
        result = self.dispatch(key, proposal, EASY, GOOD, decision("stop"))
        self.assertEqual(self.requests[1]["brief_measurements"][0]["b"], 2)
        self.assertNotIn("examples", self.requests[1]["brief"])
        self.assertEqual(set(self.requests[3]), {"steps", "claim"})
        self.assertEqual(result["records"][2]["coverage"]["checked"], 3)
        self.assertEqual(result["records"][1]["measurements"][1]["b"], 3)

    def test_generator_refutes_then_rechecks_after_restart(self):
        key = self.s.put(
            research.plan(self.s, SAT, self.agent, 2, 3000, local_search=True)
        )
        bound = {**BOUND, "p": 3, "q": 2}
        for answer in (decision("propose"), bound):
            self.dispatch(key, answer, one=True)
        worker = research_sat._worker
        with (
            patch.object(
                research_sat,
                "_worker",
                side_effect=[
                    worker(research_sat.policy(True), EASY["examples"][0], None),
                    RuntimeError("crash"),
                ],
            ),
            self.assertRaisesRegex(RuntimeError, "crash"),
        ):
            self.dispatch(key, EASY)
        self.restart()
        with patch.object(research_sat, "_worker", wraps=worker) as launch:
            result = self.dispatch(key, one=True)
        turn = result["records"][-1]
        self.assertEqual(launch.call_count, turn["coverage"]["checked"] - 1)
        self.assertEqual(len(self.requests), 3)
        item = turn["measurements"][-1]
        self.assertEqual((item["source"], item["b"], item["h"]), ("shared-v1", 5, 3))
        self.assertEqual(self.s.read(turn["witness"])["fixed_through"], 4)
        result = self.dispatch(key, decision("repair"), bound, EASY, decision("stop"))
        self.assertEqual(
            [c["verdict"] for c in result["claims"].values()], ["refuted"] * 2
        )
        self.assertEqual(
            result["records"][4]["parent_claim"], result["records"][1]["claim"]
        )
        self.assertEqual(
            result["records"][5]["measurements"][0]["source"], "prior witness"
        )
        self.assertTrue(self.requests[4]["prior"][-1]["refuted"])

    def test_failed_checks_never_refute(self):
        for i, (mock, reason) in enumerate(
            [
                (
                    patch.object(
                        research_sat,
                        "_worker",
                        side_effect=subprocess.TimeoutExpired("worker", 8),
                    ),
                    "worker_timeout",
                ),
                (
                    patch.object(
                        research.replay, "check", side_effect=ValueError("broken")
                    ),
                    "checker_disagreement",
                ),
            ]
        ):
            with mock:
                result = self.dispatch(
                    self.plan(cap=2500 + i), decision("propose"), BOUND, TEST
                )
            self.assertEqual(result["stop"], reason)
            self.assertEqual(result["records"][-1]["coverage"]["status"], "incomplete")
            self.assertEqual(next(iter(result["claims"].values()))["verdict"], "open")

    def test_bad_structured_input_never_runs_checker(self):
        for i, item in enumerate(
            [
                "unknown",
                [[0]],
                [[1, -1]],
                [[True]],
                [[14]],
                [[1]] * 5,
                [[1, 2, 3, 4, 5]],
            ]
        ):
            with patch.object(research_sat, "_worker") as work:
                result = self.dispatch(
                    self.plan(cap=2000 + i), {**decision("propose"), "examples": [item]}
                )
                self.assertEqual(result["stop"], "invalid response: schema_violation")
                work.assert_not_called()

    def test_interrupted_slot_counts_against_search_limit(self):
        policy = {**research_sat.policy(True), "slots_per_turn": 1}
        with patch.object(research_sat, "policy", return_value=policy):
            key = self.plan()
            with (
                patch.object(
                    research_sat, "_worker", side_effect=RuntimeError("crash")
                ),
                self.assertRaises(RuntimeError),
            ):
                self.dispatch(key, decision("propose"), BOUND, TEST)
            self.restart()
            with patch.object(research_sat, "_worker") as worker:
                result = self.dispatch(key)
                worker.assert_not_called()
            self.assertEqual(result["stop"], "search_limit")
            self.assertEqual(result["calls"], 3)
            self.assertEqual(result["records"][-1]["coverage"]["checked"], 0)
            self.assertEqual(next(iter(result["claims"].values()))["verdict"], "open")
