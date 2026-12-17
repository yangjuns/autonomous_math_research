# Statement and proof audit

The target is `AffineError.weighted_error` in Lean 4.19.0. The file imports Std. All counts are integers, so the displayed inequality uses twice the positive count and no division.

* `V n` is a recursively defined binary cube with one point at dimension zero. `add` uses bitwise exclusive or. Each simultaneous pair of one bits flips the sign in `chi`. The recursion defining `total` visits the two first-coordinate choices and recurses on their tails. `pairs` sums over ordered pairs.
* Each `Certificate` holds one membership predicate independent of either input. The fields `unit` and `invariant` are exactly the two conditions on K in the statement. The two arbitrary functions `active` and `offset` take only the first vector. `accepts` uses that bit and one translated membership test.
* `orthogonality` and `spike` implement the sum over the first vector. The proof of `mass_nonneg` uses translation to cancel signs. `mass_total` sums over the fixed kernel. `fibre_bound` handles both the inactive case and the translate. These yield `one_certificate`.
* `count` uses filtered list length. `many_certificates` sums with multiplicity. The two integer indicators `missed` and `falsePositive` count individual pairs once. `positive_twice` evaluates the left side. The final theorem quantifies over all dimensions, finite lists and natural D. Its sole additional hypothesis caps multiplicity on every negative pair. The proof also covers zero dimension, the empty list and zero cap.

The scope is independent of the ordered CNF reveal bound. No prior manuscript or computational search is a dependency. From the collection root run `python3 verify.py --jobs 1` to rebuild and inspect the declarations in fresh directories.

```
39efdc469aa227df94ff26543d96962e284558cd5a78a1f2abeaa26ff810b507  Main.lean
91a772a3e554b75b8fe711ded24bb95b6b8ecea4d8c5c4b47f3f996bfe01afd7  paper.md
#print axioms AffineError.character
#print axioms AffineError.shift
#print axioms AffineError.orthogonality
#print axioms AffineError.spike
#print axioms AffineError.mass_nonneg
#print axioms AffineError.mass_total
#print axioms AffineError.fibre_bound
#print axioms AffineError.one_certificate
#print axioms AffineError.many_certificates
#print axioms AffineError.positive_twice
#print axioms AffineError.weighted_error
```
