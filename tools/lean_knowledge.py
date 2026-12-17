"""Read-only local Lean results. No paper, proof credit or dispatch is inferred.

python3 -B -m tools.lean_knowledge 子句 --json
python3 -B -m tools.lean_knowledge --show UID_PREFIX
"""

import argparse
import math
import re
import sqlite3
from collections import Counter

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_status as hs
from tools import review_integrity

KINDS = {"lean_theorem": "Lean 已核定理", "lean_counterexample": "Lean 已核反例或否证"}
TRUST = "lean_verified"
LABEL = "Lean 同版核验"
NAME = "lean-pool"


def _scope_guard(code, answer):
    """Exclude explicit evidence of a vacuous translation even with a positive vote."""
    reasons = re.sub(r"\s+", "", answer["proof"] + answer["limit"])
    if re.search(
        r"结论.{0,12}(?:写在|列为|作为|放入|当作|加入|移到).{0,6}(?:假设|前提)|"
        r"(?:只|仅)覆盖.{0,14}(?:特例|特殊情况|部分情形)|截然不同|循环论证|"
        r"更强的?假设|缩小了?定义域|原命题未被证明",
        reasons,
    ):
        return False
    # Detect a direct copy of a bound premise in the final statement.
    statement = code.split("theorem result", 1)[-1].split(":=", 1)[0]
    premises = re.findall(r"[({][a-zA-Z0-9 ]+\s*:\s*([^{}()]+)[)}]", statement)
    conclusion = statement.rsplit(":", 1)[-1].strip()

    def normalize(value):
        return re.sub(r"\s+", "", value).strip("()")

    return all(normalize(p) != normalize(conclusion) for p in premises)


def _recheck_affirmative(db, row):
    """Revalidate a positive vote misparsed by the frozen v1 worker.

    Keep the raw signed response for the evidence digest. Only the conflict
    scan gets a copy with the unambiguous closing clause removed.
    """
    from tools import lean_pool as pool
    from tools import lean_pool_content as content

    dossier = pool._packet(row)
    material = pool._material(db, row, dossier)
    pool._compiled(row)
    vote = pool._settled(db, row, dossier, "audit", material["source"])
    answer = vote["answer"]
    suffix = "，无未证明依赖。"
    if (
        answer["claim"] != "通过"
        or not answer["proof"].endswith(suffix)
        or content.audit(answer) is not False
        or not _scope_guard(material["source"], answer)
    ):
        return None
    normalized = dict(answer, proof=answer["proof"].removesuffix(suffix))
    if content.audit(normalized) is not True:
        return None
    return {
        "uid": row["uid"],
        "goal": pool.pool_topics._proposal(dossier["proposal"]["answer"])["goal"],
        "claim": dossier["research"][-1]["answer"]["claim"],
        "source": material["source"],
        "evidence": digest(encode([material["evidence"], row["receipt"], vote])),
        "verified_at": row["changed"],
        "scope": material["scope"],
        "rechecked": True,
    }


def _verified():
    # The verifier imports the research protocol, which itself uses the
    # research index. Never start its service or read provisional SQL rows.
    root = shift.LAB / NAME
    if not root.exists() and not root.is_symlink():
        return []  # Older installations have no fourth pool.
    path = root / "lab.db"
    if path.resolve() != path or not path.is_file():
        raise ValueError("unavailable Lean pool database")
    from tools.lean_pool import verified

    rows = verified()
    checked = []
    with review_integrity._ledger(root) as db:
        db.execute("BEGIN")
        for row in rows:
            audit = db.execute(
                """SELECT c.result FROM lean_jobs j JOIN lean_calls c USING(uid)
                   WHERE j.uid=? AND j.evidence=? AND j.state='verified' AND c.stage='audit'""",
                (row["uid"], row["evidence"]),
            ).fetchone()
            if audit and _scope_guard(row["source"], parse(audit[0])["answer"]):
                checked.append(row)
        db.row_factory = sqlite3.Row
        for row in db.execute(
            """SELECT j.* FROM lean_jobs j JOIN lean_calls c USING(uid)
               WHERE j.stage='audit' AND c.stage='audit' AND j.state='failed'
               AND j.reason='semantic_review' AND j.evidence IS NULL
               AND instr(c.result,'，无未证明依赖。') > 0"""
        ):
            try:
                entry = _recheck_affirmative(db, row)
                if entry:
                    checked.append(entry)
            except hs.ERRORS:
                continue
    return checked


def _text(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or hs.PRIVATE.search(value)
        or hs.LOCAL_PATH.search(value)
        or any(not c.isprintable() and c not in "\t\r\n" for c in value)
    ):
        raise ValueError("invalid local Lean result")
    return value


