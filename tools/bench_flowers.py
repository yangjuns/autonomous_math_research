"""Paired, offline comparison on the same explicit witness, with identical forcing."""

from statistics import median
from time import perf_counter

from tools.flower_search import minimum
from width_five import witness


def benchmark(repeats=10):
    data = witness(5)
    times = {False: [], True: []}
    for i in range(repeats + 1):
        for reuse in (bool(i % 2), not i % 2):
            start = perf_counter()
            result, stats = minimum(data["clauses"], data["fixed"], reuse=reuse)
            seconds = perf_counter() - start
            if len(result) != 79 or stats["solved"] != (1 if reuse else 5):
                raise ArithmeticError(stats)
            if i:
                times[reuse].append(seconds)
    for use, values in times.items():
        print(f"reuse={use}, n={len(values)}, median={1000 * median(values):.1f} ms")
    print(f"ratio {median(times[False]) / median(times[True]):.2f}x")


if __name__ == "__main__":
    benchmark()
