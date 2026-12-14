"""Direct certificate checks on the original clauses, without solver reductions."""

from itertools import combinations, product


def check(clauses, tree, bound):
    if type(bound) is not int or bound < 0:
        raise ValueError("invalid height")
    for clause in clauses:
        if any(type(v) is not int or v == 0 for v in clause):
            raise ValueError("invalid literal")
        if len({abs(v) for v in clause}) != len(clause):
            raise ValueError("invalid clause")
    xs = sorted({abs(v) for c in clauses for v in c})

    def qualifies(values):
        for clause in clauses:
            if any(values.get(abs(v)) == (v > 0) for v in clause):
                continue
            if sum(abs(v) not in values for v in clause) > 2:
                return False
        return True

    def visit(node, values):
        if node is None:
            if not qualifies(values):
                raise ValueError("wide leaf")
            return
        x, left, right = node
        if type(x) is not int or x not in xs or x in values or len(values) >= bound:
            raise ValueError("invalid tree query")
        for bit, child in enumerate((left, right)):
            visit(child, values | {x: bool(bit)})

    visit(tree, {})
    for size in range(min(bound, len(xs)) + 1):
        for subset in combinations(xs, size):
            if all(
                qualifies(dict(zip(subset, bits)))
                for bits in product((False, True), repeat=size)
            ):
                raise ValueError(f"fixed set {subset} works")


def check_violation(clauses, result, bound):
    """Verify the tree at its own height and exclude every relevant fixed set."""
    p, q = bound
    h = result["h"]
    if q * result["b"] <= p * h:
        return
    check(clauses, result["tree"], h)
    through = p * h // q
    if through > h:
        check(clauses, result["tree"], through)
    result["fixed_through"] = through
