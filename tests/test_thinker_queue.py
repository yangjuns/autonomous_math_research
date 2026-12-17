"""Offline selection and real candidate preflight in a throwaway workspace."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import (hypothesis_handoff, hypothesis_plan, hypothesis_status, pursuit,
                   separation_agenda, study_intake, study_preflight, thinker_queue)


def proposals(count=12):
    items, ranking = [], []
    for i in range(1, count + 1):
        lane = f"example-{i}"
        item = dict(id=lane, title=lane, evidence="sample evidence", next="review",
                    stop="sample stop", targets=["Example.target"], source_hashes=["a"*64])
        if i == 1:
            item["y"] = 8
        item["steps"] = [f"example {i} step {j}" for j in range(item.get("y", 4))]
        items.append(item)
        ranking.append(dict(id=lane, rank=i, thinker="local reviewer", reason=f"priority {i}",
                            independent=True))
    return dict(name="pursuit-x10-y4-example", x=10, y=4, version="sample", context="sample JSON",
                rationale="sample rationale", items=items[::-1], ranking=ranking[::-1])


class ThinkerQueue(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.docs = root / "docs"
        (self.docs / "candidates").mkdir(parents=True)
        (self.docs / "study-batches").mkdir()
        (self.docs / "hypothesis-policy.json").write_bytes(encode(dict(x=10, y=4, deep_y=8)))
        (self.docs / "knowledge-sources.json").write_bytes(b"[]")
        self.active = self.docs / "hypotheses.json"
        self.pending = self.docs / "hypothesis-next.json"
        self.active.write_bytes(encode(dict(name=separation_agenda.CURRENT.name)))
        self.pending.write_bytes(self.active.read_bytes())
        self.enterContext(patch.object(hypothesis_status, "PLAN", self.active))
        self.enterContext(patch.object(hypothesis_handoff, "NEXT", self.pending))
        self.enterContext(patch.object(hypothesis_handoff.mission, "PROOF", self.active))
        self.enterContext(patch.object(hypothesis_handoff.grant.study, "_stopped", return_value=False))
        self.enterContext(patch.object(hypothesis_plan, "DOCS", self.docs))
        self.enterContext(patch.object(study_preflight, "ROOT", root))
        self.enterContext(patch.object(shift, "LAB", root / ".lab"))
        self.enterContext(patch("tools.billing_review.candidate_notice", return_value=None))
        library = dict(state="ready", version="sample",
                       entries=[dict(targets=["Example.target"], sha256="a"*64)])
        self.enterContext(patch("tools.theorem_library.read", return_value=library))
        for target in ("tools.separation.activate", "tools.separation.call", "socket.create_connection"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def test_preview_and_preparation_preserve_rank_depth_and_bound_order(self):
        source = proposals()
        path = self.docs / "example.json"
        path.write_bytes(encode(source))
        previous = self.active.read_bytes()
        with redirect_stdout(StringIO()) as stream:
            thinker_queue.main([str(path)])
        preview = parse(stream.getvalue())
        self.assertEqual(preview["selected"], [f"example-{i}" for i in range(1, 11)])
        self.assertEqual(preview["questions"], 44)
        self.assertEqual(self.pending.read_bytes(), previous)
        self.assertFalse(list((self.docs / "candidates").iterdir()))
        with redirect_stdout(StringIO()) as stream:
            thinker_queue.main([str(path), "--prepare", preview["window_sha256"]])
        report = parse(stream.getvalue())
        self.assertEqual((report["questions"], report["max_calls"]), (44, 54))
        self.assertEqual(report["cap_nusd"], 40_500_000_000)
        self.assertTrue(report["preflight_only"])
        self.assertEqual(self.active.read_bytes(), previous)
        raw = self.pending.read_bytes()
        self.assertEqual(digest(raw), preview["window_sha256"])
        window = parse(raw)
        self.assertEqual(window["pool_sha256"], digest(encode(source)))
        self.assertEqual(window["review_mode"], "final")
        self.assertEqual(window["context"], "整链复审。" + source["context"])
        batch = self.docs / "study-batches"
        self.assertEqual((batch / (source["name"] + ".window")).read_bytes(), raw)
        descriptor = parse((batch / (source["name"] + ".json")).read_bytes())
        files = descriptor["files"]
        self.assertEqual(list(files), preview["selected"])
        self.assertEqual(len(list((self.docs / "candidates").iterdir())), 10)
        selected = window["items"]
        self.assertEqual(selected[0]["y"], 8)
        self.assertNotIn("y", selected[1])
        self.assertEqual(selected, list(reversed(source["items"]))[:10])
        rate = study_preflight.protocol.RATE
        totals = dict(max_calls=0, estimate_nusd=0, bound_nusd=0, cap_nusd=0)
        for item in selected:
            candidate = parse((self.docs / "candidates" / files[item["id"]]).read_bytes())
            self.assertEqual(candidate["study"]["context"], window["context"])
            self.assertEqual(candidate["study"]["questions"], item["steps"])
            self.assertEqual(len(candidate["gates"]), len(item["steps"]))
            self.assertIn(preview["window_sha256"], candidate["gates"][0]["evidence"])
            self.assertNotIn("local reviewer", str(candidate))
            lane = study_preflight.preflight(candidate)
            calls = 9 if item["id"] == "example-1" else 5
            self.assertEqual(lane["max_calls"], calls)
            self.assertEqual(lane["estimate_nusd"], calls * (1000 * rate.input_nusd + 6000 * rate.output_nusd))
            self.assertEqual(lane["bound_nusd"], calls * rate.bound)
            self.assertEqual(lane["cap_nusd"], calls * 750_000_000)
            for key in totals:
                totals[key] += lane[key]
        self.assertEqual({key: report[key] for key in totals}, totals)
        merged = study_intake.prepare(**descriptor)
        self.assertEqual(merged["lanes"], [item["id"] for item in selected for _ in item["steps"]])
        self.assertEqual(digest(encode(merged)), report["review"])
        self.assertEqual(parse((batch / (source["name"] + ".pool")).read_bytes()), source)
        args = SimpleNamespace(name=source["name"], review=digest(previous))
        self.assertEqual(hypothesis_handoff.check_inputs(args), (window, batch))

    def test_preflight_counts_distinct_lanes_only_for_final_review(self):
        source = proposals(2)
        source["context"] = "整链复审。" + source["context"]
        window = thinker_queue.shortlist(source)
        self.assertEqual(window["context"], source["context"])
        with redirect_stdout(StringIO()):
            thinker_queue.prepare(source, digest(encode(window)))
        descriptor = self.docs / "study-batches" / (source["name"] + ".json")
        merged = study_intake.prepare(**parse(descriptor.read_bytes()))
        candidate, lanes = merged["candidate"], merged["lanes"]
        self.assertEqual((merged["preflight"]["questions"], merged["preflight"]["max_calls"]), (12, 14))
        bound = study_preflight.protocol.RATE.bound
        candidate["study"]["cap"] = 14 * bound
        report = study_preflight.preflight(candidate, lanes=lanes)
        self.assertEqual(report["bound_nusd"], 14 * bound)
        candidate["study"]["cap"] -= 1
        with self.assertRaisesRegex(study_preflight.InvalidCandidate, "invalid_cap"):
            study_preflight.preflight(candidate, lanes=lanes)
        for malformed in ([], lanes[:-1], lanes + ["other"], [""] * 12, "a" * 12):
            with self.subTest(lanes=malformed), self.assertRaisesRegex(
                    study_preflight.InvalidCandidate, "invalid_lanes"):
                study_preflight.preflight(candidate, lanes=malformed)
        candidate["study"].update(context="旧版，整链复审。", cap=24 * bound)
        for ids in (None, lanes):
            legacy = study_preflight.preflight(candidate, lanes=ids)
            self.assertEqual((legacy["max_calls"], legacy["bound_nusd"]), (24, 24 * bound))

    def test_intake_checks_each_lane_before_combining_caps_and_legacy_windows(self):
        source = proposals(2)
        window = thinker_queue.shortlist(source)
        with redirect_stdout(StringIO()):
            thinker_queue.prepare(source, digest(encode(window)))
        descriptor = parse((self.docs / "study-batches" / (source["name"] + ".json")).read_bytes())
        paths = [self.docs / "candidates" / filename for filename in descriptor["files"].values()]
        deep, ordinary = [parse(path.read_bytes()) for path in paths]
        bound = study_preflight.protocol.RATE.bound
        # The combined cap covers 14 calls, but the deep lane cannot fund its own review.
        deep["study"]["cap"] = 9 * bound - 1
        ordinary["study"]["cap"] = 5 * bound + 1
        paths[0].write_bytes(encode(deep))
        paths[1].write_bytes(encode(ordinary))
        with self.assertRaisesRegex(study_preflight.InvalidCandidate, "invalid_cap"):
            study_intake.prepare(**descriptor)
        deep["study"].update(context=source["context"], cap=16 * bound)
        paths[0].write_bytes(encode(deep))
        with self.assertRaisesRegex(study_preflight.InvalidCandidate, "context_mismatch"):
            study_intake.prepare(**descriptor)
        ordinary["study"].update(context=source["context"], cap=8 * bound)
        paths[1].write_bytes(encode(ordinary))
        legacy = study_intake.prepare(**descriptor)["preflight"]
        self.assertEqual((legacy["max_calls"], legacy["bound_nusd"]), (24, 24 * bound))

    def test_new_limits_are_enforced_even_if_pool_window_and_digests_agree(self):
        batch = self.docs / "study-batches"
        for depth in (1, 2, 3, 5, 6, 7, 9):
            source = proposals(1)
            name = source["name"] + f"-invalid-{depth}"
            source["name"] = name
            window = thinker_queue.shortlist(source)
            source["items"][0].update(y=depth, steps=[f"planned step {i}" for i in range(depth)])
            # A single rank-1 item gives the same ordered selection. Recompute
            # the pool hash too, so a stale digest cannot explain the rejection.
            pool = encode(source)
            raw = encode(dict(window, items=source["items"], pool_sha256=digest(pool)))
            (batch / (name + ".pool")).write_bytes(pool)
            (batch / (name + ".window")).write_bytes(raw)
            self.pending.write_bytes(raw)
            args = SimpleNamespace(name=name, review=digest(self.active.read_bytes()))
            with self.subTest(depth=depth, stage="shortlist"), self.assertRaises(ValueError):
                thinker_queue.shortlist(source)
            with self.subTest(depth=depth, stage="prepare"), self.assertRaises(ValueError):
                hypothesis_plan.prepare(self.pending)
            with self.subTest(depth=depth, stage="handoff"):
                with self.assertRaises((ValueError, PermissionError)):
                    hypothesis_handoff.check_inputs(args)
            self.assertEqual(self.pending.read_bytes(), raw)
            self.assertEqual((batch / (name + ".window")).read_bytes(), raw)
        self.assertFalse(list((self.docs / "candidates").iterdir()))

    def test_depth_neither_creates_questions_nor_discards_supplied_ones(self):
        for limit, count in ((None, 3), (None, 5), (None, 8), (4, 8), (8, 4), (8, 7), (8, 9)):
            source = proposals(1)
            lane = source["items"][0]
            if limit is None:
                del lane["y"]
            else:
                lane["y"] = limit
            lane["steps"] = [f"reviewed step {i}" for i in range(count)]
            before = encode(source)
            with self.subTest(limit=limit, count=count), self.assertRaises(ValueError):
                thinker_queue.shortlist(source)
            self.assertEqual(encode(source), before)
        self.assertEqual(self.pending.read_bytes(), self.active.read_bytes())
        self.assertFalse(list((self.docs / "candidates").iterdir()))
        self.assertFalse(list((self.docs / "study-batches").iterdir()))

    def test_new_depth_cannot_overwrite_an_existing_historical_window(self):
        source = proposals(1)
        window = thinker_queue.shortlist(source)
        historical = deepcopy(source)
        lane = historical["items"][0]
        lane.update(y=2, steps=lane["steps"][:2])
        raw = encode(dict(historical, pool_sha256=digest(encode(historical))))
        frozen = self.docs / "study-batches" / (source["name"] + ".window")
        frozen.write_bytes(raw)
        # Historical records remain readable under the original two-step limit.
        _, steps, _ = hypothesis_status._metadata(frozen.read_bytes())
        self.assertEqual(steps[lane["id"]], lane["steps"])
        active = self.active.read_bytes()
        with self.assertRaisesRegex(ValueError, "already exists"):
            thinker_queue.prepare(source, digest(encode(window)))
        self.assertEqual(frozen.read_bytes(), raw)
        self.assertEqual(self.active.read_bytes(), active)
        self.assertEqual(self.pending.read_bytes(), active)
        self.assertEqual(list(frozen.parent.iterdir()), [frozen])
        self.assertFalse(list((self.docs / "candidates").iterdir()))

    def test_handoff_rechecks_ranking_even_with_matching_window_and_registered_flag(self):
        source = proposals(11)
        window = thinker_queue.shortlist(source)
        batch = self.docs / "study-batches"
        name = source["name"]
        pool = batch / (name + ".pool")
        args = SimpleNamespace(name=name, review=digest(self.active.read_bytes()), registered=True)
        registered = SimpleNamespace(name=name, manifest="a" * 64)

        def freeze(plan):
            self.pending.write_bytes(encode(plan))
            (batch / (name + ".window")).write_bytes(encode(plan))

        freeze(window)
        with self.assertRaises(ValueError):
            hypothesis_handoff.check_inputs(args)
        pool.write_bytes(encode(source))
        hypothesis_handoff.check_inputs(args, registered=registered)
        for change in (
            lambda p: p.pop("ranking"), lambda p: p.pop("pool_sha256"),
            lambda p: p.pop("review_mode"), lambda p: p.update(context=source["context"]),
            lambda p: p.update(pool_sha256="0" * 64),
            lambda p: p["ranking"][0].update(rank=True),
            lambda p: p["ranking"][0].update(independent=False),
            lambda p: p["ranking"][-1].update(rank=11),
            lambda p: p["ranking"].reverse(), lambda p: p["items"].reverse(),
            lambda p: p["items"].append(source["items"][0]),
            # A legal four-step lane still cannot replace the ranked eight-step lane.
            lambda p: p["items"][0].update(y=4, steps=p["items"][0]["steps"][:4]),
        ):
            plan = deepcopy(window)
            change(plan)
            freeze(plan)
            for head in (None, registered):
                with self.assertRaises(ValueError):
                    hypothesis_handoff.check_inputs(args, registered=head)
        freeze(window)
        source["ranking"][0]["reason"] = "changed outside the shortlist"
        pool.write_bytes(encode(source))
        with self.assertRaises(ValueError):
            hypothesis_handoff.check_inputs(args)

    def test_only_registered_cutover_manifest_keeps_legacy_selection(self):
        plan = proposals(1)
        del plan["ranking"]
        raw = encode(plan)
        self.pending.write_bytes(raw)
        (self.docs / "study-batches" / (plan["name"] + ".window")).write_bytes(raw)
        args = SimpleNamespace(name=plan["name"], review=digest(self.active.read_bytes()))
        head = SimpleNamespace(name=plan["name"], manifest=hypothesis_handoff.LAST_UNRANKED)
        with self.assertRaises(ValueError):
            hypothesis_handoff.check_inputs(args)
        self.assertEqual(hypothesis_handoff.check_inputs(args, registered=head)[0], plan)
        head.manifest = "b" * 64
        with self.assertRaises(ValueError):
            hypothesis_handoff.check_inputs(args, registered=head)

    def test_no_backfill_from_unselected_and_no_minimum_batch_size(self):
        source = proposals()
        for row in source["ranking"]:
            row["independent"] = row["rank"] >= 10
        window = thinker_queue.shortlist(source)
        self.assertEqual([item["id"] for item in window["items"]], ["example-10"])
        source["ranking"] = source["ranking"][:2]
        with self.assertRaisesRegex(ValueError, "no eligible"):
            thinker_queue.shortlist(source)

    def test_legacy_dispatcher_can_refill_one_seat_only_from_selected_lanes(self):
        source = proposals()
        source["ranking"] = [row for row in source["ranking"] if row["rank"] in (1, 2, 11)]
        window = thinker_queue.shortlist(source)
        indices, calls = {}, []
        for item in window["items"]:
            start = sum(map(len, indices.values()))
            indices[item["id"]] = range(start, start + len(item["steps"]))

        def submit(index, stage):
            calls.append((index, stage))
            # Separate rejection receipts stop both lanes before their limits.
            return "rejected" if (index, stage) in ((0, "draft"), (9, "audit")) else "done"

        self.assertEqual(pursuit.run(indices, 1, submit), 0)
        self.assertEqual(calls, [(0, "draft"), (8, "draft"), (8, "audit"),
                                 (9, "draft"), (9, "audit")])

    def test_reject_ambiguous_stale_and_historical_selections(self):
        for edit in (dict(rank=True), dict(rank=0), dict(rank=2), dict(id="missing"),
                     dict(id="example-2"), dict(independent=1), dict(thinker=" "), dict(reason="")):
            source = proposals(2)
            source["ranking"][-1].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                thinker_queue.shortlist(source)
        source = proposals(1)
        expected = digest(encode(thinker_queue.shortlist(source)))
        source["items"][0]["steps"][0] += " changed"
        with self.assertRaisesRegex(ValueError, "changed"):
            thinker_queue.prepare(source, expected)
        source["name"] = separation_agenda.CURRENT.name
        with self.assertRaisesRegex(ValueError, "previously"):
            thinker_queue.shortlist(source)

    def test_pending_selection_is_protected_and_failed_preflight_restores_next(self):
        source = proposals(1)
        source["items"][0]["steps"][0] = separation_agenda.CURRENT.questions[0]
        expected = digest(encode(thinker_queue.shortlist(source)))
        with self.assertRaisesRegex(ValueError, "historical_question"):
            thinker_queue.prepare(source, expected)
        self.assertEqual(self.pending.read_bytes(), self.active.read_bytes())
        self.pending.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "pending"):
            thinker_queue.prepare(source, expected)
        self.assertEqual(self.pending.read_bytes(), b"{}")

    def test_failed_second_candidate_allows_corrected_retry_with_same_name(self):
        source = proposals(2)
        second = source["items"][0]
        second["steps"][0] = separation_agenda.CURRENT.questions[0]
        failed = digest(encode(thinker_queue.shortlist(source)))
        with self.assertRaisesRegex(ValueError, "historical_question"):
            thinker_queue.prepare(source, failed)
        self.assertEqual(self.pending.read_bytes(), self.active.read_bytes())
        self.assertFalse(list((self.docs / "candidates").iterdir()))
        second["steps"][0] = "corrected second lane"
        corrected = digest(encode(thinker_queue.shortlist(source)))
        with redirect_stdout(StringIO()) as stream:
            thinker_queue.prepare(source, corrected)
        self.assertEqual(parse(stream.getvalue())["questions"], 12)
        self.assertEqual(digest(self.pending.read_bytes()), corrected)
        self.assertEqual(len(list((self.docs / "candidates").iterdir())), 2)

    def test_rollback_preserves_preexisting_and_changed_outputs(self):
        source = proposals(2)
        expected = digest(encode(thinker_queue.shortlist(source)))
        first = self.docs / "candidates" / (source["name"] + "-example-1.json")
        second = self.docs / "candidates" / (source["name"] + "-example-2.json")
        with redirect_stdout(StringIO()):
            thinker_queue.prepare(source, expected)
        original = first.read_bytes()
        second.unlink()

        def edit_then_fail(**kwargs):
            second.write_bytes(b"edited while preparing")
            raise ValueError("injected failure")

        with patch("tools.study_intake.prepare", side_effect=edit_then_fail):
            with self.assertRaisesRegex(ValueError, "injected failure"):
                thinker_queue.prepare(source, expected)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(second.read_bytes(), b"edited while preparing")

    def test_failure_after_descriptor_creation_removes_all_new_outputs(self):
        source = proposals(1)
        expected = digest(encode(thinker_queue.shortlist(source)))
        with patch("tools.hypothesis_plan.print", side_effect=BrokenPipeError):
            with self.assertRaises(BrokenPipeError):
                thinker_queue.prepare(source, expected)
        for folder in ("candidates", "study-batches"):
            self.assertFalse(list((self.docs / folder).iterdir()))
        self.assertEqual(self.pending.read_bytes(), self.active.read_bytes())
