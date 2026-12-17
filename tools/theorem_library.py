"""Read the audited Lean targets of the pinned public release, entirely offline.

Use (entry["id"], qualified_name) for a reference into entry["targets"].
An audited target is a named check in the release. A public declaration in
the same file can support a proof without receiving that individual check.
This index does not run the release, infer corollaries or award proof credit.
"""
from hashlib import sha256
import os
from pathlib import Path
import re
import stat

from tools.note_preflight import _code, _directory


ROOT = Path(__file__).resolve().parents[1] / ".lab" / "library-v1.8.0"
VERSION = "v1.8.0"
MANIFEST = "72c959604854a0ef7b36e938be3b4e9de61bfe64a8937174876b32740bd0c469"
URL = f"https://github.com/yangjuns/lean-complexity-notes/blob/{VERSION}/"

# These scope summaries and paper targets are transcribed from the reviewed
# statements. They are independent of comments and the order of declarations.
PAPERS = {
    "sparse": (
        "闭前缀的对数预算、反复命中与有限依赖适用于任意谓词阵列。与所有目标行不同还要求预算内各行有无界且最终可靠的认证。",
        "SparseWitness.prefixBound SparseWitness.recurringHits SparseWitness.escapes "
        "SparseWitness.logSchedule SparseWitness.logDiagonal SparseWitness.locality"),
    "preview": (
        "预读终点 H 单调不减且 H(n) ≥ n。对所有阵列反复命中并满足最终间距要求的充要条件是 G 最终不超过 H。",
        "Preview.exactPreview"),
    "masks": (
        "可读列集有限、嵌套且包含过去与当前，前向冲突集有限。反复命中且最终无冲突的充要条件是冲突集最终全部可见。",
        "Masked.exactMask"),
    "diagonal": (
        "在允许前缀替换的可数谓词阵列中研究与固定目标的分歧覆盖、稳健性及按列删除。另给出部分选择的扩张判据。",
        "DiagonalSelection.criterion DiagonalSelection.recurrence DiagonalSelection.extension "
        "DiagonalSelection.robustDiagonal DiagonalSelection.columnDeletion"),
    "affine": (
        "二元正交性的加权误差下界。每份证书使用固定子空间，只限制负例上的接受重数。",
        "AffineError.weighted_error"),
    "reveal": (
        "对固定有序 CNF 计数满足赋值与定重掩码的不同配对。尾界允许从预先固定的公式列表中逐对选择见证。",
        "ProjectionDecode.compress_count ProjectionDecode.compress_geometric ProjectionDecode.short_count "
        "ProjectionDecode.compress_tail_cover ProjectionDecode.short_tail_union"),
    "matching": (
        "构造每部有 4m 个顶点的连通线性三正则三部超图。该族有正分数与带符号整数证书，最大匹配数为 3m。",
        "Matching.linear Matching.regular Matching.connected Matching.certificates Matching.exact_matching"),
    "subset": (
        "非负整数总和为 2T 且每项严格小于 T。无平分解时有 T/2 与 T 之间的拒绝模数。另核验两族构造和单组共享见证。",
        "SubsetResidues.upper_bound DenseResidues.sharpness DenseResidues.classification "
        "SubsetResidues.classification SubsetResidues.small_groups SubsetResidues.two_witnesses"),
    "projection": (
        "模二内积正交在原输入位上的精确子句代价，允许额外仿射条件。未引入辅助变量。",
        "Projection.sharp_lower Projection.sharp_upper"),
    "width": (
        "正查询高度下用覆盖行构造固定查询表。五行覆盖和 5h−4 界要求带符号四列相容条件。",
        "GuardCover.fixed_of_cover GuardCover.five_cover GuardCover.signed_four"),
    "sat": (
        "不相交的非全等三元组在给定切分处的剩余函数精确计数，按函数外延相等去重。",
        "Residuals.exact_live Residuals.exact_zero Residuals.exact_total"),
    "depth-four": (
        "每条子句至多五个不同变量。四次自适应查询若可把宽度降到二，则十一项固定查询足够，且有达到该界的实例。",
        "WidthFive.sharp"),
}

# The release's verify.py lists the targets of the three original audits.
LEGACY = {
    "projection": "Projection.sharp_lower Projection.sharp_upper",
    "sat": "Residuals.product_count Residuals.product_zero Residuals.exact_live Residuals.exact_zero Residuals.exact_total",
    "width": "GuardCover.fixed_of_cover GuardCover.five_cover GuardCover.signed_four",
}
# Same declaration and proof under different namespaces. Repeated Preview
# names in masks already share a key with the original preview manuscript.
ALIASES = {
    "Preview.along": "DiagonalSelection.along",
    "Preview.visits": "DiagonalSelection.visits",
    "SparseWitness.along": "DiagonalSelection.along",
    "SparseWitness.visits": "DiagonalSelection.visits",
    "SparseWitness.coordinates": "Preview.coordinates",
}


