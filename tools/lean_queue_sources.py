"""Reviewed input for per-theorem Lean checks on the existing verification VM.

Only the pinned revisions below are parsed. No arbitrary files, commentary,
paths, inspection commands or additional Lean declarations are exported.
"""
from hashlib import sha256
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
MASKS = "70716a7e6295f539dca85176122d91367c9a3f86d377a1c3f01b04b7d50659c4"
SPARSE = "8b009bb982f54efc8dcfe984fe066f1a6f538deffc02b2b5cd4d4a35ef73f911"
UNIFORM = "b80c5555b4f6b0757fda9a55760732e6bd68f8f5c34b83d0051f07d6d0c10115"
NEGATIVE = "639ef082b4cf79b0bf19e829be0d9c5067680c5e40c1d6b03697d8ce26d3370a"
FINITE = "2a41e37f0c01d3ccb0a0edd8dbc349069249def0ffc77b5763c487652ee74877"
DISJOINT = "39968997d3fea2b102e0133bbd8dbfbe86bd6f5fdc1c954a334c0ef9d80f5f9d"
_FILES = {
    DISJOINT: ROOT / "proofs/DisjointTransfer.lean",
    FINITE: ROOT / "proofs/FregeFinite.lean",
    MASKS: ROOT / ".lab/separation-release/masks/Main.lean",
    SPARSE: ROOT / "proofs/SparseWitness.lean",
    UNIFORM: ROOT / ".lab/library-v1.9.0/hitting/Main.lean",
    NEGATIVE: ROOT / ".lab/library-v1.10.0/negative/Main.lean",
}


def _digest(raw):
    return sha256(raw).hexdigest()


def _declarations(revision):
    """Index these exact sources in declaration order, with their original binders."""
    path = _FILES[revision]
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("untrusted Lean source")
    raw = path.read_bytes()
    if _digest(raw) != revision:
        raise ValueError("unreviewed Lean revision")
    # These files have no nested comments, strings, imports or macros. Every
    # declaration begins in column zero. See the pinned tactic exception below.
    text = re.sub(r"/-.*?-/", "", raw.decode(), flags=re.S)
    text = re.sub(r"(?m)^ *--[^\n]*$", "", text)
    if any(x in text for x in ('"', "#", "--", "/-", "-/")):
        raise ValueError("unexpected Lean text")
    index = {}
    namespace = None
    spaces = (("DisjointTransfer",) if revision == DISJOINT else
              ("FregeFinite",) if revision == FINITE else
              ("Preview", "Masked", "SparseWitness", "UniformSpacing", "NegativeCells"))
    for part in re.split(r"(?m)(?=^\S)", text):
        block = part.rstrip()
        if not block or block in ("set_option autoImplicit false", "open Preview"):
            continue
        if block.startswith("namespace ") and block[10:] in spaces:
            namespace = block.split()[1]
            continue
        if block == f"end {namespace}":
            namespace = None
            continue
        head = re.match(r"(abbrev|def|theorem) (\w+)\b", block)
        if not namespace or not head or head[2] in index:
            raise ValueError("unexpected declaration")
        # Only earlier names are in scope. In the necessity proof, for
        # example, the local 'step' predates the global declaration.
        links = index.keys() & set(re.findall(r"\b[A-Za-z_]\w*\b", block))
        # In the pinned negative/Main.lean, line 47 uses only the tactic.
        # Keep the actual lemma reference in bound (line 62) and elsewhere.
        if revision == NEGATIVE and head[2] == "point":
            links.remove("split")
        index[head[2]] = namespace, head[1], block, links
    return index


def _closure(index, target):
    ns, name = target.split(".")
    if index[name][:2] != (ns, "theorem"):
        raise ValueError("unapproved target")
    needed = {name}
    for key in reversed(index):
        if key in needed:
            needed.update(index[key][3])
    if len(needed) == len(index):
        raise ValueError("full manuscript already verified")
    chunks = ["set_option autoImplicit false"]
    for space in ("Preview", "Masked", "SparseWitness", "UniformSpacing", "NegativeCells",
                  "FregeFinite", "DisjointTransfer"):
        bodies = [body for key, (scope, _, body, _) in index.items() if scope == space and key in needed]
        if bodies:
            chunks.append(f"namespace {space}" + ("\nopen Preview" if space == "Masked" else ""))
            chunks.extend(bodies)
            chunks.append(f"end {space}")
    return ("\n\n".join(chunks) + "\n").encode()


