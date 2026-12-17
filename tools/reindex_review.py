"""Bounded follow-up to the conditional diagonal review. No automatic acceptance."""
TOPIC = "diagonal-reindex-audit"
TITLE = "对角排列的逆命题 · 无界分歧、覆盖与复杂性复审"
FILE = "REINDEX_TRIAL.md"
CAP = 37_750_000_000
GOAL = (
    "上一批核对的是给定排列后的矛盾，本批检验是否存在覆盖全部行的排列，"
    "并独立重审填充和统一时钟。八路分查，目标减少七段串行等待。"
    "逆向构造无同题耗时基线。若只证明了排列存在，保留为内部条件引理。"
    "若需预设一元分离，停止把这个重排当作独立证明。每项仅一次。"
)
TARGETS = (
    "∀ (B : Nat → Nat → Prop), (∀ i k, ∃ n, k ≤ n ∧ B i n) → "
    "∃ f : Nat → Nat, (∀ i, B i (f i)) ∧ (∀ i j, f i = f j → i = j)",
    "∀ (B : Nat → Nat → Prop) (f : Nat → Nat), (∀ i, B i (f i)) → "
    "(∀ i j, f i = f j → i = j) → (∀ n, ∃ j, B j n) → "
    "∃ g : Nat → Nat, (∀ i, g (f i) = i) ∧ (∀ n, B (g n) n)",
    "∀ (A : Nat → Nat → Prop) (D : Nat → Prop) (g : Nat → Nat), "
    "(∀ i, ∃ n, g n = i) → (∀ n, Not (A (g n) n ↔ D n)) → "
    "(∀ i k, ∃ j, ∀ n, (n < k → (A j n ↔ D n)) ∧ (k ≤ n → (A j n ↔ A i n))) → "
    "(∀ i k, ∃ n, k ≤ n ∧ Not (A i n ↔ D n))",
    "∀ (A : Nat → Nat → Prop) (D : Nat → Prop), "
    "(∀ i k, ∃ n, k ≤ n ∧ Not (A i n ↔ D n)) → "
    "(∀ n, ∃ i, Not (A i n ↔ D n)) → "
    "∃ g : Nat → Nat, (∀ i, ∃ n, g n = i) ∧ (∀ n, Not (A (g n) n ↔ D n))",
)
QUESTIONS = tuple("用 Lean 核验" + label + "。完整类型为 " + target
                  for label, target in zip(("无界的允许位置能否无碰撞指派", "已给单射的逆与空列补齐",
                                              "有限前缀修补封闭时的必要性", "不依赖其他引理的充分性"),
                                             TARGETS)) + (
    "独立审稿。原一元 NP 验证器只保证长度≤q(m) 时见证存在当且仅当属于目标。若填充至更大的 p(m)=m^c+d，"
    "直接放宽证书长度判据会不会误收？给反例并明确恰好需要的长度检查、有限小值与非规范长度。",
    "独立审稿。声称任意带时钟 n^i 的机器在足够大的 n 都可用 n² 步模拟，又声称修改成只需可计算的满射即可解决。"
    "区分两项，检查后一项的构造、反例和足够条件，不能预设线性长度证书。",
    "独立审查以下潜在错误：不可判定的一元集限制在奇数长度仍不可判定；存在一元 NP 非 P 语言严格强于 P≠NP。"
    "分别给最小更正或缺失前提，区分相对化与绝对结论。",
    "反例构造。若已知无界分歧却要求索引 g 是双射而非满射，请在每列均能被覆盖的情况下检验能否成立。"
    "再考虑行族允许任意有限前缀修改且没有重复行时是否仍会失败。明确两种情形的差异。",
)


def review(index, response):
    return dict(passed=False, kind="term" if index < len(TARGETS) else "argument",
                direction="unary-diagonal", reason="需逐一复审逆命题与闭包前提")
