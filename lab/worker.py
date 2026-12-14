"""Scripted calibration roles. Each invocation gets one JSON packet."""

import json
import sys
from itertools import combinations

from sat import adaptive, fixed


def path_methods(methods):
    for item in methods:
        tool = item["tool"]
        params = tool.get("parameters", {})
        if (
            params.get("test") == "outside-false-v1"
            and params.get("constant_answers") == [0, 1]
            and len(tool.get("hypotheses", [])) == 1
            and not {"refuted", "superseded", "disputed"}.intersection(
                item["guarantees"].values()
            )
        ):
            yield item


def use_paths(methods, clause):
    for item in path_methods(methods):
        answers = item["tool"]["parameters"]["constant_answers"]
        check = f"All triples of {clause} covered by constant answers {answers}."
        outcome = "applied"
        reason = (
            f"Candidate bound b ≤ {len(answers)}h for clauses satisfying this check."
        )
        for triple in combinations(clause, 3):
            outside = [v for v in clause if v not in triple]
            if not any(all((v > 0) != bit for v in outside) for bit in answers):
                check = f"No answer in {answers} falsifies {outside} outside {triple}."
                outcome = "failed"
                reason = check + " The bound remains open."
                break
        return {
            "version": item["version"],
            "mapping": f"Use constant paths {answers} on clause {clause}.",
            "checks": [check],
            "outcome": outcome,
            "reason": reason,
        }


def work(kind, data, methods=()):
    if kind == "transfer":
        app = use_paths(methods, data["clause"])
        if not app:
            return {"unfinished": "missing path method", "next": "develop a path cover"}
        return {"test": app["reason"], "applications": [app]}
    if kind == "proof":
        if data.get("family") == "core-pair":
            return {
                "argument": [
                    "Selecting all used core variables plus one private per clause works. Each omitted core variable costs a private replacement per incidence.",
                    "Set private literals false and choose fair core bits. Active clauses force at least r + u queries, counting active clauses and their used core variables.",
                    "Each clause and each used core variable is active with probability at least one quarter. Take expectations.",
                ],
                "gap": "Independent review and Lean required before any general exclusion.",
            }
        if data["slope"] != 2:
            return {
                "unfinished": "new slope requires a new argument",
                "next": "inspect extremizers",
            }
        result = {
            "argument": [
                "Take both constant-answer paths in an optimal tree. Their union has size at most 2h − 1 by the shared root.",
                "Every triple clause is touched. If only one variable in a four-clause were touched, the path falsifying it would leave a triple. None touched leaves the clause intact.",
                "Thus restriction to the union always leaves width at most two.",
            ],
            "gap": "Awaiting independent review and Lean.",
        }
        for item in path_methods(methods):
            result["applications"] = [
                {
                    "version": item["version"],
                    "mapping": "Two constant paths on a qualifying tree of width-four CNF.",
                    "checks": [
                        "At most one outside literal per triple. One constant assignment falsifies it."
                    ],
                    "outcome": "applied",
                    "reason": "The shared root improves the candidate bound to 2h − 1 for h ≥ 1.",
                }
            ]
            result["argument"][1] = (
                item["tool"]["rule"] + " " + result["applications"][0]["checks"][0]
            )
            break
        return result
    if kind == "propose":
        return {
            "argument": [
                "1. A fixed set must hit each clause triple. Otherwise falsify the chosen literals of that clause. Conversely no surviving clause can retain a triple.",
                "2. Querying that set gives h ≤ b.",
                "3. In width three every qualifying path touches each triple clause. Its variables therefore form a fixed set, giving b ≤ h.",
            ]
        }
    if kind == "review":
        return {
            "notes": "Line 1 uses distinct variables. Line 3 needs each triple to be a whole clause. Test a satisfying literal outside a triple at width four."
        }
    if kind == "search":
        first = [1, 2, 3, 4]
        for rest in combinations(range(2, 8), 3):
            for sign in (1, -1):
                f = [first, [sign, *rest]]
                h, tree = adaptive(f)
                chosen = fixed(f)
                if h < len(chosen):
                    return {"clauses": f, "bound": h, "tree": tree, "fixed": chosen}
    if kind == "replay":
        return data
    if kind == "repair":
        return {
            "gap": "A literal outside the triple may satisfy and delete the entire width-four clause.",
            "test": "Try to defeat the union of the constant-zero and constant-one paths. Can it miss a triple? Check the shared root when h ≥ 1.",
        }
    raise ValueError("no candidate")


if __name__ == "__main__":
    packet = json.load(sys.stdin)
    kind, data = packet["kind"], packet["input"]
    result = work(kind, data, packet.get("library", {}).get("methods", []))
    if "library" in packet and kind in ("propose", "repair", "proof"):
        from sat_methods import proposals

        if tools := proposals(kind, data):
            result["tools"] = tools
    print(json.dumps(result))
