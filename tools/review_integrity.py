"""Read-only receipt checks. A process control never counts as a third draft review."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import sqlite3

from lab import shift
from lab.providers import Provider, parse
from lab.store import digest, encode
from tools import astra_budget, astra_check, strong_office as office


# Reconstruct the historical request locally without loading a live provider or key.
CARBON = Provider("gemini", "gemini-4-carbon", 32768, 420, input_limit=1048576,
                  output_limit=32768, input_nusd=4000, output_nusd=20000, cached_nusd=200)
ERRORS = office.ERRORS + (RecursionError, OverflowError, RuntimeError)


def _ledger(root):
    path = root / "lab.db"
    if path.resolve() != path or not path.is_file():
        raise ValueError("missing ledger")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2))


def _answer(db, root, op, proofs, model):
    row = db.execute("""SELECT inputs, result FROM model_calls
                        WHERE id=? AND settled IS NOT NULL AND breach=0
                        AND cost BETWEEN 0 AND bound""", (op,)).fetchone()
    if not row or row[0] not in proofs or not astra_budget.ID.fullmatch(row[1]):
        raise ValueError("unmatched receipt")
    path = root / "objects" / row[1]
    if path.resolve() != path or not path.is_file():
        raise ValueError("invalid object path")
    raw = path.read_bytes()
    if digest(raw) != row[1]:
        raise ValueError("wrong object digest")
    result = parse(raw)
    if result["model"] != model or "error" in result:
        raise ValueError("unusable answer")
    return parse(result["text"])


def _control():
    """Only item four in the one-shot control batch uses this exact input proof."""
    try:
        pointer = shift.LAB / astra_check.POINTER
        if pointer.is_symlink():
            return False
        key = parse(pointer.read_bytes())
        if not astra_budget.ID.fullmatch(key):
            return False
        root = shift.LAB / "funding" / key / "trial"
        question = astra_check.CASES[3][1]
        body = parse(astra_budget._body(astra_check.PROMPT, dict(control=question)))
        body.update(max_output_tokens=astra_check.RATE.max_tokens, reasoning={"effort": "medium"})
        proof = digest(encode(dict(digest=digest(encode(body)))))
        with _ledger(root) as db:
            answer = _answer(db, root, digest(encode([key, 3])), {proof}, astra_check.RATE.model)
        return answer["supported"] is False
    except ERRORS:
        return False


def _verified(db, root, key, ref, item, pair):
    for kind, (op, job) in pair.items():
        prompt = job["prompt"]
        if (op != digest(encode([kind, ref])) or not item["draft"] or not item["question"]
                or any(prompt[k] != item[k] for k in ("question", "draft"))):
            return False
        # Older jobs sent the role instruction in the user packet.
        proofs = set()
        for system, data in (office.briefing(prompt), (office.SYSTEM, prompt)):
            payload = CARBON.request(system, data)
            payload["reasoning_effort"] = "high"
            proofs.add(digest(encode(dict(request_sha256=digest(encode(payload)), grant=key))))
        answer = _answer(db, root, op, proofs, CARBON.model)
        # Pre-normalization jobs retained clean alphanumeric catalogue IDs verbatim.
        raw = answer["advice"]
        variants = (raw, office.citation_labels(job, raw))
        if answer["verdict"] != "退回" or not any(
                office.clean(text) and text.strip()[:480] == job["advice"] for text in variants):
            return False
    return True


def _originals(archive):
    """Keep only unambiguous assigned reviews matching the full VM draft."""
    try:
        rows = archive["sessions"]
        counts = Counter(row["id"] for row in rows)
        unique = {row["id"]: row for row in rows if counts[row["id"]] == 1}
        items = office.receipts(dict(archive, sessions=list(unique.values())))
        for ref, item in items.items():
            topic, n = ref.rsplit("-", 1)
            solve = office.task_id(topic, int(n), "solve")
            item["draft"] = unique["resident/" + solve + "/" + item["author"]]["report"]
        return items
    except ERRORS:
        return {}


def audit(state, folder, archive):
    """Count distinct double returns, verified Carbon pairs and traceable VM reviews."""
    counts = dict(total=0, verified=0, original=0, astra_control=_control())
    pairs = {ref: {} for ref in state.get("selected", [])}
    duplicate = set()
    for op, job in state.get("jobs", {}).items():
        ref, kind = job.get("subject"), job.get("kind")
        if ref in pairs and kind in ("expert", "review") and job.get("state") == "done":
            if kind in pairs[ref]:
                duplicate.add(ref)
            pairs[ref][kind] = op, job
    returned = {ref: pair for ref, pair in pairs.items() if len(pair) == 2
                and all(job.get("verdict") == "退回" for _, job in pair.values())}
    counts["total"] = len(returned)
    if not returned:
        return counts
    originals = _originals(archive)
    try:
        folder = Path(folder).absolute()
        key = state["key"]
        if not astra_budget.ID.fullmatch(key) or folder.name != key:
            return counts
        root = folder / "trial"
        with _ledger(root) as db:
            for ref, pair in returned.items():
                try:
                    item = state["items"][ref]
                    if ref in duplicate or not _verified(db, root, key, ref, item, pair):
                        continue
                    counts["verified"] += 1
                    source = originals.get(ref)
                    if (source and source["check"]
                            and all(item[k] == source[k] for k in ("question", "draft", "author", "reviewer"))
                            and (not item.get("check") or item["check"] == source["check"])):
                        counts["original"] += 1
                except ERRORS:
                    continue
    except ERRORS:
        pass
    return counts
