"""Check the graph projection without loading live pool state or receipts."""
from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import graph_pool, hypothesis_status


_FROZEN = Path(__file__).resolve().parents[1] / "docs" / "study-batches"
_WINDOWS = {
    "pursuit-x10-y2-frontier": "08e0969c18aed1d5a55b538bbe4ac6b5900467d98206aae96d1e8279e92f7752",
    "pursuit-x10-y4-bridges": "81472078ae6039e4a311458814ea494952adbc2da1611f30104027fbd59940eb",
    "pursuit-x10-y4-selection": "d6a1b4396667efb782cf67f400d794d9d1352c7c9d435cf44736ac967c261d05",
    "pursuit-x10-y4-kernel": "22cdbebd1255f4fcf1885b47ba25325d5b56920c746b5e02199ffa2d83e29811",
    "pursuit-x10-y4-countscope": "d1efe88ba0a48bbd5f561fde99c94ada8cb59a7e8388baac111fefe05f02ed6c",
}
_LEAN_IDS = {
    "lean:SparseWitness.logDiagonal", "lean:SparseWitness.recurringHits",
    "lean:SparseWitness.locality", "lean:SparseWitness.prefixBound",
    "lean:Masked.exactMask", "lean:Masked.priority", "lean:Preview.exactPreview",
    "lean:DiagonalSelection.extension", "lean:AffineError.weighted_error",
}


class PoolGraph(unittest.TestCase):
    def test_only_reviewed_titles_and_exact_citations(self):
        expected, references = {}, []
        for name, digest in _WINDOWS.items():
            path = _FROZEN / (name + ".window")
            self.assertEqual(path.resolve(), path)
            raw = path.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest, name)
            batch, _, metadata = hypothesis_status._metadata(raw)
            self.assertEqual(batch, name)
            for item in metadata["items"]:
                target = "pool:" + item["id"]
                self.assertNotIn(target, expected)
                expected[target] = ("pool-" + name.rsplit("-", 1)[1], item["title"] + "？")
                references.extend(("lean:" + ref, target) for ref in item["targets"])
        nodes, edges = graph_pool.load(_LEAN_IDS)
        self.assertEqual({n["id"]: (n["group"], n["statement"]) for n in nodes}, expected)
        self.assertCountEqual([(e["source"], e["target"]) for e in edges], references)

    def test_display_fields_and_reference_direction(self):
        nodes, edges = graph_pool.load(_LEAN_IDS)
        self.assertEqual((len(nodes), len(edges)), (48, 73))
        self.assertEqual(len({n["label"] for n in nodes}), len(nodes))
        ids = {n["id"] for n in nodes}
        self.assertEqual(len(ids), len(nodes))
        self.assertEqual(graph_pool.GROUPS.keys(), {n["group"] for n in nodes})
        self.assertEqual(list(graph_pool.GROUPS)[-2:], ["pool-kernel", "pool-countscope"])
        for node in nodes:
            self.assertEqual(set(node), {"id", "kind", "label", "statement", "scope", "source", "url", "group"})
            self.assertEqual(node["kind"], "hypothesis")
            self.assertRegex(node["label"], r"^[一-鿿]{1,9}$")
            self.assertRegex(node["statement"], r"^[一-鿿]+？$")
            self.assertRegex(node["scope"], r"^[一-鿿，、]+。$")
            self.assertEqual(node["source"], "共享假设池 · " + graph_pool.GROUPS[node["group"]])
            self.assertEqual(node["url"], "/architecture#research-flow")
        self.assertEqual({e["source"] for e in edges}, _LEAN_IDS)
        self.assertEqual({e["target"] for e in edges}, ids)
        self.assertEqual(len({(e["source"], e["target"]) for e in edges}), len(edges))
        for edge in edges:
            self.assertEqual(set(edge), {"source", "target", "kind", "reason"})
            self.assertEqual(edge["kind"], "reference")
            self.assertIn("引用本身不构成证明", edge["reason"])

    def test_missing_or_unrelated_lean_nodes_never_create_edges(self):
        nodes, edges = graph_pool.load(_LEAN_IDS)
        for unavailable in (set(), {"lean:Preview.priority", "Masked.priority",
                                    "lean:Masked.priority.extra", "pool:rank-parity"}):
            self.assertEqual(graph_pool.load(unavailable), (nodes, []))
        keep = {"lean:Masked.priority", "lean:SparseWitness.prefixBound"}
        self.assertEqual(graph_pool.load(keep), (nodes, [e for e in edges if e["source"] in keep]))

    def test_external_changes_and_returned_mutations_cannot_change_snapshot(self):
        expected = graph_pool.load(_LEAN_IDS)
        nodes, edges = graph_pool.load(_LEAN_IDS)
        nodes[0]["statement"] = "unreviewed"
        edges[0]["kind"] = "implies"
        with (patch.object(Path, "open", side_effect=AssertionError("unexpected file read")),
              patch("builtins.open", side_effect=AssertionError("unexpected file read")),
              patch.object(hypothesis_status, "read", side_effect=AssertionError("live pool access")),
              patch.dict(graph_pool.GROUPS, {"pool-frontier": "unreviewed"})):
            self.assertEqual(graph_pool.load(_LEAN_IDS | {"lean:unreviewed"}), expected)
