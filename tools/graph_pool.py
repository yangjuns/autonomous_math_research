"""Frozen questions for the local P vs NP graph.

Only the display titles, lane IDs and citations reviewed in the five windows
are transcribed here. Scopes describe what to check, independent of any live
draft, assignment or review status. The pinned window comparison lives in
test_graph_pool so loading the graph never opens the working pool.
"""

# Each row contains the lane, short label, full display title, scope and
# cited canonical Lean names. These nine names have no aliases in v1.8.0.
_SNAPSHOT = (
    ("pool-frontier", "稀疏选择与证书", (
        ("count-transfer", "计数取补", "有限次计数取补能否跨越任意固定幂",
         "考察每个固定根指数下的取补，所依赖的一元非确定性单指数时间类对补封闭这一前提仍未证明。", "SparseWitness.logDiagonal"),
        ("rank-window", "可变秩与选点", "可变秩次与逐块选点的等价性",
         "比较两点最小元与一元取补封闭性，考察正负证书的统一代价。", "SparseWitness.logDiagonal"),
        ("thin-window", "稀化保留范围", "稀化能否保留不止无穷多块",
         "以正证书法在无穷多块上取到上界为对照，考察能保留哪些块。", "SparseWitness.recurringHits"),
        ("negative-cost", "整块否定证书", "全块否定证书是否隐含过强的封闭性",
         "比较选取最小元时排除较小真点与统一否定整块的要求。", "SparseWitness.logDiagonal"),
        ("reliable-rows", "部分行可靠性", "对数稀疏行的可靠性可否只核一部分",
         "对照稀疏对角选择中每个预算内的行在某阈值后都可靠的前提。",
         "SparseWitness.logDiagonal", "SparseWitness.locality"),
        ("sparse-mask", "前缀预算与预读", "前缀预算与冲突预读可否同时满足",
         "考察合并两种约束时，优先级规则会不会挤占后续请求。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("release-rate", "不规则预算", "不规则预算是否破坏选择的有效性",
         "考察前缀预算调度对已知请求释放时刻这一前提的依赖。",
         "SparseWitness.recurringHits", "SparseWitness.prefixBound"),
        ("feedback-mask", "单比特反馈", "过去的一个选择位能否代替嵌套读取",
         "在可读列嵌套的条件下，区分选择反馈和对输入的纯函数依赖。", "Masked.exactMask"),
        ("coupled-reads", "行列读取限制", "读行和读列同时受限的条件",
         "考察各列读行半径不一致时，能否重演过去的选择。",
         "Preview.exactPreview", "Masked.priority"),
        ("unary-slots", "双槽候选位置", "可分辨的候选位置能否克服双槽限制",
         "比较带固定标签的双槽与任意两个候选位置，考察一元缩减的适用范围。", "DiagonalSelection.extension"),
        ("advice-lists", "短预测器合并", "有限多个短预测器合并后能否仍避交",
         "以逐块单值输出的有限命中为对照，考察平方间距目标。", "SparseWitness.logDiagonal"),
        ("row-cap", "逐行误证次数", "每行仅可误认证固定次数能否容忍更弱的出现性",
         "考察对角排除中无限次命中与未知错误截止点的关系。", "SparseWitness.logDiagonal"),
        ("shifted-covers", "删边与选点", "有限删边能否升级为带预算的选点",
         "区分全列指定选择的扩张条件和稀疏命中的要求。",
         "DiagonalSelection.extension", "SparseWitness.recurringHits"),
        ("signed-cover", "仿射证书误差", "仿射证书的加权误差能否改由平均冲突控制",
         "对固定子空间证书，考察少数极高重数的负例对误差界的影响。", "AffineError.weighted_error"),
    )),
    ("pool-bridges", "计数与冲突约束", (
        ("prefix-scale", "前缀输入长度", "前缀子块空性的输入长度分界",
         "比较整块的一元输入与固定半长前缀可容纳的二进制输入。", "SparseWitness.logDiagonal"),
        ("regular-thinning", "自动机与稀化", "有限自动机能否校准稀化阈值",
         "对阶乘稀疏集，比较固定周期规则和可以识别非周期集合的二进制自动机。", "SparseWitness.recurringHits"),
        ("threshold-count", "多阈值认证", "带标签计数能否同时认证一族阈值",
         "从固定根指数下的条件性取补推导出发，考察批量否定证书的门槛。", "SparseWitness.logDiagonal"),
        ("positive-ranks", "正证书与固定秩", "不用负证书时固定秩能保留多少信息",
         "考察正见证稀化只在取到上界时有效对逐块保留的限制。", "SparseWitness.logDiagonal"),
        ("colour-rank", "逐块分色", "逐块分色的统一缩减代价",
         "对照固定双槽的一元缩减，考察颜色数量增长引入的额外输入。", "DiagonalSelection.extension"),
        ("effective-budget", "有效收敛", "何种有效收敛恰好保证稀疏选择",
         "区分可计算预算趋于无穷与存在可计算的非降无界下界。",
         "SparseWitness.recurringHits", "SparseWitness.prefixBound"),
        ("visibility-conflict", "可见性与冲突图", "不可见位置与冲突图是否有统一判据",
         "比较平方预读模型中利用紧邻后继制造的冲突与一般冲突图。",
         "Preview.exactPreview", "Masked.priority"),
        ("weighted-requests", "加权前缀预算", "冲突选择能否服从加权前缀预算",
         "比较只计请求数的限制和按位置计入验证代价的限制。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("bounded-replay", "有限记忆与冲突", "有限记忆能否分解长距离冲突",
         "比较利用完整选择历史与利用有界记忆重演服务记录的条件。", "Masked.exactMask"),
        ("error-slots", "局部误证与命中", "局部错误预算与反复命中",
         "考察总误证比例很低时，误证是否仍可能覆盖所有被选中点。",
         "SparseWitness.logDiagonal", "SparseWitness.locality"),
        ("list-compression", "预测列表", "中等规模列表与可验证图的预测障碍",
         "比较固定个预测器与规模增长的列表中鸽巢原理的适用条件。", "SparseWitness.logDiagonal"),
        ("forced-density", "强制选点与间距", "强制选点和局部间距的相容性",
         "在前缀预算的剩余容量之外，考察已选位置造成的不可逆冲突。",
         "DiagonalSelection.extension", "SparseWitness.recurringHits"),
        ("local-trust", "局部可靠证据", "用稀疏的局部可靠证据替代最终无误",
         "区分可靠性覆盖的位置与正证书能验证的位置，考察与目标行的分歧。", "SparseWitness.logDiagonal"),
        ("affine-moment", "逐行碰撞约束", "仿射证书误差与逐行碰撞约束",
         "考察只控制平均误报重数时，少数负例被大量覆盖对加权误差的影响。", "AffineError.weighted_error"),
    )),
    ("pool-selection", "预读与延迟选择", (
        ("error-dilation", "误证窗口与秩", "误证窗口随秩增长的精确界",
         "对照连续误证最终有界的条件，考察误证窗口随候选秩变化时的必要条件。",
         "SparseWitness.logDiagonal", "SparseWitness.locality"),
        ("edge-delay", "匹配迟记", "匹配迟记的剩余信息需求",
         "在切宽无界的情况下，考察匹配迟记对过去所有列可见这一前提的依赖。", "Masked.exactMask"),
        ("modulus-oracle", "预算承诺", "先验预算承诺的统一性",
         "区分发散模数的存在性和能否从预算承诺中提取计算程序。",
         "SparseWitness.recurringHits", "SparseWitness.prefixBound"),
        ("visibility-fibres", "缺失行与冲突", "缺失行集合与冲突必要性",
         "对照前缀读取中固定高行不可见的情形，考察非前缀掩码。",
         "Preview.exactPreview", "Masked.priority"),
        ("shared-charge", "同列成本分摊", "同列多行共享成本",
         "以单点正整数代价下的全表选择为对照，考察逐行分摊的影响。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("row-promises", "逐行尾部正确性", "逐行尾部正确性的量词",
         "考察连续误证段有界的承诺对满足预算的目标行有何要求。",
         "SparseWitness.logDiagonal", "SparseWitness.locality"),
        ("modulus-one-sided", "单侧预算证书", "单侧预算证书能否避免取补",
         "考察利用发散模数构造选择时，能否放宽确定性访问模数的要求。",
         "SparseWitness.recurringHits", "SparseWitness.prefixBound"),
        ("cost-oblivious", "费用标签可见性", "费用标签揭示时刻的必要性",
         "考察全表选择时各点的代价标签不可见对选择判据的影响。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("finite-queries", "逐列查询下界", "每列有限格查询的稀疏读取下界",
         "区分所读行号的限制与同一行不同列的访问代价。",
         "Preview.exactPreview", "Masked.priority"),
        ("block-delay", "有限块多重服务", "分离有限块中的多重服务",
         "以匹配端点仅需单选的迟记情形为对照，考察有限块内的多重服务。", "Masked.exactMask"),
        ("finite-resource", "多维前缀余量", "多维前缀预算的联合余量",
         "考察一维余量判据对多种资源能否同时成立。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("finite-injury", "有限次修订", "有限次修订与预算收敛",
         "比较永久决定和有限次修订对有效模数及选择可定义性的要求。",
         "SparseWitness.recurringHits", "SparseWitness.prefixBound"),
    )),
    ("pool-kernel", "选择约束与间距", (
        ("cofinite-kernel", "有限特征与间距", "有限特征选择族的统一间距判据",
         "对有限预算约束形成的遗传族，考察逐坐标余量之外还需要哪些条件。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("vector-history", "多维资源与历史", "任意维正整数资源的历史依赖",
         "考察单点代价跨维无界时，统一剩余量趋于无穷能否保证选出两个点。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("finite-merge", "独立约束合并", "多份独立约束能否合并",
         "区分同列共享代价的计量方式与多种选择约束同时成立的条件。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
        ("online-obstruction", "无预读选择", "有统一间距是否意味着无预读实现",
         "以只能读取过去列的平方窗口为对照，比较统一间距与在线选择的要求。",
         "Preview.exactPreview", "Masked.priority"),
        ("obstruction-table", "单一反证表", "用单一反证表判停所有选择",
         "区分逐表可行与存在统一策略的量词，考察反证能否独立于选择器。",
         "SparseWitness.logDiagonal", "Masked.exactMask"),
    )),
    ("pool-countscope", "计数认证与编码", (
        ("rank-parity", "计数奇偶见证", "计数的单比特见证与完整认证",
         "比较认证精确零值与仅为某一种奇偶性提供正证书的要求。", "SparseWitness.logDiagonal"),
        ("width-check", "宽度余量标签", "宽度余量的可认证标签",
         "考察完整名单的正证书如何结合可靠上界来排除候选遗漏。", "SparseWitness.logDiagonal"),
        ("prefix-packing", "标签一元编码", "可变标签数与一元编码代价",
         "比较对数长前缀的连续编号与少量标签分布不均时的码长。", "SparseWitness.logDiagonal"),
    )),
)

GROUPS = {group: name for group, name, _ in _SNAPSHOT}


def load(lean_ids):
    """Return fresh nodes and only those references available in the Lean graph."""
    nodes, edges = [], []
    for group, name, rows in _SNAPSHOT:
        for lane, label, title, scope, *references in rows:
            target = "pool:" + lane
            nodes.append(dict(id=target, kind="hypothesis", label=label, statement=title + "？",
                              scope=scope, source="共享假设池 · " + name,
                              url="/architecture#research-flow", group=group))
            for ref in references:
                source = "lean:" + ref
                if source in lean_ids:
                    edges.append(dict(source=source, target=target, kind="reference",
                                      reason=f"题目引用 {ref} 作为背景，引用本身不构成证明。"))
    return nodes, edges
