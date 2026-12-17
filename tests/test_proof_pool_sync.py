"""Independent, in-memory telemetry fixtures. No source discovery, compiler or VM."""

from hashlib import sha256
import unittest
from unittest.mock import patch

from tools import proof_pool_sync as sync


RUN = "a" * 64
OTHER = "b" * 64


def task(i):
    group = "alpha" if i % 2 else "beta"
    lemma = f"fixture_{i}"
    rel = f"{group}/Fixture.lean"
    statement = f"theorem {lemma} : True :="
    ident = sha256(f"{rel}\n{statement}".encode()).hexdigest()
    return dict(id=ident, group=group, lemma=lemma, rel=rel, statement=statement,
                prefix=statement, original="by trivial")


def receipt(i, seat, start, end=None, state="exhausted"):
    item = task(i)
    row = dict(id=item["id"], seat=seat, start=start, steps=1, method="normalize")
    if end is None:
        row.update(state="search", run=RUN, progress=start + 1,
                   group=item["group"], lemma=item["lemma"])
    else:
        row.update(state=state, end=end)
        if state in ("verified", "candidate", "rejected"):
            # Compute the expected digest independently of worker.candidate and worker.ident.
            text = item["prefix"] + " by\n  simp_all\n#print axioms " + item["lemma"] + "\n"
            row["proof"] = sha256(text.encode()).hexdigest()
            if state != "candidate":
                row["reviewed"] = end + 1
    return row


class ProofPoolSync(unittest.TestCase):
    def setUp(self):
        for module, name in ((sync.vm, "_instance"), (sync.vm, "read"),
                             (sync.worker, "discover"), (sync.worker, "compile_lean")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError("not offline")))
        self.jobs = [task(i) for i in range(7)]
        self.plan = dict(run=RUN, start=100, expires=200, seats=12, count=len(self.jobs))

    def verify(self, *, ended=(), active=(), **changes):
        packet = dict(run=RUN, at=180, drained=False, peak=12,
                      pending=len(self.jobs) - len(ended) - len(active),
                      ended=list(ended), active=list(active))
        return sync.verify(dict(packet, **changes), self.plan, self.jobs, 180)

    def test_recompute_overlap_and_refills_across_different_tasks(self):
        # Half-open intervals permit an immediate handoff at 120 and 165.
        # Three seats overlap only from 135 to 140. The reported peak of 12 is ignored.
        ended = [receipt(5, 2, 135, 145), receipt(1, 0, 120, 140),
                 receipt(3, 1, 112, 165), receipt(0, 0, 110, 120)]
        active = [receipt(4, 1, 165), receipt(2, 0, 150)]
        result = self.verify(ended=ended, active=active)
        self.assertEqual((result["peak"], result["refilled"]), (3, 3))
        self.assertEqual((result["tasks"], result["sources"], result["pending"]), (7, 2, 1))
        self.assertEqual((result["exhausted"], result["checked"], result["failed"]), (4, 0, 0))
        self.assertCountEqual([r["id"] for r in result["active"]], [r["id"] for r in active])

    def test_reject_repeated_tasks_and_concurrent_use_of_one_seat(self):
        first = receipt(0, 0, 110, 130)
        for ended, active in (
            ([first, receipt(0, 1, 140, 150)], []),
            ([first], [receipt(0, 1, 150)]),
            ([first, receipt(1, 0, 129, 149)], []),
            ([first, receipt(1, 0, 120, 120)], []),
            ([first], [receipt(1, 0, 125)]),
            ([], [receipt(1, 1, 150), receipt(2, 1, 160)]),
            ([], [receipt(1, 0, 150), receipt(1, 2, 160)]),
        ):
            with self.subTest(ended=ended, active=active), self.assertRaises(ValueError):
                self.verify(ended=ended, active=active)

    def test_snapshot_and_all_receipts_must_belong_to_the_same_lease(self):
        active = receipt(1, 1, 150)
        done = receipt(0, 0, 110, 130, "verified")
        for change in (
            dict(run=OTHER), dict(at=99), dict(at=184),
            dict(active=[dict(active, run=OTHER)]), dict(ended=[dict(done, run=OTHER)]),
            dict(active=[dict(active, start=99)]), dict(ended=[dict(done, start=99)]),
            dict(active=[dict(active, progress=181)]), dict(active=[dict(active, progress=149)]),
            dict(ended=[dict(done, end=181, reviewed=181)]),
            dict(ended=[dict(done, reviewed=129)]), dict(ended=[dict(done, reviewed=181)]),
            dict(ended=[dict(done, state="rejected", reviewed=181)]),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.verify(**change)
        self.plan["expires"] = 179
        with self.assertRaises(ValueError):
            self.verify(ended=[done])

    def test_failures_before_the_first_step_do_not_claim_a_seat_or_delivery(self):
        row = dict(receipt(1, 0, 110, 120), steps=0)
        with self.assertRaises(ValueError):
            self.verify(ended=[row])
        failures = [dict(row, state="failed"),
                    dict(receipt(2, 0, 130, 140), state="interrupted", steps=0)]
        result = self.verify(ended=failures)
        self.assertEqual((result["peak"], result["refilled"], result["failed"]), (0, 0, 2))
        self.assertEqual((result["checked"], result["found"], result["exhausted"]), (0, 0, 0))

    def test_only_rechecked_proofs_enter_verified_receipts(self):
        rows = [receipt(i, i, 110, 130, state)
                for i, state in enumerate(("verified", "candidate", "rejected"))]
        result = self.verify(ended=rows)
        self.assertEqual((result["checked"], result["found"], result["failed"]), (1, 2, 1))
        checked, = result["recent"]
        self.assertEqual((checked["id"], checked["sha256"]), (rows[0]["id"], rows[0]["proof"]))
        for row in rows:
            for bad in (dict(proof="0" * 64), dict(proof=receipt(6, 0, 110, 130, "verified")["proof"]),
                        dict(steps=0)):
                with self.subTest(state=row["state"], bad=bad), self.assertRaises(ValueError):
                    self.verify(ended=[dict(row, **bad)])

    def test_active_rows_require_known_identity_and_real_steps(self):
        row = receipt(1, 1, 140)
        for bad in (dict(id=OTHER), dict(seat=12), dict(seat=True), dict(group="other"),
                    dict(lemma="other"), dict(steps=False), dict(steps=0), dict(method="other")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.verify(active=[dict(row, **bad)])

    def test_drained_requires_a_receipt_for_every_task(self):
        rows = [receipt(i, i, 110, 130) for i in range(len(self.jobs))]
        result = self.verify(ended=rows, drained=True)
        self.assertTrue(result["drained"])
        self.assertEqual((result["peak"], result["refilled"], result["exhausted"]), (7, 0, 7))
        with self.assertRaises(ValueError):
            self.verify(ended=rows[:-1], drained=True)
        with self.assertRaises(ValueError):
            self.verify(ended=rows[:-1], active=[receipt(6, 6, 140)], drained=True)
