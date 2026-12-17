# Five test inputs for adaptive width reduction in signed CNF

**Research note · Lean 4.19.0**  
[Definitions and proofs](Main.lean) in the namespace `GuardCover`

## Abstract

Suppose an adaptive Boolean query tree of height at most $h>0$ reduces every clause to width at most two. Under a local compatibility condition for clauses of width at most five, we construct a fixed query list of length at most $5h-4$ that works for every input. The test inputs use four binary columns. Variables may flip their columns independently. Two variables in a five-literal clause may even use the same column when their signs and flips impose the same bit. The condition gives a way to rule out candidates in a search for gaps larger than five.

## Model

A variable is a natural number. A literal $(v,s)$ is true on a total Boolean input $x$ when $x(v)=s$. A formula is a finite list of clauses, each a finite list of literals. Width counts positions. Querying a variable reveals its input bit. A clause disappears if a queried literal is true. Otherwise each occurrence of a queried variable disappears. We allow no propagation, inference from contradictions or component splitting.

The predicate `Reduces F x q` specifies the target directly. For every clause and every permutation of it into three leading positions and a remainder, at least one of the three variables occurs in the query list $q$, or some queried literal in that clause is true. This forbids a surviving triple. The three positions need not have distinct variables. List lengths charge repeat queries in full.

At an internal node the tree queries a variable, goes left on false and right on true. A leaf makes no query. Height counts the largest number of queries along a root-to-leaf path. We require `Reduces` for the path of every input. A fixed list must satisfy the same predicate for all inputs without adapting its entries.

## A conversion for arbitrary width

**Theorem 1** (`fixed_of_cover`). Let $h$ be a positive integer and let a tree of height at most $h$ meet the target. Suppose a list of $N$ total inputs **covers** the formula. For every choice of three positions in a clause, some listed input falsifies all literals in the remainder of that clause. Then a fixed list of length at most

$$1 + N(h-1)$$

meets the target.

**Proof.** For a leaf use the empty list. Otherwise take the root variable once and append the paths of the listed inputs with their first query removed. Each tail has length at most $h-1$. For any triple, use its covering input. The corresponding path must query one of the three variables. Indeed, even if the clause disappears because of a queried true literal, that literal can only be in the triple. The fixed list includes every variable on this path, so it hits the triple independently of the eventual input. This argument applies to all triples.

## Four columns with independent flips

Give each variable $v$ a phase bit $p(v)$ and either no color or a color in $\{0,1,2,3\}$. For a literal $(v,s)$ define its demand to be $1$ when $s=p(v)$ and $0$ otherwise. The assumptions of `Compatible` are the following.

1. Every clause has at most five positions.
2. In clauses of length at least four, every uncolored occurrence $(v,s)$ satisfies $p(v)\ne s$.
3. In each clause of length five, any two colored occurrences of the same color have equal demands.

**Theorem 2** (`five_cover`, `signed_four`). Under these assumptions five inputs cover the formula. Given a tree as in Theorem 1, there exists a fixed query list of length at most $5h-4$ meeting the target on every input.

**Proof.** Use the following columns, indexed from zero.

| Row | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| 0 | 1 | 1 | 1 | 1 |
| 1 | 1 | 0 | 0 | 0 |
| 2 | 0 | 1 | 0 | 0 |
| 3 | 0 | 0 | 1 | 0 |
| 4 | 0 | 0 | 0 | 1 |

On each row an uncolored variable takes its phase bit. A colored variable takes the exclusive OR of its phase and the entry of its column. Thus a colored literal is false when its column supplies its demand.

The remainder after selecting three positions has at most two literals. Uncolored literals there are false by assumption. One colored demand can take either bit in its column. For two demands in a single column, compatibility makes them identical. For different columns, row zero supplies two ones, the respective singleton rows supply the two mixed pairs, and a singleton row for a third column supplies two zeros. Hence a row exists in every case. Apply Theorem 1 with $N=5$.

## Scope and verification

The hypotheses require a supplied coloring and phase assignment. Failure to find one leaves the query costs undecided. The result concerns width reduction under the stated syntactic rules. It supplies no general SAT running-time bound or resolution of P versus NP. We make no priority claim.

The proof uses only Lean's implicit `Init` import. With Lean 4.19.0 run `lean Main.lean` in this directory. The file prints the axiom dependencies of both the conversion and the two specialized theorems. The row construction and the conversion are proved inside Lean for arbitrary formulas and trees.