# The final Masked.exactMask uses all 37 declarations. It is deliberately
# absent. Each entry below removes at least one declaration from its source.
_FRAGMENTS = {
    # Internal common restriction accounting, Init only.
    "FregeFinite.witness": "3225086ccc9a246f27602ad55497340dc491b0ed7421cb7d4c8c888cbf9f86da",
    "FregeFinite.allClear": "768197d50849630ad9ab0ba17a2bb6fda6da80a4dd7d8ad476fdba2461d00c2c",
    "FregeFinite.charge": "1ffa33c5ddf4725ca53ec06451e2d2dc7a1ccea802cf415e47bade00958d0812",
    "FregeFinite.addBound": "d6b8f0c6ba4fac6f649991299497a51969880059042ddcaa1a7be8de35d520b7",
    "FregeFinite.accumulate": "8043dd91c292603fce672c6d814c0d9b44f7475ba588ecfb4a70ce12fa44d2b0",
    "FregeFinite.survivors": "112e1b3fdea7e183d3344b33df6f481dc343d25b46f316c0e1742a0ff66a6bdd",
    "FregeFinite.productCap": "d72cdb4f91c7893f6dfaa2e8c0e0d8eda074398349c3f81de93c266be07b2c8e",
    "FregeFinite.tail": "de3df7bf9742d1c8a133c2acbbf91443191844ae0c00d09e48061a264ae18d7b",
    "FregeFinite.cubic": "35b7b62aed3656ff7561d0dd9e9d2f5b9e8a8beee6b40ef3fcf11208862324c1",
    "FregeFinite.slack": "214dae39814ed3b537c55a8e23ee9744ed6feb0c7c1f837b6e068c2cb5b49223",
    "FregeFinite.unionCost": "d8c3c5a20ca1ef6d1fe4c44d655a94d632f91bf16224742e2d739e1bd3ffbc05",
    "FregeFinite.oneOutcome": "e5d5cc4ed9fbe88a8492ef02d616f63c2b7035bd74b6703fd67b0b0765d1b8be",
    "FregeFinite.noLoss": "604dd412ee1aa2d17ad141cf10234cee627bacbedabeeba3acd7cf8e0980762f",
    "FregeFinite.gateCost": "dfdb2f632e27357f37af06809d83197bd7c5e23198438c2ed8888bf9a373cef7",
    "FregeFinite.sharedSample": "0ceb83fdbaaf1a1c917b2068d9e55743c1d58aaeeb205ee4159b3565d25f4c6b",
    "FregeFinite.cubicSample": "512714517f2131bd0672b2a99eee1b7ed11fe2bc0d4a74b72fd7fc3f8817fafa",
    "FregeFinite.halfBudget": "f2eb5ea131293cf9476b6d5c806ee1155aba6ed1c08074e4afb86a2f074ee4ac",
    "Masked.necessary": "6f7a12046dd1b7e462da9441ec8b83745e3b14c0cb0f61988fbeb1f5c5ea4a74",
    "Masked.localStep": "c134a9c7e0c56a8d537e59a1457ff573ed4621bba8cb65d35a7ceec0779131da",
    "Masked.serviceRule": "9b032496b1bb9019cdcca1be31b7789d64646ddf6b7fbefaa2e31e10fe43b364",
    "Masked.reads": "94ebc76a1ab0aa85111d7204aa9536d1208be238d472e32e7878881c78022b9e",
    "Masked.earlyBound": "50978c166b8c2fc989d13cfa39e7178c5f169290b0610ff13427cb3aa5eeab05",
    "Masked.serveOne": "9e2d90d0feb03b1d9c45062f14a77710c1e5a5a30c9a20ca627bdce4b1b210cf",
    "Masked.priority": "48a3fa519cbdf222dafc1271b9b024b7aba0de06d5fd0f06af43dae25151b4ca",
    "Masked.recurrent": "7d40e943a93bb8606b339b94b4bf167c4dfe69a80219b3f5b729b6a9ba8c73e7",
    "Masked.sufficient": "1f196bef3ee1d825e36f9af9051ce9fad687bc917e1602690cb37bfe26e0e2fc",
    "SparseWitness.locality": "c468ba57ea0b009af613c151aa0dfc2d17bfe4ae17af235a898bd5009149055c",
    "SparseWitness.logDiagonal": "0a7f8cd9044e2f4ec1cf4d787a24b4108e123545670002eab0bf6381fea27383",
    # v1.9.0 excludes the two reused enumeration lemmas and the nine
    # closures outside the character set of the deployed worker.
    "UniformSpacing.emptyGood": "34782cf2fbb564123c6f047ac7e3654d73446f6d8252f7acbbb3b68821d0b66e",
    "UniformSpacing.goodMember": "8e949da202e499347c60174514601da56ef4e6a4153b8cd786358cb5376bfd08",
    "UniformSpacing.finiteBound": "7895a7eab0b360c335f5e3869d97b8e202212a8d1ed75a17b6bb75b4bb188cd8",
    "UniformSpacing.majorant": "f2800d306ee051ef153959aa0ae3ab59a7e89d9b310facc97e93b4082492bfd6",
    "UniformSpacing.rising": "96687bc81acaa3e5a017ed24f018bffa4e594426d1f72f79a4ce371c395aeb4f",
    "UniformSpacing.latest": "56177a1da6ff23437649fa6735284b9d326e22dc16afafc5f9600f4112f0302b",
    "UniformSpacing.budgetDown": "2562e7382fb0790f0bf21f02df9863ef90f0ac1eb9e8e1559aef840404e8e191",
    "UniformSpacing.budgetClosed": "513c567616286e74b559654c144b87df1e5e602af0363ac3b79108fd59966599",
    "UniformSpacing.listBound": "9891a46ddd830039b6439054ffea08865c15327ed4db18daf7b80bcb4d27d27d",
    "UniformSpacing.totalCost": "f4033ea27128137f6d7c8ff3d17610281c1cfc882ad4af3b0ad394fe8f0a50df",
    "UniformSpacing.exactSize": "2c64b687b22446b5a9e09fc6fd6ec6f591aa2dc26220698b305125e5e37b82c8",
    "UniformSpacing.slack": "a5a6dd157bcda53ea4ecd391d2ebfe913bfd30c7f08efb358f7865f7f9601cbc",
    # v1.10.0 keeps the deployed worker unchanged. In proof bodies its
    # command filter rejects the lemma name constant in exchange and bound.
    # cover also uses ←, which the worker excludes. Neither it nor adjacent,
    # finiteRows, unbounded or impossible can pass the same unchanged gate.
    "NegativeCells.constant": "d85302271c9302df188c87db7c3131ae673f8547bc37077661ee16b55ae49684",
    "NegativeCells.monotone": "d2946edf40d50e3ce0ab4fefff2553e44756e6eafb09583a2d5fa2f7ac3231c9",
    "NegativeCells.split": "aec3c7a6c6e7e540e57e2cf9e6ada55d3e893dc9d976533d2ac4f1e5c2b18af0",
    "NegativeCells.point": "7446b3141c107f796c387b99f3365ec13a9224af1a85117325c4572f60865241",
    "NegativeCells.cofinite": "e9512fe0dbb05ac90c32831b955f39801b4e6c1ec760270f137fc926d4fcd445",
    "NegativeCells.common": "b2ba3e0e1fbd9c71f430c27a80d0172a6a11709c1b08f01b764973a9a85eebdd",
    "NegativeCells.reduce": "f10659a2ce9ccccd6a70504d99abbc683fab378f4b5969dbf7d5e5390e3d8ba8",
    "NegativeCells.clash": "14b51ddcbb3020a6fd17983d2027215618b45e5be763dddea65dd983b39d119e",
    "NegativeCells.blocks": "b86fb57f394bd0b89fbad46e77948511b178a94a4434ba9c79c972c4592bc776",
    "DisjointTransfer.oneValid": "c06d618bc79d298d42bf4213c72a7741a1074049596231545e33a432bef5b589",
    "DisjointTransfer.transfer": "caaecab06c3f779f227ccfec0fce47d160fd5d0b9afff2914c48f181c9cc92c0",
    "DisjointTransfer.missing": "81c12b105401fb7bfe472512fcac33c79e12c23e926047cde9d2ddbcf4d5b8f4",
    "DisjointTransfer.sufficient": "1ff5bd8b1148f4f7f55b272d8215f5d049ecf8df9f5ac81291fc85290c0d5a56",
    "DisjointTransfer.overlap": "c3e4d1d2f4e519e03538d49c087561299af2964c133c7380f2fdcf6d586c04fc",
}

