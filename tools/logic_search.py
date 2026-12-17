"""Bounded constructive proof search for small Lean propositional goals.

This generates candidates only. Always run lab.formal.verify on the original
statement and keep the separate meaning review for research submissions.
"""

import re


def _parse(lean):
    # One block of single-letter proposition variables. Restrict the entire
    # input so unsupported Lean syntax cannot be silently dropped.
    match = re.fullmatch(
        r" *∀ *([A-Za-z](?: +[A-Za-z])*) *: *Prop *, *([A-Za-z ()∧∨→]+)",
        lean,
    )
    if not match:
        raise ValueError
    names = match[1].split()
    tokens = re.findall(r"[A-Za-z]+|[()∧∨→]", match[2])
    if len(set(names)) != len(names) or len(tokens) > 128:
        raise ValueError
    tokens.reverse()
    precedence = {"→": 1, "∨": 2, "∧": 3}

    def formula(minimum):
        left = tokens.pop()
        if left == "(":
            left = formula(1)
            if tokens.pop() != ")":
                raise ValueError
        elif left not in names:
            raise ValueError
        # All three connectives associate to the right.
        while tokens and precedence.get(tokens[-1], 0) >= minimum:
            op = tokens.pop()
            left = (op, left, formula(precedence[op]))
        return left

    goal = formula(1)
    if tokens:
        raise ValueError
    return names, goal


def _bounded(term):
    if len(term) > 4096:
        raise ValueError
    return term


def _build(goal, facts):
    if goal in facts:
        return facts[goal]
    if goal[0] == "∧":
        left, right = _build(goal[1], facts), _build(goal[2], facts)
        if left and right:
            return _bounded(f"(And.intro {left} {right})")
    if goal[0] == "∨":
        left = _build(goal[1], facts)
        if left:
            return _bounded(f"(Or.inl {left})")
        right = _build(goal[2], facts)
        if right:
            return _bounded(f"(Or.inr {right})")
    return None


def search(lean: str) -> str | None:
    """Return a candidate term, or None for unsupported or unresolved goals.

    Introduce hypotheses, saturate by conjunction projections and implication
    elimination, then split unresolved disjunctions. This is incomplete even
    for the supported syntax, e.g. implications needing new lambda arguments.
    """
    if not isinstance(lean, str) or len(lean) > 2048:
        return None
    branches = 256

    def prove(facts, depth):
        nonlocal branches
        branches -= 1
        if branches < 0:
            raise ValueError
        while True:
            answer = _build(goal, facts)
            if answer:
                return answer
            before = len(facts)
            for prop, proof in list(facts.items()):
                if prop[0] == "∧":
                    facts.setdefault(prop[1], _bounded(f"(And.left {proof})"))
                    facts.setdefault(prop[2], _bounded(f"(And.right {proof})"))
                elif prop[0] == "→" and prop[2] not in facts:
                    argument = _build(prop[1], facts)
                    if argument:
                        facts[prop[2]] = _bounded(f"({proof} {argument})")
            if len(facts) == before:
                break

        for prop, proof in facts.items():
            if prop[0] != "∨" or prop[1] in facts or prop[2] in facts:
                continue
            name = f"x{depth}"
            left = prove({**facts, prop[1]: name}, depth + 1)
            if not left:
                return None
            right = prove({**facts, prop[2]: name}, depth + 1)
            if not right:
                return None
            return _bounded(
                f"(Or.elim {proof} (fun {name} => {left}) (fun {name} => {right}))"
            )
        return None

    try:
        names, goal = _parse(lean)
        facts = {}
        while goal[0] == "→":
            name = f"h{len(names)}"
            names.append(name)
            facts[goal[1]] = name
            goal = goal[2]
        term = prove(facts, 0)
        return _bounded(f"fun {' '.join(names)} => {term}") if term else None
    except (ValueError, IndexError):
        return None
