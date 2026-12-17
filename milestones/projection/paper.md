# Exact clause cost of binary inner-product orthogonality with an affine side condition

**Research note · Lean 4.19.0**  
[Definitions and proofs](Main.lean) in the namespace `Projection`

## Statement

For two strings $x,y$ of $n$ bits each, define

$$
d_n(x,y)=\bigoplus_{i=1}^n (x_i\land y_i).
$$

We want to accept exactly the inputs with $d_n(x,y)=0$. Our representation is a conjunction of a CNF on the original $2n$ bits and a single free side condition $A$ on those same bits. We call $A$ affine if it is closed under coordinatewise XOR of any three of its members. This closure is the only property required of the side condition. There are no auxiliary variables. Clauses may have any length. We count clauses with repetitions.

**Theorem.** For every integer $n\ge 0$, every exact representation in this model has a universally true side condition and at least

$$
\frac{3^n-1}{2}
$$

clauses. There is an exact CNF attaining the bound with the constant true side condition.

## Proof

The accepted inputs include $(x,0)$, $(0,y)$ and $(0,0)$ for arbitrary $x,y$. Each satisfies $A$. Their XOR is $(x,y)$, so the side condition holds everywhere.

A clause rejects an input precisely when all of its literals are false. If two inputs are rejected by a clause, every coordinatewise mixture of them is also rejected by it. Each literal still sees its falsifying bit. We call any set closed under this mixing operation a box.

We bound the number of boxes needed to cover exactly the inputs with $d_n=p$, for either bit $p$. Write

$$
T_n(0)=3^n+1,\qquad T_n(1)=3^n-1.
$$

We prove that twice the number of boxes is at least $T_n(p)$. At $n=0$ the only input has parity zero, giving the required bounds. For the induction step, split off the first pair of bits, leaving $n$ pairs. Look at the three slices with first pair $01$, $10$, or $11$.

A box in the cover cannot meet two of these slices. If it meets both $01$ and $10$, take the tail from its $01$ point and mix the first pair to $11$. This changes parity while staying inside the box. If it meets $11$ and either of the other slices, the same contradiction follows by putting $11$ ahead of the other point's tail.

Restrict the boxes meeting each slice to that slice and remove the first pair. Each resulting family is an exact box cover on the tail. The first two cover parity $p$, the third covers parity $1-p$. Since no box was counted twice, the lower bound on twice the original count is

$$
2T_n(p)+T_n(1-p)=T_{n+1}(p).
$$

Use $p=1$ and the rejection boxes of the clauses to obtain the stated lower bound.

For equality, construct a list of clauses whose rejection sets cover exactly parity $p$. On zero pairs use one empty clause for $p=0$ and the empty list for $p=1$. Given the tail lists, form the following three groups by adjoining literals to each clause.

| Tail parity | Added literals | First pair allowing rejection |
|---|---|---|
| $p$ | $x_1$ | $00,01$ |
| $p$ | $y_1$ | $00,10$ |
| $1-p$ | $\neg x_1,\neg y_1$ | $11$ |

Together these groups reject exactly the desired parity, including the overlapping case $00$. Their sizes follow the same recurrence with equality. The list rejecting parity one therefore has the desired cost.

## Formal correspondence and limits

In [Main.lean](Main.lean), `Exact` uses both directions of acceptance. The last bit in each literal specifies its falsifying value. `box_reject` verifies the mixing property, `incompatible` and `three_parts` justify the disjoint counting step, and `lower` works for arbitrary lists of boxes. `sharp_lower` combines this with the elimination of the side condition. `build`, `size` and `complete` supply the explicit construction for `sharp_upper`.

This concerns exact representation on the given variables. It does not bound the time needed to decide satisfiability or to compute the inner product. It gives no bound for formulas with auxiliary variables, and it does not resolve P versus NP. We make no priority claim.
