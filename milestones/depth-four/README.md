# Four adaptive queries versus eleven fixed variables in width-five CNF

[Paper (PDF)](paper.pdf) · [Main theorem](Main.lean) · [Expanded specification](Audit.lean) · [Check log](verification.txt)

For finite CNF formulas with at most five literals on distinct variables
per clause, suppose a sequential tree can always reduce the formula to
width two using at most four queries. **Eleven fixed variables suffice,
and some formula requires all eleven.** The same example requires four
adaptive queries.

This is an AI-assisted preprint awaiting peer review. The Lean proof
covers the main theorem, both inequalities and the witness. We make no
claim about larger query budgets or a resolution of P versus NP.

## Recheck the proof

Use Lean 4.19.0 with its standard library and a POSIX shell. With that
toolchain installed, this needs no network, external proof certificates
or solver. Run from the repository root.

```sh
./verify.sh
```

The script copies only the nine Lean sources and the toolchain pin into
an empty directory, builds with warnings treated as errors, and checks
that the only axioms reported for the theorem are `propext`,
`Classical.choice` and `Quot.sound`.

## How to read the formal statement

[Page one](paper.pdf) embeds the statement of `WidthFive.sharp` directly
from [Main.lean](Main.lean). Page four reads the definitions from the
sources. The prose and formal statement still require human comparison.

| Question | Formal check |
|---|---|
| Which formulas qualify? | [Model](Model.lean) bounds every clause separately and rules out repeated variables. [Reduction](Reduction.lean) defines syntactic restriction. An empty clause never excuses another wide clause. |
| Can a tree stop early? | [Trees](Trees.lean) defines a recursive budget. The next variable is chosen before the answer, may name a dummy and cannot repeat on that path. Both branches must work. |
| Does a single fixed set work for all assignments? | [Semantics](Semantics.lean) quantifies over total assignments and proves the clause test equivalent. [Sets](Sets.lean) removes repeated and unused labels. |
| Why eleven? | [Upper](Upper.lean) proves the hypotheses of the two-query reduction from the tree itself. No external enumeration is assumed. |
| Is the bound attained? | [Lower](Lower.lean) gives eight explicit clauses and proves the bound for arbitrary lists. [Main](Main.lean) also excludes height three for that witness. |
| Are the predicates used as intended? | [Audit](Audit.lean) type-checks the main theorem against an expanded statement and checks boundary cases. |

## Check the release artifacts

Run `sha256sum -c SHA256SUMS` for a local consistency check. For a full
rebuild with the same typesetter, install the Python package
`typst==0.15.2` and run `python3 check_release.py` on Linux. This runs
the proof checks, compares their output and rebuilds the PDF from the
checked Lean sources and [paper.typ](paper.typ). The comparison is
byte-for-byte and may depend on the system fonts available.
