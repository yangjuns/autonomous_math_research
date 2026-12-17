"""Offline replay of the 2026-12-15 GCE session decisions, without model calls."""
import json

from tools import three_sat, vm_strategy

# In shard order. These are actions observed on this run, not a policy for new inputs.
ACTIONS = ((6, 7), (2, 3), (2, 3), (2, 3), (2, 3),
           (2, 4), (2, 3), (2, 3), (2, 3), (2, 3))


def replay():
    for index, actions in enumerate(ACTIONS):
        choices = iter(actions)
        report = vm_strategy.run_agent(index, lambda _: json.dumps({"action": next(choices)}))
        answers = [three_sat.decide(c, frequent=True)["sat"] for c in vm_strategy._cases(index)]
        if report["sat"] != answers:
            raise AssertionError("independent SAT check failed")
        yield report


def exhaustive_control():
    """Compare with evaluating the entire small action set on the same inputs."""
    totals = [0] * len(vm_strategy.RULES)
    for i in range(len(ACTIONS)):
        cases, report = vm_strategy._experiment(i)
        for j, rule in enumerate(vm_strategy.RULES):
            totals[j] += sum(vm_strategy._replay(cases, rule, report["sat"]))
    return totals


def check():
    rows = list(replay())
    stats = {}
    for key in ("base", "tuned", 0, 1):
        counts = [r[key] if isinstance(key, str) else r["trials"][key]["splits"] for r in rows]
        stats[str(key)] = dict(traps=sum(sum(c[:2]) for c in counts),
                               random=sum(sum(c[2:]) for c in counts))
    return dict(groups=len(rows), cases=sum(len(r["sat"]) for r in rows),
                splits=stats, fixed_rules=exhaustive_control())


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
