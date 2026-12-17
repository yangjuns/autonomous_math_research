"""Build graph records from the offline, audited Lean Complexity Notes v1.11.0.

Edges record direct citations in the published proofs. They neither assert
implication nor expand the dependencies of unaudited helper declarations.
"""
import re

from tools import theorem_library as library
from tools.note_preflight import _code


# Review the citation locations and the variable scopes again on a new release.
_MANIFEST = "c4d3855e460e61fd9b36dbf3f5e0480c419337d3426e332606f63f57eef9bebc"

# One entry per canonical target. The numbers are lines in the *using* proof.
# Bare references are in its namespace. Explicit qualifiers disambiguate open
# namespaces. A repeated citation needs only one witness line.
_TARGETS = {
    "LocalOmission.descend": ("漏证沿秩下降", {}),
    "LocalOmission.reflect": ("缺陷还原漏证", {}),
    "LocalOmission.localized": ("同长漏证局部化", {62: "LocalOmission.descend", 63: "LocalOmission.reflect"}),
    "LocalOmission.noShort": ("界内证书全拒绝", {}),
    "LocalOmission.uncovered": ("缺少分解覆盖反例", {}),
    "UnionOmission.defectAtLength": ("同长缺陷定位", {}),
    "UnionOmission.allAtBase": ("基例缺陷逐项成立", {}),
    "UnionOmission.branchMember": ("单系统分支判据", {}),
    "UnionOmission.branchIntersection": ("子式标签交集判据", {153: "UnionOmission.branchMember"}),
    "UnionOmission.unionOnlyBranch": ("仅并标签出现缺陷", {164: "UnionOmission.branchIntersection"}),
    "UnionOmission.twoColors": ("双标签异色判据", {}),
    "UnionOmission.vertexWitness": ("同一父式见证判据", {}),
    "UnionOmission.joinedSound": ("并标签可靠性", {}),
    "UnionOmission.comparableBranch": ("可比分支见证", {220: "UnionOmission.joinedSound", 221: "UnionOmission.branchIntersection"}),
    "UnionOmission.comparableVertex": ("可比顶点见证", {236: "UnionOmission.allAtBase", 237: "UnionOmission.comparableBranch"}),
    "UnionOmission.sameLength": ("共同漏证与同长缺陷", {244: "LocalOmission.reflect UnionOmission.joinedSound", 248: "LocalOmission.descend"}),
    "UnionOmission.terminalCommon": ("终点共同缺陷", {}),
    "UnionOmission.emptyProof": ("空证书实现标签", {}),
    "UnionOmission.heightOne": ("高度一分解结构", {}),
    "UnionOmission.oppositeLeaf": ("缺陷位于对侧叶", {}),
    "UnionOmission.noCommonVertex": ("缺陷无共同顶点", {316: "UnionOmission.defectAtLength", 318: "UnionOmission.sameLength UnionOmission.heightOne", 320: "UnionOmission.oppositeLeaf"}),
    "PromiseOmission.defectAt": ("逐点缺陷判据", {}),
    "PromiseOmission.eligibleTruth": ("候选顶点为真", {}),
    "PromiseOmission.truthPromise": ("真式承诺替代判据", {356: "PromiseOmission.eligibleTruth"}),
    "PromiseOmission.shortWitnesses": ("正负短证书见证", {366: "PromiseOmission.truthPromise", 367: "PromiseOmission.defectAt"}),
    "PromiseOmission.oneChild": ("单子式承诺判据", {378: "PromiseOmission.eligibleTruth"}),
    "PromiseOmission.pointwiseCriterion": ("逐点报告可靠性", {}),
    "PromiseOmission.noDefect": ("无缺陷与精确标签", {403: "LocalOmission.descend", 405: "LocalOmission.reflect"}),
    "PromiseOmission.eligibleWhenExact": ("精确标签保证候选", {}),
    "PromiseOmission.lengthCriterion": ("逐长报告可靠性", {421: "PromiseOmission.noDefect", 424: "PromiseOmission.eligibleWhenExact", 430: "PromiseOmission.eligibleTruth"}),
    "PromiseOmission.existenceCriterion": ("缺陷存在等价判据", {436: "PromiseOmission.lengthCriterion"}),
    "PromiseOmission.uniqueOmission": ("唯一分解承诺反例", {}),
    "RootOmission.reachableTruth": ("可达顶点同长保真", {}),
    "RootOmission.rootDescent": ("根漏证下降到缺陷", {541: "RootOmission.reachableTruth"}),
    "RootOmission.along": ("路径传递标签", {}),
    "RootOmission.rootMissing": ("可达缺陷排除根证", {563: "RootOmission.along"}),
    "RootOmission.retainedCriterion": ("保留分解的根判据", {571: "RootOmission.rootDescent RootOmission.rootMissing"}),
    "RootOmission.allEdges": ("全分解的根判据", {576: "RootOmission.retainedCriterion"}),
    "RootOmission.preservingPairs": ("保标签分解对判据", {585: "RootOmission.retainedCriterion"}),
    "RootOmission.fiveVertices": ("五顶点根反例", {}),

    "NegativeCells.constant": ("常数列求和", {}),
    "NegativeCells.monotone": ("有限和保序", {}),
    "NegativeCells.split": ("有限和拆分", {}),
    "NegativeCells.exchange": ("双重求和换序", {34: "constant", 37: "split"}),
    # Lines 47 and 64 use the split tactic. Only line 62 cites the theorem in bound.
    "NegativeCells.point": ("单点指示求和", {}),
    "NegativeCells.bound": ("列表覆盖计数界", {53: "constant", 55: "monotone", 62: "split point"}),
    "NegativeCells.cover": ("双侧列表覆盖界", {74: "monotone", 78: "constant split",
                                              80: "exchange", 82: "bound"}),
    "NegativeCells.cofinite": ("可选列余有限", {}),
    "NegativeCells.common": ("有限行共同阈值", {134: "cofinite"}),
    "NegativeCells.reduce": ("负证书投影到行", {}),
    "NegativeCells.clash": ("相邻列交叉阻挡", {}),
    "NegativeCells.blocks": ("逐行选取阻挡表", {182: "reduce"}),
    "NegativeCells.adjacent": ("相邻列证书下界", {190: "common", 193: "blocks",
                                                 195: "cover", 196: "clash"}),
    "NegativeCells.finiteRows": ("定额证书行数界", {200: "adjacent"}),
    "NegativeCells.unbounded": ("相邻证书和趋无穷", {206: "adjacent"}),
    "NegativeCells.impossible": ("常数负证书不可能", {211: "finiteRows"}),
    "NegativeCells.zeroPersists": ("零预算选点保持", {}),
    # Line 262 repeats the citation at 241. The split calls at 270 and 280 are tactics.
    "NegativeCells.eventuallyPositive": ("两行预算最终为正", {241: "zeroPersists"}),
    "NegativeCells.alternatingValues": ("交替预算的奇偶值", {}),
    "NegativeCells.adjacentNotSufficient": ("相邻和发散仍不足", {282: "eventuallyPositive",
                                                      284: "alternatingValues"}),

    "UniformSpacing.emptyGood": ("空集是好集", {}),
    "UniformSpacing.goodMember": ("好集属于该族", {}),
    "UniformSpacing.cofinite": ("好集的单点扩张", {100: "visits"}),
    "UniformSpacing.finiteBound": ("有限前缀统一界", {}),
    "UniformSpacing.majorant": ("包络逐点上界", {}),
    "UniformSpacing.rising": ("包络单调性", {}),
    "UniformSpacing.latest": ("前缀末点判据", {}),
    "UniformSpacing.uniformOfTall": ("从反复命中取间距", {184: "cofinite", 188: "finiteBound",
                                                 190: "majorant rising", 198: "emptyGood",
                                                 217: "latest", 239: "goodMember"}),
    "UniformSpacing.spacedHits": ("按间距反复命中", {264: "visits"}),
    "UniformSpacing.tallOfUniform": ("间距保证反复命中", {272: "spacedHits"}),
    "UniformSpacing.criterion": ("统一间距判据", {277: "uniformOfTall tallOfUniform"}),
    "UniformSpacing.intersection": ("两族交仍可命中", {282: "uniformOfTall", 285: "spacedHits"}),
    "UniformSpacing.budgetDown": ("预算向下封闭", {}),
    "UniformSpacing.budgetClosed": ("预算的有限特征", {}),
    "UniformSpacing.budgetCriterion": ("多资源预算判据", {311: "criterion budgetDown budgetClosed"}),
    "UniformSpacing.listBound": ("有限列表上界", {}),
    "UniformSpacing.totalCost": ("等额费用总和", {}),
    "UniformSpacing.exactSize": ("选点数精确上界", {343: "listBound", 345: "totalCost"}),
    "UniformSpacing.slack": ("单点预算余量", {}),
    "UniformSpacing.many": ("无界集取指定点数", {366: "listBound"}),
    "UniformSpacing.obstruction": ("点数上限阻碍命中", {382: "many", 383: "exactSize"}),

    "SparseWitness.firstExists": ("首次命中存在", {}),
    "SparseWitness.firstUnique": ("首次命中唯一", {}),
    "SparseWitness.countByRequests": ("请求计数界", {}),
    "SparseWitness.prefixBound": ("闭前缀预算", {70: "countByRequests firstUnique"}),
    "SparseWitness.recurringHits": ("无界行反复命中", {78: "firstExists"}),
    "SparseWitness.escapes": ("避开所有目标行", {93: "prefixBound", 97: "recurringHits"}),
    "SparseWitness.logSchedule": ("对数预算调度", {146: "visits", 147: "coordinates"}),
    "SparseWitness.locality": ("选择的有限依赖", {160: "coordinates"}),
    "SparseWitness.logDiagonal": ("对数预算对角化", {170: "prefixBound logSchedule recurringHits escapes"}),

    "Preview.builtPrefix": ("前缀一致性", {}),
    "Preview.fixed": ("因果映射不动点", {46: "builtPrefix"}),
    "Preview.causalInput": ("对抗输入的因果性", {}),
    "Preview.necessary": ("预读必要条件", {79: "fixed causalInput"}),
    "Preview.coordinates": ("枚举坐标界", {}),
    "Preview.localStep": ("预读单步依赖", {180: "coordinates"}),
    "Preview.serviceRule": ("预读服务递推", {200: "fixed localStep"}),
    "Preview.localSelection": ("预读选择依赖", {211: "serviceRule", 212: "localStep"}),
    "Preview.spacing": ("选点间距界", {221: "serviceRule"}),
    "Preview.serveOne": ("预读请求得到响应", {242: "serviceRule"}),
    "Preview.priority": ("预读旧请求不可见", {268: "serveOne"}),
    "Preview.recurrent": ("预读反复命中", {291: "visits", 292: "coordinates", 295: "priority",
                                     296: "serveOne", 298: "serviceRule"}),
    "Preview.exactPreview": ("预读充要条件", {303: "necessary", 305: "recurrent",
                                         307: "localSelection", 309: "spacing"}),

    # The local variable 'reads' on lines 115 and 176 is not Masked.reads.
    "Masked.necessary": ("掩码必要条件", {189: "Preview.fixed"}),
    "Masked.localStep": ("掩码单步依赖", {242: "Preview.coordinates"}),
    "Masked.serviceRule": ("掩码服务递推", {263: "Preview.fixed localStep"}),
    "Masked.reads": ("掩码读取范围", {273: "serviceRule", 274: "localStep"}),
    "Masked.earlyBound": ("早期冲突上界", {}),
    "Masked.serveOne": ("掩码请求得到响应", {308: "earlyBound", 315: "serviceRule"}),
    "Masked.priority": ("掩码旧请求不可见", {338: "serveOne"}),
    "Masked.recurrent": ("掩码反复命中", {365: "Preview.visits", 366: "Preview.coordinates",
                                    369: "priority", 370: "serveOne", 372: "serviceRule"}),
    "Masked.sufficient": ("掩码充分条件", {378: "reads recurrent", 380: "serviceRule"}),
    "Masked.exactMask": ("掩码充要条件", {394: "necessary sufficient"}),

    "DiagonalSelection.necessity": ("行分歧无界", {}),
    "DiagonalSelection.cover": ("满射覆盖构造", {}),
    "DiagonalSelection.criterion": ("分歧覆盖判据", {112: "necessity", 113: "cover"}),
    "DiagonalSelection.along": ("沿对角线枚举", {}),
    "DiagonalSelection.visits": ("数对枚举满射", {136: "along"}),
    "DiagonalSelection.recurrence": ("反复选择判据", {161: "visits", 163: "cover"}),
    "DiagonalSelection.extension": ("部分选择扩张", {193: "recurrence"}),
    "DiagonalSelection.robustness": ("稳健与反复选择", {225: "recurrence"}),
    "DiagonalSelection.robustDiagonal": ("稳健对角化", {242: "criterion", 245: "robustness recurrence"}),
    "DiagonalSelection.columnDeletion": ("删行后各列仍可选", {}),
    "DiagonalSelection.tailsExample": ("互异尾集示例", {}),

    "AffineError.character": ("特征标乘法", {}),
    "AffineError.shift": ("求和平移不变", {}),
    "AffineError.orthogonality": ("特征标正交性", {}),
    "AffineError.spike": ("原点脉冲求和", {}),
    "AffineError.mass_nonneg": ("子空间符号和非负", {156: "character", 158: "shift"}),
    "AffineError.mass_total": ("子空间符号总和", {175: "orthogonality", 176: "spike"}),
    "AffineError.fibre_bound": ("纤维符号和上界", {183: "mass_nonneg", 186: "shift", 190: "character"}),
    "AffineError.one_certificate": ("单证书上界", {199: "mass_total", 200: "fibre_bound"}),
    "AffineError.many_certificates": ("多证书上界", {223: "one_certificate"}),
    "AffineError.positive_twice": ("正例数的两倍", {238: "orthogonality spike"}),
    "AffineError.weighted_error": ("加权误差下界", {258: "positive_twice", 260: "many_certificates"}),

    "ProjectionDecode.encode_injective": ("编码单射性", {}),
    "ProjectionDecode.compress_injective": ("压缩单射性", {226: "encode_injective"}),
    "ProjectionDecode.compress_length": ("压缩长度等式", {}),
    "ProjectionDecode.image_nodup": ("压缩像无重复", {424: "compress_injective"}),
    "ProjectionDecode.compress_count": ("定长压缩计数", {439: "image_nodup", 444: "compress_length"}),
    "ProjectionDecode.geometric": ("二项系数比值界", {}),
    "ProjectionDecode.compress_geometric": ("压缩计数几何界", {506: "compress_length", 509: "compress_count",
                                                    513: "geometric"}),
    "ProjectionDecode.short_count": ("特定掩码重量计数", {523: "compress_geometric"}),
    "ProjectionDecode.compress_tail": ("压缩长度尾界", {555: "compress_length", 562: "compress_geometric"}),
    "ProjectionDecode.short_tail": ("特定掩码重量尾界", {591: "compress_tail"}),
    "ProjectionDecode.compress_tail_cover": ("公式覆盖尾界", {626: "compress_tail"}),
    "ProjectionDecode.short_tail_union": ("公式并集尾界", {660: "compress_tail_cover"}),

    "Matching.linear": ("超图线性性", {}),
    "Matching.regular": ("超图三正则性", {}),
    "Matching.connected": ("超图连通性", {}),
    "Matching.signed_range": ("带符号权值范围", {}),
    "Matching.certificates": ("两类匹配证书", {}),
    "Matching.partial_bound": ("局部装填上界", {}),
    "Matching.block_bound": ("分块装填上界", {305: "partial_bound"}),
    "Matching.no_perfect": ("无完美匹配", {322: "block_bound"}),
    "Matching.attain": ("每块三边构造", {}),
    "Matching.exact_matching": ("精确最大匹配数", {363: "block_bound", 364: "attain"}),

    "SubsetResidues.data": ("双区间族权重", {}),
    "SubsetResidues.spectrum": ("双区间族可达和", {}),
    "SubsetResidues.impossible": ("双区间族无平分", {101: "spectrum"}),
    "SubsetResidues.grouped": ("同余组整除判据", {}),
    "SubsetResidues.classification": ("双区间族模数组", {154: "spectrum grouped"}),
    "SubsetResidues.first_failure": ("双区间族首个拒绝模数", {165: "classification"}),
    "SubsetResidues.small_groups": ("小模数组通过", {190: "classification"}),
    "SubsetResidues.example32": ("四模数拒绝示例", {198: "small_groups", 199: "classification"}),
    "SubsetResidues.two_witnesses": ("互补共享见证", {225: "grouped"}),
    "DenseResidues.data": ("稠密族权重", {}),
    "DenseResidues.spectrum": ("稠密族可达和", {}),
    "DenseResidues.impossible": ("稠密族无平分", {297: "spectrum"}),
    "DenseResidues.classification": ("稠密族模数组", {305: "spectrum", 306: "SubsetResidues.grouped"}),
    "DenseResidues.first_failure": ("稠密族首个拒绝模数", {333: "classification"}),
    "SubsetResidues.upper_bound": ("拒绝模数上界", {}),
    "DenseResidues.sharpness": ("拒绝模数界可达", {448: "data", 451: "impossible first_failure"}),

    "Projection.sharp_lower": ("正交子句数下界", {}),
    "Projection.sharp_upper": ("正交子句数上界", {}),
    "GuardCover.fixed_of_cover": ("覆盖转固定查询", {}),
    "GuardCover.five_cover": ("五行覆盖构造", {}),
    "GuardCover.signed_four": ("带符号四列上界", {190: "fixed_of_cover five_cover"}),
    "Residuals.product_count": ("非零函数乘积计数", {}),
    "Residuals.product_zero": ("乘积零函数判据", {}),
    "Residuals.exact_live": ("非零剩余函数计数", {265: "product_count"}),
    "Residuals.exact_zero": ("零剩余函数判据", {276: "product_zero"}),
    "Residuals.exact_total": ("剩余函数总数", {282: "exact_live exact_zero"}),
    "WidthFive.reduction": ("末两次查询归约", {}),
    "WidthFive.can_iff": ("四次查询等价性", {}),
    "WidthFive.upper": ("十一变量上界", {38: "reduction"}),
    "WidthFive.lower": ("十一变量下界", {}),
    "WidthFive.sharp": ("十一变量紧界", {50: "can_iff", 51: "lower"}),
}

