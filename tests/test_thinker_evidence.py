"""Read-only batch matching on isolated local snapshots."""
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from lab.providers import parse
from lab.store import encode
from tools import thinker_evidence as evidence, theorem_library


class ThinkerEvidence(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        for name in ("docs", "dashboard", ".lab", "opengoat"):
            (self.root / name).mkdir()
        self.enterContext(patch.object(evidence, "ROOT", self.root))
        self.enterContext(patch.object(evidence.opengoat, "ROOT", self.root / "opengoat"))
        for target in ("socket.create_connection", "subprocess.run", "tools.opengoat.search",
                       "tools.opengoat.sync", "tools.theorem_graph._open", "tools.thinker_queue.prepare"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))
        self.outcomes = dict(incomplete=[], items=[dict(
            id="gap/a", direction="proof-front", kind="missing_lemma", trust="open",
            title="Clique obstacle", context="fixed premise", decision="missing", finding="缺少统一界",
            stop="先查反例", next="先核条件", source=dict(path="dashboard/directions.json", key="a"),
            draft="PRIVATE DRAFT", audit="PRIVATE REVIEW")])
        self.history = self.enterContext(patch.object(evidence.research_outcomes, "search",
                                                       return_value=self.outcomes))
        version = theorem_library.CURRENT_VERSION
        url = theorem_library.URL.replace(theorem_library.VERSION, version)
        row = dict(name="Example.target", canonical="Example.target", path="toy/Main.lean",
                   line=7, role="main")
        paper = dict(title="一个限定目标", scope="有限情形", records=[row, dict(row, name="Alias.target")])
        self.library = self.enterContext(patch.object(theorem_library, "read",
            return_value=dict(state="ready", version=version, url=url, entries=[paper])))
        self.notes = self.root / "docs/knowledge-sources.json"
        self.note = dict(title="Clique paper", url="https://arxiv.org/abs/2401.01234", source="arXiv",
                         scope="仅核 v1 摘要", reviewed=True, version=1)
        self.notes.write_bytes(encode([self.note, self.note]))
        self.arxiv = self.root / "dashboard/arxiv.json"
        self.arxiv.write_bytes(encode(dict(date="2026-12-15", items=[
            ["2401.01234", "2024-01-01", "Clique paper", "A. Example", ["图"]],
            ["math/0607331", "2006-07-01", "Other article", "B. Example", ["秩"]]])))
        self.graph = self.root / ".lab/theorem-graph.sqlite3"
        with closing(sqlite3.connect(self.graph)) as db, db:
            db.execute("CREATE TABLE node(id,kind,label,statement,scope,source,url)")
            db.execute("CREATE TABLE gap(source,reason)")
            db.executemany("INSERT INTO node VALUES (?,?,?,?,?,?,?)", [
                ("lean:Example.target", "theorem", "例子", "theorem Example.target", "有限",
                 "release", url + "toy/Main.lean#L7"),
                ("one", "hypothesis", "Clique A", "可能", "条件", "note", "https://example.org/paper"),
                ("two", "hypothesis", "Clique B", "可能", "条件", "note", "https://example.org/paper")])
            db.execute("INSERT INTO gap VALUES ('two','缺少统一界')")
        self.external = self.root / "opengoat/sources.sqlite3"
        with closing(sqlite3.connect(self.external)) as db, db:
            db.execute("CREATE TABLE snapshot(revision,toolchain)")
            db.execute("INSERT INTO snapshot VALUES (?,?)", ("c"*40, "lean"))
            db.execute("CREATE TABLE source(path TEXT PRIMARY KEY,blob TEXT,preview TEXT)")
            for i, (name, hint) in enumerate((("A", "theorem cliqueWeights"), ("Clique", "theorem weights"),
                                               ("Literal", "theorem name_with%mark"))):
                db.execute("INSERT INTO source VALUES (?,?,?)", ("lean/PEqualNP/" + name + ".lean",
                                                                 str(i)*40, hint))

    def files(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("*") if p.is_file()}

    def test_once_per_source_parallel_literal_terms_and_no_writes(self):
        ready = Barrier(2, timeout=4)
        def read_history():
            ready.wait()
            return self.outcomes
        def read_library(*, current):
            ready.wait()
            return self.library.return_value
        self.history.side_effect = read_history
        self.library.side_effect = read_library
        before = self.files()
        original = sqlite3.connect
        with patch.object(sqlite3, "connect", wraps=original) as connect:
            data = evidence.search([" Clique ", "CLIQUE", "weights", "Example.target", "秩", "缺少统一界"])
        self.history.assert_called_once_with()
        self.library.assert_called_once_with(current=True)
        self.assertEqual(connect.call_count, 2)
        for call in connect.call_args_list:
            self.assertIn("?mode=ro", call.args[0])
            self.assertTrue(call.kwargs["uri"])
        self.assertEqual(self.files(), before)
        self.assertEqual(data["terms"], ["Clique", "weights", "Example.target", "秩", "缺少统一界"])
        self.assertFalse(data["proof_credit"] or data["auto_select"])
        self.assertNotIn("PRIVATE", str(data))
        self.assertEqual(len(data["sources"]), 6)
        hits = {name: src["hits"] for name, src in data["sources"].items()}
        self.assertEqual(hits["opengoat"]["Clique"], 2)
        self.assertEqual(hits["opengoat"]["weights"], 2)
        self.assertEqual(data["sources"]["opengoat"]["returned"], 2)
        self.assertEqual(hits["theorem_graph"]["Clique"], 2)
        self.assertEqual(hits["theorem_graph"]["缺少统一界"], 1)
        self.assertEqual(hits["arxiv"]["秩"], 1)
        self.assertEqual(hits["research_outcomes"]["缺少统一界"], 1)
        rows = {row["id"]: row for row in data["candidates"]}
        self.assertEqual(len(rows), len(data["candidates"]))
        self.assertEqual(hits["knowledge"]["Clique"], 1)
        paper = rows[self.note["url"]]
        self.assertEqual({c["trust"] for c in paper["citations"]}, {"reviewed_scope v1", "metadata_only"})
        formal = rows["lean:Example.target@" + theorem_library.CURRENT_VERSION]
        self.assertEqual([c["source"] for c in formal["citations"]], ["theorem_library", "theorem_graph"])
        self.assertIn("https://arxiv.org/abs/math/0607331", rows)

    def test_open_goat_uses_bounded_literal_sql_and_paths_first(self):
        attack = "x' OR 1=1 --"
        data = evidence.search(["Clique", "%", "_", attack], limit=1)
        self.assertEqual(data["sources"]["opengoat"]["hits"], {"Clique": 2, "%": 1, "_": 1, attack: 0})
        rows = [r for r in data["candidates"] if r["id"].startswith("opengoat:")]
        self.assertTrue(rows[0]["title"].endswith("Clique.lean"))
        self.assertEqual(rows[1]["terms"], ["%", "_"])
        self.assertIn(attack, data["gaps"]["opengoat"]["no_match"])
        for row in rows:
            ref, = row["citations"]
            self.assertEqual(ref["trust"], "external_unreviewed")
            self.assertIn("/blob/" + "c"*40 + "/", ref["ref"])

    def test_unavailable_and_partial_are_distinct_from_zero_hits(self):
        self.graph.unlink()
        self.external.write_bytes(b"invalid")
        self.library.return_value = dict(state="unavailable")
        self.outcomes["incomplete"] = ["unverified"]
        self.notes.write_bytes(encode([self.note, dict(self.note, reviewed=False)]))
        before = self.files()
        data = evidence.search("Clique")
        for name in ("theorem_graph", "theorem_library", "opengoat"):
            self.assertIsNone(data["sources"][name]["hits"]["Clique"])
            self.assertEqual(data["gaps"][name]["state"], "unavailable")
        for name in ("research_outcomes", "knowledge"):
            self.assertEqual(data["sources"][name]["hits"]["Clique"], 1)
            self.assertEqual(data["gaps"][name]["state"], "partial")
        self.assertEqual(self.files(), before)

    def test_cli_terms_and_untrusted_input_bounds(self):
        for terms, limit in (([], 1), ([" "], 3), (["\0"], 3), (["x"*151], 1), (["x"], True),
                             (["x"], 0), (["x"], 31)):
            with self.subTest(terms=terms, limit=limit), self.assertRaises(ValueError):
                evidence.search(terms, limit=limit)
        self.history.assert_not_called()
        self.notes.write_bytes(encode([dict(self.note, scope="a"*300 + "末尾关键词")]))
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(evidence.main(["末尾关键词", "--limit", "1", "--json"]), 0)
        data = parse(out.getvalue())
        row, = data["candidates"]
        excerpt = row["citations"][0]["excerpt"]
        self.assertIn("末尾关键词", excerpt)
        self.assertLessEqual(len(excerpt), 160)
