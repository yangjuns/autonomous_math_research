# 本所成果 · Discrete mathematics and Boolean complexity in Lean

本所公开的 8 篇研究短文和 1 篇预印本收录在这里。点击题目阅读英文正文，或按篇查看 Lean 证明和核验说明。

| 研究题目 · Paper | Lean 4.19.0 | 核验说明 · Audit |
| --- | --- | --- |
| [可数谓词阵列中的稳健对角选择](diagonal/paper.md) · Robust diagonal selection in countable predicate arrays · [PDF](diagonal/paper.pdf) | [DiagonalSelection](diagonal/Main.lean) | [扩张判据与删边边界](diagonal/AUDIT.md) |
| [仿射证书的加权误差界](affine/paper.md) · A weighted error bound for affine certificates of binary orthogonality | [AffineError](affine/Main.lean) | [定义、误判与重数](affine/AUDIT.md) |
| [按揭示变量数计算赋值与掩码对](reveal/paper.md) · Counting satisfying assignments with a prescribed number of reveals in an ordered CNF | [ProjectionDecode](reveal/Main.lean) | [编码与计数](reveal/AUDIT.md) |
| [三维匹配的两种证书为何仍不够？](matching/paper.md) · Three quarters of a perfect matching in connected linear cubic tripartite hypergraphs · [PDF](matching/paper.pdf) | [Matching](matching/Main.lean) | [构造与匹配数](matching/AUDIT.md) |
| [多大的模数能拒绝无解的平分问题？](subset/paper.md) · A sharp bound on the first rejecting modulus for number partitioning · [PDF](subset/paper.pdf) | [SubsetResidues and DenseResidues](subset/Main.lean) | [上界与两族构造](subset/AUDIT.md) |
| [模二内积为零需要多少条子句？](projection/paper.md) · Exact clause cost of binary inner-product orthogonality | [Projection](projection/Main.lean) | [定义与上下界](projection/AUDIT.md) |
| [什么时候可以提前列好问题？](width/paper.md) · Five test inputs for adaptive width reduction in signed CNF | [GuardCover](width/Main.lean) | [相容条件与适用范围](width/AUDIT.md) |
| [不同赋值会留下多少种函数？](sat/paper.md) · Exact residual counts for disjoint not-all-equal triples | [Residuals](sat/Main.lean) | [切分与计数](sat/AUDIT.md) |
| [深度四查询树预印本（PDF）](depth-four/paper.pdf) · Four adaptive queries versus eleven fixed variables in width-five CNF | [WidthFive](depth-four/Main.lean) | [命题核对](depth-four/Audit.lean) · [复验指南](depth-four/README.md) |

These eight research notes and one preprint are AI-assisted and have not been peer reviewed.
They study countable selection, combinatorial optimization, modular tests, Boolean representations and query models. We make no claim of priority or resolution of P versus NP.

## Results and scope

- **Diagonal selection.** Under prefix replacement, a cover by disagreements implies a recurrent choice even after finitely many deletions per row preserving inhabited columns. Deleting at most one entry per column can destroy all covers. The note also characterizes extensions from arbitrary prescribed sets of columns.
- **Affine certificates.** With a fixed subspace for each certificate, the weighted error of a list for binary orthogonality is bounded below in terms of the dimension and list length. Only multiplicity on negative pairs needs a cap.
- **Ordered CNF.** For a fixed list on n bits of width at most w with (12w + 1)t ≤ n, at most a fraction 3⁻ˢ of all assignment and weight-t mask pairs both satisfy the formula and reveal exactly s bits.
- **Three-dimensional matching.** For every positive m, a connected linear 3-partite 3-uniform hypergraph with degree three and 4m vertices per part has maximum matching size exactly 3m in our construction. It has both strictly positive fractional and signed integer solutions to the perfect matching equations.
- **Number partitioning.** For nonnegative integers summing to 2T, each strictly below T, infeasibility implies rejection by some modulus strictly between T/2 and T. The first rejection can occur at T − 1 for arbitrarily large T even with distinct positive entries.
- **Clause cost.** On the original bits, binary inner-product orthogonality needs exactly (3ⁿ − 1)/2 clauses even with a free affine side condition.
- **Adaptive queries.** For a positive height budget h, a cover by N test rows gives a fixed list of at most 1 + N(h − 1) queries. Under the signed four-column compatibility condition the bound is 5h − 4.
- **Residual functions.** For disjoint not-all-equal triples, a cut with r triples read once and s read twice leaves 2ʳ3ˢ distinct live functions. An additional false function occurs exactly when a triple is fully read.
- **Depth four.** For CNF of width at most five with distinct variables in each clause, if four adaptive queries always suffice to reduce every clause to width at most two by restriction, eleven fixed variables suffice. One formula requires all eleven and has minimum adaptive height four.

## 复验全部成果 · Verify all nine proofs

Use Linux with Python 3.10 or later and Lean 4.19.0 on PATH. Run both commands from the collection root.

```sh
sha256sum -c SHA256SUMS
python3 verify.py
```

The checks rebuild each proof in an empty directory with warnings treated as errors.
The named theorems use only Lean's standard axioms from the set `propext`, `Classical.choice` and `Quot.sound`.
Each audit separately reviews the correspondence between the paper and the formal statements. Use `python3 verify.py --jobs 1` for serial builds. The default is up to four concurrent jobs. The verifier discovers new note directories containing `Main.lean`, `paper.md` and `AUDIT.md`. Include the output of `sha256sum Main.lean paper.md` and one fully qualified `#print axioms` command per audited target in the audit. Run the verifier tests with `python3 -B -m unittest test_verify`.

To compare the four PDFs byte for byte, install `typst==0.15.2` and `pypandoc-binary==1.17` for Python (Pandoc 3.9). Run `python3 render.py` for the matching, number partitioning and diagonal selection notes and `python3 depth-four/check_release.py` for the preprint. The new PDFs are typeset directly from the audited Markdown.

## Citing a note

Please cite the title, the collection *Lean Complexity Notes*, the release tag and the permanent link to the individual note. Each entry in the [BibTeX file](references.bib) identifies one of the recent notes. The repository account identifies the publisher. No individual authorship is inferred.

## 版本 · Versions

[Collection v1.5.0](https://github.com/yangjuns/lean-complexity-notes/releases/tag/v1.5.0) adds the diagonal selection note. The eight earlier papers and proofs are unchanged.

[Collection v1.4.0](https://github.com/yangjuns/lean-complexity-notes/releases/tag/v1.4.0) adds the weighted error bound for affine certificates. The seven earlier papers and proofs are unchanged.

[Collection v1.3.1](https://github.com/yangjuns/lean-complexity-notes/releases/tag/v1.3.1) extends the same note to tail counts with multiple possible witness formulas. The other six contributions are unchanged.

[Collection v1.3.0](https://github.com/yangjuns/lean-complexity-notes/releases/tag/v1.3.0) adds the ordered CNF counting note with a Lean proof and audit.

[Collection v1.2.0](https://github.com/yangjuns/lean-complexity-notes/releases/tag/v1.2.0) adds two research notes on matching and number partitioning. The four earlier manuscripts and proofs are unchanged.

Collection v1.1.0 brings together the [three notes at v1.0.0](https://github.com/yangjuns/lean-complexity-notes/tree/v1.0.0) and the [original preprint at v1.0.0](https://github.com/yangjuns/lean-width-five/tree/v1.0.0).
The papers, proofs and audits are unchanged. For the preprint's stand-alone instructions, use `depth-four/` as the working directory.
