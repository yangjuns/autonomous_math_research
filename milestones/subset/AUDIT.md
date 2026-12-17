# Proof audit for the first rejecting modulus

The [paper](paper.md) and [Lean source](Main.lean) have the following SHA-256 digests.

```text
50d9426d6265a1a83a2825ff14e4d6370140830dc3dde2b63c559bce0ae9e6b9  paper.md
06d011178cc45ca73f68973af364439b1dc30c1389f037b62e320d87506c05b2  Main.lean
```

## Model

All input weights, targets and moduli are natural numbers. In `SubsetResidues`, `Reach` requires the sum of a sublist to equal the proposed sum. `Test` requires one sublist before quantifying over all listed moduli. Repetitions are allowed. The paper uses positive moduli. The formal classifications also cover zero via Lean's natural remainder operation. `period` folds least common multiples with initial value one. `grouped` checks the equivalence of simultaneous remainder equalities and divisibility of the absolute deviation, represented by `gap`.

`Split` sends each successive item to exactly one of two sublists, preserving order. `complement` constructs the second sublist. `two_witnesses` proves both sublists meet the same group's constraints for any balanced list passing that group. This gives support for each original item individually. The theorem assumes no prior variable restrictions.

## Statement review

### Universal upper bound

`SubsetResidues.upper_bound` quantifies over arbitrary lists of natural numbers, including repetitions and zero weights. The hypotheses are balance, the strict per-entry bound and exact infeasibility. It produces a singleton test failure strictly between half the target and the target. The private lemmas `pull`, `largest` and `fill` justify deletion of one maximum and the interval argument with actual sublists.

### Dense family

All names below belong to `DenseResidues`. The parameter `k : Nat` includes zero.
`block` is the recursive list before the last weight is added.
`block_data` and `block_reach` give its size, sum, distinctness, weight bounds and exact attainable sums.
`weights` prepends the final weight. `data` proves the four input properties for this list.
`spectrum` characterizes reachability of every natural sum using the absolute deviation from `target`.
`impossible` rules out equality. `classification` quantifies over every list of moduli using
`SubsetResidues.Test` and `SubsetResidues.period`. `first_failure` specializes to singleton lists. `sharpness` packages these results with a target above any given bound.

### Two intervals and bounded groups

Names here belong to `SubsetResidues`. The second family uses `bits` and `weights` at every natural parameter, including zero. `data` checks the count, total, distinctness and bounds on each weight. `insert` handles the choice of a head item and `binary` classifies all small-weight sums. `spectrum` checks both directions of the reachability criterion for every sum. `impossible` excludes an exact solution. `band_divisor` proves closure under positive divisors. `classification` checks the passing criterion for all lists, while `first_failure` covers every smaller positive modulus and the claimed rejection.

`period_bound` bounds a group's least common multiple by the power of its positive modulus bound. `small_groups` quantifies over every list up to a length bound and requires the displayed numerical inequality. `example32` proves the universal three-modulus statement and rejection by the four specified moduli. Numerical checks use kernel reduction.

The results apply to feasibility of individual groups. They give no complexity lower bound, priority claim or peer-review status.

## Clean build

Lean 4.19.0 checked the source in a fresh directory with `LEAN_PATH=.` and `-DwarningAsError=true`. The direct imports were the toolchain's `Init` and `Std`. The following checks on a fresh import reported only dependencies from `propext`, `Classical.choice` and `Quot.sound`.

```lean
import Main
#print axioms SubsetResidues.data
#print axioms SubsetResidues.spectrum
#print axioms SubsetResidues.impossible
#print axioms SubsetResidues.grouped
#print axioms SubsetResidues.classification
#print axioms SubsetResidues.first_failure
#print axioms SubsetResidues.small_groups
#print axioms SubsetResidues.example32
#print axioms SubsetResidues.two_witnesses
#print axioms DenseResidues.data
#print axioms DenseResidues.spectrum
#print axioms DenseResidues.impossible
#print axioms DenseResidues.classification
#print axioms DenseResidues.first_failure
#print axioms SubsetResidues.upper_bound
#print axioms DenseResidues.sharpness
```
