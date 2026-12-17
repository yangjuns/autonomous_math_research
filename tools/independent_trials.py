"""Only finite certificates, never execute an external model answer."""
from itertools import combinations

from lab.providers import integer, parse
from tools.branch_checks import graph, trace_counts, colorable

QUESTIONS = (
    "三维匹配。三部各 6 点，每点度 3，两条边最多共用一点，最大匹配不超过 4。提交 18 条三元边，每个坐标 0 至 5。",
    "三染色。找 14 点、最多 26 边的无三角形图，不能三染色且删任一点即可三染色。提交边列表。",
    "团。造两张 12 点连通图，度序列相同，邻接矩阵同谱，只有一张含 5 点团。提交两个边列表组成的数组。",
    "整数平分。找 11 个互异正整数，总和 1200，最大项小于 600，子集和取不到 600，但每个模数 2 到 240 分别有子集和与 600 同余。提交整数列表。",
)


def check(i, rows):
    if not isinstance(rows,list):
        return False
    if i==0:
        if len(rows)!=18 or any(type(r)!=list or len(r)!=3 for r in rows):
            return False
        triples=[tuple(integer(v,0,5) for v in r) for r in rows]
        if any(col.count(v)!=3 for col in zip(*triples) for v in range(6)):
            return False
        if any(sum(u==v for u,v in zip(x,y))>1 for x,y in combinations(triples,2)):
            return False
        return not any(all(len(set(c))==5 for c in zip(*m)) for m in combinations(triples,5))
    if i==1:
        a=graph(14,rows)
        vs=set(range(14))
        return (len(rows)<=26 and all(not a[i]&a[j] for i,j in rows) and not colorable(a,vs)
                and all(colorable(a,vs-{v}) for v in vs))
    if i==2:
        a,b=[graph(12,r) for r in rows]
        def connected(g):
            seen={0}
            for _ in g:
                seen |= set().union(*(g[v] for v in seen))
            return len(seen)==12
        def has5(g):
            return any(all(y in g[x] for x,y in combinations(s,2)) for s in combinations(range(12),5))
        return (connected(a) and connected(b) and sorted(map(len,a))==sorted(map(len,b))
                and list(trace_counts(a))==list(trace_counts(b)) and has5(a)!=has5(b))
    if i==3 and len(rows)==11 and len(set(rows))==11:
        sums={0}
        for x in rows:
            x=integer(x,1,599)
            sums |= {s+x for s in sums}
        return sum(rows)==1200 and 600 not in sums and all(
            any((s-600)%m==0 for s in sums) for m in range(2,241))
    return False


def review(index,response):
    try:
        value=parse(response['text'])['result']
        passed=type(value)==str and len(value)<4096 and check(index,parse(value))
    except (ValueError,KeyError,TypeError,RecursionError,OverflowError):
        passed=False
    return dict(passed=passed)