def _result(row):
    uid, evidence, verified_at = row["uid"], row["evidence"], row["verified_at"]
    goal, claim, code = map(_text, (row["goal"], row["claim"], row["source"]))
    scope = row["scope"]
    if (
        not all(re.fullmatch("[a-f0-9]{64}", item) for item in (uid, evidence))
        or type(verified_at) not in (float, int)
        or not math.isfinite(verified_at)
        or verified_at <= 0
        or scope["goal"] != "P vs NP"
    ):
        raise ValueError("invalid verified evidence")
    if claim.startswith(("Proved: ", "Disproved: ")):
        prefix, _, conclusion = claim.partition(": ")
        kind = {"Proved": "lean_theorem", "Disproved": "lean_counterexample"}[prefix]
    else:
        # Preserve the exact spelling of historical Chinese claims and hashes.
        prefix, _, conclusion = claim.partition("：")
        kind = {"原命题已证": "lean_theorem", "原命题已否": "lean_counterexample"}[prefix]
    if not conclusion.strip():
        raise ValueError("empty verified claim")
    # Keep only public mathematical scope fields. Never propagate worker metadata.
    context = {k: _text(scope[k]) for k in ("goal", "question", "connection", "stop")}
    return {
        "uid": uid,
        # Entries here come exclusively from authenticated local research
        # chains. Imported literature never enters through this reader.
        "origin": "lab",
        "authorship": "lab",
        "channel": "lab",
        "kind": kind,
        "goal": goal,
        "claim": claim,
        "scope": context,
        "evidence": evidence,
        "verified_at": verified_at,
        "rechecked": row.get("rechecked") is True,
        "source": code,
        "source_sha256": digest(code.encode()),
    }


def _records(incomplete):
    try:
        rows = _verified()
        if type(rows) is not list:
            raise ValueError("invalid verifier snapshot")
    except hs.ERRORS:
        incomplete.append(NAME)
        return []
    counts = Counter(
        row.get("uid")
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("uid"), str)
    )
    results = []
    for i, row in enumerate(rows):
        try:
            item = _result(row)
            if counts[item["uid"]] != 1:
                raise ValueError("ambiguous result")
            results.append(item)
        except hs.ERRORS:
            incomplete.append(f"{NAME}#{i}")
    return sorted(results, key=lambda r: (-r["verified_at"], r["uid"]))


def outcomes(incomplete):
    """Expose a citation to the six-source reader without passing source code."""
    for row in _records(incomplete):
        scope = row["scope"]
        yield {
            "id": f"{NAME}/{row['uid']}",
            "origin": row["origin"],
            "authorship": row["authorship"],
            "channel": row["channel"],
            "title": row["goal"],
            "context": scope["connection"],
            "finding": row["claim"],
            "kind": row["kind"],
            "trust": TRUST,
            "direction": NAME,
            "decision": KINDS[row["kind"]],
            "stop": scope["stop"],
            "next": "复用前核对 Lean 原声明的定义、量词和适用范围。",
            "source": {
                "path": NAME,
                "key": row["uid"],
                "lane": row["uid"],
                "at": row["verified_at"],
                "sha256": row["evidence"],
                "source_sha256": row["source_sha256"],
            },
        }


def search(terms=(), *, kind=None, show=None):
    """Look up the exact verified source only on explicit single-record requests."""
    if show is not None and not re.fullmatch("[a-f0-9]{1,64}", show):
        raise ValueError("请输入有效的十六进制编号或前缀")
    incomplete = []
    rows = _records(incomplete)
    if show is not None:
        rows = [r for r in rows if r["uid"].startswith(show)]
        if len(rows) != 1 or incomplete:
            raise ValueError("编号不唯一、没有匹配项或核验记录不完整")
    else:
        keywords = [s.casefold() for s in terms]
        matches = []
        for row in rows:
            if kind is not None and row["kind"] != kind:
                continue
            text = "\n".join(
                (
                    row["goal"],
                    row["claim"],
                    *row["scope"].values(),
                    KINDS[row["kind"]],
                    row["source"],
                )
            ).casefold()
            if all(term in text for term in keywords):
                matches.append(
                    {key: value for key, value in row.items() if key != "source"}
                )
        rows = matches
    return {
        "items": rows,
        "incomplete": incomplete,
        "trust": TRUST,
        "proof_credit": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="只读查询已核验的单条 Lean 结果，独立于论文发布和证明进度。"
    )
    parser.add_argument(
        "terms", nargs="*", help="多个关键词取交集，可查题面、结论与 Lean 源码"
    )
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument(
        "--show", metavar="UID", help="按唯一编号前缀查看同版 Lean 源码"
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.show is not None and (args.terms or args.kind):
        parser.error("--show 只接受单条编号")
    try:
        result = search(args.terms, kind=args.kind, show=args.show)
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        print(encode(result).decode())
    else:
        print(
            "Lean 已核局部结果",
            len(result["items"]),
            "项，单条核验不计入论文或最终证明进度。",
        )
        for row in result["items"]:
            print(row["uid"], KINDS[row["kind"]], row["goal"])
            print(row["claim"])
            if args.show:
                print(row["scope"]["connection"], row["scope"]["stop"])
                print(
                    "核验时间（Unix 秒）",
                    row["verified_at"],
                    "证据摘要",
                    row["evidence"],
                )
                print("源码 SHA-256", row["source_sha256"])
                print(row["source"])
        if result["incomplete"]:
            print("未能核清全部记录，缺件未列入。")
    return int(bool(result["incomplete"]))


if __name__ == "__main__":
    raise SystemExit(main())