# Only section binders used in the type, omitting those shadowed by explicit
# binders. Each listed prefix occurs verbatim in a preceding variable command.
_VARIABLES = {
    "affine/Main.lean": ("variable {n : Nat}", {"positive_twice"}),
    "reveal/Main.lean": ("variable {n w : Nat}", {"geometric"}),
    "matching/Main.lean": ("variable {I : Type} (s : Cycle I)", {"partial_bound", "signed_range", "exact_matching"}),
    "projection/Main.lean": ("variable {n : Nat}", {"sharp_upper"}),
    "sat/Main.lean": ("variable {A B X Y : Type}", {"exact_live", "exact_zero", "exact_total"}),
    "depth-four/Reduction.lean": ("variable {I : Type} {P : I → Row} {old : List Nat}", set()),
}


# The four omission namespaces have distinct variable commands. Only include
# free binders in the theorem type and their type dependencies.
_OMISSION_VARIABLES = {
    "LocalOmission.descend": "variable {F : Type} (D : Frame F)",
    "LocalOmission.reflect": "variable {F : Type} (D : Frame F)",
    "LocalOmission.localized": "variable {F : Type} (D : Frame F)",
    "LocalOmission.noShort": "variable {F : Type} (D : Frame F)",
    "UnionOmission.defectAtLength": "variable {F : Type}",
    "UnionOmission.allAtBase": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f : F}",
    "UnionOmission.branchMember": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f g h : F}",
    "UnionOmission.branchIntersection": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f g h : F}",
    "UnionOmission.unionOnlyBranch": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f g h : F}",
    "UnionOmission.twoColors": "variable {F : Type} {D : Frame F} {f g h : F}",
    "UnionOmission.vertexWitness": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f : F}",
    "UnionOmission.joinedSound": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop}",
    "UnionOmission.comparableBranch": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f g h : F}",
    "UnionOmission.comparableVertex": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {f : F}",
    "UnionOmission.sameLength": "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {n : Nat}",
    "UnionOmission.terminalCommon": "variable {F : Type} {D : Frame F} {f : F}",
    "PromiseOmission.defectAt": "variable {F : Type} (D : Frame F) (C : F → Prop)",
    "PromiseOmission.eligibleTruth": "variable {F : Type} (D : Frame F) (C : F → Prop)",
    "PromiseOmission.truthPromise": "variable {F : Type} (D : Frame F) (C N : F → Prop)",
    "PromiseOmission.shortWitnesses": "variable {F : Type} (D : Frame F)",
    "PromiseOmission.oneChild": "variable {F : Type} (D : Frame F) (C N : F → Prop)",
    "PromiseOmission.pointwiseCriterion": "variable {F : Type} (D : Frame F) (C N : F → Prop)",
    "PromiseOmission.noDefect": "variable {F : Type} (D : Frame F) (C : F → Prop)",
    "PromiseOmission.eligibleWhenExact": "variable {F : Type} (D : Frame F) (C : F → Prop)",
    "PromiseOmission.lengthCriterion": "variable {F : Type} (D : Frame F) (C N : F → Prop)",
    "PromiseOmission.existenceCriterion": "variable {F : Type} (D : Frame F) (C N : F → Prop)",
    "RootOmission.reachableTruth": "variable {F : Type} {D : Frame F} {K : F → F → F → Prop} {root x : F}",
    "RootOmission.rootDescent": "variable {F : Type} {D : Frame F} {K : F → F → F → Prop} {C : F → Prop} {root : F}",
    "RootOmission.along": "variable {F : Type} {K : F → F → F → Prop} {C : F → Prop} {root x : F}",
    "RootOmission.rootMissing": "variable {F : Type} {D : Frame F} {K : F → F → F → Prop} {C : F → Prop} {root : F}",
    "RootOmission.retainedCriterion": "variable {F : Type} {D : Frame F} {K : F → F → F → Prop} {C : F → Prop} {root : F}",
    "RootOmission.allEdges": "variable {F : Type} {D : Frame F} {C : F → Prop} {root : F}",
    "RootOmission.preservingPairs": "variable {F : Type} {D : Frame F} {C : F → Prop} {root : F}",
}


