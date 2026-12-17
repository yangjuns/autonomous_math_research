#let title = [Four adaptive queries versus eleven fixed variables #linebreak() in width-five CNF]
#set document(title: "Four adaptive queries versus eleven fixed variables in width-five CNF", author: "yangjuns", date: none)
#let accent = rgb("#135451")
#let muted = rgb("#425b63")
#set page(paper: "a4", margin: (x: 24mm, top: 24mm, bottom: 24mm),
  header: context [
    #set text(size: 8.5pt, fill: muted)
    LEAN 4   /   WIDTH-FIVE BACKDOORS #h(1fr) FORMALIZED NOTE  /  DECEMBER 2026
    #v(-4pt)
    #line(length: 100%, stroke: .5pt + accent)
  ],
  footer: context [
    #set text(size: 9pt, fill: muted)
    #link("https://github.com/yangjuns/lean-width-five")[github.com/yangjuns/lean-width-five]
    #h(1fr) #counter(page).display("1") / #counter(page).final().first()
  ])
#set text(font: "Libertinus Serif", size: 11.4pt, lang: "en")
#set par(justify: true, leading: .58em, spacing: .82em)
#set heading(numbering: "1.")
#show heading: it => text(fill: accent, it)
#let tag(body) = text(fill: accent, weight: "bold", body)
#let boxnote(body) = block(fill: rgb("#edf6f4"), inset: 11pt, width: 100%, radius: 3pt, body)
#align(center)[
  #set par(justify: false)
  #text(size: 19pt, weight: "bold")[#title]
    #v(3pt)
  #text(fill: muted)[yangjuns #h(8pt) · #h(8pt) Preprint #h(8pt) · #h(8pt) Lean 4.19.0]
]
#tag[Abstract.]
A binary decision tree can choose the next variable of a Boolean formula after seeing the preceding answers. A strong 2-CNF backdoor must choose all its variables in advance. We prove that if at most four adaptive queries always suffice to reduce clauses of width at most five to width at most two, then eleven fixed variables suffice. An eight-clause formula needs exactly four adaptive queries and exactly eleven fixed variables. The main argument uses one representative occurrence of each new query variable to control the cost of the final two queries. The Lean development proves the upper bound and the matching example together.

= Statement and model

Variables are natural numbers. A literal $(v,a)$ is true when $v$ is assigned the Boolean value $a$. A clause is a list of at most five literals on distinct variables. A formula is a finite list of clauses. A restriction deletes satisfied clauses and removes false literals from each remaining clause. It _qualifies_ if every surviving clause has width at most two. An empty clause has width zero and does not excuse a wide clause elsewhere. We apply no propagation, decomposition or other simplification.

An adaptive tree may stop whenever the current path qualifies. Otherwise it chooses one variable absent from the current path and must succeed for both answers. It may name a variable outside the formula, which permits padding. Height counts queries along a longest path. A fixed set contains only variables of the formula. It is a _strong backdoor_ when the restriction qualifies for every assignment of values to that set.

#boxnote[
  #tag[Theorem 1.] Among width-at-most-five formulas admitting an adaptive tree of height at most four, the largest minimum size of a strong backdoor is *eleven*. A single formula attaining eleven also has minimum adaptive height exactly four.
]

The following statement is typeset directly from #raw("Main.lean"). The first conjunct is universal. The second supplies the same witness for both minima. Section 4 explains the predicates.
#let declaration = "theorem sharp :" + read("Main.lean").split("theorem sharp :").at(1).split(" := by").first()
#block(fill: rgb("#f3f5f6"), inset: 9pt, width: 100%)[
  #set text(size: 10.2pt)
  #raw(declaration, block: true)
]
The problem uses the strong backdoor framework of Nishimura, Ragde and Szeider #link(<nrs>)[[1]] and ordinary backdoor trees as studied by Samer and Szeider #link(<ss>)[[2]]. Our resource is sequential height. The theorem makes no claim about arbitrary heights or the resolution of P versus NP.

#pagebreak()
= Why eleven variables suffice

