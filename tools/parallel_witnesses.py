"""Five finite challenges and two proof obligations. Never execute model output."""
from collections import Counter
from itertools import combinations

from lab.providers import parse
from tools.branch_checks import colorable, graph

TOPIC = "parallel-witnesses"
TITLE = "七项并行 · 一般算法证明缺口与五项局部反例"
FILE = "PARALLEL_WITNESSES.md"
CAP = 33_040_000_000
GOAL = ("既有对照为一次错点、均匀代价、单模数和固定图样本。本批改检两错点、非均匀矩、"
        "模数两两相容、带符号二元统计及三角形共享。同时分别审查从仿射误差界到全体算法的转换和"
        "全输入 SAT 状态更新的充分条件。无同题基线，七题并行以减少六次串行等待。"
        "每题一次，各自核验，遇到反例即停用相应充分条件。一般证明须独立审计。")
DIRECTIONS = ("growth-samples", "tail-cost", "subset", "direct-sat", "coloring",
              "projection", "direct-width")
QUESTIONS = (
    "有限样本。给两条不同的三次整系数多项式，所有系数严格为正，和一张 x=0..6 的整数观测表。每条曲线恰好偏离表中两项。提交[低次到高次系数表一,系数表二,七项观测表]。所有项小于十万。用来检验两次误测时七点是否足够。",
    "非均匀代价。四个确定事件的概率依次为 1/12,2/12,3/12,6/12。给两组对应代价，均为 1..100 的整数，要求均值和二阶原点矩分别相同，第一组的峰值至少为另一组的 1.5 倍。提交两个四项列表组成的数组。",
    "整数平分。给六个互异正整数，总和 2T 且 35<T<105，每个数小于 T。要求对模数 3、5、7 的任意一对都有同一子集之和同余于 T，但没有一个子集同时通过三个。提交六项列表。",
    "3-SAT 共享状态。给两个五变量公式，每个有 8 到 32 个互异三文字子句，每句三个不同变量。所有变量正负均出现。两式每种带符号文字对同句出现次数相同，但恰有一个可满足。提交[公式一,公式二]，每式为子句列表，子句为 ±1..±5 的整数三元组。尝试用奇偶约束构造。",
    "三染色共享约束。构造 7 点至多 11 边的无四点团图，所有点参与三角形，不能三染色，删去任一点就可三染色。用它测试能否只检查单个三角形。顶点为 0..6，提交无向边列表。",
    "一般下界转换。N=2^n。判定模二内积为零，每一证书对给定 x 接受空集或 a(x)+K，二元子空间 K 可随证书改变但与 x 无关。已证 k 项并集漏收 F 对、误收 G 对、负例重数至多 D 时 F+DG≥(N²+N)/2-kN。能否将任意多项式时间判定器编译为 k,D 均多项式且 F+DG=o(N²) 的这种表示？再检验即使允许每个证书从多项式多个固定 K 中依 x 任选其一如何。区分一致算法与表示下界。",
    "全输入 SAT 充分条件。确定性算法以多项式时间选择变量顺序，每层至多多项式个可达状态。给出必须额外满足的统一初始、逐位转移、合并和终止条件以及总时间证明。用 ∧ᵢ(xᵢ∨yᵢ) 比较所有 x 在前与交错次序，核算两种语义残式宽度，再检查只要求保留可满足性会否让这个反例失效。缺少哪项才是走向 P=NP 的障碍？",
)


def numbers(row, size, lo, hi):
    return (type(row) is list and len(row) == size
            and all(type(x) is int and lo <= x <= hi for x in row))


def sat_profile(clauses):
    if type(clauses) is not list or not 8 <= len(clauses) <= 32:
        raise ValueError
    pairs, seen = Counter(), set()
    assignments = set(range(32))
    for c in clauses:
        if not numbers(c, 3, -5, 5) or 0 in c or len(set(map(abs, c))) != 3:
            raise ValueError
        seen.add(tuple(sorted(c)))
        pairs.update(combinations(sorted(c), 2))
        assignments = {m for m in assignments
                       if any(bool(m & (1 << (abs(v)-1))) == (v > 0) for v in c)}
    if len(seen) != len(clauses) or len(set().union(*seen)) != 10:
        raise ValueError
    return pairs, bool(assignments)


def check(index, data):
    if type(data) is not list:
        return False
    if index == 0:
        a, b, table = data
        return (numbers(table, 7, 0, 99999) and a != b
                and all(numbers(p, 4, 1, 99999)
                        and sum(sum(c * x**j for j, c in enumerate(p)) != t
                                for x, t in enumerate(table)) == 2 for p in (a, b)))
    if index == 1:
        a, b = data
        def moment(p, k):
            return sum(w*v**k for w, v in zip((1, 2, 3, 6), p, strict=True))
        return (all(numbers(p, 4, 1, 100) for p in (a, b)) and 2*max(a) >= 3*max(b)
                and all(moment(a, k) == moment(b, k) for k in (1, 2)))
    if index == 2:
        if not numbers(data, 6, 1, 103) or len(set(data)) != 6:
            return False
        target, odd = divmod(sum(data), 2)
        sums = {0}
        for v in data:
            sums |= {a+v for a in sums}
        return (not odd and 35 < target < 105 and max(data) < target and target not in sums
                and all(any((s-target) % m == 0 for s in sums) for m in (15, 21, 35)))
    if index == 3:
        a, b = data
        pa, sa = sat_profile(a)
        pb, sb = sat_profile(b)
        return pa == pb and sa != sb
    if index == 4:
        adj = graph(7, data)
        vertices = set(range(7))
        return (len(data) <= 11 and all(any(adj[v] & adj[u] for u in adj[v]) for v in vertices)
                and not any(all(v in adj[u] for u, v in combinations(group, 2))
                            for group in combinations(vertices, 4))
                and not colorable(adj, vertices)
                and all(colorable(adj, vertices - {v}) for v in vertices))
    return False


def review(index, response):
    if index >= 5:
        return dict(passed=False, kind="argument", direction=DIRECTIONS[index],
                    reason="一般推导须独立复核，不按有限样例验收")
    try:
        value = parse(response["text"])["result"]
        passed = type(value) is str and len(value) <= 4096 and check(index, parse(value))
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        passed = False
    return dict(passed=passed, kind="finite", direction=DIRECTIONS[index])