# Match the independent audit of the exact published hitting/Main.lean.
_UNIFORM_AXIOMS = {
    "UniformSpacing.emptyGood": (),
    "UniformSpacing.goodMember": (),
    "UniformSpacing.finiteBound": ("propext", "Classical.choice", "Quot.sound"),
    "UniformSpacing.majorant": ("propext", "Classical.choice", "Quot.sound"),
    "UniformSpacing.rising": ("propext",),
    "UniformSpacing.latest": ("propext", "Classical.choice", "Quot.sound"),
    "UniformSpacing.budgetDown": (),
    "UniformSpacing.budgetClosed": (),
    "UniformSpacing.listBound": ("propext", "Quot.sound"),
    "UniformSpacing.totalCost": ("propext", "Quot.sound"),
    "UniformSpacing.exactSize": ("propext", "Quot.sound"),
    "UniformSpacing.slack": ("propext", "Quot.sound"),
}


# Exact order from the independent v1.10.0 readback in docs/NEGATIVE_READBACK.md.
_NEGATIVE_AXIOMS = {
    "NegativeCells.constant": ("propext",),
    "NegativeCells.monotone": ("propext", "Quot.sound"),
    "NegativeCells.split": ("propext", "Quot.sound"),
    "NegativeCells.point": ("propext", "Quot.sound"),
    "NegativeCells.cofinite": ("propext", "Classical.choice", "Quot.sound"),
    "NegativeCells.common": ("propext", "Classical.choice", "Quot.sound"),
    "NegativeCells.reduce": ("propext", "Quot.sound"),
    "NegativeCells.clash": ("propext", "Quot.sound"),
    "NegativeCells.blocks": ("propext", "Classical.choice", "Quot.sound"),
}


