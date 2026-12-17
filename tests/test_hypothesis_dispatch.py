"""Exercise real ranked preparation and preflight with an isolated prior and no launches."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import budget_policy
from lab import mission, shift
from lab.providers import parse
from lab.store import digest, encode
from tests.test_thinker_queue import proposals
from tools import hypothesis_dispatch as dispatch, hypothesis_handoff as handoff
from tools import hypothesis_plan, hypothesis_status, separation as grant, separation_status as status
from tools import study_close, study_intake, study_preflight, thinker_queue


class HypothesisDispatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        docs = self.root / "docs"
        self.batch = docs / "study-batches"
        self.batch.mkdir(parents=True)
        (docs / "candidates").mkdir()
        self.enterContext(patch.multiple(hypothesis_plan, ROOT=self.root, DOCS=docs))
        self.enterContext(patch.object(study_preflight, "ROOT", self.root))
        self.enterContext(patch.object(hypothesis_status, "PLAN", docs / "hypotheses.json"))
        self.enterContext(patch.object(handoff, "NEXT", docs / "hypothesis-next.json"))
        self.enterContext(patch.object(mission, "PROOF", self.root / "proof.json"))
        self.enterContext(patch.object(shift, "LAB", self.root / ".lab"))
        self.enterContext(patch.object(study_close, "RETIRED", shift.LAB / "funding/retired-studies"))
        self.enterContext(patch.object(study_close, "POOL_ADMISSION", None))
        self.run = self.enterContext(patch("subprocess.run"))
        for target in ("socket.create_connection", "sqlite3.connect", "tools.astra_access.read_key",
                       "tools.separation.activate", "tools.separation.call", "budget_policy.receipt",
                       "lab.shift.claim", "tools.study_register.register", "funding.save"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        self.enterContext(patch("tools.billing_review.candidate_notice", return_value=None))
        library = dict(state="ready", version="sample",
                       entries=[dict(targets=["Example.target"], sha256="a"*64)])
        self.enterContext(patch("tools.theorem_library.read", return_value=library))
        self.live = self.enterContext(patch("tools.hypothesis_pool.live", return_value=0))
        self.prior = dict(active=1, held=0, total=4, reviews=0, failed=0, inadmissible=0, state="active")
        self.enterContext(patch.object(status, "_report", return_value=self.prior))
        shift.LAB.mkdir()
        self.pointer = shift.LAB / grant.POINTER
        self.pointer.write_bytes(encode("a" * 64))
        self.allowance = shift.LAB / "shift-budget.json"
        self.allowance.write_bytes(encode(dict(start=100, end=int(time.time())+20000,
                                                cap_nusd=20_000_000_000, claims={})))
        mission.PROOF.write_bytes(encode(dict(proof_plans={}, reviews=[dict(at="checked", verified={})])))
        hypothesis_status.PLAN.write_bytes(encode(dict(name=grant.agenda.CURRENT.name)))
        (docs / "hypothesis-policy.json").write_bytes(encode(dict(x=10, y=4, deep_y=8)))
        (docs / "knowledge-sources.json").write_bytes(b"[]")
        source = proposals(2)
        self.name = source["name"]
        self.window = thinker_queue.shortlist(source)
        with redirect_stdout(StringIO()):
            thinker_queue.prepare(source, digest(encode(self.window)))
        self.descriptor = self.batch / (self.name + ".json")
        self.spec = parse(self.descriptor.read_bytes())

    def cli(self, *args, code=0):
        output, error = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            result = dispatch.main(list(args))
        self.assertEqual(result, code, error.getvalue())
        self.assertIsNone(study_close.POOL_ADMISSION)
        if code:
            self.assertEqual(output.getvalue(), "")
            self.assertTrue(error.getvalue())
            return error.getvalue()
        return parse(output.getvalue())

    def test_read_only_preview_checks_the_live_pool_and_complete_intake(self):
        def files():
            return {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        before = files()
        with patch.object(handoff, "verify_order", wraps=handoff.verify_order) as order:
            plan = self.cli()
        order.assert_called_once()
        self.live.assert_called_once()
        self.assertEqual(self.live.call_args.args[-1], 10)
        self.assertEqual(plan["selected"], ["example-1", "example-2"])
        self.assertEqual(plan["prior"], "a" * 64)
        self.assertEqual(plan["review"], digest(mission.PROOF.read_bytes()))
        self.assertEqual(plan["intake"], digest(encode(study_intake.prepare(**self.spec))))
        self.assertEqual(plan["cap"], 10_500_000_000)
        self.assertEqual(plan["preflight"]["max_calls"], 14)
        self.assertEqual(plan["window_sha256"], digest(encode(self.window)))
        self.assertEqual(plan["pool_sha256"], self.window["pool_sha256"])
        self.assertEqual(plan["exclusive_limit_usd"], budget_policy.LIMIT_USD)
        self.assertNotIn("sample evidence", str(plan))
        self.assertNotIn("example 1 step", str(plan))
        self.assertEqual(plan, self.cli("--name", self.name))
        sha = plan.pop("preview_sha256")
        self.assertEqual(sha, digest(encode(plan)))
        self.assertEqual(before, files())
        self.run.assert_not_called()

    def test_explicit_digest_submits_one_hardened_unit_without_registering_locally(self):
        plan = self.cli()
        self.prior.update(state="done", reviews=4, active=0)
        result = self.cli("--dispatch", plan["preview_sha256"])
        self.assertEqual(result["state"], "submitted")
        self.assertEqual(result["unit"], "math-research-pursuit-example")
        self.run.assert_called_once_with([
            "systemd-run", "--user", "--unit=math-research-pursuit-example",
            "--working-directory=" + str(self.root), "--property=RuntimeMaxSec=14400",
            "--property=UMask=0077", "--property=LimitCORE=0", "--property=NoNewPrivileges=yes",
            "--collect", "/usr/bin/python3", "-B", "-u", "-m", "tools.hypothesis_handoff",
            "--prior", plan["prior"], "--name", self.name, "--review", plan["review"],
            "--intake", plan["intake"], "--cap", "10500000000"],
            check=True, timeout=25, capture_output=True)
        (shift.LAB / ("separation-" + self.name + ".json")).write_bytes(encode("b"*64))
        self.cli("--dispatch", plan["preview_sha256"], code=1)
        self.run.assert_called_once()

    def test_no_implicit_dispatch_or_retry_on_timeout(self):
        plan = self.cli()
        for bad in ("", "1" * 63, "G" * 64, "0" * 64, plan["window_sha256"], plan["intake"]):
            self.cli("--dispatch", bad, code=1)
        self.cli("--name", "another", "--dispatch", plan["preview_sha256"], code=1)
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            dispatch.main(["--dis", plan["preview_sha256"]])
        self.run.assert_not_called()
        self.run.side_effect = subprocess.TimeoutExpired("private details", 25)
        error = self.cli("--dispatch", plan["preview_sha256"], code=1)
        self.assertNotIn("private", error)
        self.run.assert_called_once()

    def test_stale_proof_prior_intake_and_ranking_are_blocked(self):
        sha = self.cli()["preview_sha256"]
        pool = self.batch / (self.name + ".pool")
        data = parse(pool.read_bytes())
        data["ranking"][0]["reason"] += " changed"
        files = self.spec["files"]
        reordered = dict(self.spec, files=dict(reversed(files.items())))
        candidate = hypothesis_plan.DOCS / "candidates" / next(iter(files.values()))
        changed = parse(candidate.read_bytes())
        changed["gates"][0]["decision"] += " changed"
        for path, value in ((mission.PROOF, mission.PROOF.read_bytes() + b"\n"),
                            (self.pointer, encode("f"*64)), (pool, encode(data)),
                            (candidate, encode(changed)),
                            (self.descriptor, json.dumps(reordered).encode())):
            original = path.read_bytes()
            with self.subTest(path=path.name):
                path.write_bytes(value)
                self.cli("--dispatch", sha, code=1)
            path.write_bytes(original)
        self.run.assert_not_called()

    def test_shared_shift_cap_strict_invoice_limit_and_stop(self):
        sha = self.cli()["preview_sha256"]
        with patch.object(budget_policy, "LIMIT_USD", 10):
            self.cli("--dispatch", sha, code=1)
        cap = budget_policy.LIMIT_USD * 1_000_000_000
        first, second = [hypothesis_plan.DOCS / "candidates" / f for f in self.spec["files"].values()]
        raw = first.read_bytes()
        candidate = parse(raw)
        candidate["study"]["cap"] = cap - parse(second.read_bytes())["study"]["cap"]
        first.write_bytes(encode(candidate))
        self.cli(code=1)
        first.write_bytes(raw)
        original = self.allowance.read_bytes()
        for change in (dict(end=int(time.time())+30), dict(cap_nusd=10_499_999_999)):
            self.allowance.write_bytes(encode(dict(parse(original), **change)))
            self.cli(code=1)
        self.allowance.write_bytes(original)
        (shift.LAB / "STOP").touch()
        self.cli("--dispatch", sha, code=1)
        self.run.assert_not_called()

    def test_held_prior_registry_change_and_read_race_fail_closed(self):
        sha = self.cli()["preview_sha256"]
        self.prior["held"] = 1
        self.cli("--dispatch", sha, code=1)
        self.prior["held"] = 0
        with patch.object(grant.agenda, "registered", return_value=()):
            self.cli("--dispatch", sha, code=1)
        with patch.object(grant, "_check_prior", side_effect=PermissionError("blocked")):
            self.cli("--dispatch", sha, code=1)
        self.live.side_effect = lambda *args: self.pointer.write_bytes(encode("f"*64))
        self.cli("--dispatch", sha, code=1)
        self.run.assert_not_called()

    def test_source_change_during_pool_checks_and_unverified_gate_order(self):
        sha = self.cli()["preview_sha256"]
        candidate = hypothesis_plan.DOCS / "candidates" / next(iter(self.spec["files"].values()))
        original = candidate.read_bytes()
        changed = parse(original)
        changed["gates"][0]["evidence"] = "unbound"
        candidate.write_bytes(encode(changed))
        self.cli(code=1)
        candidate.write_bytes(original)
        self.live.side_effect = lambda *args: candidate.write_bytes(encode(changed))
        self.cli("--dispatch", sha, code=1)
        self.run.assert_not_called()
