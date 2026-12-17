"""Offline exact fixed-set check. Never split an adaptive SAT instance."""

from collections import Counter, defaultdict
from functools import cache
from itertools import combinations

from lab.sat import canonical


def triples(clauses):
    return {t for c in canonical(clauses) for t in combinations(sorted(map(abs, c)), 3)}


def petals(edges, limit, by_degree=True):
    """Find checkable singleton-core sunflower certificates for a fixed budget."""
    incident = defaultdict(list)
    for edge in edges:
        for v in edge:
            incident[v].append(tuple(x for x in edge if x != v))
    forced = {}
    for v, pairs in incident.items():
        if len(pairs) <= limit:
            continue
        degree = Counter(x for pair in pairs for x in pair)
        used, packing = set(), []
        for pair in sorted(
            pairs, key=lambda p: (sum(degree[x] for x in p) if by_degree else 0, p)
        ):
            if used.isdisjoint(pair):
                used.update(pair)
                packing.append(pair)
        if len(packing) > limit:
            forced[v] = packing
    return forced


def components(edges):
    incident = defaultdict(set)
    for edge in edges:
        for v in edge:
            incident[v].add(edge)
    while incident:
        stack = [next(iter(incident))]
        component = set()
        while stack:
            for edge in incident.pop(stack.pop(), ()):
                if edge not in component:
                    component.add(edge)
                    stack.extend(edge)
        yield component


def minimum(clauses, incumbent, *, reuse=True):
    """The incumbent is a checked feasible set, so forcing preserves every optimum."""
    edges = triples(clauses)
    incumbent = set(incumbent)
    if any(incumbent.isdisjoint(t) for t in edges):
        raise ValueError("incumbent misses a triple")
    forced = petals(edges, len(incumbent))
    answer = set(forced)
    residual = [t for t in edges if answer.isdisjoint(t)]
    blocks = list(components(residual))

    @cache
    def block(local):
        # Branch on a one-element core. The negative branch keeps the petals.
        incidence = defaultdict(int)
        for i, edge in enumerate(local):
            for v in edge:
                incidence[v] |= 1 << i

        @cache
        def solve(live, banned):
            if not live:
                return ()
            candidates = {}
            for v, mask in incidence.items():
                active = mask & live
                if active and not (banned >> v & 1):
                    candidates[active] = v
            # Discard dominated columns. If all edges containing x also contain
            # y, selecting y in place of x never increases the cost.
            covered = kept = 0
            supports = []
            for mask in sorted(candidates, key=int.bit_count, reverse=True):
                if any(mask & other == mask for other in supports):
                    continue
                supports.append(mask)
                covered |= mask
                kept |= 1 << candidates[mask]
            if covered != live:
                return None
            v = candidates[supports[0]]
            disabled = all_vars ^ kept
            yes = solve(live ^ supports[0], disabled)
            no = solve(live, disabled | (1 << v))
            if yes is None:
                return no
            if no is not None and len(no) <= len(yes):
                return no
            return (v,) + yes

        all_vars = sum(1 << v for v in incidence)
        result = solve((1 << len(local)) - 1, 0)
        solve.cache_clear()
        return result

    for piece in blocks:
        variables = sorted(set().union(*piece))
        pos = {v: i for i, v in enumerate(variables)}
        key = tuple(sorted(tuple(pos[v] for v in edge) for edge in piece))
        answer.update(
            variables[i] for i in (block(key) if reuse else block.__wrapped__(key))
        )
    if any(answer.isdisjoint(t) for t in edges):
        raise AssertionError("invalid result")
    return sorted(answer), {
        "triples": len(edges),
        "petals": {v: len(p) for v, p in forced.items()},
        "remaining": len(residual),
        "components": len(blocks),
        "solved": block.cache_info().misses if reuse else len(blocks),
    }


if __name__ == "__main__":
    from width_five import witness

    data = witness()
    result, stats = minimum(data["clauses"], data["fixed"])
    print(stats, "minimum", len(result))
