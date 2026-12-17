"""Offline editorial intake against real temporary controller and settlement ledgers."""
from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import funding
from lab import mission, shift
from lab.store import encode
from tests.test_pool_billing import DESIGN, DRAFT, FINAL, SCREEN, SEED, UNKNOWN
from tools import paper_impact as paper, pool_billing as billing, pool_topics as topics
from tools import publication_queue, research_pools, theorem_library, lean_knowledge, pool_papers


class PoolPapers(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.lab = root / ".lab"
        self.lab.mkdir()
        docs = root / "docs"
        docs.mkdir()
        self.enterContext(patch.multiple(paper, ROOT=root, DOCS=docs))
        self.enterContext(patch.object(shift, 'LAB', self.lab))
        self.enterContext(patch.object(mission, "PROOF", root / "proof.json"))
        self.enterContext(patch.object(theorem_library, "read", return_value=dict(state='ready', entries=[])))
        self.enterContext(patch.object(paper, "lean_items", return_value=[]))
        self.enterContext(patch.object(paper, "successors", return_value={}))
        self.enterContext(patch.object(paper, "study_items", return_value=[]))
        self.study = SimpleNamespace(name="fixture", questions=())
        funding.save(docs / "paper-baseline.json", dict(before=self.study.name, existing_lean=[]))
        funding.save(docs / "paper-profiles.json", {})
        now = int(time.time())
        funding.save(self.lab / "shift-budget.json",
                     dict(start=now-1, end=now+15000, claims={}, cap_nusd=20_000_000_000))
        funding.save(mission.PROOF, dict(proof_plans={}, reviews=[dict(verified={}, at="cut")]))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))

    def record(self, *replies):
        controller = research_pools.Scheduler(research_pools.home(), billing, topics)
        self.addCleanup(controller.close)
        self.sql = controller.sql
        with patch.object(topics, "seed", side_effect=lambda i,*a,**kw: SEED if i == 0 else None), \
                patch.object(topics, "_historical", return_value=set()), \
                patch.object(billing.astra_access, "read_key", return_value="dummy-secret"), \
                patch.object(billing.transport, "_request") as send:
            for reply in replies:
                send.return_value = (dict(model=billing.RATE.model, usage=dict(cost_nusd=8000,
                    input_tokens=1, output_tokens=0, cached_tokens=0, cache_write_tokens=0),
                    text=encode(reply).decode()), 8000, False)
                controller.tick()
                self.assertFalse(wait(controller.pending,timeout=4).not_done)
                controller.harvest()
            self.assertEqual(send.call_count,len(replies))

    def scan(self, previous=None):
        with patch.object(billing.astra_access, "read_key", side_effect=AssertionError), \
                patch.object(billing, "call", side_effect=AssertionError), \
                patch.object(billing, "activate", side_effect=AssertionError), \
                patch.object(funding, "save", side_effect=AssertionError):
            return paper.scan([self.study], previous)

    def result(self, **changes):
        item = dict(uid="a"*64, origin="lab", kind="lean_theorem", evidence="b"*64,
                    verified_at=100.0, source_sha256="c"*64, goal="Private statement",
                    claim="Proved: A", scope=dict(goal="P vs NP", stop="Boundary"))
        return dict(item, **changes)

    def lookup(self, *items):
        return self.enterContext(patch.object(lean_knowledge, "search", return_value=dict(
            trust="lean_verified", items=list(items), incomplete=[])))

    def test_raw_stage_six_has_no_paper_path(self):
        self.assertFalse(self.scan()["items"])
        self.assertFalse(research_pools.home().exists())
        self.record(DESIGN, SCREEN, UNKNOWN, DRAFT, FINAL)
        uid, = self.sql("SELECT uid FROM pool_jobs").fetchone()
        packet = pool_papers.dossier(uid)
        self.assertEqual([r["answer"] for r in packet["research"]], [UNKNOWN, DRAFT])
        self.assertEqual(packet["review"]["answer"],FINAL)
        with patch.object(pool_papers, "collect", side_effect=AssertionError):
            self.assertFalse(self.scan()["items"])
        self.sql("DELETE FROM pool_calls WHERE operation_stage='research1'")
        with self.assertRaises(ValueError):
            pool_papers.dossier(uid)

    def test_corrupt_paid_object_blocks_dossier(self):
        self.record(DESIGN, SCREEN, DRAFT, FINAL)
        uid,key = self.sql("SELECT uid,grant_key FROM pool_jobs").fetchone()
        self.assertFalse(self.scan()["items"])
        ledger = billing._Reader(self.lab / "funding" / key / "trial")
        try:
            op = pool_papers.dossier(uid)["review"]["operation"]
            output = ledger.sql("SELECT result FROM model_calls WHERE id=?", (op,)).fetchone()[0]
            (ledger.objects / output).write_bytes(b"{}")
        finally:
            ledger.db.close()
        with self.assertRaises(RuntimeError):
            pool_papers.dossier(uid)

    def test_only_verified_lab_results_with_no_duplicate_or_replay(self):
        item = self.result()
        counter = self.result(uid="d"*64, source_sha256="e"*64, evidence="f"*64,
                              kind="lean_counterexample", claim="Disproved: B")
        self.lookup(item, item, counter, self.result(uid="2"*64, origin="external"),
                    self.result(uid="3"*64, origin=None),
                    self.result(uid="4"*64, channel="github"),
                    self.result(uid="5"*64, authorship="external"))
        old = dict(pool_review="old",id="historical",stage="assess")
        state = self.scan(dict(items=[old]))
        self.assertFalse(state["missing"])
        self.assertEqual(state["pool_history"],[old])
        self.assertEqual(self.scan(state),state)
        self.assertEqual(state["counts"],{"assess":2})
        self.assertEqual({r["lean_knowledge"]["kind"] for r in state["items"]},set(lean_knowledge.KINDS))
        summary = paper.summary(state)
        self.assertEqual((summary["pool_total"],summary["pool_assess"]),(2,2))
        queue = publication_queue.queue(state)
        self.assertEqual({g["knowledge"]["uid"] for g in queue["pending_groups"]},{item["uid"],counter["uid"]})
        self.assertFalse(queue["release"] or queue["verify"])
        for private in (item["goal"],item["evidence"],item["uid"]):
            self.assertNotIn(private, str(summary) + paper.advice(summary))

    def test_changed_or_lost_evidence_retires_old_approval(self):
        lookup = self.lookup(self.result())
        candidate, = self.scan()["items"]
        decision = dict(id=candidate["id"], owner="owner", group="paper", stage="deepen",
                        scores=dict.fromkeys(paper.AXES,1), rationale="novel", next="test",
                        comparison="related work", stop="counterexample")
        folder = paper.DOCS/"paper-reviews"
        folder.mkdir()
        funding.save(folder/(candidate["id"]+".json"),decision)
        prior = self.scan()
        self.assertEqual(prior["counts"],{"deepen":1})
        for changes in (dict(evidence="d"*64), dict(source_sha256="d"*64),
                        dict(claim="Proved: other statement")):
            lookup.return_value["items"]=[self.result(**changes)]
            updated = self.scan(prior)
            self.assertEqual(updated["counts"],{"assess":1})
            self.assertEqual(updated["pool_history"],prior["items"])
            self.assertFalse(publication_queue.queue(prior)["counts"])
        lookup.return_value["items"]=[]
        stale = self.scan(prior)
        self.assertFalse(stale["items"] or stale["groups"] or stale["manuscripts"])
        self.assertEqual(stale["pool_history"],prior["items"])
        self.assertEqual(paper.summary(stale)["pool_total"],0)
        self.assertEqual(self.scan(stale),stale)

    def test_conflicts_or_failures_never_authorize(self):
        lookup = self.lookup(self.result(), self.result(evidence="d"*64))
        state = self.scan()
        self.assertFalse(state["items"])
        self.assertTrue(state["missing"])
        lookup.side_effect=OSError()
        self.assertFalse(self.scan()["items"])
        self.assertTrue(self.scan()["missing"])

    def test_flow_requires_an_observed_adjacent_handoff_of_the_same_version(self):
        self.lookup(self.result())
        state = self.scan()
        item, = state["items"]
        with patch.object(paper.time, "time", return_value=111.0):
            def events(before, after, **fields):
                old = dict(items=[dict(item, stage=before)] if before else [])
                return paper._transfers(old, [dict(item, stage=after, **fields)])

            self.assertEqual(paper.summary(state, {})["transfers"], {"collect":111.0})
            self.assertEqual(paper.summary(state, state)["transfers"], {})
            for before, after, edge in [
                ("assess","merge","verify"), ("deepen","formalize","compare"),
                ("merge","verify","compare"), ("verify","release","audit"),
                ("release","closed","publish"),
            ]:
                self.assertEqual(events(before, after), {edge:111.0})
                self.assertEqual(events(after, before), {})
                self.assertEqual(events(before, after, blocker="pending"), {})
            self.assertFalse(events("assess", "hold"))
            self.assertFalse(events("assess", "release"))
            self.assertFalse(events("formalize", "verify"))
            self.assertFalse(events("release", "closed", id="other"))
            self.assertFalse(paper._transfers(dict(pool_history=[item]), [item]))

    def test_first_intake_survives_repeat_scans_and_recovery(self):
        lookup = self.lookup(self.result())
        with patch.object(paper.time, "time", return_value=101.0):
            prior = self.scan()
        with patch.object(paper.time, "time", return_value=102.0):
            self.assertEqual(paper.summary(self.scan(prior))["last_intake"],101.0)
            lookup.return_value["items"] = []
            lost = self.scan(prior)
            self.assertEqual(paper.summary(lost)["last_intake"],0)
            lookup.return_value["items"] = [self.result()]
            self.assertEqual(self.scan(lost),prior)
            lookup.return_value["items"].append(self.result(uid="9"*64, evidence="d"*64))
            current = paper.summary(self.scan(prior))
            self.assertEqual(current["last_intake"],102.0)
            self.assertEqual(current["pool_counts"]["assess"],2)
            self.assertEqual(sum(current["pool_counts"].values()),2)
            self.assertEqual(set(current["pool_counts"]),set(paper.ORDER))


class PaperDashboard(TestCase):
    def test_live_counts_survive_empty_transfers_and_expose_only_public_edges(self):
        import monitor
        with TemporaryDirectory() as tmp, patch.object(monitor, "BASE", Path(tmp)):
            path = Path(tmp)/".lab/night-watch/organization.json"
            path.parent.mkdir(parents=True)
            now = time.time()
            info = dict(counts=dict(assess=100), pool_counts=dict.fromkeys(paper.ORDER, 0),
                        pool_assess=0, pool_total=1, last_intake=now, transfers={})
            info["pool_counts"]["hold"] = 1

            def live():
                funding.save(path, dict(proposal=dict(at=now, paper_impact=info)))
                return monitor._paper_cycle()

            self.assertEqual(live()["pool_counts"]["hold"], 1)
            self.assertEqual(live()["transfers"], {})
            info["transfers"] = dict(collect=now, verify=True, private=now, publish=now+120)
            self.assertEqual(live()["transfers"], {"collect": now})
            info["pool_total"] = 0
            self.assertIsNone(live())
