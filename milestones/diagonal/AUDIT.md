# Statement and dependency audit

All targets are in the namespace `DiagonalSelection`. This note is independent of the other manuscripts. The only implicit import of Main.lean is Lean's Init. The dependency check allows only the standard axioms propext, Classical.choice and Quot.sound.

* Theorem 1 uses `Disagrees` for negated logical equivalence. The target D is fixed. `Patch` quantifies over every row and every cutoff and requires a single replacement row for all columns at that cutoff. `Covers` requires surjectivity, with no injectivity condition. `necessity` and `cover` give the two implications of `criterion`. The former needs prefix replacement. The latter works for every available relation.
* `along` and `visits` prove that every request occurs in the diagonal traversal. `recurrence` proves the equivalence of properties 2 and 3 for arbitrary relations. `Robust` uses a subrelation with a separate tail threshold for each row, exactly finite deletion on that row. It tests every legal prefix of every length including zero. `robustness` assumes inhabited original columns so the clause cannot hold vacuously. `robustDiagonal` includes that condition explicitly and gives the equivalence of properties 1 and 4.
* Theorem 2 is `extension`. Both S and p are arbitrary. The hypothesis on p and the agreement conclusion apply only on S. The two alternatives on the right are exactly membership in the displayed union. No prefix closure is needed.
* Theorem 3 is `columnDeletion`. The resulting relation keeps precisely the allowed pairs whose row differs from a single index j. Thus the only possible loss at any column is the pair with that index. The conclusion keeps all columns inhabited and negates existence of a cover on the original row index set. `tailsExample` verifies prefix replacement, existence of a cover and pairwise distinct rows in the example.
* There is no machine enumeration, running time assumption, or complexity separation in any declaration. The historical reference supplies context only.

From the collection root run `sha256sum -c SHA256SUMS` and `python3 verify.py --jobs 1` with Lean 4.19.0. The verifier builds the source in a fresh directory, checks each declaration is a theorem of that module, and checks its reported axioms.

```
b98a32638a02ed28ef1c6654010f46519930f1e49cd04f039a373542555ab80d  Main.lean
174aaa3ffd4f8f25a8266222771ec1738f4399b95db67ad46b929de37cd030f4  paper.md
#print axioms DiagonalSelection.necessity
#print axioms DiagonalSelection.cover
#print axioms DiagonalSelection.criterion
#print axioms DiagonalSelection.along
#print axioms DiagonalSelection.visits
#print axioms DiagonalSelection.recurrence
#print axioms DiagonalSelection.extension
#print axioms DiagonalSelection.robustness
#print axioms DiagonalSelection.robustDiagonal
#print axioms DiagonalSelection.columnDeletion
#print axioms DiagonalSelection.tailsExample
```