_FINITE_AXIOMS = {
    "FregeFinite.witness": ("propext",),
    "FregeFinite.allClear": ("propext", "Quot.sound"),
    "FregeFinite.charge": ("propext",),
    "FregeFinite.addBound": ("propext", "Quot.sound"),
    "FregeFinite.accumulate": ("propext", "Quot.sound"),
    "FregeFinite.survivors": ("propext", "Quot.sound"),
    "FregeFinite.productCap": (),
    "FregeFinite.tail": ("propext", "Quot.sound"),
    "FregeFinite.cubic": ("propext",),
    "FregeFinite.slack": (),
    "FregeFinite.unionCost": ("propext", "Quot.sound"),
    "FregeFinite.oneOutcome": ("propext", "Quot.sound"),
    "FregeFinite.noLoss": ("propext",),
    "FregeFinite.gateCost": ("propext", "Quot.sound"),
    "FregeFinite.sharedSample": ("propext", "Quot.sound"),
    "FregeFinite.cubicSample": ("propext", "Quot.sound"),
    "FregeFinite.halfBudget": ("propext", "Quot.sound"),
}


def _task(target):
    if not isinstance(target, str) or target not in _FRAGMENTS:
        raise ValueError("unknown theorem")
    if target.startswith("DisjointTransfer."):
        return dict(source=DISJOINT, fragment=_FRAGMENTS[target], target=target,
                    axioms=[] if target == "DisjointTransfer.overlap" else
                    ["propext", "Classical.choice", "Quot.sound"])
    if target.startswith("FregeFinite."):
        return dict(source=FINITE, fragment=_FRAGMENTS[target], target=target,
                    axioms=list(_FINITE_AXIOMS[target]))
    if target.startswith("NegativeCells."):
        return dict(source=NEGATIVE, fragment=_FRAGMENTS[target], target=target,
                    axioms=list(_NEGATIVE_AXIOMS[target]))
    if target.startswith("UniformSpacing."):
        return dict(source=UNIFORM, fragment=_FRAGMENTS[target], target=target,
                    axioms=list(_UNIFORM_AXIOMS[target]))
    revision = MASKS if target.startswith("Masked.") else SPARSE
    axioms = ["propext", "Quot.sound"]
    if target != "Masked.earlyBound":
        axioms.insert(1, "Classical.choice")
    return dict(source=revision, fragment=_FRAGMENTS[target], target=target, axioms=axioms)


