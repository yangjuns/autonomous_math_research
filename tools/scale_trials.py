"""Finite, data-only checks for independently scoped witness searches."""

from collections import Counter
from functools import cache
from itertools import combinations

from lab.providers import integer, parse
from lab.sat import canonical, variables
from tools.branch_checks import colorable, graph
from tools.three_sat import decide

# These are achieved controls, not claims about the optimum. The offline
# regression suite constructs one witness for every entry.
SPLITS = (6, 6, 6, 6, 8, 8, 8, 8, 8, 8, 9, 10, 7, 8, 8, 8, 7, 7, 8, 8)
MODULI = (
    16,
    22,
    16,
    23,
    31,
    30,
    30,
    31,
    19,
    25,
    32,
    33,
    16,
    20,
    33,
    37,
    42,
    28,
    43,
    33,
)
COUNTS = (
    (1,),
    (2,),
    (3,),
    (1, 2),
    (1, 3),
    (1, 4),
    (1, 5),
    (1, 6),
    (2, 3),
    (2, 4),
    (2, 6),
    (3, 6),
    (4, 6),
    (5, 6),
    (1, 2, 4),
    (1, 2, 5),
    (1, 3, 4),
    (1, 4, 6),
    (2, 3, 4),
    (2, 3, 6),
)


def sat(rows, n, m):
    if len(rows) != m:
        raise ValueError
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        for x in row:
            integer(x, -n, n)
    f = canonical(rows)
    if len(f) != m or variables(f) != list(range(1, n + 1)):
        raise ValueError
    scores = []
    for frequent in (False, True):
        result = decide(f, frequent=frequent)
        if result["sat"]:
            raise ValueError
        scores.append(result["splits"])
    return min(scores)


def coloring(rows, n):
    adj = graph(n, rows)
    vertices = set(range(n))
    if min(map(len, adj)) < 3 or colorable(adj, vertices):
        raise ValueError
    if any(not colorable(adj, vertices - {v}) for v in vertices):
        raise ValueError
    return -max(map(len, adj))


def pair(rows, n):
    if len(rows) != 2:
        raise ValueError
    a, b = [graph(n, edges) for edges in rows]
    if sorted(map(len, a)) != sorted(map(len, b)):
        raise ValueError
    for adj in (a, b):
        seen = {0}
        stack = [0]
        while stack:
            for v in adj[stack.pop()] - seen:
                seen.add(v)
                stack.append(v)
        if len(seen) != n:
            raise ValueError
    return a, b


def has_cycle(adj):
    @cache
    def visit(v, remaining):
        if not remaining:
            return 0 in adj[v]
        return any(visit(u, remaining ^ (1 << u)) for u in adj[v] if remaining >> u & 1)

    try:
        return visit(0, (1 << len(adj)) - 2)
    finally:
        visit.cache_clear()


def cycle(rows, n):
    a, b = pair(rows, n)
    if min(map(len, a)) < 2 or has_cycle(a) == has_cycle(b):
        raise ValueError
    return min(map(len, a))


def clique(rows, n, k, edges):
    a, b = pair(rows, n)
    if len(rows[0]) != edges:
        raise ValueError

    def contains(adj):
        return any(
            all(j in adj[i] for i, j in combinations(group, 2))
            for group in combinations(range(n), k)
        )

    def profile(adj):
        return Counter(
            (j in adj[i], len(adj[i] & adj[j])) for i, j in combinations(range(n), 2)
        )

    if contains(a) == contains(b):
        raise ValueError
    return -sum((profile(a) - profile(b)).values())


def subset(rows, n, target):
    if len(rows) != n:
        raise ValueError
    values = {integer(v, 1, target - 1) for v in rows}
    if len(values) != n or sum(values) != 2 * target:
        raise ValueError
    sums = {0}
    for v in values:
        sums.update({s + v for s in sums})
    if target in sums or not {target - 1, target + 1} <= sums:
        raise ValueError
    return next(
        m - 1 for m in range(2, target + 2) if all((s - target) % m for s in sums)
    )


