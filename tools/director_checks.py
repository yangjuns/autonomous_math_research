"""Small offline controls for candidate representation bounds. No external calls."""
from itertools import combinations, product
from pathlib import Path

from tools import cloud_recheck


def rank(rows, prime):
    basis = {}
    for row in rows:
        for i in range(len(row)):
            x = row[i]
            if x % prime == 0:
                continue
            if i not in basis:
                basis[i] = [v * pow(x, -1, prime) % prime for v in row]
                break
            row = [(v - x*b) % prime for v, b in zip(row, basis[i])]
    return len(basis)


def tensor_support():
    count = 0
    for m, prime in product((1, 2), (2, 3)):
        n = 2**m
        free = [(i, j) for i in range(n) for j in range(n) if not i & j]
        maxima = [0] * (n+1)
        for values in product(range(prime), repeat=len(free)):
            mat = [[0] * n for _ in range(n)]
            for (i, j), v in zip(free, values):
                mat[i][j] = v
            r = rank(mat, prime)
            maxima[r] = max(maxima[r], sum(v != 0 for v in values))
            count += 1
        if maxima != ([0, 2, 3] if m == 1 else [0, 4, 7, 8, 9]):
            raise AssertionError(maxima)
    return dict(matrices=count)


def marginals():
    xs = list(product(range(2), repeat=6))
    counts = []
    for b in (0, 1):
        good = [x for x in xs if sum(x[i]*x[i+1] for i in (0, 2, 4)) % 2 == b]
        if rank([[1, *x] for x in good], 2) != 7:
            raise AssertionError('unexpected affine equation')
        for x in set(xs) - set(good):
            if not any(x[:2] != y[:2] and x[-2:] != y[-2:] for y in good):
                raise AssertionError(x)
        counts.append(len(good))
    return dict(local_configurations=counts)


def boundary_rank():
    # Every edge variable is x_i + x_{i+1}. Enumerate all cuts of a four-cycle.
    rows = [1, 2, 4, 8, 3, 6, 12, 9]
    vectors = [[x >> i & 1 for i in range(4)] for x in rows]
    count = 0
    for left in combinations(range(4), 2):
        for extra in range(16):
            side = set(left) | {i+4 for i in range(4) if extra >> i & 1}
            for q in range(16):
                query = [[q >> i & 1 for i in range(4)]]
                a, b = (rank([v for i, v in enumerate(vectors) if (i in side) == s]
                             + query, 2) for s in (True, False))
                # A perfect crossing matching supplies two independent common bits.
                if a+b-4-rank(query, 2) < 2-int(bool(q)):
                    raise AssertionError((left, extra, q))
                count += 1
    return dict(cuts_and_queries=count)


def archived_cuts():
    # The private archives are deliberately absent from a fresh checkout.
    directory = Path(__file__).resolve().parents[1] / '.lab/cloud-trial'
    if not all(any(directory.glob(key+'*/result.json'))
               for key in ('c0ed9e708b3e449a', 'acfa9fdf386e5983')):
        return dict(available=False)
    out = cloud_recheck.replay()
    sizes = [sum(len(s) == k for s in out['minimal']) for k in (1, 2, 3)]
    if sizes != [27, 12, 1] or out['tested'] != 49:
        raise AssertionError(sizes)
    return dict(available=True, tested=out['tested'], minimal=sizes)


def three_state():
    """Check the literal table for both starting states up to five bit pairs."""
    count = 0
    for n in range(1, 6):
        for initial, bits in product((0, 1), product((0, 1), repeat=2*n)):
            state = initial
            for x, y in zip(bits[::2], bits[1::2]):
                for matrix in (((1, 0, 0), (0, 1-x, x), (0, 0, 0)),
                               ((1-y, 0, y), (0, 1, 0), (y, 0, 1-y)),
                               ((1, 0, 0), (0, 1, 0), (1-x, x, 0))):
                    if sum(matrix[state]) != 1:
                        raise AssertionError("not a unique transition")
                    state = matrix[state].index(1)
            expected = initial ^ (sum(x*y for x, y in zip(bits[::2], bits[1::2])) % 2)
            if state != expected:
                raise AssertionError((bits, initial))
            count += 1
    return count
