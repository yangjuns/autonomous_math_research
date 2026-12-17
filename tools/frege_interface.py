"""Read-only verifier for the additional ModFrege.Graph interface audit.

Only this order emits the extra record. Original build receipts still go
directly through frege_receipt.verify, which also checks this order's base data.
"""
import base64
from hashlib import sha256
import re

from tools import frege_receipt as baseline


GRAPH = "51ffdbcee2b83c8edbc0b9e4b465bece091ffe34c1b0fba7a865d3c8a8dcfc56"
LOG = "ModFrege.Ports.logarithmic"
LOWER = "ModFrege.Ports.lower"
TARGETS = (LOG, LOWER)
_FRAGMENT = re.compile(r"([1-9][0-9]?):([1-9][0-9]?):([A-Za-z0-9+/=]{1,640})")
_CHUNK = 640
_LIMIT = 64
_LOCATION = re.compile(r"(?m)^[ \t]*(?:info:[ \t]*)?(?:(?:[./\w-]+/)?Interface\.lean:"
                       r"[0-9]+:[0-9]+:[ \t]*(?:info:[ \t]*)?)?")
# The two statements at Graph.lean:301-305 and :211-214. Keep their different
# depth, network size and room conditions separate. Neither is unconditional.
_COMMON = ("(h : Round b D (ZMod q)) (hb : 2 ≤ b) (small : 8*D ≤ b) "
           "(different : p ≠ q) (few : q ≤ 3) ")
_REFUTATION = "{G : Net p (Edge b × ZMod q) ι ℓ} (refute : Refutation G (formula (ZMod q) hb)) : "
_BODY = {
    LOG: _COMMON + "(positive : 1 ≤ ℓ) {S k : ℕ} (size : Fintype.card ι ≤ S) "
         "(scale : b < (D+1)^k) " + _REFUTATION + "b < (48*(p-1)*(S.log2+2))^(ℓ*k)",
    LOWER: _COMMON + "(room : 16*(3*(r+1)*(p-1))^ℓ ≤ D) " + _REFUTATION + "2^r < Fintype.card ι",
}
_NAMES = {
    "ModFrege.Ports.Round": "Round", "ModFrege.Ports.Edge": "Edge",
    "ModFrege.Net": "Net", "ModFrege.Refutation": "Refutation",
    "ModFrege.Ports.formula": "formula", "Nat": "ℕ",
}


def _tokens(body):
    # Recognize both field notation and its fully qualified form. Do not
    # concatenate identifiers or digits separated by whitespace.
    body = re.sub(r"\bNat\.log2\s+S\b", "S.log2", body)
    body = re.sub(r"\{S\s*:\s*(?:Nat|ℕ)\s*\}\s*\{k\s*:\s*(?:Nat|ℕ)\s*\}", "{S k : ℕ}", body)
    return tuple(_NAMES.get(x, x) for x in re.findall(r"[\w.]+|[^\s]", body))


def _statement(name, statement):
    """Check the implicit binders, all hypotheses and the entire conclusion."""
    words = statement.split(maxsplit=1)
    baseline._require(len(words) == 2 and words[0] == name, "wrong Lean declaration")
    rest = words[1]
    required = {"b", "D", "p", "q", "ℓ"} | ({"r"} if name == LOWER else set())
    naturals = []
    types = []
    classes = []
    while rest.startswith(("{", "[")):
        opener = rest[0]
        part, end, rest = rest[1:].partition("}" if opener == "{" else "]")
        baseline._require(end, "truncated Lean binder")
        rest = rest.strip()
        if opener == "{":
            names, _, kind = part.partition(":")
            baseline._require(names.strip() and kind.strip() in ("Nat", "ℕ", "Type"),
                              "unexpected implicit type")
            (types if kind.strip() == "Type" else naturals).extend(names.split())
        else:
            # Lean may print generated names for the instance binders.
            instance = re.sub(r"^\s*[\w✝'.]+\s*:\s*", "", part)
            instance = " ".join(instance.split())
            prime = re.fullmatch(r"Fact (?:\(Nat\.Prime ([pq])\)|([pq])\.Prime)", instance)
            baseline._require(prime or instance == "Fintype ι", "unexpected Lean instance")
            classes.append((prime[1] or prime[2]) if prime else instance)
    baseline._require(len(required) == len(naturals)
                      and set(naturals) == required and types == ["ι"]
                      and sorted(classes) == ["Fintype ι", "p", "q"], "wrong Lean parameters")
    baseline._require(_tokens(rest) == _tokens(_BODY[name]), "changed interface statement")


def _inspect(text):
    clean = text.replace("\r\n", "\n")
    baseline._require(not baseline._DIAGNOSTIC.search(clean), "unsafe Lean interface diagnostic")
    clean = _LOCATION.sub("", clean)
    reports = list(baseline._REPORT.finditer(clean))
    baseline._require(tuple(m[1] for m in reports) == TARGETS, "missing or unexpected interface axiom report")
    first, second = reports
    baseline._require(not clean[first.end():second.start()].strip() and not clean[second.end():].strip(),
                      "extra interface output")
    statements = clean[:first.start()].strip()
    left, sep, right = statements.partition("\n" + LOWER)
    baseline._require(sep, "missing lower statement")
    _statement(LOG, left)
    _statement(LOWER, LOWER + right)
    return {m[1]: baseline._members(m[2]) for m in reports}


def _decode(encoded, digest):
    raw = base64.b64decode(encoded, validate=True)
    baseline._require(0 < len(raw) <= _LIMIT * _CHUNK * 3 // 4 and
                      base64.b64encode(raw).decode("ascii") == encoded,
                      "invalid interface encoding")
    baseline._require(sha256(raw).hexdigest() == digest, "interface digest mismatch")
    return raw.decode("utf-8")


def _separate(lines, run):
    """Pass all ordinary events unchanged to the frozen dual-audit verifier."""
    original = []
    parts = []
    count = digest = None
    after_audit = ended = False
    for stage, value in baseline._events(lines, run):
        baseline._require(not ended, "event after terminal marker")
        if stage == "INTERFACE":
            part = _FRAGMENT.fullmatch(value)
            baseline._require(part and after_audit and digest is None, "unexpected interface fragment")
            index, total, data = part.groups()
            baseline._require(int(index) == len(parts) + 1 <= int(total) <= _LIMIT
                              and count in (None, int(total))
                              and (index == total or len(data) == _CHUNK), "invalid interface sequence")
            parts.append(data)
            count = int(total)
        elif stage == "INTERFACE_SHA":
            baseline._require(digest is None and count == len(parts)
                              and re.fullmatch(r"[0-9a-f]{64}", value), "invalid interface checksum record")
            digest = value
        else:
            baseline._require(not parts or digest is not None, "interrupted interface record")
            if stage == "AUDIT" and value == "InstanceAudit":
                after_audit = True
            if stage == "OK":
                ended = True
            original.append(f"FREGE_BUILD {run} {stage} {value}")
    baseline._require(ended and digest is not None, "incomplete interface receipt")
    return original, "".join(parts), digest


def verify(lines: list[str], run: str) -> dict:
    """Verify both original audits and the independent, uncompressed CLI output."""
    original, encoded, digest = _separate(lines, run)
    result = baseline.verify(original, run)
    text = _decode(encoded, digest)
    result["interface"] = dict(text=text, sha256=digest, axioms=_inspect(text))
    return result
