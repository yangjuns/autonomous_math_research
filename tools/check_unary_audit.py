"""Recheck the five pinned conditional statements from scratch, with no network."""
from hashlib import sha256
from pathlib import Path
import re

from lab import isolate
from tools import diagonal_review, reindex_review

BASE = Path(__file__).resolve().parents[1]
HASH = "7b8f09d719d568250a32781017b7dc5112f9a529b4992f74b7bb0512fff169d7"


def check():
    raw = (BASE/'proofs/UnaryAudit.lean').read_bytes()
    text = raw.decode()
    names = ['diagonal','noEventualAgreement','arbitraryPositions','necessity','sufficiency']
    targets = [*diagonal_review.TARGETS.values(), *reindex_review.TARGETS[2:]]
    if sha256(raw).hexdigest() != HASH or re.findall(r'^theorem (\w+)', text, re.M) != names:
        raise ValueError('unexpected revision')
    for name, target in zip(names, targets, strict=True):
        if f'theorem {name} :\n    {target} :=' not in text:
            raise ValueError('statement drift')
    result = isolate.run(['/lean/bin/lean','--stdin'],
                         [(BASE/'.tools/lean-4.19.0-linux','/lean')], text, output_limit=16384)
    expected = ["'UnaryAudit."+name+"' does not depend on any axioms" for name in names[:-1]]
    expected.append("'UnaryAudit.sufficiency' depends on axioms: [propext, Classical.choice, Quot.sound]")
    if result.returncode or result.stdout.splitlines()!=expected:
        raise ValueError('clean Lean check failed')
    return dict(conditional=names, sha256=HASH, final_proof=False)


if __name__=='__main__':
    print(check())