def _declaration(record, lines):
    """Read the simple v1.11.0 declaration layout, preserving let bindings."""
    start = record["line"]
    short = record["name"].split(".")[-1]
    if not re.match(rf"theorem {re.escape(short)}\b", lines[start]):
        raise ValueError("unexpected Lean declaration")
    head = []
    proof = {}
    for number in range(start, len(lines)):
        line = lines[number]
        if number > start and line and not line[0].isspace():
            break
        if proof:
            proof[number] = line
        elif ":=" in line and not line.lstrip().startswith("let "):
            statement, body = line.split(":=", 1)
            head.append(statement.rstrip())
            proof[number] = body
        else:
            head.append(line)
    if not any(line.strip() for line in proof.values()):
        raise ValueError("missing Lean proof")
    path = record["path"]
    if path == "omission/Main.lean":
        if prefix := _OMISSION_VARIABLES.get(record["name"]):
            head.insert(0, prefix)
    elif path in _VARIABLES:
        variable, excluded = _VARIABLES[path]
        if short not in excluded:
            if not any(line.startswith(variable) for line in lines[:start]):
                raise ValueError("missing Lean section variables")
            head.insert(0, variable)
    return "\n".join(head).rstrip(), proof


def _lines(data):
    """One-based source lines with comments removed and indentation retained."""
    source = data.decode()
    return [""] + [raw[:len(raw) - len(raw.lstrip())] + code if code else ""
                   for raw, code in zip(source.splitlines(), _code(source), strict=True)]


