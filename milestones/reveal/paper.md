# Counting satisfying assignments with a prescribed number of reveals in an ordered CNF

Research note · Lean 4.19.0

## Abstract

Fix an ordered list of clauses of width at most $w$. Start with a Boolean assignment and a mask of $t$ live coordinates. Scan the list, revealing every live coordinate of a clause whenever its fixed literals fail to satisfy it. We count pairs in which the assignment satisfies the entire list and the scan reveals exactly $s$ coordinates. For $n\ge (12w+1)t$, their number times $3^s$ is at most $2^n\binom nt$. The key observation is that a modified assignment tells the decoder which clauses caused reveals. This lets the record use positions within a clause without storing clause indices or the initial mask.

## Model and statement

All parameters are natural numbers. A clause on $n$ coordinates specifies a used subset $U$, a preferred bit $b_i$ for each used coordinate, and distinct positions $p_i$ in $\{0,\ldots,w-1\}$ for these coordinates. In the formal representation both bit and position maps are total, with unused entries ignored. An assignment $y$ satisfies the clause if $y_i=b_i$ for some $i\in U$. The list $F$, its order and its position maps are fixed across all inputs.

The input is a pair $(y,M)$ of bit vectors, identifying $M$ with its set of live coordinates. Starting at the first clause, apply the following rule to each clause in order.

1. If some $i\in U\setminus M$ has $y_i=b_i$, skip the clause.
2. Otherwise reveal $D=U\cap M$ and replace $M$ by $M\setminus D$.

The assignment used for all tests remains $y$. The reveal count is the total number of coordinates removed, so one clause can contribute several reveals.

**Theorem.** Let $A$ be any list of distinct input pairs. Suppose each assignment satisfies every clause, each initial mask has weight $t$, and each scan makes exactly $s$ reveals. Then

$$
|A|\le 2^n\binom n{t-s}(4w)^s.
$$

Here subtraction in the lower index truncates at zero. If $n\ge 12wt+t$, then

$$
|A|\,3^s\le 2^n\binom nt.
$$

In particular the second bound holds for every $r,s$ with $t=32(r+1)$, $w\ge 1$ and $n\ge 512w(r+1)$. The reference count includes every assignment and every initial mask of weight $t$, even when the assignment fails to satisfy $F$.

## Proof

**Encoding.** For each clause that causes a reveal, save the pairs $(p_i,y_i)$ for $i\in D$ in increasing coordinate order as one step. In an output copy of $y$, replace each revealed bit by $1-b_i$ for the clause that revealed it. Each coordinate is written at most once. Append the final mask and the ordered steps to this modified vector.

**Recovering a step.** Consider the first clause of the current suffix and the modified vector for that suffix. A coordinate fixed at entry to the suffix retains its original value throughout. If the clause was skipped, a satisfying fixed literal therefore remains true in the modified vector. If it was processed, all fixed literals were false and every live literal in the clause was written false. Hence satisfaction on this vector determines whether to skip the clause.

In the processed case consume the next step. Distinct positions within the clause identify every revealed coordinate and its saved bit. Restore these bits. The result is precisely the modified vector for the remaining suffix, since the restored coordinates were already fixed on entry to that suffix. Apply induction to the suffix with the remaining steps and the same final mask. This recovers the assignment and the mask after the current clause. Adding back the recorded coordinates recovers the mask before it. In the skipped case induction applies without any change. For an empty suffix the supplied vector and final mask are the original pair. This proves injectivity with explicit steps.

**Packing and counting.** On satisfying inputs every processed clause has a satisfying live literal, so each step is nonempty. Attach one end-of-step bit to each saved pair and concatenate the steps. Splitting at these markers recovers the steps. Each token has $4w$ possible values, and the number of tokens equals the loss of mask weight. Thus the code consists of an $n$-bit vector, a mask of weight $t-s$, and a word of length $s$. Enumerating these three components gives the first bound by injectivity. This enumeration need only cover the image.

**Geometric estimate.** The empty input list is immediate. Otherwise $s\le t$. Write $B_k=\binom nk$ using Pascal's recurrence. The adjacent identity

$$
(k+1)B_{k+1}+k B_k=n B_k
$$

follows by induction on $n$ using the recurrence. For $k<t$, the scale assumption implies $12w(k+1)+k\le n$. Substitution and cancellation of $k+1$ give $12w B_k\le B_{k+1}$. Iterating from $t-s$ to $t$ yields $(12w)^s B_{t-s}\le B_t$. Multiply the first bound by $3^s$ to conclude. Finally $32(12w+1)\le512w$ for $w\ge1$, which proves the stated specialization.

## A tail bound with multiple possible witnesses

The formula may now be a witness. Fix a list of $K$ ordered formulas, all on the same $n$ coordinates with the same width bound $w$. Consider a list of $N$ distinct assignment and mask pairs with mask weight $t$. For each pair require at least one formula in the fixed list that is satisfied by the assignment and whose scan reveals at least $d$ coordinates. Different pairs may use different formulas.

If $n\ge (12w+1)t$, then

$$
2\cdot 3^d N\le 3K\cdot 2^n\binom nt.
$$

In particular, for $K\le 2^r$, $d=r+3$, $t=32(r+1)$, $w\ge 1$ and $n\ge 512w(r+1)$,

$$
18N\le 2^n\binom nt.
$$

**Proof.** For one formula write $B=2^n\binom nt$. The bound for the exact layer $d$ gives at most $B/3^d$ pairs. The remaining pairs have at least $d+1$ reveals. Starting with the empty tail above $t$ and descending, the bound $3B/(2\cdot 3^{d+1})$ for the remainder gives $3B/(2\cdot 3^d)$ for the whole tail. For several formulas assign each pair to its first qualifying witness. Each resulting list is duplicate-free and satisfies the single-formula estimate. Adding the estimates gives the first inequality, including when $K=0$. The special choice of parameters satisfies the scale condition. Using $K\le 2^r\le 3^r$ and cancelling $3^r$ gives the second inequality.

## Formal scope

The Lean namespace is `ProjectionDecode`. In `Main.lean`, `visible`, `unmark` and `encode_injective` establish recovery with explicit steps. The packed version uses `nonempty_steps`, `read_all`, `compress_injective` and `compress_length`. In the same file, `image_nodup` and `compress_count` give the first inequality, `geometric` and `compress_geometric` give the second, and `short_count` gives the specialization.

The tail estimates are formalized by `compress_tail`, `short_tail`, `compress_tail_cover` and `short_tail_union`. Their common list of candidate formulas is fixed before choosing a pair. A witness may depend on that pair. The reference count still includes all assignments. These estimates do not establish a lower bound for general algorithms.
