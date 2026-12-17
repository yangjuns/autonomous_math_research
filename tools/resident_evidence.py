"""Verify individual returned CNF witnesses without invoking a model or running a search."""
import json
from pathlib import Path

from tools.resident_research import CASES


def reconstruct(mode, n, formula, pair):
    bits, mask = pair
    if (len(bits) != n or not all(type(b) is int and b in (0, 1) for b in bits)
            or mask != sorted(set(mask)) or not all(type(i) is int and 0 <= i < n for i in mask)):
        raise ValueError("invalid input pair")
    live = sum(1 << i for i in mask)
    output = bits.copy()
    full, short = [], []
    for clause in formula:
        if (not clause or not all(type(v) is int and 1 <= abs(v) <= n for v in clause)
                or list(map(abs, clause)) != sorted(set(map(abs, clause)))):
            raise ValueError("invalid clause")
        ix = [abs(v)-1 for v in clause]
        true = [p for p, v in enumerate(clause) if bits[ix[p]] == (v > 0)]
        if not true:
            raise ValueError("unsatisfied formula")
        if any(not live & (1 << ix[p]) for p in true):
            continue
        positions = [p for p, i in enumerate(ix) if live & (1 << i)]
        original = [bits[ix[p]] for p in positions]
        step = [[p, bits[ix[p]]] for p in positions]
        full.append(step)
        for p in positions:
            live ^= 1 << ix[p]
            output[ix[p]] = int(clause[p] < 0)
        if mode == "marks":
            short.extend(step)
        else:
            short.append({"values": positions, "positions": original,
                          "parity": [positions, sum(original) % 2], "count": [positions, len(true)],
                          "mod2": [[p & 1, v] for p, v in step], "first": true[0],
                          "satisfied": true, "suffix": step, "bag": step}[mode])
    rest = [i for i in range(n) if live & (1 << i)]
    header = [len(mask), len(mask)-len(rest), output]
    return header+[rest, full], header+[len(rest) if mode == "suffix" else rest,
                                      sorted(short) if mode == "bag" else short]


def verify(mode, row):
    try:
        n, formula = row["n"], row["formula"]
        if type(n) is not int or n not in (2, 3) or not 1 <= len(formula) == row["length"] <= 3:
            return False
        left, right = row["inputs"]
        a, short_a = reconstruct(mode, n, formula, left)
        b, short_b = reconstruct(mode, n, formula, right)
        return left != right and a != b and short_a == short_b == row["record"]
    except (AttributeError, ValueError, TypeError, IndexError, KeyError):
        return False


def handover(row):
    """A generated interpretation may contradict the tool. Preserve it only in the archive."""
    line = row["report"].splitlines()[0]
    if not line.startswith("TOOL "):
        return None
    try:
        sample = json.loads(line[5:])[-1]
        if sample.get("exhausted") is True and "inputs" not in sample:
            return "工具未给出碰撞样例，不能据此断言一般单射。"
        if verify(row["id"].split("/")[1], sample):
            return "独立重建确认缩写碰撞，原记录不同。只停止该变体。公式与两份输入：" + json.dumps(
                [sample["formula"], sample["inputs"]], separators=(",", ":"))
    except (IndexError, KeyError, TypeError, AttributeError, ValueError):
        pass
    return "工具样例没有通过复算，勿采用模型结论。"


def check(path=None):
    if path is None:
        root = Path(__file__).resolve().parents[1] / ".lab/cloud-trial"
        pointer = root / "office.json"
        if not pointer.exists():
            return {}
        lease = json.loads(pointer.read_bytes())
        if not isinstance(lease, str) or len(lease) != 64 or any(c not in "0123456789abcdef" for c in lease):
            raise ValueError("invalid office pointer")
        path = root / lease / "archive.json"
    if not path.exists():
        return {}
    records = {r["id"]:r for r in json.loads(path.read_bytes())["sessions"] if r["state"] == "done"}
    results = {}
    for mode, label, owner, *_ in CASES:
        row = records.get("resident/"+mode+"/"+owner)
        if not row or not row["report"].startswith("TOOL "):
            continue
        evidence = json.loads(row["report"].splitlines()[0][5:])[-1]
        if "inputs" not in evidence:
            results[mode] = "未收到碰撞，不能判断单射"
        elif verify(mode, evidence):
            results[mode] = {key: evidence[key] for key in ("n", "length", "formula", "inputs", "record")}
        else:
            raise ValueError("unverified collision: "+label)
    return results


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False, indent=2))