#tag[Clause test.]
A fixed list works precisely when at most two literals of each clause have variables outside the list. Sufficiency follows by restriction. For necessity, fix one clause and falsify every literal of that clause on the selected variables. The distinctness condition makes this assignment consistent. It may depend on the clause because the backdoor must work for all assignments. This equivalence is #raw("strong_iff").

#tag[Choosing prefixes.]
A qualifying path stays qualifying after an extra fresh query. Pad the tree to four levels, taking a label larger than the sum of the labels on the current path whenever padding is needed. The theorem #raw("can_iff") proves equivalence with the full four-layer description, allowing the label at each node to depend on all preceding answers.

Take all four rows of answers to the first two queries. Each row lists the signed literals made true. Their labels lie in the list of three old variables consisting of the root and its two children, possibly with repetition. Each row has two distinct variables. The rows _avoid pairs_ in the following sense. For any two literals on different variables, one row contains neither. Indeed at each query one can select an answer avoiding both forbidden literals.

#tag[The two-query reduction.]
More generally, take $k$ prefix rows covered by a list of $m$ old labels. Assume the rows avoid pairs and each contains at least two distinct variables. Write $q_i$ for the next label on row $i$, and $f_i (b)$ for the last label after answer $b$. Suppose all two-answer completions qualify. Then a list of length at most $m+2k$ meets the clause test. The following construction proves #raw("reduction").

For every distinct new label among the $q_i$, designate one occurrence as its representative. Write 0 for false and 1 for true. On a representative row keep only the false answer. Everywhere else keep both answers. Put all old labels into the list and add two entries per row.
#align(center)[
  #table(columns: 3, inset: (x: 12pt, y: 5pt), stroke: none,
    [*Row*], [*First entry*], [*Second entry*],
    table.hline(stroke: .6pt + accent),
    [Representative], [$f_i (0)$], [$q_i$],
    [Other], [$f_i (0)$], [$f_i (1)$],
    table.hline(stroke: .6pt + accent))
]
Every label on each retained completion now occurs in the list. In particular, a new label needed at a different occurrence is paid for at its representative.

#tag[Why the retained rows still avoid pairs.]
Replace a forbidden literal on a represented variable by a proxy already true on its representative row. Keep other forbidden literals unchanged. Choose the first proxy on a variable different from the second original variable. Then choose the second proxy on a variable different from the first proxy's variable. Each choice is possible by the two distinct variables per row. The resulting pair has distinct variables.

A row avoiding these proxies cannot be a representative of a replaced variable. The replaced literals were absent from the original prefix, since their variables are new. Thus a forced answer on this row is harmless. At a free choice at most one answer is forbidden. This proves avoidance through the penultimate query. A singleton can be extended to a pair on different variables.

#pagebreak()
#tag[Completing the upper bound.]
Suppose a clause has three or more variables outside the constructed list. Since its width is at most five, at most two literals have variables on the list. Choose a retained penultimate row avoiding those literals, then choose the last answer to falsify the clause literal of that variable if present. No other clause literal can have been made true, because every queried variable is on the list. The clause survives with at least three literals. This contradicts qualification.

For the four rows selected above the list length is at most $3+2 dot 4=11$. Remove duplicates and labels absent from the formula. Each clause still meets the same demand. This last step ensures that the output is a set of variables actually occurring in the formula.

= An example requiring eleven

Let $L(v,b)$ be the literal true at $v=b$, with $0$ and $1$ denoting false and true. For each pair of answers $(a,b)$ use the two clauses below. Set $y(a)=1+a$ and $p=3+12a+6b$. The notation $X_i$ means the positive literal on variable $i$.
$ L(0,1-a) or L(y(a),1-b) or X_p or X_(p+1) or X_(p+2), $
$ L(0,1-a) or L(y(a),1-b) or X_(p+3) or X_(p+4) or X_(p+5). $

