# Verification record

The certificate concerns a fixed ordered formula, distinct satisfying assignment–mask pairs and exactly s revealed variables. The reference count includes all assignments. Natural subtraction truncates at zero. The two inequalities correspond to compress_count and compress_geometric. The last choice of parameters is short_count. The additional tail result allows any witness from a fixed list of K formulas. The parameter d is a lower threshold for the reveal count. The input pairs are distinct, even when more than one witness qualifies. The bounds are unconditional counts. No general complexity lower bound is asserted.

Lean 4.19.0 with Std. The checker rebuilds the proof in a fresh directory and checks each declaration and its dependencies.

```
c92057fd9b247e98e8bff749e46c0b0e00e3aebf8db0a21128f2479836a913e6  paper.md
163b6ced4672ff1ed08be063ebc7f176c19a2001cc685f65715a64e20d88abdb  Main.lean
#print axioms ProjectionDecode.encode_injective
#print axioms ProjectionDecode.compress_injective
#print axioms ProjectionDecode.compress_length
#print axioms ProjectionDecode.image_nodup
#print axioms ProjectionDecode.compress_count
#print axioms ProjectionDecode.geometric
#print axioms ProjectionDecode.compress_geometric
#print axioms ProjectionDecode.short_count
#print axioms ProjectionDecode.compress_tail
#print axioms ProjectionDecode.short_tail
#print axioms ProjectionDecode.compress_tail_cover
#print axioms ProjectionDecode.short_tail_union
```
