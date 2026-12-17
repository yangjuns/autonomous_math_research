"""Small offline falsification tests. These are not formal publication certificates."""

from itertools import combinations, permutations


def projection():
    """Check the odd inner-product witnesses and the corresponding subcubes."""
    masks = []
    for n in range(1, 7):
        full = (1 << n)-1
        pairs = range(1 << n)
        witnesses = [(x, y) for x in pairs for y in pairs
                     if x | y == full and (x & y).bit_count() % 2]
        cubes = set()
        for x, y in witnesses:
            # Fix all 11 pairs and the zero of each 01 or 10 pair.
            ones = x & y
            cubes.add((ones, full ^ x, full ^ y))
        if len(cubes) != len(witnesses) or len(cubes) != (3**n-1)//2:
            raise AssertionError("wrong witness count")
        for x in pairs:
            for y in pairs:
                covered = sum((x & y & ones) == ones and not (x & zx or y & zy)
                              for ones, zx, zy in cubes)
                if bool(covered) != bool((x & y).bit_count() % 2):
                    raise AssertionError("cover mismatch")
                if x | y == full and covered > 1:
                    raise AssertionError("nonprivate witness")
        masks.append(len(cubes))
    return {"pairs": list(range(1, 7)), "clauses": masks}


def matching():
    """Latin transversals, comparing Z/4 and the Klein group."""
    results = []
    for op in (lambda r, c: (r+c) % 4, lambda r, c: r ^ c):
        rows = range(4)
        triples = [(r, c, op(r, c)) for r in rows for c in rows]
        # A fractional perfect matching gives each triple weight 1/4.
        if any(sum(t[i] == v for t in triples) != 4 for i in range(3) for v in rows):
            raise AssertionError("fractional matching failed")
        results.append(sum(len({op(r, p[r]) for r in rows}) == 4 for p in permutations(rows)))
    if results != [0, 8]:
        raise AssertionError(results)
    return {"weight": "1/4", "integral_matchings": results, "obstruction": matching_obstruction()}


def degree_test(vertices, edges, degree):
    """Test whether 1 lies in the degree-bounded Boolean GF(2) ideal span.

    Monomials are supports (bit masks). A row is a polynomial whose bit at
    index columns[m] is the coefficient of monomial m. Bound degrees before reduction.
    """
    n = vertices * 3
    equations = []
    for v in range(vertices):
        colors = [1 << (3*v+c) for c in range(3)]
        equations.append((1, [0, *colors]))
        equations.extend((2, [x|y]) for x, y in combinations(colors, 2))
    for u, v in edges:
        for c in range(3):
            equations.append((2, [(1 << (3*u+c)) | (1 << (3*v+c))]))
    columns = {0: 0}
    basis = {}
    for d, terms in equations:
        for k in range(degree - d + 1):
            for subset in combinations(range(n), k):
                multiplier = sum(1 << i for i in subset)
                row = 0
                for term in terms:
                    row ^= 1 << columns.setdefault(term | multiplier, len(columns))
                while row:
                    pivot = row.bit_length()-1
                    if pivot == 0:
                        return True
                    if pivot not in basis:
                        basis[pivot] = row
                        break
                    row ^= basis[pivot]
    return False


def algebra():
    edges = list(combinations(range(4), 2))
    refutes = [
        [degree_test(4, g, d) for d in range(2, 6)] for g in [edges, edges[:-1]]
    ]
    if refutes != [[False, True, True, True], [False]*4]:
        raise AssertionError(refutes)
    triangle_free = []
    for i in range(5):
        j = (i+1) % 5
        triangle_free.extend([(i,j),(i+5,j),(i,j+5),(i+5,10)])
    if not degree_test(11, triangle_free, 3):
        raise AssertionError("missing degree-3 refutation")
    return {"groetzsch_degree_3": True, "degrees": [2, 3, 4, 5], "refutes": refutes}


def matching_obstruction():
    edges = ["000", "011", "101", "110", "222", "002", "120", "200"]
    for weights, target in [([1, 3, 2, 2, 4, 1, 1, 1], 5), ([-1, 1, 0, 0, 0, 1, 1, 1], 1)]:
        for pos in range(3):
            for value in "012":
                if sum(w for e, w in zip(edges, weights, strict=True) if e[pos] == value) != target:
                    raise AssertionError("bad matching witness")
    if any(all(len(set(col)) == 3 for col in zip(*choice)) for choice in combinations(edges, 3)):
        raise AssertionError("perfect matching found")
    return edges


def isolation():
    """Small checks independent of the two analytic counting arguments."""
    results = []
    for m in range(1, 4):
        paths = [(i, i+1) for i in range(1, 4*m) if i % 4]
        dense = [(i, j) for i, j in combinations(range(1, 3*m+1), 2)
                 if (i-1)//m != (j-1)//m]
        for n, edges in [(4*m+1, paths), (3*m+1, dense)]:
            clauses = [1 | (1 << i) | (1 << j) for i, j in edges]
            models = [x for x in range(1 << n) if all(0 < x & c < c for c in clauses)]
            # Parity table by subset transform. The coefficient at mask is
            # the parity of the number of models extending its 1 bits.
            table = bytearray(1 << n)
            for x in models:
                table[x] = 1
            for i in range(n):
                for x in range(1 << n):
                    if not x & (1 << i):
                        table[x] ^= table[x | (1 << i)]
            least = min(x.bit_count() for x, odd in enumerate(table) if odd)
            if least != m + 1:
                raise AssertionError((m, n, least))
            results.append({"variables": n, "models": len(models), "least_rank": least})
    return results
