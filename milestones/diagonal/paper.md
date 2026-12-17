# Robust diagonal selection in countable predicate arrays

**Abstract.** Choose one allowed row in every column of a countable array. If a choice hits every row at least once, must there exist a choice that hits every row infinitely often? For disagreement with a fixed target, closure under prefix replacement suffices. We characterize exactly which partial choices extend to recurrent ones. The criterion shows an asymmetry between two kinds of deletion. Finitely many deletions per row preserve recurrence whenever no column is emptied. In every covered array with this closure, deleting at most one allowed position per column can rule out all covers while leaving every column inhabited.

## 1. From a cover to recurrence

Rows and columns are indexed by the natural numbers, starting at zero. Write $B(i,n)$ when row $i$ is allowed in column $n$. A **choice** is a total function $g$ with $B(g(n),n)$ for every $n$. It is a **cover** if it is onto, and **recurrent** if for every $i,k$ some $n \ge k$ has $g(n)=i$. Call $B$ **available** if every column has an allowed row and each row is allowed at arbitrarily large columns.

For a predicate array $A$ and a fixed predicate $D$, put
$$
 B(i,n) \iff \neg (A(i,n) \leftrightarrow D(n)).
$$
Say that $A$ admits **prefix replacement** by $D$ if for every $i,k$ there is a row $j$ equal to $D$ before $k$ and equal to row $i$ from $k$ onward. The replacement index may depend on both parameters.

**Theorem 1.** Under prefix replacement, the following properties of the disagreement relation are equivalent.

1. There exists a cover.
2. The relation is available.
3. There exists a recurrent choice.
4. Every column has an allowed row, and the following extension property holds. Delete finitely many allowed positions in each row, leaving every column inhabited. Any finite initial segment legal in the remaining relation extends to a recurrent choice in that relation.

**Proof.** Suppose $g$ is a cover. It witnesses the column condition. Given $i,k$, choose the replacement row $j$. Some $n$ has $g(n)=j$. It cannot be below $k$, where row $j$ agrees with $D$. Thus row $i$ disagrees with $D$ at this $n$. This proves availability and is the only implication that uses prefix replacement.

Every available relation has a cover. Reserve a column for each row in turn, strictly beyond the last reserved column. Assign the reserved columns to their respective rows. On each remaining column choose any allowed row.

To obtain recurrence, use this same argument with requests $(i,k)$ in place of rows. Enumerate pairs by increasing sum, starting each diagonal at $(i+k,0)$ and ending at $(0,i+k)$. A request accepts column $n$ if $B(i,n)$ and $n \ge k$. Each request has arbitrarily late options. Every column has an eligible request with second coordinate zero. A cover of the requests projects to a recurrent choice by keeping the first coordinate.

Conversely, recurrence witnesses availability directly. After the deletions in property 4, arbitrarily late options remain in each row because the deletion bound can be exceeded in that row. The column condition is assumed. Take a recurrent choice for the remaining relation and overwrite the prescribed finite prefix. Each row still occurs beyond every threshold. Finally, property 4 with no deletions and the empty prefix gives a recurrent choice, hence a cover. $\square$

## 2. Prescribing infinitely many columns

For an arbitrary relation $B$ with every column inhabited, fix a set $S$ of columns and a function $p$ legal on $S$. Values of $p$ outside $S$ are immaterial. For row $i$ define
$$
 T_i = \{n \in S : p(n)=i\} \cup \{n \notin S : B(i,n)\}.
$$

**Theorem 2.** A recurrent choice agreeing with $p$ on $S$ exists exactly when every $T_i$ is unbounded.

**Proof.** Every column assigned to $i$ by such an extension lies in $T_i$, proving necessity. Conversely, declare $i$ allowed at $n$ exactly when $n \in T_i$. On $S$ the only option is the prescribed row. Elsewhere the original options remain. This new relation has every column inhabited, and the hypothesis gives the row condition. The request construction in Theorem 1 applies to any available relation. Its recurrent choice is the desired extension. $\square$

## 3. The cost of deleting by column

**Theorem 3.** Under the hypotheses of Theorem 1, suppose a cover exists. There is a row whose entire set of allowed positions can be deleted while every column retains an option. The remaining relation has no cover.

**Proof.** Put $i=g(0)$ for a cover $g$. Replace the first entry of row $i$ by $D(0)$ to obtain row $j$. These rows differ at zero. Every column allowing $j$ also allows $i$, since such a column is positive and the rows agree there. Delete row $j$ from the options of every column, leaving the index set unchanged. This removes at most one option per column. Any column that lost its chosen row can use $i$, yet no choice can hit $j$. $\square$

**Example.** Let $D$ be constantly false and let $A(i,n)$ mean $i \le n$. The identity is a cover. Replacement at $k$ sends $i$ to $\max(i,k)$. The first true entry distinguishes every pair of rows. Thus the obstruction also occurs with pairwise distinct rows.

## 4. Scope and verification

The request construction is an elementary countable instance of the idea of disjoint refinement. For broader background see B. Balcar and P. Simon, [Disjoint Refinement](https://euclid.colorado.edu/~monkd/monk48.pdf#page=35), *Handbook of Boolean Algebras*, vol. 2, chapter 9 (1989). We make no priority claim.

The target is supplied in advance. These arguments use classical choice and give no computational bound on the selector. They supply neither a complexity class for the target nor a separation of P and NP.

[Lean 4.19.0 proof](Main.lean) · [Statement and dependency audit](AUDIT.md) · AI-assisted research note, not peer reviewed.