def circuit(rows, counts):
    if not 1 <= len(rows) <= 25:
        raise ValueError
    signals = [0] + [sum(((x >> i) & 1) << x for x in range(64)) for i in range(6)]

    def wire(i):
        limit = len(signals) - 1
        if not integer(i, -limit, limit):
            raise ValueError
        return signals[abs(i)] ^ ((1 << 64) - 1 if i < 0 else 0)

    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        op, x, y = row
        a, b = wire(x), wire(y)
        signals.append({"and": a & b, "or": a | b, "xor": a ^ b}[op])
    if signals[-1] != sum(1 << x for x in range(64) if x.bit_count() in counts):
        raise ValueError
    return -len(rows)


def tasks():
    for i, baseline in enumerate(SPLITS):
        n = 8 + i // 4
        m = 8 + 2 * (n - 3) + i % 4
        yield (
            (
                f"3-SAT 分支。用全体变量 1 至 {n} 和恰好 {m} 条互异三元子句构造无解公式。"
                f"两种策略的分支节点数取较小者，争取超过 {baseline}。提交有符号整数三元组列表。"
            ),
            sat,
            (n, m),
            baseline,
        )
    for n in range(10, 20):
        baseline = n - (4 if n % 2 else 1)
        yield (
            (
                f"图三染色。构造 {n} 点不可三染色图，删除任意一个点后均可三染色。"
                f"最大度争取低于 {baseline}。提交边列表。"
            ),
            coloring,
            (n,),
            -baseline,
        )
    for n in range(8, 18):
        yield (
            (
                f"哈密顿回路。构造两张 {n} 点连通图，度序列相同，只有一张存在遍历所有点恰一次的回路。"
                "最小度争取超过 2。提交两个边列表组成的数组。"
            ),
            cycle,
            (n,),
            2,
        )
    for k in (4, 5):
        baseline = 2 * k * (k - 1)
        for n in range(10, 20):
            edges = k * (k - 1) + 1 + n - 2 * k
            yield (
                (
                    f"团判别。构造两张 {n} 点 {edges} 边连通图，度序列相同，只有一张含 {k} 点完全子图。"
                    f"共同邻居直方图距离争取低于 {baseline}。提交两个边列表组成的数组。"
                ),
                clique,
                (n, k, edges),
                -baseline,
            )
    for i, baseline in enumerate(MODULI):
        n = 7 + i // 4
        t = (210, 300, 350, 420)[i % 4]
        yield (
            (
                f"子集和。提交 {n} 个互异正整数，均小于 {t}，和为 {2 * t}。子集和能取 {t - 1} 和 {t + 1}，"
                f"但取不到 {t}。从模 2 开始逐模检查能否取 {t} 的余数，连续通过的最大模数争取超过 {baseline}。"
            ),
            subset,
            (n, t),
            baseline,
        )
    for counts in COUNTS:
        gates = 17 + 2 * len(counts) + len(counts) - 1
        yield (
            (
                f"布尔电路。六个输入中恰有 {list(counts)} 中任一数量为真时输出真，其他情况输出假。"
                f"门数争取少于 {gates}。提交按求值次序排列的门列表。"
            ),
            circuit,
            (counts,),
            -gates,
        )


TASKS = tuple(tasks())
QUESTIONS = tuple(t[0] for t in TASKS)


def review(index, response):
    try:
        _, check, args, baseline = TASKS[integer(index, 0, len(TASKS) - 1)]
        text = response["text"]
        if not isinstance(text, str) or len(text) > 65536:
            raise ValueError
        raw = parse(text)["result"]
        if not isinstance(raw, str) or len(raw) > 8192:
            raise ValueError
        rows = parse(raw)
        if not isinstance(rows, list):
            raise TypeError
        score = check(rows, *args)
        return {
            "passed": score >= baseline,
            "improved": score > baseline,
            "value": abs(score),
            "baseline": abs(baseline),
            "family": check.__name__,
        }
    except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
        return {"passed": False, "improved": False, "reason": "invalid witness"}
