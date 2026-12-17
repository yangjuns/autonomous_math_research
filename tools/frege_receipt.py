"""Verify both AC0P-Frege Lean CLI audits from one serial run.

The caller must select the approved instance and its run id. Parsing a
transcript alone cannot authenticate a machine or establish provenance.
"""
import base64
import binascii
from hashlib import sha256
import re
import zlib


COMMIT = "28f4fcd20026866803f4dd465e23a21c1c88f4e0"
TOOLCHAIN = "0a0a3208617e9eab92f1041efa83ad94d405e69d172fb654a62dbfa9fbc5313b"
MATHLIB = "69552756cd8a2d2d48763cf7279fd814d6a1224d"
PUBLIC_TOTAL = 1459  # ModularLower.md, including private and generated lemmas
GROUPS = ("RankApprox", "PhaseCheck", "SpectrumCheck", "ModFrege", "Rademacher",
          "GUEModel", "GUEBarrier", "GUEStein", "GUEWindow", "ModTree")
AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
TARGETS = {
    "ModularLower": (
        "ModTree.for_every_prime", "ModTree.Refutes.compile", "GUEWindow.for_every_prime",
        "GUEWindow.exponential", "GUEWindow.superpoly", "GUEWindow.invariant_law",
        "GUEWindow.good_spectrum", "GUEModel.law", "GUEBarrier.h_zero", "GUEBarrier.j_zero",
        "Rademacher.bounds", "PhaseCheck.Stable.package", "RankApprox.common",
        "ModFrege.exponential",
    ),
    "InstanceAudit": ("audit",),
}
MAX_RAW = 1 << 20  # per CLI audit, including stderr
MAX_PARTS = 256
MAX_ENCODED = MAX_PARTS * 640
_REPORT = re.compile(
    r"(?m)^[ \t]*'([A-Za-z0-9_.]+)'\s+(?:does\s+not\s+depend\s+on\s+any\s+axioms|"
    r"depends\s+on\s+axioms:\s*\[([A-Za-z0-9_.,\s]+)\])[ \t]*$"
)
_DIAGNOSTIC = re.compile(
    r"(?i)\b(?:error|panic|sorry|sorryAx|admit|native_decide|unsafeCast|ofReduceBool|ofReduceNat)\b"
    r"|[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _unpack(encoded, expected):
    """One zlib stream, canonical standard base64, no trailing bytes or second frame."""
    _require(0 < len(encoded) <= MAX_ENCODED, "invalid encoded audit size")
    try:
        blob = base64.b64decode(encoded, validate=True)
        _require(base64.b64encode(blob).decode("ascii") == encoded, "noncanonical base64")
        _require(blob.startswith(b"\x78\xda"), "unexpected zlib header")
        decoder = zlib.decompressobj()
        raw = decoder.decompress(blob, MAX_RAW + 1)
    except (binascii.Error, zlib.error) as exc:
        raise ValueError("invalid compressed audit") from exc
    _require(0 < len(raw) <= MAX_RAW and decoder.eof
             and not decoder.unused_data and not decoder.unconsumed_tail, "incomplete or oversized audit")
    _require(sha256(raw).hexdigest() == expected, "audit digest mismatch")
    return raw.decode("utf-8")


def _members(payload):
    if payload is None:
        return []  # explicit "does not depend on any axioms"
    names = [name.strip() for name in payload.split(",")]
    _require(len(names) == len(set(names)) and set(names) <= AXIOMS, "invalid Lean axiom set")
    return names


def _counts(tail, total):
    # Lean may fold a logInfo across lines. Match the complete suffix.
    words = " ".join(tail.split())
    groups = {}
    for group in GROUPS:
        count = re.match(group + r": ([1-9][0-9]{0,8}) ", words)
        _require(count, "missing, repeated or invalid theorem group")
        groups[group] = int(count[1])
        words = words[count.end():]
    _require(words == f"Axiom check passed for {total} project theorems "
                      "(including private and generated lemmas)." and sum(groups.values()) == total,
             "invalid Lean theorem total")
    _require(total == PUBLIC_TOTAL, "public theorem count differs from 1459, manual review required")
    return groups


def _inspect(name, text, total):
    # Only strip CLI location and info prefixes from the working copy.
    clean = text.replace("\r\n", "\n")
    _require(not _DIAGNOSTIC.search(clean), "unsafe Lean diagnostic")
    clean = re.sub(r"(?m)^[ \t]*(?:info:[ \t]*)?(?:(?:[./\w-]+/)?" + name
                   + r"\.lean:[0-9]+:[0-9]+:[ \t]*(?:info:[ \t]*)?)?", "", clean)
    reports = list(_REPORT.finditer(clean))
    _require(tuple(match[1] for match in reports) == TARGETS[name], "unexpected Lean declarations")
    deps = {match[1]: _members(match[2]) for match in reports}
    before = _REPORT.sub("", clean[:reports[-1].end()])
    _require(not re.search(r"(?i)\baxioms?\b", before)
             and not re.search(r"(?m)^(?:" + "|".join(GROUPS) + r"):", before),
             "extra or malformed Lean audit")
    tail = clean[reports[-1].end():]
    if name == "InstanceAudit":
        _require(not tail.strip(), "unexpected instance audit output")
        return deps, {}
    return deps, _counts(tail, total)


_HEADER = (("START", None), ("SOURCE", COMMIT), ("TOOLCHAIN", TOOLCHAIN),
           ("CACHE", MATHLIB), ("BUILD", None), ("AUDIT", "ModularLower"),
           ("AUDIT", "InstanceAudit"))
_FRAGMENT = re.compile(r"(ModularLower|InstanceAudit):([1-9][0-9]{0,3}):([1-9][0-9]{0,3}):"
                       r"([A-Za-z0-9+/=]{1,640})")
_OK = re.compile(r"([1-9][0-9]{0,8}):([a-f0-9]{64}):([a-f0-9]{64})")


def _events(lines, run):
    _require(type(run) is str and re.fullmatch("[a-f0-9]{32}", run), "invalid run id")
    _require(type(lines) is list and 0 < len(lines) <= 1100, "invalid receipt size")
    prefix = f"FREGE_BUILD {run} "
    seen = set()
    for line in lines:
        _require(type(line) is str and len(line) <= 768, "invalid serial line")
        line = line.removesuffix("\n").removesuffix("\r")
        _require(line.startswith(prefix) and line.isascii() and line.isprintable(), "wrong serial prefix")
        if line in seen:
            continue
        seen.add(line)
        stage, _, payload = line[len(prefix):].partition(" ")
        _require(payload and stage != "ERROR", "failed or malformed serial stage")
        yield stage, payload


def verify(lines: list[str], run: str) -> dict:
    """Return both inspected transcripts or raise ValueError, including while incomplete."""
    position = 0
    current = None
    epoch = log_size = 0
    times = {}
    parts = {name: [] for name in TARGETS}
    next_audit = iter(TARGETS)
    expected_name = next(next_audit)
    expected_parts = None
    size = 0
    done = None
    for stage, payload in _events(lines, run):
        _require(done is None, "data after terminal marker")
        if stage == "PROGRESS":
            mark = re.fullmatch(r"([A-Za-z]+):([1-9][0-9]{0,11}):(0|[1-9][0-9]{0,18})", payload)
            _require(mark and mark[1] == current and int(mark[2]) >= epoch
                     and int(mark[3]) >= log_size, "invalid progress")
            epoch, log_size = int(mark[2]), int(mark[3])
        elif position < len(_HEADER):
            kind, value = _HEADER[position]
            _require(stage == kind, "missing or out-of-order stage")
            if value is None:
                _require(re.fullmatch(r"[1-9][0-9]{0,11}", payload)
                         and int(payload) >= epoch, "invalid stage timestamp")
                times[stage] = epoch = int(payload)
            else:
                _require(payload == value, "unexpected source, toolchain, cache or audit")
            current = payload if stage == "AUDIT" else stage
            log_size = 0
            position += 1
        elif stage == "DATA":
            current = None
            part = _FRAGMENT.fullmatch(payload)
            _require(part and part[1] == expected_name, "wrong audit fragment")
            name, index, count, fragment = part.groups()
            size += len(fragment)
            _require(int(index) == len(parts[name]) + 1 <= int(count) <= MAX_PARTS
                     and expected_parts in (None, count) and size <= MAX_ENCODED, "invalid fragment sequence")
            parts[name].append(fragment)
            expected_parts = count
            if index == count:
                expected_name = next(next_audit, None)
                expected_parts, size = None, 0
        else:
            _require(stage == "OK" and expected_name is None, "missing data or invalid stage")
            done = _OK.fullmatch(payload)
            _require(done, "invalid terminal marker")
    _require(done, "incomplete receipt")
    total = int(done[1])
    audits = {}
    for name, digest in zip(TARGETS, (done[2], done[3]), strict=True):
        text = _unpack("".join(parts[name]), digest)
        deps, counts = _inspect(name, text, total)
        if name == "ModularLower":
            groups = counts
        audits[name] = dict(text=text, sha256=digest, axioms=deps)
    return dict(run=run, commit=COMMIT, toolchain_sha256=TOOLCHAIN, mathlib_rev=MATHLIB,
                started=times["START"], build_started=times["BUILD"], theorem_count=total,
                groups=groups, audits=audits)
