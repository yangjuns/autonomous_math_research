"""Check an explicit layered SAT pruning certificate. No search for a certificate."""
from dataclasses import dataclass

from lab.sat import canonical, restrict, variables


@dataclass(frozen=True)
class Split:
    variable: int
    zero: object
    one: object


@dataclass(frozen=True)
class Rewrite:
    target: str
    # Simultaneous replacement of every remaining bit by a signed input
    # variable or by a Boolean constant, in the given suffix order.
    outputs: tuple


def _conflict(clauses):
    """Unit propagation only. Failure to derive a conflict proves nothing."""
    while () not in clauses:
        unit = next((c[0] for c in clauses if len(c) == 1), None)
        if unit is None:
            return False
        clauses = restrict(clauses, unit)
    return True


def _check_tree(source, kept, suffix, tree):
    todo = [(source, tree)]
    seen = set()
    while todo:
        premise, node = todo.pop()
        if isinstance(node, Split):
            if id(node) in seen:
                raise ValueError("use an explicit tree, not shared split nodes")
            seen.add(id(node))
            x = node.variable
            if type(x) is not int or x not in suffix:
                raise ValueError("test must read a suffix variable")
            # Retain path units, since the target can read a tested bit too.
            todo.append((premise + ((-x,),), node.zero))
            todo.append((premise + ((x,),), node.one))
            continue
        if node is None and _conflict(premise):
            continue
        if (not isinstance(node, Rewrite) or type(node.target) is not str
                or node.target not in kept):
            raise ValueError("missing rewrite or unproved dead end")
        if type(node.outputs) is not tuple or len(node.outputs) != len(suffix) or any(
            type(v) is not bool and (type(v) is not int or abs(v) not in suffix)
            for v in node.outputs
        ):
            raise ValueError("invalid suffix substitution")
        mapping = dict(zip(suffix, node.outputs, strict=True))
        for clause in kept[node.target]:
            # Refute premise AND the negation of this substituted target clause.
            assumptions = []
            for literal in clause:
                value = mapping[abs(literal)]
                if type(value) is bool:
                    if value == (literal > 0):
                        break
                else:
                    assumptions.append((-value if literal > 0 else value,))
            else:
                if not _conflict(premise + tuple(assumptions)):
                    raise ValueError("unproved target clause")


def verify(clauses, order, layers):
    """Return SAT/UNSAT only on a complete, sound trace. Raise on a failed check.

    List every generated prefix explicitly with "keep" or a deletion tree.
    A None leaf requires a contradiction. This avoids implicit exponential
    expansion when a purported certificate omits its surviving branches.
    """
    if (not all(isinstance(x, (list, tuple)) for x in (clauses, order, layers))
            or not all(isinstance(c, (list, tuple)) for c in clauses)):
        raise ValueError("use explicit ordered lists or tuples")
    formula = canonical(clauses)
    if (any(len(c) > 3 for c in formula) or any(type(x) is not int for x in order)
            or sorted(order) != variables(formula) or len(order) != len(layers)):
        raise ValueError("expected width at most three and one step per variable")
    kept = {"": formula}
    for i, (x, layer) in enumerate(zip(order, layers, strict=True)):
        generated = {p + bit: restrict(f, sign * x)
                     for p, f in kept.items() for bit, sign in (("0", -1), ("1", 1))}
        if not isinstance(layer, dict) or layer.keys() != generated.keys():
            raise ValueError("missing or unexpected prefix")
        kept = {p: f for p, f in generated.items() if layer[p] == "keep"}
        for p, tree in layer.items():
            if p not in kept:
                _check_tree(generated[p], kept, order[i+1:], tree)
    return any(not residual for residual in kept.values())
