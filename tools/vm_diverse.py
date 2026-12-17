"""Independent finite probes. Cloud payload is self-contained and never executes model text."""
import json
from functools import lru_cache
from itertools import combinations
from random import Random

FRESH_COUNT = 20
TOPICS = (
    "Subset sum. Maximize the smallest modulus that detects no equal partition.",
    "Three-dimensional matching. Minimize the maximum matching in a regular Latin subarray.",
    "Clique. Maximize clique number gap after switching a four-vertex set.",
    "Coloring. Maximize edges of a triangle-free graph which cannot be 3-colored.",
    "Parity queries. Maximize minimum worst-case query depth.",
)


def subset(n, rng, a):
    weights = rng.sample(range(1, (12+5*a)*n), n)
    if sum(weights)%2:
        weights[-1] += 1
    total = sum(weights)
    reachable = 1
    for w in weights:
        reachable |= reachable << w
    target = total//2
    if reachable >> target & 1 or max(weights)>=target or len(set(weights))<n:
        return 0
    # Positive deviations suffice by complement symmetry.
    above = reachable >> target
    return next(m for m in range(2,target+2) if not any(above>>d&1 for d in range(m,target+1,m)))


def matching(n, rng, a):
    # Balance symbols separately from the three perfect row/column matchings.
    shifts = [0,1,2+a%(n-2)]
    symbols = list(range(n))*3
    for attempt in range(10000):
        rng.shuffle(symbols)
        edges = [[((i+d)%n,symbols[3*i+j]) for j,d in enumerate(shifts)] for i in range(n)]
        if (all(len({s for c,s in row})==3 for row in edges)
                and len({pair for row in edges for pair in row})==3*n):
            break
    else:
        raise ValueError("no linear instance")
    @lru_cache(None)
    def opt(i,cols,symbols):
        if i==n:
            return 0
        best=0
        for c,s in edges[i]:
            if not ((cols>>c | symbols>>s)&1):
                best=max(best,1+opt(i+1,cols|1<<c,symbols|1<<s))
                if best==n-i:
                    return best
        return max(best,opt(i+1,cols,symbols))
    return opt(0,0,0)


def clique(n,rng,a):
    # Godsil-McKay switching. The first four vertices induce a regular graph.
    common = {(i,j) for i,j in combinations(range(4,n),2) if rng.random()<(.15+.06*a)}
    common.update({(0,1),(1,2),(2,3),(0,3)})
    half=[set(rng.sample(range(4),2)) for _ in range(n-4)]
    def maximum(flip):
        edges = common | {(i,j) for j,neighbors in enumerate(half,4)
                          for i in range(4) if (i in neighbors)!=flip}
        def search(vertices):
            best=0
            while len(vertices)>best:
                u=vertices.pop()
                best=max(best,1+search([v for v in vertices if (v,u) in edges]))
            return best
        return search(list(range(n)))
    return [maximum(False),maximum(True)]


def coloring(n,rng,a):
    edges=list(combinations(range(n),2))
    rng.shuffle(edges)
    edges=edges[:len(edges)*(a+9)//20]
    adj=[set() for _ in range(n)]
    for i,j in edges:
        if not adj[i]&adj[j]:
            adj[i].add(j)
            adj[j].add(i)
    colors={}
    def solve():
        if len(colors)==n:
            return True
        def used(i):
            return {colors[v] for v in adj[i] if v in colors}
        i=max((v for v in range(n) if v not in colors),key=lambda v:(len(used(v)),len(adj[v])))
        for c in set(range(min(3,len(set(colors.values()))+1)))-used(i):
            colors[i]=c
            if solve():
                return True
            del colors[i]
        return False
    return [sum(map(len,adj))//2,solve()]


def parity(n,rng,a):
    # Exact minimum worst-case depth, allowing any nonzero linear form.
    size=1<<n
    mask=(1<<size)-1
    f=sum(1<<bit for bit in rng.sample(range(size),2+a))
    tests=[sum(1<<x for x in range(size) if (x&m).bit_count()%2) for m in range(1,size)]
    @lru_cache(None)
    def depth(domain):
        if f&domain in (0,domain):
            return 0
        parts={min(domain&t,domain&~t) for t in tests}
        return 1+min(max(depth(a),depth(domain^a)) for a in parts if a)
    return [f,depth(mask)]


def evaluate(index, action):
    if type(index)!=int or not 0<=index<FRESH_COUNT or type(action)!=int or not 0<=action<12:
        raise ValueError('bad selection')
    topic,group=index%5,index//5
    n=(10+group,6+group,12+group,14+2*group,4+group%2)[topic]
    check=(subset,matching,clique,coloring,parity)[topic]
    seed=700000+index*10000+action*100
    return dict(action=action,n=n,seed=seed,observations=[check(n,Random(seed+i),action) for i in range(4)])


def run_agent(index,ask):
    variable=("range cap (12+5a)*n", "cyclic shifts 0,1,2+a mod (n-2) for last offset",
              "edge density .15+.06a outside switch", "fraction (9+a)/20 of candidate edges",
              "truth table weight 2+a")[index%5]
    trials=[]
    for turn in range(5):
        allowed=[a for a in range(12) if a not in [x["action"] for x in trials]]
        prompt=(TOPICS[index%5]+f" Independent shard {index}. Choose a=action 0 to 11 controlling {variable}. Try a distinct setting, "
                "Each setting tests four fresh examples. Return JSON with one integer action. "
                +('Last result '+json.dumps(trials[-1]) if trials else '')
                +' Allowed N: '+json.dumps(allowed))
        obj=json.loads(ask(prompt))
        if type(obj)!=dict or set(obj)!={'action'} or obj['action'] not in allowed:
            raise ValueError('bad selection')
        trials.append(evaluate(index,obj['action']))
    return dict(index=index,topic=index%5,trials=trials)


def verify_agent(index,result):
    try:
        actions=[t['action'] for t in result['trials']]
        if len(actions)!=5 or len(set(actions))!=5:
            return False
        expected=dict(index=index,topic=index%5,trials=[evaluate(index,a) for a in actions])
        return json.dumps(expected, sort_keys=True)==json.dumps(result,sort_keys=True)
    except (IndexError,KeyError,TypeError,ValueError):
        return False
