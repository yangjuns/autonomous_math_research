# Three quarters of a perfect matching in connected linear cubic tripartite hypergraphs

## Abstract

For every positive integer $m$ we construct a connected linear 3-partite 3-uniform hypergraph with $4m$ vertices per part, degree three at every vertex and matching number exactly $3m$. The vertex equations for a perfect matching admit both a strictly positive rational solution and a signed integral solution. The two separate certificates therefore coexist with a matching deficit of $m$. The construction links copies of a partial Latin square by moving one symbol incidence per copy. A local obstruction survives even if that incidence is ignored.

## Theorem and conventions

An edge is a triple consisting of a row, a column and a symbol. Linearity means that two distinct edges share at most one vertex. Connectivity means that any two-coloring of the vertices in which every edge is monochromatic is constant. Write $A$ for the vertex-edge incidence matrix. A matching has nonnegative integer edge weights $w$ with $Aw \leq \mathbf 1$. Each edge has weight zero or one since it meets a row. Its size is the sum of the weights.

**Theorem.** For each $m \geq 1$ there is a connected linear hypergraph as above on three parts of size $4m$, with degree three everywhere, such that

- $Ax=\mathbf 1$ has a solution with all coordinates $1/3$,
- $Ay=\mathbf 1$ has an integral solution with coordinates in $\{-1,0,1,2\}$,
- the maximum matching size is $3m$. In particular, the equations have no nonnegative integral solution.

## Construction and proof

Index blocks by $i$ modulo $m$. Rows, columns and symbols each have local labels $0,1,2,3$. In each occupied cell the first number is the symbol and the number in parentheses is the signed edge weight.

| Row / column | 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- |
| 0 | — | 1 (1) | 2 (1) | 3 (−1) |
| 1 | 2 (−1) | — | 3 (0) | 0 (2) |
| 2 | 3 (2) | 0 (−1) | — | 1 (0) |
| 3 | 1* (0) | 2 (1) | 0 (0) | — |

All three endpoints belong to block $i$ except for the starred symbol. It is symbol 1 of block $i+1$. Thus symbol 1 of each block receives its third incidence from the preceding block.

**Structure and certificates.** Each row and column has three entries, and each symbol occurs three times after the cyclic reassignment. Two edges sharing a row or a column belong to the same block. Within the table no row or column repeats a symbol label, and each cell contains at most one entry. This proves linearity. Summing the signed weights at any row, column or symbol gives one. The starred weight is zero, so the reassignment preserves these sums. The uniform fractional certificate follows from the degrees.

Within a block, row 0 meets columns 1, 2 and 3. Each other row meets one of these columns, and row 1 also meets column 0. Every local symbol occurs on an unstarred edge. Hence in a coloring with monochromatic edges the whole block has one color. The starred edges force equality of the colors of consecutive blocks.

**Upper bound.** Group the selected edges by their row block. Four edges from one block would have to occupy all four rows and all four columns. Even if we ignore the starred incidence, the remaining symbols would have to be distinct. The table below lists all column permutations avoiding the empty diagonal, with the selected symbol labels in row order. A star represents the ignored incidence.

| Columns | Symbols | Columns | Symbols | Columns | Symbols |
| --- | --- | --- | --- | --- | --- |
| 1032 | 1210 | 1230 | 131* | 1302 | 1030 |
| 2031 | 2212 | 2301 | 2032 | 2310 | 200* |
| 3012 | 3200 | 3201 | 3332 | 3210 | 330* |

Every string repeats a local symbol. This bounds each block by three, hence the whole matching by $3m$.

**Attainment.** In every block take the three row-column-symbol triples $011,102,320$. They have distinct rows, columns and symbols and use no starred edge. Their union has size $3m$.

## Related work and scope

The partial Latin square is a **3-protoplex**. [Cavenagh, Kuhl and Wanless, *Longest partial transversals in plexes* (2014)](https://users.monash.edu.au/~iwanless/abstracts/transinplex.html) give a general lower bound of $3n/5$ on the maximum partial transversal length for 3-protoplexes of order $n$. The signed certificate is a 1-weight in the terminology of [Pula, *A Generalization of Plexes of Latin Squares*](https://cs.du.edu/~mathfiles/preprints/nsm-math-preprint-1021.pdf), supported on the occupied cells.

The degree-three example of [Aharoni et al., *Ramsey-nice families of graphs*, §5](https://arxiv.org/pdf/1708.07369#page=14) also has matching ratio $3/4$. Their construction allows distinct edges to share two vertices and uses disjoint copies to scale the order. Here the ratio occurs together with linearity, connectivity and both certificates at every order divisible by four. We make no priority or extremality claim. The construction tests the sufficiency of two feasibility conditions and gives no complexity lower bound.

## Formal correspondence

[Main.lean](Main.lean) verifies the family in Lean 4.19.0. The proof of the local obstruction uses integer inequalities directly. [The audit](AUDIT.md) identifies the incidence definitions, theorems and dependencies.
