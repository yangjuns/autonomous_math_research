# Exact residual counts for disjoint not-all-equal triples

## Abstract

A cut in the variables of a Boolean formula leaves a family of functions on the unread bits, one function for each assignment to the read bits. We count these functions up to equality on every unread assignment. For disjoint pairs of opposite three-literal clauses, reading two bits per triple can yield more distinct functions than reading one. We give an exact count for every cut profile, including assignments that already force false. The proof uses a product rule for arbitrary independent Boolean blocks.

## Model and theorem

One block has three private Boolean variables and two clauses

$$
D(a,b,c)=(a\lor b\lor c)\land(\neg a\lor\neg b\lor\neg c).
$$

Take a finite list of blocks and conjoin them. Each variable occurs in just one block. Choose the cut separately in each block by naming the read variables first. Its stage is one of the following.

| Stage | Read | Unread | Distinct live functions |
| --- | --- | --- | ---: |
| fresh | none | a, b, c | 1 |
| one | a | b, c | 2 |
| two | a, b | c | 3 |
| full | a, b, c | none | 1 |

For each assignment to all read variables, the residual is the Boolean function of **all** unread variables obtained by substitution. A residual is live if it takes the value true at least once. An empty tuple has one possible assignment. The empty conjunction is true.

**Theorem.** For every list of stages, let $r$ count the blocks at stage one and $s$ count those at stage two. The number of distinct live residuals is

$$
2^r 3^s.
$$

The identically false function occurs exactly when at least one block is full. Thus the number of distinct residuals, including false when reachable, is

$$
2^r 3^s + \mathbf{1}_{\{\text{some block is full}\}}.
$$

## Proof

For a fresh block the sole residual is $D$ itself, which accepts $(0,0,1)$. At stage one, setting $a$ to 0 or 1 leaves respectively $b\lor c$ or $\neg b\lor\neg c$. Both accept $(0,1)$ and they differ at $(0,0)$. At stage two, the choices $00$, either mixed pair, and $11$ leave respectively $c$, true, and $\neg c$. All three functions are distinct and live. In a full block, $001$ gives true and $000$ gives false. The unread tuple is empty, so these exhaust the possibilities.

**Product rule.** Suppose two Boolean blocks have independent read assignments and independent unread assignments. If their respective numbers of distinct live residuals are $m$ and $n$, their conjunction has exactly $mn$ distinct live residuals.

Indeed, for residuals $f,g$ on unread domains $X,Y$, the conjunction on $X\times Y$ has satisfying set equal to the Cartesian product of the two satisfying sets. It is live exactly when both factors are live. Every pair of live residuals can be realized together because the read assignments are independent. A nonempty Cartesian product determines each factor by projection, so different pairs give different functions. This proves the product rule. When both read domains are nonempty, a false residual is reachable in the conjunction exactly when it is reachable in at least one factor.

Apply the rule inductively starting from the empty conjunction. Multiplying the live counts in the table gives the stated product. Every block has a read assignment, and only a full block can yield false. All assignments yielding false give the same function, accounting for the single extra term.

## Scope and formal correspondence

This is a count of functions at a specified cut. It gives no running-time bound for adaptive SAT solvers. In particular, the product argument requires private variables, so it does not cover gadgets linked by shared variables. No claim of priority or resolution of P versus NP is made.

[Main.lean](Main.lean) uses Lean 4.19.0 and imports only `Std`. All names below are in `Residuals`.

- `clauses`, `block`, `bits` and `formula` give the two clauses, the four cuts, the assignment tuples and their conjunction.
- `LiveCount` and `AllCount` express exact size by a duplicate-free list whose membership is equivalent to the specified reachability condition. Equality is equality of functions.
- `product_count` proves the product rule. `product_zero` takes an inhabitant of each read domain.
- `fresh_count`, `one_count`, `two_count`, `full_count` and `block_zero` establish the single-block cases.
- `exact_live`, `exact_zero` and `exact_total` prove the three claims for arbitrary lists, including the empty list.
