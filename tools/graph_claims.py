"""Reviewed public statements, separate from the local Lean release.

Each implication has its own argument. A missing converse means only that
this index does not assert it. A theorem can also be evidence for an edge.
"""
COOK = ("Cook · The P versus NP Problem", "https://www.claymath.org/wp-content/uploads/2022/06/pvsnp.pdf")
KARP = ("Karp · Reducibility Among Combinatorial Problems",
        "https://www2.seas.gwu.edu/~simhaweb/champalg/tsp/papers/KarpOriginal.pdf#page=13")
CATALOG = ("Senellart & Gnatenko · 图 5，§6.1", "https://arxiv.org/pdf/2609.18261#page=9")
LADNER = ("Ladner 定理 · §2.2，定理 1", "https://arxiv.org/pdf/1601.02258#page=3")
VERIFIER = ("Formal Conjectures · p_ne_np_of_unary_verifier",
            "https://github.com/google-deepmind/formal-conjectures/blob/"
            "3bc39c3ca064f803f3c959ece04039846e6b3b33/FormalConjectures/Millennium/PvsNP.lean#L48-L82")
RECKHOW = ("Cook & Reckhow · The Relative Efficiency of Propositional Proof Systems",
            "https://www.cs.utoronto.ca/~sacook/homepage/cook_reckhow.pdf#page=4")
NPC = "完备性均指确定性多项式时间多一归约。问题属于 NP，且每个 NP 语言都能归约到它。"
CIRCUITS = "每个输入长度允许一条独立的布尔电路。只限制电路规模，无需统一高效地构造电路。"
DECISION = "时间上界按输入的总位数衡量，要求确定性算法在所有输入上都正确。"
GROUPS = {"core": "P vs NP 总览", "conditions": "两种结论的充分条件", "proofs": "补类与命题证明",
          "reductions": "NP 完全问题", "criteria": "条件定理"}
# Explicit shared membership. The node and all incident edges keep their IDs.
ALSO = {
    "conditions": ["eq", "sat", "neq", "nonuniform-lower", "co-neq"],
    "proofs": ["eq", "neq", "co-eq", "co-neq"],
    "reductions": ["eq", "neq", "sat", "3sat", "clique", "hard-sat", "hard-3sat", "hard-clique"],
}


