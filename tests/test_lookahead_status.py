"""Local synthetic VM plans and progress packets. No external access."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cloud_trial
from tools import capacity_review, experiment_status, lookahead_status as status


def ident(i):
    return f"{i + 1:064x}"


def running(i, seat, start=140, progress=175):
    return dict(id=ident(i), seat=seat, start=start, progress=progress, steps=77)


def ended(i, seat, start, end, state="exhausted"):
    return dict(id=ident(i), seat=seat, start=start, end=end, state=state, steps=155)


class LookaheadStatus(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(cloud_trial, "_instance", side_effect=AssertionError("local only")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("no network")))
        self.lease = dict(verification=True, minutes=2, script="private-script")
        self.key = cloud_trial.digest(cloud_trial.encode(self.lease))
        self.folder = self.root / self.key
        self.run = self.folder / "lookahead"
        self.run.mkdir(parents=True)
        self.job = dict(key=self.key, decision="approved", state="running",
                        started=100, expires=220, instance_id="private-instance")
        labels = ("行选择 1-2", "区间 · 2", "边界", "行选择 1-2", "区间 · 2", "边界")
        self.plan = dict(key=self.key, instance=self.job["instance_id"], start=110, expires=220,
                         run="a" * 64, seats=10, tasks=[dict(id=ident(i), label=label)
                                                      for i, label in enumerate(labels)])
        self.packet = dict(run=self.plan["run"], at=180, peak=2, replenished=3, drained=False,
                           active=[running(3, 1, 130), running(4, 0, 140, 165)],
                           ended=[ended(0, 0, 111, 125, "witness"), ended(1, 1, 115, 130),
                                  ended(2, 0, 125, 140, "failed")])
        self.pointer = self.root / "verification30.json"
        cloud_trial.save(self.pointer, self.key)
        cloud_trial.save(self.folder / "plan.json", self.lease)
        cloud_trial.save(self.folder / "job.json", self.job)
        cloud_trial.save(self.run / "plan.json", self.plan)
        cloud_trial.save(self.run / "live.json", self.packet)

    def test_replay_matches_disk_and_redacts_private_evidence(self):
        self.packet["active"][0].update(label="private-label", prompt="private-question")
        self.packet["ended"][0]["evidence"] = "private-witness"
        cloud_trial.save(self.run / "live.json", self.packet)
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        packet = deepcopy(self.packet)
        report, agents = status.read(self.root, 200)
        self.assertEqual((report, agents), status.read_validated(self.plan, packet, 200))
        self.assertEqual(packet, self.packet)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.json")})
        self.assertEqual(report, dict(
            kind="lookahead", seats=10, live=True, at=180, expires=220, tasks=6, active=2,
            tracks=2, sources=3, queued=1, delivered=2, refilled=3, peak=2, checked=0, failed=1,
            found=1, exhausted=1, drained=False,
            queue=dict(published=6, ready=1, busy=2, reviewing=0, dead=0, retries=0, remaining=0,
                       batches=1, review_slots=0, producer_at=180)))
        self.assertEqual(len({a["id"] for a in agents}), 2)
        for agent in agents:
            self.assertRegex(agent["id"], "^[0-9a-f]{8}$")
            self.assertEqual((agent["location"], agent["role"], agent["department"], agent["work"]),
                             ("cloud_vm", "子 Agent", "效率部", "research"))
            self.assertEqual((agent["model"], agent["state"], agent["end"]), ("组合反例搜索程序", "running", None))
            self.assertIn("77 步", agent["task"])
        self.assertIn("行选择 1-2", agents[0]["task"])
        self.assertEqual(agents[0]["events"][0][0], 175)
        for secret in ("private", "Lean", "模型", self.key, self.plan["run"], ident(3)):
            self.assertNotIn(secret, str((report, agents)))

    def test_ten_progress_reports_and_stale_individual_seats(self):
        plan = dict(self.plan, tasks=[dict(id=ident(i), label=f"方向 {i}") for i in range(12)])
        packet = dict(self.packet, active=[running(i, i, progress=165) for i in range(10)],
                      ended=[], peak=10, replenished=0)
        report, agents = status.read_validated(plan, packet, 200)
        self.assertEqual((len(agents), report["peak"], report["queued"]), (10, 10, 2))
        self.assertNotIn("concurrency", report)
        packet["active"][0]["progress"] = 164
        report, agents = status.read_validated(plan, packet, 200)
        self.assertEqual((len(agents), report["active"], report["queue"]["busy"]), (9, 9, 10))
        self.assertEqual(status.read_validated(plan, packet, 201)[1], [])

    def test_stale_packet_or_lease_keeps_no_live_seats(self):
        for now in (216, 220, 500):
            report, agents = status.read(self.root, now)
            self.assertFalse(report["live"])
            self.assertEqual((report["active"], report["tracks"], agents), (0, 0, []))
        newer = dict(self.packet, at=219, active=[dict(a, progress=219) for a in self.packet["active"]])
        report, agents = status.read_validated(self.plan, newer, 220)
        self.assertFalse(report["live"])
        self.assertEqual(agents, [])

    def test_drained_history_replays_peak_and_all_seat_handoffs(self):
        history = self.packet["ended"] + [ended(3, 1, 130, 151), ended(4, 0, 140, 147), ended(5, 0, 147, 179)]
        packet = dict(self.packet, active=[], ended=history[::-1], drained=True, replenished=4)
        report, agents = status.read_validated(self.plan, packet, 200)
        self.assertEqual((agents, report["live"], report["drained"]), ([], False, True))
        self.assertEqual((report["refilled"], report["peak"], report["queued"]), (4, 2, 0))
        self.assertEqual((report["delivered"], report["failed"], report["checked"]), (5, 1, 0))
        self.assertEqual(report["concurrency"], dict(elapsed_seconds=68, average=104 / 68, full_seconds=0))

    def test_concurrency_includes_idle_gaps_and_accumulates_only_ten_seat_intervals(self):
        plan = dict(self.plan, tasks=[dict(id=ident(i), label=f"方向 {i}") for i in range(12)])
        history = [ended(i, i, 120.125, 124.125) for i in range(9)]
        # The tenth seat changes tasks at 122.125. All seats are idle from
        # 124.125 to 127.75, then a final task runs to its stopping limit.
        history += [ended(9, 9, 121, 122.125), ended(10, 9, 122.125, 123.25),
                    ended(11, 2, 127.75, 130.5, "failed")]
        packet = dict(self.packet, active=[], ended=history[::-1], peak=10, replenished=2, drained=True,
                      concurrency=dict(elapsed_seconds=99, average=10, full_seconds=99))
        cloud_trial.save(self.run / "plan.json", plan)
        cloud_trial.save(self.run / "live.json", packet)
        report, _ = status.read(self.root, 200)
        self.assertEqual(report["concurrency"],
                         dict(elapsed_seconds=10.375, average=(9 * 4 + 2.25 + 2.75) / 10.375,
                              full_seconds=2.25))
        # Even a quiet queue between tasks has no final measurement.
        packet.update(drained=False, ended=history[:-1], replenished=1)
        self.assertNotIn("concurrency", status.read_validated(plan, packet, 200)[0])

    def test_public_identity_is_specific_to_a_task_and_run(self):
        packet = dict(self.packet, ended=[], active=[running(0, 0)], peak=1, replenished=0)

        def identity(plan, row):
            _, agents = status.read_validated(plan, dict(packet, run=plan["run"], active=[row]), 200)
            return agents[0]["id"]

        ident_a = identity(self.plan, running(0, 0))
        self.assertEqual(ident_a, identity(self.plan, running(0, 9)))
        self.assertNotEqual(ident_a, identity(self.plan, running(1, 0)))
        self.assertNotEqual(ident_a, identity(dict(self.plan, run="b" * 64), running(0, 0)))

    def test_invalid_packets_fail_closed_for_both_consumers(self):
        for bad in (dict(run="b" * 64), dict(at=201), dict(at=109), dict(at=True), dict(drained=True),
                    dict(drained=1), dict(active={}), dict(ended=None), dict(replenished=4),
                    dict(peak=3), dict(peak=True), dict(seats=9), dict(instance="wrong")):
            with self.subTest(change=bad):
                packet = dict(self.packet, **bad)
                with self.assertRaises(ValueError):
                    status.read_validated(self.plan, packet, 200)
                cloud_trial.save(self.run / "live.json", packet)
                self.assertEqual(status.read(self.root, 200), (None, []))

    def test_one_task_per_id_and_one_nonoverlapping_interval_per_seat(self):
        for name, changes in (
                ("active", [dict(seat=0), dict(seat=True), dict(seat=10), dict(id=ident(4)),
                            dict(id=ident(9)), dict(id=ident(1)), dict(state="done"), dict(end=172),
                            dict(steps=0), dict(steps=True), dict(progress=181), dict(progress=129),
                            dict(progress=False), dict(start=129), dict(run="f" * 64)]),
                ("ended", [dict(end=126), dict(end=111), dict(end=181), dict(start=109), dict(state="verified"),
                           dict(id=ident(1)), dict(seat=-1), dict(steps=0), dict(steps=1.0)])):
            for change in changes:
                with self.subTest(name=name, change=change):
                    packet = deepcopy(self.packet)
                    packet[name][0].update(change)
                    with self.assertRaises(ValueError):
                        status.read_validated(self.plan, packet, 200)

    def test_untrusted_plan_or_label_cannot_supply_agents(self):
        for invalid in (dict(label="<script>"), dict(label="题\n目"), dict(label=" "), dict(label="字" * 41),
                        dict(id=ident(0)), dict(id="not-an-id")):
            with self.subTest(change=invalid):
                plan = deepcopy(self.plan)
                plan["tasks"][3].update(invalid)
                with self.assertRaises(ValueError):
                    status.read_validated(plan, self.packet, 200)

    def test_only_absence_of_a_plan_permits_fallback(self):
        cloud_trial.save(self.folder / "proof-live.json", self.packet)
        live, plan = self.run / "live.json", self.run / "plan.json"
        live.unlink()
        self.assertEqual(status.read(self.root, 200), (None, []))
        live.symlink_to(self.folder / "proof-live.json")
        self.assertEqual(status.read(self.root, 200), (None, []))
        cloud_trial.save(self.pointer, "c" * 64)
        self.assertEqual(status.read(self.root, 200), (None, []))
        self.pointer.unlink()
        self.assertEqual(status.read(self.root, 200), (None, []))
        plan.unlink()
        self.assertIsNone(status.read(self.root, 200))
        cloud_trial.save(self.pointer, self.key)
        self.assertIsNone(status.read(self.root, 200))
        plan.symlink_to(self.run / "nonexistent")
        self.assertEqual(status.read(self.root, 200), (None, []))

    def test_deployment_masks_legacy_seats_even_before_the_first_packet(self):
        old = dict(run="b" * 64, instance=self.job["instance_id"], start=110, expires=220)
        legacy = dict(run=old["run"], at=180, seats=12, tasks=1, sources=1, pending=0, drained=False,
                      active=[dict(running(0, 0), group="previous", lemma="previous")],
                      peak=1, refilled=0, checked=0, found=0, exhausted=0, failed=0)
        cloud_trial.save(self.folder / "proof-pool.json", old)
        cloud_trial.save(self.folder / "proof-live.json", legacy)
        summary = experiment_status.summary(self.root, 200)
        self.assertEqual(summary["kind"], "lookahead")
        self.assertEqual(len(experiment_status.sessions(self.root, 200)), 2)
        self.assertEqual(capacity_review.assess(200, None, {"plans": 0}, summary)["reason"], "vm_dispatch")
        (self.run / "live.json").unlink()
        self.assertIsNone(experiment_status.summary(self.root, 200))
        self.assertEqual(experiment_status.sessions(self.root, 200), [])
        (self.run / "plan.json").unlink()
        self.assertEqual(len(experiment_status.sessions(self.root, 200)), 1)

    def test_late_stop_while_reading_does_not_leave_live_agents(self):
        verify = status.read_validated

        def stop(*args):
            result = verify(*args)
            cloud_trial.save(self.folder / "job.json", dict(self.job, state="finished"))
            return result

        with patch.object(status, "read_validated", side_effect=stop):
            self.assertEqual(status.read(self.root, 200), (None, []))

    def test_deployed_plan_digest_and_typed_results_are_rechecked_on_disk(self):
        plan = dict(self.plan, source="b" * 64, limit=200, incremental_nusd=0)
        plan.pop("run")
        plan["run"] = cloud_trial.digest(cloud_trial.encode(plan))
        packet = dict(self.packet, run=plan["run"])
        for row in packet["ended"]:
            row.update(split=50, strategy=row["state"] == "exhausted", adversary=row["state"] == "witness",
                       reason="states" if row["state"] == "failed" else None)
        cloud_trial.save(self.run / "plan.json", plan)
        cloud_trial.save(self.run / "live.json", packet)
        report, agents = status.read(self.root, 200)
        self.assertEqual((len(agents), report["found"], report["checked"]), (2, 1, 0))
        for altered in (dict(plan, start=109), dict(plan, source="f" * 64)):
            cloud_trial.save(self.run / "plan.json", altered)
            self.assertEqual(status.read(self.root, 200), (None, []))
        cloud_trial.save(self.run / "plan.json", plan)
        for key, change in (("ended", dict(strategy=True)), ("active", dict(steps=202))):
            altered = deepcopy(packet)
            altered[key][0].update(change)
            cloud_trial.save(self.run / "live.json", altered)
            self.assertEqual(status.read(self.root, 200), (None, []))
        plan.pop("run")
        plan["incremental_nusd"] = 1
        plan["run"] = cloud_trial.digest(cloud_trial.encode(plan))
        cloud_trial.save(self.run / "plan.json", plan)
        cloud_trial.save(self.run / "live.json", dict(packet, run=plan["run"]))
        self.assertEqual(status.read(self.root, 200), (None, []))

    def test_vm_approval_instance_and_original_lease_are_required(self):
        for path, original, changes in (
                (self.folder / "job.json", self.job,
                 [dict(decision="pending"), dict(state="finished"), dict(instance_id="old"),
                  dict(key="a" * 64), dict(started=111), dict(expires=221)]),
                (self.run / "plan.json", self.plan,
                 [dict(key="f" * 64), dict(run="not-hex"), dict(instance="other"), dict(seats=9),
                  dict(start=99), dict(expires=221), dict(tasks=[])])):
            for change in changes:
                with self.subTest(change=change):
                    cloud_trial.save(path, dict(original, **change))
                    self.assertEqual(status.read(self.root, 200), (None, []))
            cloud_trial.save(path, original)
        cloud_trial.save(self.folder / "job.json", dict(self.job, expires=221))
        cloud_trial.save(self.run / "plan.json", dict(self.plan, expires=221))
        self.assertEqual(status.read(self.root, 200), (None, []))
        cloud_trial.save(self.folder / "job.json", self.job)
        cloud_trial.save(self.run / "plan.json", self.plan)
        cloud_trial.save(self.folder / "plan.json", dict(self.lease, script="tampered"))
        self.assertEqual(status.read(self.root, 200), (None, []))
