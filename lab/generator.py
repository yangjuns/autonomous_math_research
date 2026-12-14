"""Offline parameterized sign generator. Input is a bounded slice of binary indices."""

import json
import sys


def generate(index):
    return [
        [(-1 if index & (1 << (2 * i + j)) else 1) * (j + 1) for j in range(2)]
        + list(range(3 + 3 * i, 6 + 3 * i))
        for i in range(4)
    ]


if __name__ == "__main__":
    p = json.load(sys.stdin)
    print(json.dumps([generate(i) for i in range(p["start"], p["stop"])]))
