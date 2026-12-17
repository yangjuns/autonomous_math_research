"""A read-only topic for independently verified local findings.

Always consult the same receipts as the knowledge reader. Never persist
a second copy that could outlive a failed recheck, or infer an edge to P vs NP.
"""
from tools import lean_knowledge, provenance

TOPIC = {"id": "verified-lean", "label": "Verified Lean results", "category": "Local knowledge"}
PREFIX = "verified:"
KINDS = {"lean_theorem": "Theorem", "lean_counterexample": "Counterexample"}


def nodes():
    snapshot = lean_knowledge.search()
    result = []
    for record in snapshot["items"]:
        # A counterexample establishes a negation. Display the verified
        # conclusion and keep the research question separate from it.
        reference = record["uid"][:10]
        label = KINDS[record["kind"]]
        node = {
            "id": PREFIX + record["uid"],
            "label": f"{label} · {reference}",
            "kind": "theorem",
            "result_kind": record["kind"],
            "group": TOPIC["id"],
            "topic": TOPIC["label"],
            "statement": record["claim"],
            "scope": f"Question · {record['goal']}\n{record['scope']['connection']}",
            "source": f"Lean verification pool · {reference}",
            "url": "/architecture#flow-knowledge",
            "verified_at": record["verified_at"],
        }
        result.append(provenance.tag(node, origin=record.get("origin", "unknown"),
                                     channel=record.get("channel", "unknown")))
    return result


def summary(node):
    return {key: value for key, value in node.items() if key not in ("scope", "statement")}
