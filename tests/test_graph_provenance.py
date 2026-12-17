"""Source labels are about provenance, never independent verification."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tools import graph_verified, knowledge_view, opengoat, provenance
from tools import theorem_graph as graph


def attribution(row):
    return row["origin"], row["channel"], row["authorship"]


class ProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(graph, "DATABASE", self.root / "graph.sqlite3"))
        self.live = self.enterContext(patch.object(graph_verified.lean_knowledge, "search"))
        self.live.return_value = {"items": [], "incomplete": []}

    def test_local_storage_or_review_does_not_establish_lab_authorship(self):
        material = {"source": "lab", "origin": "lab", "authorship": "lab", "reviewed": True}
        self.assertEqual(attribution(provenance.external(material)), ("unknown",) * 3)
        for url in ("file:///mirror/arXiv", "https://u@github.com/a/b", "https://[invalid"):
            self.assertEqual(attribution(provenance.external(dict(material, url=url))), ("unknown",) * 3)
        site = {"url": "https://github.com.example.org/a/b", **material}
        self.assertEqual(attribution(provenance.external(site)), ("web", "web", "external"))
        self.assertEqual(attribution(provenance.external(dict(material, url=opengoat.URL+"/tree/main"))),
                         ("opengoat", "github", "external"))

    def test_feed_retains_references_and_does_not_promote_new_versions(self):
        note = {"title": "Example", "url": "https://arxiv.org/abs/1234.5678", "source": "arXiv",
                "at": 10, "reviewed": True, "scope": "Restricted model", "version": 1, "origin": "lab"}
        path = self.root / "notes.json"
        path.write_text(json.dumps([note]))
        update = {"title": "New version", "source": "arXiv", "at": 12, "url": note["url"], "version": 2}
        commit = "1"*40
        git = {"title": "Pinned", "source": "GitHub DeepMind", "at": 11, "commit": commit,
               "url": "https://github.com/example/repo/commit/"+commit}
        payload = {"sources": [{"name": "arXiv cs.CC"}, {"name": "GitHub DeepMind"}], "items": [update, git]}
        with patch.object(knowledge_view, "SOURCES", path), patch.object(
                knowledge_view.knowledge_feed, "read", return_value=payload):
            report = knowledge_view.read()
        self.assertEqual([s["origin"] for s in report["sources"]], ["web", "github"])
        rows = report["items"]
        self.assertEqual([s["origin"] for s in rows], ["web", "github", "web"])
        self.assertEqual([s["reviewed"] for s in rows], [False, False, True])
        self.assertEqual(rows[1]["commit"], commit)
        self.assertEqual(rows[2]["scope"], note["scope"])
        self.assertTrue(all(r["authorship"] == "external" for r in rows))

    def test_graph_sqlite_view_search_and_details_agree(self):
        web = ("web", "web", "external")
        github = ("github", "github", "external")
        expected = {"eq": web, "unary": github, "pool:count-transfer": ("lab",)*3}
        if graph.query({})["release"]:
            expected["lean:SparseWitness.logDiagonal"] = ("lab", "github", "lab")
        with closing(graph._open()) as db:
            for key, values in expected.items():
                row = db.execute("SELECT * FROM node WHERE id=?", (key,)).fetchone()
                self.assertEqual(attribution(row), values)
                detail = graph.query({"node": [key]})
                self.assertEqual(attribution(detail), values)
                self.assertEqual(detail["url"], row["url"])
                topic = graph.query({"group": [detail["group"]]})
                self.assertEqual(attribution(next(n for n in topic["nodes"] if n["id"] == key)), values)
                hits = graph.query({"q": [detail["label"]]})["results"]
                hit = next(n for n in hits if n["id"] == key)
                self.assertEqual(attribution(hit), values)
                self.assertEqual((hit["source"], hit["url"]), (row["source"], row["url"]))

    def test_live_lean_group_is_distinct_and_fails_closed_on_recheck(self):
        row = {"uid": "1"*64, "kind": "lean_counterexample", "goal": "Example original question",
               "claim": "Disproved: restricted form", "scope": {"connection": "Comparison only"},
               "source": "private code", "verified_at": 100.0}
        self.live.return_value = {"items": [provenance.tag(row, origin="lab")], "incomplete": []}
        topic = graph.query({"group": ["verified-lean"]})
        self.assertEqual(topic["verified_count"], 1)
        self.assertFalse(topic["edges"])
        item, = topic["nodes"]
        detail = graph.query({"node": [item["id"]]})
        self.assertEqual(detail["statement"], row["claim"])
        self.assertEqual(detail["result_kind"], "lean_counterexample")
        self.assertEqual(attribution(detail), ("lab",)*3)
        self.assertNotIn("private code", json.dumps(detail))
        self.assertFalse(detail["paths"])
        hit, = graph.query({"q": ["Example original question"]})["results"]
        self.assertEqual(hit["id"], detail["id"])
        self.live.return_value = {"items": [], "incomplete": ["lean-pool"]}
        with self.assertRaises(LookupError):
            graph.query({"node": [item["id"]]})
        self.assertFalse(graph.query({"q": ["Example original question"]})["results"])
        self.assertEqual(graph.query({})["counts"], topic["counts"])

    def test_opengoat_search_keeps_commit_and_external_status(self):
        commit = "a"*40
        with closing(sqlite3.connect(self.root / "sources.sqlite3")) as db, db:
            db.executescript("CREATE TABLE snapshot (revision,toolchain);CREATE TABLE source (path,blob,preview);")
            db.execute("INSERT INTO snapshot VALUES (?,?)", (commit, "lean"))
            db.execute("INSERT INTO source VALUES (?,?,?)", ("Demo.lean", "b"*40, "A hint"))
        report = opengoat.search("Demo", self.root)
        item, = report["results"]
        self.assertEqual(report["status"], "external_unreviewed")
        self.assertIn(commit, item["url"])
        for record in (report, item, opengoat.dashboard_snapshot(self.root)):
            self.assertEqual(attribution(record), ("opengoat", "github", "external"))
