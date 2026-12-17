"""Regression checks for implication semantics and the loopback read-only graph."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

import monitor
from tools import theorem_graph as graph, theorem_library


class GraphTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "graph.sqlite3"
        db = patch.object(graph, "DATABASE", self.db)
        db.start()
        self.addCleanup(db.stop)

    def test_reachability_has_no_false_converses_or_proof_credit(self):
        def reachable(db, key):
            # UNION terminates even on cycles representing equivalence.
            return {row[0] for row in db.execute("""
                WITH RECURSIVE reach(id) AS (
                    SELECT ? UNION SELECT target FROM reach JOIN edge ON source=id
                    WHERE kind='implies'
                ) SELECT id FROM reach""", [key])}

        with closing(graph._open()) as db:
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM node")
            self.assertEqual({r[0] for r in db.execute("SELECT id FROM node WHERE kind='hypothesis' "
                                                       "AND id IN ('eq','neq')")}, {"eq","neq"})
            self.assertTrue({"sat","3sat","clique","vc","co-eq","bounded"} <= reachable(db, "eq"))
            self.assertIn("eq", reachable(db, "3sat"))
            self.assertIn("neq", reachable(db, "unary"))
            self.assertIn("neq", reachable(db, "unbounded"))
            self.assertNotIn("co-neq", reachable(db, "neq"))
            self.assertNotIn("eq", reachable(db, "co-eq"))
            self.assertNotIn("eq", reachable(db, "nonuniform"))
            self.assertNotIn("unary", reachable(db, "neq"))
            self.assertFalse(reachable(db, "eq") & reachable(db, "neq"))
            for n, in db.execute("SELECT id FROM node WHERE kind='theorem' OR id LIKE 'pool:%'"):
                self.assertFalse({"eq", "neq"} & reachable(db, n), n)

    def test_every_edge_is_accessible_and_identity_is_global(self):
        first = graph.query({})
        visible = set()
        for topic in first["groups"]:
            data = graph.query({"group": [topic["id"]]})
            ids = {n["id"] for n in data["nodes"]}
            self.assertEqual(len(ids), len(data["nodes"]))
            for e in data["edges"]:
                self.assertIn(e["source"], ids)
                self.assertIn(e["target"], ids)
                self.assertTrue(e["reason"].strip())
                if e["kind"] == "gap":
                    self.assertEqual(set(e), {"source", "target", "kind", "reason"})
                elif e["via"]:
                    via = graph.query({"node":[e["via"]]})
                    self.assertEqual(via["kind"], "theorem")
                    self.assertEqual((e["evidence"], e["via_group"]), (via["label"], via["group"]))
                visible.add((e["source"],e["target"],e["kind"]))
        with closing(graph._open()) as db:
            self.assertEqual(visible, {tuple(r) for r in db.execute("""
                SELECT source,target,kind FROM edge UNION ALL SELECT source,target,'gap' FROM gap""")})
            self.assertIn("incoming", {r["name"] for r in db.execute("PRAGMA index_list(edge)")})

    def test_every_hypothesis_has_a_route_to_a_visible_goal(self):
        # Work backwards within each topic. Neither a citation nor an arrow
        # that only appears in another topic can complete a displayed route.
        seen = set()
        with closing(graph._open()) as db:
            for topic in graph.view(db, "core")["groups"]:
                data = graph.view(db, topic["id"])
                hypotheses = {n["id"] for n in data["nodes"] if n["kind"] == "hypothesis"}
                seen.update(hypotheses)
                reached = hypotheses & {"eq", "neq"}
                while True:
                    previous = reached.copy()
                    reached.update(e["source"] for e in data["edges"]
                                   if e["kind"] in {"implies", "gap"} and e["target"] in previous)
                    if previous == reached:
                        break
                self.assertFalse(hypotheses - reached, topic["id"])
        self.assertEqual(sum(key.startswith("pool:") for key in seen), 48)
        self.assertEqual(len(seen), 70)

    def test_missing_converses_share_one_gap_without_entering_implications(self):
        with closing(graph._open()) as db:
            for group, sources in [("core", {"co-eq", "nonuniform"}), ("proofs", {"co-eq"})]:
                data = graph.view(db, group)
                self.assertEqual(data["counts"]["implies"], 37)
                self.assertNotIn("gap", data["counts"])
                gaps = {(e["source"], e["target"]) for e in data["edges"] if e["kind"] == "gap"}
                self.assertEqual(gaps, {(key, "eq") for key in sources})
                proved = {(e["source"], e["target"]) for e in data["edges"] if e["kind"] == "implies"}
                self.assertTrue({("eq", key) for key in sources} <= proved)
                self.assertFalse(gaps & proved)
            self.assertEqual(db.execute("SELECT count(*) FROM gap").fetchone()[0], 50)
            for key in ("co-eq", "nonuniform", "taut", "bounded"):
                info = graph.details(db, key)
                self.assertFalse(any(e["kind"] == "gap" for e in info["links"]))
                self.assertFalse({"eq", "sat"} & {n["id"] for path in info["paths"] for n in path})

    def test_reduction_evidence_follows_direction(self):
        data = graph.query({"group":["reductions"]})
        checked = 0
        for e in data["edges"]:
            a, b = e["source"], e["target"]
            if {a,b} & {"eq","neq"}:
                continue
            self.assertEqual(e["via"], "npc-" + (b[5:] if a.startswith("hard-") else a))
            checked += 1
        self.assertEqual(checked, 12)
        info = graph.query({"node":["npc-sat"]})
        self.assertTrue(any(e["via"] == info["id"] and e["target"] == "eq" for e in info["links"]))

    def test_indirect_consequences_never_follow_references(self):
        def paths(node):
            return [[n["id"] for n in chain] for chain in graph.query({"node":[node]})["paths"]]

        self.assertIn(["sat", "clique", "vc"], paths("eq"))
        self.assertIn(["neq", "hard-sat"], paths("unary"))
        self.assertNotIn("eq", {n for path in paths("eq") for n in path})
        self.assertEqual(paths("npc-sat"), [["npc-3sat","npc-clique"],
                                            ["npc-3sat","npc-clique","npc-vc"]])
        if graph.query({})["release"]:
            self.assertEqual(paths("lean:SparseWitness.logDiagonal"), [])

    def test_pool_questions_have_aims_but_no_implication_to_a_goal(self):
        questions = {}
        with closing(graph._open()) as db:
            core = graph.view(db, "core")
            self.assertEqual(core["questions"], 48)
            self.assertEqual(core["counts"]["hypothesis"] - core["questions"], 22)
            for topic in core["groups"]:
                view = graph.view(db, topic["id"])
                if topic["category"] != "假设池":
                    self.assertNotIn("context", view)
                    continue
                context = view["context"]
                self.assertEqual(set(context), {"questions"})
                self.assertEqual(set(context["questions"]),
                                 {n["id"] for n in view["nodes"] if n["group"] == topic["id"]})
                affine = {"pool:signed-cover", "pool:affine-moment"} & context["questions"].keys()
                shared = {"eq", "neq", "sat", "tally"}
                implications = {("sat", "eq"), ("eq", "sat"), ("tally", "neq")}
                if affine:
                    shared.add("hard-sat")
                    implications.update({("hard-sat", "neq"), ("neq", "hard-sat")})
                self.assertEqual({n["id"] for n in view["nodes"] if n["kind"] == "hypothesis"},
                                 shared | context["questions"].keys())
                self.assertEqual({(e["source"], e["target"]) for e in view["edges"] if e["kind"] == "implies"},
                                 implications)
                gaps = {e["source"]: e for e in view["edges"] if e["kind"] == "gap"}
                self.assertEqual(gaps.keys(), context["questions"].keys())
                for key, note in context["questions"].items():
                    info = graph.details(db, key)
                    self.assertEqual(info["paths"], [])
                    self.assertTrue(all(e["kind"] == "reference" for e in info["links"]))
                    research = info["research"]
                    self.assertEqual(note, {k: research[k] for k in note})
                    for field in ("route","purpose","explanation","gap"):
                        self.assertTrue(research[field].strip())
                    self.assertEqual(gaps[key]["target"], "hard-sat" if key in affine else "tally")
                    for field in ("purpose", "gap"):
                        self.assertIn(research[field], gaps[key]["reason"])
                    if key in affine:
                        self.assertIn("排除所有判定 SAT 的确定性多项式时间算法，尚无推导", gaps[key]["reason"])
                    questions[key] = research
            self.assertEqual(len(questions), 48)
            self.assertEqual(len({q["purpose"] for q in questions.values()}), len(questions))
            self.assertEqual({k for k,q in questions.items() if q["criterion"] != "tally"},
                             {"pool:signed-cover","pool:affine-moment"})
            self.assertIsNone(questions["pool:affine-moment"]["criterion"])
            self.assertIn("前提仍未证明", graph.details(db, "pool:count-transfer")["scope"])
            for key in ("tally", "neq"):
                topics = graph.details(db, key)["topics"]
                self.assertEqual(sum(t["questions"] for t in topics), 46)
                for t in topics:
                    self.assertIn(t["id"], graph.view(db, t["group"])["context"]["questions"])
            self.assertNotIn("topics", graph.details(db,"eq"))

    def test_search_symbols_mixed_scripts_and_fts_punctuation(self):
        for q, key in [("P=NP", "eq"), ("P != NP", "neq"), ("p ≠ np", "neq"),
                       ("NP ⊈ P/poly", "nonuniform-lower"), ("Ladner", "ladner")]:
            self.assertEqual(graph.query({"q":[q]})["results"][0]["id"], key)
        self.assertTrue(graph.query({"q":["一元"]})["results"])
        self.assertEqual(graph.query({"q":['" OR (*) --']})["results"], [])
        self.assertLessEqual(len(graph.query({"q":["e"]})["results"]), 30)

    def test_without_lean_no_stale_references(self):
        with patch.object(theorem_library,"CURRENT_ROOT",self.db.parent / "missing"):
            for _ in range(2):
                data = graph.query({})
                self.assertIsNone(data["release"])
                self.assertEqual((data["counts"]["uses"],data["counts"]["reference"]), (0,0))
                pool = graph.query({"group":["pool-kernel"]})
                self.assertEqual({e["kind"] for e in pool["edges"]}, {"gap", "implies"})
                self.assertFalse(any(n["id"].startswith("lean:") for n in pool["nodes"]))
                self.assertTrue(pool["context"]["questions"])
                self.assertEqual({e["source"] for e in pool["edges"] if e["kind"] == "gap"},
                                 pool["context"]["questions"].keys())
                self.assertFalse(graph.query({"q":["SparseWitness"]})["results"])
                self.db.unlink()
                self.db.write_bytes(b"another file")

    @unittest.skipUnless(theorem_library.CURRENT_ROOT.is_dir(), "release not installed")
    def test_same_size_tamper_cannot_keep_lean_graph(self):
        folder = self.db.parent / "release"
        shutil.copytree(theorem_library.CURRENT_ROOT, folder)
        with patch.object(theorem_library,"CURRENT_ROOT",folder):
            counts = graph.query({})["counts"]
            self.assertEqual(counts, {"theorem":195,"hypothesis":70,"implies":37,"uses":192,"reference":75})
            test = folder / "sparse/Main.lean"
            original = test.read_bytes()
            test.write_bytes(b"!" + original[1:])
            self.assertIsNone(graph.query({})["release"])
            self.assertEqual(graph.query({"q":["SparseWitness.logDiagonal"]})["results"], [])
            test.write_bytes(original)
            self.assertEqual(graph.query({})["counts"], counts)

    def test_get_endpoints_on_loopback(self):
        with monitor.ThreadingHTTPServer(("127.0.0.1",0), monitor.Handler) as server:
            thread = Thread(target=server.serve_forever,args=(.03,),daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api/theorem-graph"
                for path in ("", "?q=SAT", "?node=neq", "?group=proofs"):
                    with urlopen(base + path, timeout=5) as response:
                        self.assertIsNone(response.headers.get("X-Lab-Token"))
                        self.assertEqual(response.headers.get_content_type(), "application/json")
                        self.assertTrue(json.load(response))
                for path, code in [("?group=bad",404),("?node=bad",404),("?q=x&q=y",400),
                                   ("?q=%00",400),("?q="+"x"*151,400),("?arbitrary=value",400)]:
                    with self.assertRaises(HTTPError) as exc:
                        urlopen(base + path,timeout=4)
                    self.assertEqual(exc.exception.code,code)
                    exc.exception.close()
            finally:
                server.shutdown()
                thread.join()
