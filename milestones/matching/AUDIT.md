# Audit of the cyclic matching construction

The [manuscript](paper.md) and [formalization](Main.lean) correspond at the following SHA-256 digests.

```text
5830be5f648bc2c53d5f8d3079dc17b711ad6e326ded88262643f0f5f03f45b7  Main.lean
043b7e3fb115ae2296e2705830606a51124699c6d505edacd5c90d6ed5941594  paper.md
```

## Definitions and quantifiers

All identifiers are in `Matching`. For every natural number `n`, `ring n` constructs a cycle on `Fin (n+1)` and proves both inverse laws and constancy of every Boolean function invariant under the successor. Taking $m=n+1$ covers all positive sizes. The structural theorems accept any such cycle, so the concrete construction requires no unproved hypothesis.

The three parts are separate copies of `Point I = I × Fin 4`, distinguished by the endpoint maps `R`, `C`, `S` and by separate color functions. The edge type is `I × Fin 12`. The indices in order are 011, 022, 033, 102, 123, 130, 203, 210, 231, 301, 312 and 320. Only edge 9 (301) sends its symbol to the next block.

| Claim | Formal check |
| --- | --- |
| Linearity | `linear` recovers equality of the edge indices from equality in any pair of parts. |
| Cubic incidence | `regular` proves `Star` for each part at every block and local label. The three listed edges are distinct and membership is equivalent to incidence for every edge. `fromSym` uses the predecessor for edge 9. |
| Connectivity | `connected` compares all three vertex colors at any point to the row-0 color of any block under the monochromatic-edge hypothesis. |
| Both certificates | `Loads` sums over precisely the stars above. `certificates` checks positive unit numerators with common denominator three by clearing that denominator, and checks the displayed `signed` weights at right-hand side one. `signed_range` checks that all twelve coefficients lie in the stated four-element set. |
| Matching model | `Packing` means nonnegative integral weights with all vertex loads at most one. `total` sums the twelve weights in row order. `size` sums these totals once per block. |
| Obstruction | `partial_bound` drops edge 9 from the local symbol-1 constraint. `block_bound` derives that relaxed constraint from the actual star by nonnegativity. `no_perfect` rules out nonnegative integral unit loads on every nonempty cycle. |
| Exact optimum | `three` selects indices 0, 3 and 11. `attain` proves feasibility. `exact_matching` combines a universal upper bound with an existential witness for every `n`. |

The human-readable permutation table illustrates the local check. Lean proves the bound directly from the incidence inequalities, independently of that table. The bibliography and historical comparison are background. This audit does not assess priority or peer review.

## Clean build

Lean 4.19.0 (commit `6caaee842e94`) compiled the source in an empty directory with `LEAN_PATH=.` and warnings treated as errors. The dependency list contained only `Init` and `Std`. A fresh import reported only `propext` for `linear`, `regular`, `connected`, `certificates`, `signed_range` and `attain`. The remaining four checks reported `propext` and `Quot.sound`.

```lean
import Main
#print axioms Matching.linear
#print axioms Matching.regular
#print axioms Matching.connected
#print axioms Matching.signed_range
#print axioms Matching.certificates
#print axioms Matching.partial_bound
#print axioms Matching.block_bound
#print axioms Matching.no_perfect
#print axioms Matching.attain
#print axioms Matching.exact_matching
```