def load():
    nodes, edges = [], []

    def add(key, label, statement, scope, ref=COOK, *, theorem=False):
        nodes.append(dict(id=key, kind="theorem" if theorem else "hypothesis", group=group,
                          label=label, statement=statement, scope=scope, source=ref[0], url=ref[1]))

    def arrow(a, b, why, via=None):
        edges.append(dict(source=a, target=b, kind="implies", reason=why, via=via))

    group = "core"
    add("eq", "P = NP", "每个属于 NP 的判定问题，都存在一个在所有输入上正确的确定性多项式时间算法。",
        "P 已知包含于 NP。只需证明反向包含，例如给出 SAT 的最坏情况多项式时间算法。")
    add("neq", "P ≠ NP", "存在一个属于 NP 的判定问题，没有任何确定性多项式时间算法能在所有输入上正确判定它。",
        "与 P = NP 互为否定，二者均未解决。排除某一种算法或受限电路模型仍不足以证明分离。")
    add("co-eq", "NP = coNP", "每个 NP 语言的补语言也在 NP 中。", "coNP 由所有 NP 语言的补语言组成。反推 P = NP 尚无已知证明。")
    add("co-neq", "NP ≠ coNP", "存在一个 NP 语言，其补语言不属于 NP。", "该分离足以推出 P ≠ NP。逆向尚无已知证明。")
    add("nonuniform", "NP ⊆ P/poly", "对每个 NP 语言，都存在规模由输入长度的某个多项式界定的布尔电路族，逐长度精确判定该语言。", CIRCUITS)
    add("nonuniform-lower", "NP ⊈ P/poly", "某个 NP 语言不能由任何多项式规模的一般布尔电路族精确判定。", CIRCUITS)
    arrow("eq", "co-eq", "确定性算法可以翻转接受与拒绝。若 NP = P，NP 也就对补封闭。")
    arrow("co-neq", "neq", "如果 P = NP，则 NP 对补封闭，与前提矛盾。")
    arrow("eq", "nonuniform", "每个确定性多项式时间计算都可以按输入长度展开为多项式规模电路。")
    arrow("nonuniform-lower", "neq", "P ⊆ P/poly。前提给出的 NP 语言因此不在 P 中。")

    problems = [
        ("sat", "SAT", "给定合取范式布尔公式，是否存在使它为真的赋值", COOK),
        ("3sat", "3-SAT", "给定每条子句至多含三个文字的合取范式，是否存在满足赋值", COOK),
        ("clique", "CLIQUE", "给定无向简单图和整数 k，是否存在至少 k 个两两相邻的顶点", KARP),
        ("vc", "点覆盖", "给定无向简单图和整数 k，是否能选至多 k 个顶点覆盖每条边", KARP),
    ]
    for key, name, question, ref in problems:
        group = "reductions" if key == "vc" else "core"
        add(key, name + " ∈ P", f"{question}？存在确定性多项式时间算法判定这个问题。", DECISION, ref)
        add("hard-" + key, name + " ∉ P", f"{question}？不存在确定性多项式时间算法判定这个问题。", DECISION, ref)
        group = "core"
        add("npc-" + key, name + " 完备", f"{question}？这一判定问题（{name}）是 NP 完全的。",
            NPC, CATALOG if key == "clique" else ref, theorem=True)
    arrow("npc-sat", "npc-3sat", "把长子句用辅助变量拆成三文字子句，保持可满足性且规模多项式有界。3-SAT 的赋值可高效核验。")
    arrow("npc-3sat", "npc-clique", "每个文字出现对应一个顶点。只连接来自不同子句且不矛盾的文字。每个子句各取一点成团恰好对应可满足性，团可高效核验。")
    arrow("npc-clique", "npc-vc", "原图中有大小至少 k 的团，当且仅当补图中有大小至多 n−k 的点覆盖。点覆盖可高效核验。")
    arrow("eq", "sat", "SAT 的满足赋值可在多项式时间核验，因此 SAT 属于 NP。若 P = NP，SAT 就也属于 P。")
    arrow("sat", "eq", "每个 NP 语言均可多项式时间归约到 SAT，复合 SAT 判定算法即可。", "npc-sat")
    arrow("neq", "hard-sat", "若 SAT 在 P 中，由其完备性便有 P = NP。", "npc-sat")
    arrow("hard-sat", "neq", "SAT 属于 NP。若它不在 P 中，它本身就见证了分离。")
    # Membership flows backwards through a reduction. Nonmembership flows forwards.
    names = {key: name for key, name, *_ in problems}
    for a, b in [("sat", "3sat"), ("sat", "clique"), ("clique", "vc")]:
        for first, second in [(a, b), (b, a)]:
            left, right, via = names[first], names[second], "npc-" + first
            arrow(first, second, f"{right} 属于 NP，可多项式时间归约到 NP 完全问题 {left}。再调用 {left} 的判定算法即可。", via)
            arrow("hard-" + second, "hard-" + first,
                  f"{right} 可多项式时间归约到 {left}。若 {left} 在 P 中，{right} 也会在 P 中。", via)

    group = "conditions"
    add("unary", "统一一元验证器", "存在覆盖所有 P 语言的序列 E 和同一个多项式时间验证器 R，使每个 n 都满足以下等价条件。"
        "Eₙ 拒绝 0ⁿ 当且仅当存在长度至多 n 的 w 使 R(0ⁿ,w) 接受。", "覆盖与统一验证必须同时成立。验证器的存在仍是未证前提。", VERIFIER)
    add("tally", "一元语言分离", "存在仅由 0 的有限串组成的语言 L，使 L 属于 NP 且不属于 P。", "这是比一般分离更具体的充分条件。", VERIFIER)
    add("intermediate", "NP 中间语言", "存在语言 L ∈ NP，它不在 P 中，且在多项式时间多一归约下不是 NP 完全的。",
        "存在性不指定某个自然候选问题。", LADNER)
    add("linear", "P ⊆ 线性电路", "每个 P 语言均可由规模 O(n) 的一般布尔电路族精确判定。", "线性常数可依赖语言，n 为输入长度。见 Cook 命题 2。")
    arrow("unary", "tally", "取所有存在上述证书的 0ⁿ 组成 L。它属于 NP，并在 0ⁱ 处与 Eᵢ 相反，故任何 P 语言都不等于 L。")
    arrow("tally", "neq", "若能找到这样的一元语言，它就是属于 NP 却不属于 P 的例子，因而 P ≠ NP。这个前提仍未证明。")
    arrow("unary", "neq", "由同一个短证书验证器定义 NP 语言。若它在 P 中，覆盖序列的某一行表示它，却在自己的对角位上与它相反。", "criterion")
    arrow("intermediate", "neq", "中间语言按定义属于 NP 且不属于 P。")
    arrow("neq", "intermediate", "Ladner 定理在 P ≠ NP 的前提下给出这样的语言。", "ladner")
    arrow("linear", "neq", "若 P = NP，多项式层级将坍缩到 P。但层级中有语言没有线性规模电路，与前提冲突。见 Cook 命题 2。")

    group = "proofs"
    add("bounded", "多项式有界证明", "存在一个 Cook–Reckhow 命题证明系统和一个多项式 p，使每个重言式 φ 都有长度至多 p(|φ|) 的证明。", "系统必须可靠、完备且可在多项式时间核验。", RECKHOW)
    add("unbounded", "无多项式界", "对每个 Cook–Reckhow 命题证明系统和每个多项式 p，都有重言式 φ 没有长度至多 p(|φ|) 的该系统证明。", "对单个系统的下界不能推出这一全称结论。", RECKHOW)
    add("taut", "TAUT ∈ NP", "所有命题重言式构成的语言属于 NP。", "重言式是对每个真值赋值都为真的公式。")
    add("no-taut", "TAUT ∉ NP", "所有命题重言式构成的语言不属于 NP。", "不能仅凭某一套证明规则的局限判定此命题。")
    arrow("co-eq", "taut", "TAUT 的反例是使公式为假的赋值，故 TAUT 在 coNP 中。")
    arrow("taut", "co-eq", "TAUT 对 coNP 完备。若它在 NP 中，则 coNP ⊆ NP，取补得到反向包含。")
    arrow("co-neq", "no-taut", "从 TAUT 属于 NP 会推出 NP = coNP，取逆否。")
    arrow("no-taut", "co-neq", "TAUT 属于 coNP，因此它不属于 NP 就能分离两类。")
    arrow("taut", "bounded", "用 NP 验证器核对重言式及其短证书，构造统一的多项式有界证明系统。", "reckhow")
    arrow("bounded", "taut", "把短证明作为 NP 证书，用同一套系统高效核验。", "reckhow")
    arrow("no-taut", "unbounded", "任一多项式有界系统都会给出 TAUT 的 NP 验证器。", "reckhow")
    arrow("unbounded", "no-taut", "若 TAUT 属于 NP，可把验证器转成多项式有界系统，与前提矛盾。", "reckhow")

    group = "criteria"
    add("criterion", "一元对角判据", "若存在覆盖 P 的序列 E 与统一多项式时间验证器，使 Eₙ 对 0ⁿ 的拒绝恰好有长度至多 n 的存在性证书，则 P ≠ NP。",
        "条件定理只给出充分性。源码中的一般分离目标仍标为开放。", VERIFIER, theorem=True)
    add("ladner", "Ladner 定理", "如果 P ≠ NP，则 NP 中存在既不属于 P、又不是 NP 完全的语言。", "采用确定性多项式时间多一归约。", LADNER, theorem=True)
    add("reckhow", "证明长度判据", "存在多项式有界的 Cook–Reckhow 命题证明系统，当且仅当 NP = coNP。",
        "一个系统和同一个多项式必须覆盖所有重言式。", RECKHOW, theorem=True)
    return nodes, edges