#align(center)[
  #table(columns: 4, inset: (x: 10pt, y: 5pt), stroke: none, align: center,
    [*Answers*], [*Second query*], [*First private triple*], [*Second private triple*],
    table.hline(stroke: .6pt + accent),
    [$(0,0)$], [1], [3, 4, 5], [6, 7, 8],
    [$(0,1)$], [1], [9, 10, 11], [12, 13, 14],
    [$(1,0)$], [2], [15, 16, 17], [18, 19, 20],
    [$(1,1)$], [2], [21, 22, 23], [24, 25, 26],
    table.hline(stroke: .6pt + accent))
]
#tag[Adaptive strategy.]
Query variable 0, observe $a$, then query $y(a)$ and observe $b$. All clauses except the two for $(a,b)$ have a true guard. Query $p$ and $p+3$. Each remaining triple is either satisfied or shortened to two literals. The proof in #raw("Lower.lean") checks the explicit strategy on both answers at every level by kernel reduction.

#tag[Counting missed variables.]
All 27 variables occur. A strong backdoor leaves at most two unselected occurrences per clause by the clause test. Every missing variable accounts for at least one missed occurrence. Counting occurrences with multiplicity therefore gives
$ 27 <= |S| + 2 dot 8, quad |S| >= 11. $
The upper bound gives equality for this formula.

#tag[Why three queries cannot work.]
For a tree of height $t$, list all internal labels, counting repetitions. The list has length at most $2^t-1$. For a given clause one can follow a path that never satisfies it by choosing a falsifying answer at each relevant query. At most two literals remain at the leaf. The full list therefore meets that clause's demand. At height three the list would have length at most seven, contradicting the same counting argument, which works even for lists with repetitions. This proves Theorem 1. #h(1fr) $square$

#pagebreak()
= Connecting the statement to Lean

The formalization uses Lean 4.19.0 with its standard library. The declarations below are read from the same source files as the main theorem. A row stores signed literals made true, most recent first. In a clause the same pair represents the value that satisfies the literal. A variable outside the row has no assigned value.

#let excerpt(file, start, end) = {
  let code = start + read(file).split(start).at(1).split(end).first()
  block(fill: rgb("#f3f5f6"), inset: 8pt, width: 100%)[
    #set text(size: 9.6pt)
    #raw(code.trim(), block: true)
  ]
}
#excerpt("Model.lean", "abbrev Formula", "def Adaptive4")
#excerpt("Reduction.lean", "def Unset", "variable {I")
The antecedent of #raw("Qualifies") says that the clause has no literal made true on the path. Only in that case must the number of unassigned occurrences be at most two.
#excerpt("Trees.lean", "def Can", "private theorem sumBound")
The existential choice of a fresh label precedes the universal choice of the answer. The recursion permits stopping early only when all clauses qualify.
#excerpt("Semantics.lean", "def signedPath", "private theorem pathVars")
#excerpt("Sets.lean", "def support", "private theorem trim")
The fixed set is chosen before the assignment. Quantifying over total Boolean functions covers all choices on the finite set. The additional type check in #raw("Audit.lean") expands the width and fixed-set definitions. Running #raw("./verify.sh") rebuilds the sources in an empty directory and checks the axiom dependencies of #raw("WidthFive.sharp").

#tag[Scope of verification.]
The kernel checks the formal theorem. Correspondence with ordinary mathematical language requires reading the definitions. This AI-assisted preprint has not been peer reviewed. OpenAI Codex assisted with proofs, code and writing. We make no claim of priority.

#heading(numbering: none, level: 2)[References]
#set text(size: 10pt)
#block[\[1\] N. Nishimura, P. Ragde and S. Szeider. #link("https://ac.tuwien.ac.at/files/pub/nishimura-ragde-szeider-2004.pdf")[#emph[Detecting Backdoor Sets with Respect to Horn and Binary Clauses]]. 2004, Section 4.] <nrs>
#block[\[2\] M. Samer and S. Szeider. #link("https://ac.tuwien.ac.at/files/pub/SamerSzeider08b.pdf")[#emph[Backdoor Trees]]. AAAI, 2008.] <ss>