def _require(ok):
    if not ok:
        raise ValueError("published theorem evidence mismatch")


def _file(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= 2**21)
        data = stream.read(info.st_size)
        _require(len(data) == info.st_size and os.fstat(fd).st_ctime_ns == info.st_ctime_ns)
        return data


def _manifest(data):
    rows = {}
    for line in data.decode("ascii").splitlines():
        row = re.fullmatch(r"([0-9a-f]{64})  ((?:[a-z-]+/)?\.?[A-Za-z][A-Za-z0-9_.-]*)", line)
        _require(row and row[2] not in rows)
        rows[row[2]] = row[1]
    return rows


# Keep the original v1.8.0 release reproducible. The active library and
# reviewed graph always use the same frozen published snapshot.
CURRENT_VERSION = "v1.11.0"
CURRENT_ROOT = ROOT.parent / ("library-" + CURRENT_VERSION)
CURRENT_MANIFEST = "c4d3855e460e61fd9b36dbf3f5e0480c419337d3426e332606f63f57eef9bebc"
CURRENT_PAPERS = {
    "omission": (
        "设二元分解保长、降秩、保真，覆盖所有非基真式，且正标签可靠。有限并出现缺陷时，"
        "每个参与者在同一长度都有缺陷，位置可不同。逐长报告可靠的充要条件是该长度上正标签一旦"
        "恰好表示真值就与负标签互斥。未证明漏证必定存在或可高效寻找。",
        "UnionOmission.sameLength PromiseOmission.lengthCriterion"),
    "negative": (
        "固定选择规则在每张布尔表上选出无相邻列，前 r 行中的每个无界行至少命中一次。"
        "若固定全部原真格和至多 k(t) 个假格即可保持第 t 列入选，则对充分大的 t 有 k(t)+k(t+1)≥r。"
        "即使只要求命中前两行中的无界行，也须从某一列起每列预算都为正。"
        "交替预算说明相邻和趋于无穷仍不足以保证存在这样的规则。未推出运行时间下界。",
        "NegativeCells.adjacent NegativeCells.finiteRows NegativeCells.unbounded NegativeCells.impossible "
        "NegativeCells.eventuallyPositive NegativeCells.adjacentNotSufficient"),
    "hitting": (
        "有限特征遗传族的可数反复命中等价于统一间距充分。适用于任意指标集的自然数前缀预算。"
        "证明使用经典选择，不提供有效间距或多项式时间验证器。",
        "UniformSpacing.cofinite UniformSpacing.criterion UniformSpacing.intersection "
        "UniformSpacing.budgetCriterion UniformSpacing.exactSize UniformSpacing.slack UniformSpacing.obstruction"),
    **PAPERS,
}
CURRENT_ALIASES = {
    **ALIASES,
    "UniformSpacing.along": "DiagonalSelection.along",
    "UniformSpacing.visits": "DiagonalSelection.visits",
}


def _release(*, current=False):
    root, manifest, papers = ((CURRENT_ROOT, CURRENT_MANIFEST, CURRENT_PAPERS)
                              if current else (ROOT, MANIFEST, PAPERS))
    _require(root.resolve() == root)
    files = {}
    with _directory(root) as base:
        data = _file(base, "SHA256SUMS")
        _require(sha256(data).hexdigest() == manifest)
        hashes = _manifest(data)
        for path, expected in hashes.items():
            slug, _, name = path.rpartition("/")
            if slug:
                _require(slug in papers)
                with _directory(slug, base) as folder:
                    raw = _file(folder, name)
            else:
                raw = _file(base, name)
            _require(sha256(raw).hexdigest() == expected)
            if name.endswith((".md", ".lean", ".txt")) or name == "SHA256SUMS":
                files[path] = raw
    for name, expected in _manifest(files["depth-four/SHA256SUMS"]).items():
        _require(hashes["depth-four/" + name] == expected)
    return hashes, files


def _declarations(files, slug):
    """Only the simple public declaration syntax of this immutable release."""
    found = {}
    for path, data in files.items():
        if not path.startswith(slug + "/") or not path.endswith(".lean"):
            continue
        namespace = None
        for line, text in enumerate(_code(data.decode()), 1):
            if text.startswith("namespace "):
                _require(namespace is None)
                namespace = text.split()[1]
            elif text.startswith("end "):
                _require(namespace == text.split()[1])
                namespace = None
            match = re.match(r"(?:@\[simp\] )?(theorem|lemma|corollary) (\w+)\b", text, re.ASCII)
            if match:
                _require(namespace)
                name = namespace + "." + match[2]
                _require(name not in found)
                found[name] = dict(name=name, kind=match[1], path=path, line=line)
        _require(namespace is None)
    return found


