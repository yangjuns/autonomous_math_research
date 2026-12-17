"""Recompile only the independently audited sparse selection theorems, offline."""
from hashlib import sha256
from pathlib import Path
import re

from lab import isolate

SOURCE = Path(__file__).resolve().parents[1] / "proofs/SparseWitness.lean"
REVISION = "8b009bb982f54efc8dcfe984fe066f1a6f538deffc02b2b5cd4d4a35ef73f911"
NAMES = ("firstExists", "firstUnique", "countByRequests", "prefixBound",
         "recurringHits", "escapes", "along", "visits", "coordinates",
         "logSchedule", "locality", "logDiagonal")


def check():
    raw = SOURCE.read_bytes()
    text = raw.decode()
    if sha256(raw).hexdigest() != REVISION or tuple(re.findall(r"^theorem (\w+)", text, re.M)) != NAMES:
        raise ValueError("sparse selection revision changed")
    inspection = "".join("#print axioms SparseWitness." + name + "\n" for name in NAMES)
    result = isolate.run(["/lean/bin/lean", "-j1", "-DwarningAsError=true", "--stdin"],
                         [(isolate.LEAN, "/lean")], text + inspection, output_limit=16384)
    expected = []
    for name in NAMES:
        deps = "[propext, Quot.sound]" if name in ("along", "visits") else "[propext, Classical.choice, Quot.sound]"
        suffix = "does not depend on any axioms" if name == "firstUnique" else "depends on axioms: " + deps
        expected.append(f"'SparseWitness.{name}' {suffix}")
    if result.returncode or result.stdout.splitlines() != expected:
        raise ValueError("sparse selection axiom or compilation mismatch")
    return dict(conditional=list(NAMES), sha256=REVISION, final_proof=False,
                scope="prefix cardinality, finite dependence, conditional escape")


if __name__ == "__main__":
    print(check())
