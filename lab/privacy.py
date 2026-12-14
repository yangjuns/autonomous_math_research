"""Local previews only. No transport or external publishing."""

from . import workflow

PUBLIC_TERMS = frozenset(
    {"SAT backdoors", "2-CNF", "backdoor trees", "Boolean satisfiability"}
)


def check_request(kind, content):
    if kind != "search" or content not in PUBLIC_TERMS:
        raise PermissionError("private or unapproved destination")
    return content


def draft(s, claim, witness):
    text = (
        "# Fixed and adaptive costs at width four\n\n"
        "We test equality for CNF restriction without propagation or decomposition. "
        "The attached tree and clauses give a proposed separation. "
        "Verify every leaf, then enumerate all fixed sets through the tree height "
        "and find a failing assignment for each. This says nothing about general SAT. "
        "Prior work comparison and independent manuscript review remain open."
    )
    s.sql(
        "INSERT OR IGNORE INTO packets VALUES(?,?,0,?)", (claim, s.put(text), witness)
    )


def ready(s, claim, key):
    s.sql("UPDATE packets SET ready=1,evidence=? WHERE claim=?", (key, claim))


def preview(s, claim, destination):
    if not destination.startswith("mock://"):
        raise PermissionError("only mock destinations supported")
    packet = s.sql("SELECT * FROM packets WHERE claim=?", (claim,)).fetchone()
    row = s.claim(claim)
    if (
        not packet
        or not packet["ready"]
        or row["evidence"] != packet["evidence"]
        or row["validation"] != "replayed witness"
    ):
        raise ValueError("verification incomplete")
    evidence = s.read(packet["evidence"])
    files = {
        "draft.md": packet["draft"],
        "certificate.json": s.put(
            {k: evidence[k] for k in ("clauses", "tree", "bound")}
        ),
    }
    for key in files.values():
        s.read(key)
    return {
        "purpose": "mock-review",
        "claim": row["spec"],
        "files": files,
        "destination": destination,
    }


def release(s, claim, destination, signature):
    with s.transaction():
        message = preview(s, claim, destination)
        workflow.authorized(s, message, signature)
        key = s.put(message)
        if s.sql("SELECT 1 FROM releases WHERE approval=?", (key,)).fetchone():
            raise PermissionError("preview already used")
        s.sql(
            "INSERT INTO releases VALUES(?,?,?)",
            (key, s.clock(), s.put(signature.hex())),
        )
        return {name: s.read(h) for name, h in message["files"].items()}