def _targets(slug, audit, files, hashes):
    if slug == "depth-four":
        # Audit.lean rechecks the expanded type of Main.sharp. The release
        # log also records four checks in the component modules.
        log = files["depth-four/verification.txt"].decode()
        names = re.findall(r"^'(WidthFive\.\w+)' depends on axioms:", log, re.M)
        _require(names.count("WidthFive.sharp") == 2 and "#print axioms sharp" in audit.splitlines())
        return list(dict.fromkeys(names)), "depth-four/verification.txt"
    for name in ("Main.lean", "paper.md"):
        _require(audit.splitlines().count(hashes[slug + "/" + name] + "  " + name) == 1)
    if slug in LEGACY:
        targets = LEGACY[slug].split()
        _require(all(f"`{name.split('.')[1]}`" in audit for name in targets))
        return targets, "verify.py"
    targets = re.findall(r"^#print axioms (\w+(?:\.\w+)+)$", audit, re.M | re.ASCII)
    _require(targets and len(targets) == len(set(targets)) == audit.count("#print axioms "))
    return targets, slug + "/AUDIT.md"


def _entry(slug, hashes, files, *, current=False):
    papers, aliases = (CURRENT_PAPERS, CURRENT_ALIASES) if current else (PAPERS, ALIASES)
    preprint = slug == "depth-four"
    path = slug + "/Main.lean"
    audit = slug + ("/Audit.lean" if preprint else "/AUDIT.md")
    paper = slug + ("/paper.pdf" if preprint else "/paper.md")
    title = files[slug + "/README.md" if preprint else paper].decode().splitlines()[0]
    declarations = _declarations(files, slug)
    targets, evidence = _targets(slug, files[audit].decode(), files, hashes)
    scope, main_names = papers[slug]
    main = set(main_names.split())
    _require(title.startswith("# ") and main <= set(targets) <= declarations.keys())
    records = []
    for name in targets:
        canonical = aliases.get(name, name)
        reused = name != canonical or (slug == "masks" and name.startswith("Preview."))
        role = "reused" if reused else "main" if name in main else "support"
        record = declarations[name]
        records.append(dict(record, canonical=canonical, role=role, sha256=hashes[record["path"]]))
    return dict(id=slug, work_id="preview" if slug == "masks" else slug, title=title[2:],
                kind="preprint" if preprint else "extension" if slug == "masks" else "note",
                path=path, sha256=hashes[path], audit=audit, audit_sha256=hashes[audit],
                paper=paper, paper_sha256=hashes[paper], scope=scope, evidence=evidence,
                targets=targets, records=records, auxiliary=sorted(declarations.keys() - set(targets)))


def read(*, current=False):
    """Check the complete release on each read. Never serve cached evidence on failure."""
    papers, aliases = (CURRENT_PAPERS, CURRENT_ALIASES) if current else (PAPERS, ALIASES)
    version, manifest = (CURRENT_VERSION, CURRENT_MANIFEST) if current else (VERSION, MANIFEST)
    try:
        hashes, files = _release(current=current)
        entries = [_entry(slug, hashes, files, current=current) for slug in papers]
        records = [record for entry in entries for record in entry["records"]]
        unique = {row["name"]: row["kind"] for row in records}
        canonical = {row["canonical"] for row in records}
        _require(canonical <= unique.keys() and aliases.keys() <= unique.keys())
        return dict(state="ready", version=version, manifest_sha256=manifest, url=URL.replace(VERSION, version),
                    works=len({entry["work_id"] for entry in entries}), entries=entries,
                    theorems=sum(kind == "theorem" for kind in unique.values()),
                    corollaries=sum(kind == "corollary" for kind in unique.values()),
                    audited_targets=len(records), canonical_targets=len(canonical),
                    auxiliary=len({name for entry in entries for name in entry["auxiliary"]}),
                    scope="按发布审计目标的完整名称计数。复用证明另标，辅助声明单列。数量不表示独立命题数或最终证明进度。")
    except (OSError, ValueError, RuntimeError, KeyError, IndexError):
        return dict(state="unavailable", version=version, entries=[], works=None, theorems=None,
                    corollaries=None, audited_targets=None, canonical_targets=None, auxiliary=None,
                    scope="固定发布清单、文件或审计记录未通过本地核对。")
