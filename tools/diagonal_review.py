"""External, one-shot review. Only the local proof checker may accept terms."""
TOPIC = "unary-diagonal-scope"
TITLE = "一元对角化 · 统一验证器、量词与下界的十项独立审查"
FILE = "DIAGONAL_TRIAL.md"
CAP = 47_190_000_000
GOAL = (
    "检验 GitHub 的对角充分条件能否摆脱一元语言分离障碍。未找到同题历史批次。"
    "十个不同问题并行，目标省去九段串行等待。按一次总耗时登记，无实测速比。"
    "分开核对逻辑与复杂性。若等价于已有未决分离则停止把换写当突破。"
    "不重试超时，不因受限下界、条件定理或模型意见调整证明分。"
)
TARGETS = {
    0: ("∀ (D : Nat → Prop) (E : Nat → Nat → Prop), "
        "(∀ n, Not (E n n) ↔ D n) → Not (∃ i, ∀ n, E i n ↔ D n)"),
    1: ("∀ (D : Nat → Prop) (E : Nat → Nat → Prop), "
        "(∀ i k, ∃ n, k ≤ n ∧ Not (E i n ↔ D n)) → "
        "Not (∃ i, ∃ k, ∀ n, k ≤ n → (E i n ↔ D n))"),
    2: ("∀ (D : Nat → Prop) (E : Nat → Nat → Prop) (f : Nat → Nat), "
        "(∀ i, D (f i) ↔ Not (E i (f i))) → "
        "Not (∃ i, ∀ n, D n ↔ E i n)"),
}
QUESTIONS = (
    "逻辑复核。请用 Lean 4.19 的单行证明项证明：" + TARGETS[0],
    "审查有限改写与最终一致。用 Lean 4.19 单行证明项验证：" + TARGETS[1],
    "换成任意见证位置，审计是否真的需要单射。给 Lean 4.19 单行证明项：" + TARGETS[2],
    "必要性。若上述 E,R 都存在，能否得到只接受一元输入的 NP 语言不在 P 中？"
    "核查一般输入上的补集、时间界和证书长度，讨论这比 P≠NP 多要求什么。",
    "逆向构造。假设存在一元 NP 语言不在 P 中，是否足以推出题设的 E,R 同时存在？"
    "逐项处理证书长度从多项式降到线性、有限差异、碰撞下标、空余下标和零长。不要假设 E 可计算。",
    "独立审计。对一元 NP 非 P 的假设，若 E 还必须是只枚举带时钟多项式时间机器的可计算满射，"
    "能否仍安排每台机器在它的对角位出错？区分构造 E 的时间与验证器的时间，说明能否得到全局多项式模拟。",
    "检查量词。若每个 n 都有自己的多项式时间验证器 R_n，能否推出原充分条件？"
    "给出一个不依赖 P 与 NP 是否相等的反例，说明把证书验证关系统一化的错误。",
    "时间层级核验。用标准 E=DTIME(2^O(n)) 与 NE=NTIME(2^O(n))，核查一元 NP 与 P 的分离是否等价于"
    " E 与 NE 分离。检查自由前导零、非规范长度、见证开销和有限例外，禁止用 EXP 替换 E。",
    "布尔模型对照。已知同一 P 语言对每个常数 A>0 最终都需超过 2^(A√n) 个三层 OR-AND-OR 门。"
    "精确说明它否决了把所有多项式时间计算转成三层电路的哪些规模代价，给出量词误推的数值增长反例。",
    "代数模型对照。假设形式哈密顿回路多项式在每个域上有超多项式算术电路下界。"
    "独立检验该命题对布尔判定的推论，在布尔立方体上相同的形式多项式是否相同？"
    "给最小反例和仍缺的归约，不要构造求解算法。",
)


def review(index, response):
    return dict(passed=False, kind="term" if index in TARGETS else "argument",
                direction="unary-diagonal", reason="分开核对命题、证明项及适用范围")
