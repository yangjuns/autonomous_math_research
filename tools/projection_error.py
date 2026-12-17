"""Frozen independent challenges. A witness check never accepts a general proof."""
from itertools import combinations

from lab.providers import parse

TOPIC = "projection-error"
TITLE = "变量消去 · 误收与多证书重叠 · 10 项独立检验"
FILE = "PROJECTION_ERROR_TRIAL.md"
CAP = 47_190_000_000
GOAL = ("对照是无误收的单证书分析，暂无同题并行实测。10 题同时请求，目标把串行十次等待降至一次最慢等待。"
        "反例通过独立枚举即停用对应前提。一般推导逐条待审，不自动给分。每题一次，无自动重试。")
QUESTIONS = (
    "截断容斥。n=4，给四个不同的非空真子立方体，每个非空真子族的交都非空且偏差为零，但并集偏差非零。提交四个点列表组成的列表。说明可推广的阶数。",
    "误收复用。n=4，给四个不同的仿射子空间的平移，每个恰含两个点且偏差为零，整体只误收一个点且接受四个偶点。提交四个点列表组成的列表。分析任意 n 上的最坏损失。",
    "平均重数。n=5，给六个不同且各含至少两个点的子立方体。要求非空并集上平均重数至多 2，但某一点重数达 6，且所有单项及两两交偏差均为零，并集偏差非零。提交六个点列表组成的列表。",
    "秩累积。n=8，要求四个不同的非零线性形式，每个重量恰 5，任意不超过三个的非空子组的异或和距全一向量至少 2，但四个之和为全一向量。提交四个系数掩码的整数列表。解释对交集的影响。",
    "误差质量。反驳或证明，当每点重数至多 D，且每个候选的 |b| 不超过 ε，是否总有 b(U)≤kε+(D−1)×误收点数，其中 k 为候选数？给出最优系数的必要条件及构造。",
    "高重叠尾。尝试推翻只用二阶矩的修补方案。已知所有单项 |b|≤ε，总二阶阶乘矩 H=Σ_y m(y)(m(y)−1)。给出 b(U) 的尖锐上界及等号条件，不假设最大重数。",
    "截断余项。若只知各 j 重交的偏差绝对值总和≤E_j (1≤j≤d)，请反驳忽略剩余项的推论，给出只用重数直方图和 E_j 的精确修补项。比较 d=1 与阶乘矩修补。",
    "短子句揭示。每个证书由宽度 w 的 CNF 和任意仿射系统组成。随机留下坐标 I，扫描未被定真文字满足的子句并揭示其余变量。检验若全一向量限于 I 到受限行空间的距离至少 d，则揭示少于 d 的成功叶对 b 的贡献为零。允许误收，仔细检查叶的划分。",
    "长子句丢弃。独立以概率 p 留下每一位，其余按均匀 y 固定。尝试推翻在 k 个候选共用 M 条子句表时按 M 而非 kM 支付长子句失败概率的说法。区分并集偏差与各证书偏差相加，给出适用条件。",
    "反向约束。只有平均多重覆盖次数 μ=Σ_y m(y)/|U| 及每项偏差上界 ε 时，能否对并集偏差给出非平凡界？求最坏情形并检验用 μ 代替最大重数控制奇点重复损失是否成立。",
)


def check(index, witness):
    if type(witness) is not list or len(witness) != (6 if index == 2 else 4):
        return False
    if index == 3:
        if any(type(m) is not int or not 0 < m < 256 or m.bit_count() != 5 for m in witness):
            return False
        if len(set(witness)) != 4:
            return False
        a, b, c, d = witness
        return a ^ b ^ c ^ d == 255 and all(
            (255 ^ u ^ v).bit_count() >= 2 for u, v in combinations(witness, 2))
    if index not in (0, 1, 2):
        return False
    n = 5 if index == 2 else 4
    sets = []
    for row in witness:
        if (type(row) is not list or not 2 <= len(row) < 1 << n
                or any(type(y) is not int or not 0 <= y < 1 << n for y in row)
                or len(set(row)) != len(row)):
            return False
        varying = 0
        for y in row:
            varying |= y ^ row[0]
        if len(row) != (2 if index == 1 else 1 << varying.bit_count()):
            return False
        sets.append(frozenset(row))
    if len(set(sets)) != len(sets):
        return False

    def bias(points):
        return sum((-1) ** y.bit_count() for y in points)

    union = frozenset.union(*sets)
    if not bias(union) or any(map(bias, sets)):
        return False
    if index == 1:
        return len(union) == 5 and bias(union) == 3
    if index == 2 and (sum(map(len, sets)) > 2 * len(union) or not frozenset.intersection(*sets)):
        return False
    for j in range(2, 4 if index == 0 else 3):
        for group in combinations(sets, j):
            common = frozenset.intersection(*group)
            if bias(common) or (index == 0 and not common):
                return False
    return True


def review(index, response):
    if index >= 4:
        return dict(passed=False, reason="一般推导待独立核验", kind="argument")
    try:
        value = parse(response["text"])["result"]
        passed = type(value) is str and len(value) <= 2048 and check(index, parse(value))
    except (ValueError, TypeError, KeyError, RecursionError):
        passed = False
    return dict(passed=passed, kind="finite")