def _graph():
    if library.CURRENT_VERSION != "v1.11.0" or library.CURRENT_MANIFEST != _MANIFEST:
        raise ValueError("unreviewed Lean release")
    # Use the very same bytes for the manifest, audited index and excerpts.
    url = library.URL.replace(library.VERSION, library.CURRENT_VERSION)
    hashes, files = library._release(current=True)
    nodes, edges = [], []
    sources, declarations = {}, {}
    for slug in library.CURRENT_PAPERS:
        entry = library._entry(slug, hashes, files, current=True)
        local = {row["name"]: row["canonical"] for row in entry["records"]}
        for row in entry["records"]:
            name = row["canonical"]
            path = row["path"]
            if path not in sources:
                sources[path] = _lines(files[path])
            statement, proof = _declaration(row, sources[path])
            # An alias can appear before its owner in the release index.
            excerpt = statement, "\n".join(proof.values()).rstrip()
            if declarations.setdefault(name, excerpt) != excerpt:
                raise ValueError("mismatched Lean alias")
            if row["role"] == "reused":
                continue
            label, uses = _TARGETS[name]
            nodes.append(dict(id="lean:" + name, kind="theorem", label=label, statement=statement,
                              scope=entry["scope"], source=f"Lean Complexity Notes {library.CURRENT_VERSION} · {name}",
                              url=f"{url}{path}#L{row['line']}", group=slug))
            namespace = name.split(".")[0]
            for line, citations in uses.items():
                for ref in citations.split():
                    original = ref if "." in ref else f"{namespace}.{ref}"
                    short = original.split(".")[-1]
                    spelling = rf"(?:{re.escape(original)}|{re.escape(short)})"
                    if not re.search(rf"(?<![\w'.]){spelling}(?![\w'])", proof[line]):
                        raise ValueError("missing direct Lean citation")
                    canonical = local[original]
                    reuse = f"（复用 {canonical}）" if canonical != original else ""
                    edges.append(dict(source="lean:" + canonical, target="lean:" + name, kind="uses",
                                      reason=f"{path} 第 {line} 行的证明引用 {original}{reuse}。"))
    ids = {node["id"] for node in nodes}
    if (len(nodes) != 188 or declarations.keys() != _TARGETS.keys()
            or ids != {"lean:" + name for name in _TARGETS}
            or any(edge["source"] not in ids for edge in edges)):
        raise ValueError("incomplete Lean graph")
    return nodes, edges


def load():
    """Return the pinned graph, raising ValueError on missing or invalid evidence."""
    try:
        return _graph()
    except (OSError, RuntimeError, KeyError, IndexError) as exc:
        raise ValueError("unavailable Lean graph evidence") from exc