def source(task):
    """Return only the exact approved dependency closure, never a full manuscript."""
    if not isinstance(task, dict) or task != _task(task.get("target")):
        raise ValueError("unapproved task")
    raw = _closure(_declarations(task["source"]), task["target"])
    if _digest(raw) != task["fragment"]:
        raise ValueError("dependency closure changed")
    return raw


def catalog():
    """Recheck each revision and every fragment pin before exposing the manifest."""
    tasks = [_task(name) for name in _FRAGMENTS]
    for task in tasks:
        source(task)
    return tasks


def task_id(task):
    if not isinstance(task, dict) or task != _task(task.get("target")):
        raise ValueError("unapproved task")
    return _digest(json.dumps(task, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode())


def metadata(revision):
    """Local review purpose. The controller binds the current proof review at signing."""
    if revision == MASKS:
        title = "嵌套读取与冲突选择的独立依赖核验"
        question = "移除无关声明后，必要性和充分性等九条定理能否仅凭各自的语法依赖通过核验？"
        connection = "核查一元对角化路线中反复命中与有限预读的适用边界，仍缺统一多项式时间验证器。"
    elif revision == SPARSE:
        title = "稀疏选择的局部性与条件结论分离核验"
        question = "移除可靠性与对角结论后，局部读取引理能否独立成立？删除局部读取引理后，对角结论能否独立核验？"
        connection = "区分读取范围和条件性分离所需的可靠性假设，尚未构造统一的短拒绝证书验证器。"
    elif revision == UNIFORM:
        title = "统一间距与前缀预算的独立依赖核验"
        question = "移除无关声明后，统一间距和前缀预算的十二条引理能否在各自的依赖闭包内保留原公理集合？"
        connection = "核查一元对角化中反复命中与资源约束的组合前提，仍缺有效间距与统一多项式时间验证器。"
    elif revision == DISJOINT:
        title = "变量互不相交时的证长传递与缺证条件"
        question = "任意项数下，分项长度、局部模拟和分项证长预算能否用固定三层多项式复合，给出单个困难项和系统族的条件下界？"
        connection = "核查一般证明系统路线的充分条件。每个系统和每个指数的困难析取仍须独立构造，尚未给出一般下界或分离证明。"
    elif revision == FINITE:
        title = "混合合取门共同限制的有限计数复核"
        question = "给定逐门支撑假设、同一有限样本空间的三项联合计数界和严格删除余量，能否使全部预设门共用一个合格样本，逐门支撑至多为 t²(l³+l²)？"
        connection = "固定句法下界只复核计数及最终量词。实际流分布、三项尾界和局部代换尚未形式化，仍缺一般证明系统的证长下界。"
    elif revision == NEGATIVE:
        title = "无相邻选点的负证书下界独立依赖核验"
        question = "移除无关声明后，求和、可选列阈值和阻挡列表等九条引理能否分别保留原命题与公理集合？"
        connection = "核查一元计数与选点路线中负证书的组合限制。此次未覆盖相邻列下界主定理，尚缺一般计算下界。"
    else:
        raise ValueError("unknown revision")
    return dict(title=title, proof_scope=dict(
        goal="P vs NP", question=question, connection=connection,
        stop="每个闭包只核验一次。摘要、声明、依赖公理或编译结果不符即停止该项，不重投整稿。"))
