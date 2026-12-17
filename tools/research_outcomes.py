"""Read-only index of P vs NP research obstacles and separately verified Lean results.

Run python3 -B -m tools.research_outcomes [terms ...] [--kind refutation] [--json].
An empty search result is inconclusive when 'incomplete' is nonempty. No record
in this index by itself awards progress or authorizes a retry.
"""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re

from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, hypothesis_status as hs, lean_knowledge, paper_impact


ROOT = Path(__file__).resolve().parents[1]
OBSTACLES = {"exploration_failure": "探索失败", "missing_lemma": "缺失引理或条件", "refutation": "限定反驳"}
KINDS = {**OBSTACLES, **lean_knowledge.KINDS}
TRUST = {"open": "方向缺口", "direction_review": "方向复审", "independent_review": "独立复核",
         lean_knowledge.TRUST: lean_knowledge.LABEL}
DECISIONS = {"refuted": "refutation", "replace": "exploration_failure"}


def _text(value):
    if (not isinstance(value, str) or not value.strip() or hs.PRIVATE.search(value)
            or hs.LOCAL_PATH.search(value)):
        raise ValueError("invalid outcome text")
    return value


def _directions(incomplete):
    directions = {}
    for filename in ("directions.json", "direction_reviews.json"):
        path = ROOT / "dashboard" / filename
        source = str(path.relative_to(ROOT))
        try:
            raw = hs._bytes(path)
            entries = parse(raw)
            if not isinstance(entries, dict):
                raise ValueError("invalid directions")
        except hs.ERRORS:
            incomplete.append(source)
            continue
        for key, entry in entries.items():
            try:
                ref = dict(path=source, key=key, sha256=digest(raw))
                if filename == "directions.json":
                    row = dict(direction=key, title=_text(entry["label"]), context=_text(entry["question"]),
                               next=_text(entry["next"]), stop=_text(entry["stop"]))
                    gap = _text(entry["missing"])
                    directions[key] = dict(row, context_source=ref)
                    yield dict(row, id=f"gap/{key}", kind="missing_lemma", trust="open",
                               decision="missing", finding=gap, source=ref)
                else:
                    verdict = entry["verdict"]
                    if verdict == "保留局部":
                        continue
                    if verdict not in ("排除推论", "退回补证"):
                        raise ValueError("unknown verdict")
                    # A failed inference or unsupported draft does not refute the question.
                    ref.update(batch=_text(entry["batch"]), at=entry["audit_end"])
                    yield dict(directions[key], id=f"review/{ref['batch']}/{key}",
                               kind="exploration_failure", trust="direction_review",
                               decision=verdict, finding=_text(entry["reason"]), source=ref)
            except hs.ERRORS:
                incomplete.append(f"{source}#{key}")


def _decisions(incomplete):
    grouped = defaultdict(dict)
    if not cycle.DECISIONS.is_dir() or cycle.DECISIONS.resolve() != cycle.DECISIONS:
        incomplete.append("docs/hypothesis-reviews")
        return grouped
    for path in sorted(cycle.DECISIONS.glob("*.json")):
        try:
            raw = hs._bytes(path)
            rec = parse(raw)
            name, lane = rec["window"], rec["id"]
            if path.name != f"{name}-{digest(raw)}.json" or rec["action"] not in cycle.ACTIONS:
                raise ValueError("invalid review")
            # Never break a tie between different decisions for one hypothesis.
            if lane in grouped[name]:
                grouped[name][lane] = None
                raise ValueError("ambiguous review")
            grouped[name][lane] = (path, raw, rec)
        except hs.ERRORS:
            incomplete.append(str(path.relative_to(ROOT)))
    return grouped


def _check_proposal(path, raw, rec):
    """Only a fully reviewed design can be left out without a missing-evidence warning."""
    from tools import hypothesis_verdict as verdict

    info, pins, questions, _ = verdict._lane(rec["window"], rec["id"])
    note, evidence, text = verdict._evidence(rec["review"])
    hs._require(info.get("review_mode") == "final" and not info["replace_only"]
                and digest(evidence) == rec["audit_hash"]
                and type(rec["at"]) in (int, float) and rec["at"] > 0)
    verdict._verify(info, text, rec, questions)
    verdict._unchanged({**pins, note: evidence, path: raw})


def _hypotheses(incomplete):
    from tools import separation_agenda, thinker_inbox

    studies = {s.name: s for s in separation_agenda.REGISTERED}
    for name, decisions in _decisions(incomplete).items():
        chosen = [v for v in decisions.values() if v and v[2]["action"] in DECISIONS]
        if not chosen:
            continue
        try:
            study = studies[name]
            if study.context.startswith("整链复审。") and thinker_inbox.is_proposal(name, study.context):
                # paper_impact deliberately yields no academic findings for proposals.
                # Validate each decision against its signed window and original replies.
                for path, raw, rec in chosen:
                    try:
                        _check_proposal(path, raw, rec)
                    except paper_impact.ERRORS:
                        incomplete.append(str(path.relative_to(ROOT)))
                continue
            window = ROOT / "docs/study-batches" / (name + ".window")
            plan = hs._bytes(window)
            # This existing verifier checks the registered window, the signed
            # question order, paired receipts and independent audit hashes.
            checked = defaultdict(list)
            for item in paper_impact.study_items(study):
                if item["lane_action"] in DECISIONS:
                    checked[item["lane"]].append(item)
            if hs._bytes(window) != plan:
                raise ValueError("window changed")
            window_data = parse(plan)
            final = window_data.get("review_mode") == "final"
            details = {r["id"]: r for r in window_data["items"]}
        except paper_impact.ERRORS:
            incomplete.append(name)
            continue
        for path, raw, rec in chosen:
            try:
                lane, action = rec["id"], rec["action"]
                entry, matches = details[lane], checked[lane]
                if (len(matches) != (1 if final else len(entry["steps"])) or not matches
                        or any(m["decision_hash"] != digest(encode(rec)) for m in matches)
                        or not re.fullmatch(r"[\w.-]+\.md", rec["review"])
                        or _text(rec["owner"]).strip() == _text(rec["reviewer"]).strip()):
                    raise ValueError("incomplete decision evidence")
                fields = dict(title=_text(entry["title"]), context=_text(entry["evidence"]),
                              finding=_text(rec["finding"]), next=_text(rec["next"]), stop=_text(entry["stop"]))
                if any(q in value for q in study.questions for value in fields.values()):
                    raise ValueError("private question")
                # One decision per hypothesis, even when several pairs were required.
                source = dict(path=str(path.relative_to(ROOT)), sha256=digest(raw), at=rec["at"],
                              window=str(window.relative_to(ROOT)), window_sha256=digest(plan), lane=lane,
                              indices=[m["index"] for m in matches], receipt_sha256=rec["receipt_hash"],
                              audit="docs/" + rec["review"], audit_sha256=rec["audit_hash"],
                              owner=rec["owner"], reviewer=rec["reviewer"])
                yield dict(fields, id=f"hypothesis/{name}/{lane}", direction=entry.get("parent") or lane,
                           kind=DECISIONS[action], trust="independent_review", decision=action, source=source)
            except hs.ERRORS:
                incomplete.append(str(path.relative_to(ROOT)))


def search(terms=(), *, kind=None, direction=None, trust=None):
    """All keywords must occur, in any order. Preserve digits and inequalities."""
    incomplete = []
    lean_only = kind in lean_knowledge.KINDS or trust == lean_knowledge.TRUST
    items = []
    if not lean_only and kind != "refutation" and trust != "independent_review":
        items.extend(_directions(incomplete))
    if not lean_only and kind != "missing_lemma" and trust in (None, "independent_review"):
        try:
            items.extend(_hypotheses(incomplete))
        except paper_impact.ERRORS:
            incomplete.append("docs/hypothesis-reviews")
    if (kind is None or kind in lean_knowledge.KINDS) and trust in (None, lean_knowledge.TRUST):
        items.extend(lean_knowledge.outcomes(incomplete))
    matches = []
    for item in items:
        if ((kind and item["kind"] != kind) or (trust and item["trust"] != trust)
                or (direction and direction not in (item["direction"], item["source"].get("lane")))):
            continue
        # Search the mathematical content and stable identifiers. JSON keys,
        # timestamps and random digits inside hashes would cause false hits.
        text = "\n".join([*(v for k, v in item.items() if isinstance(v, str)
                            and not (item["trust"] == lean_knowledge.TRUST and k == "id")),
                          KINDS[item["kind"]], TRUST[item["trust"]], item["source"].get("audit", "")]).casefold()
        if all(term.casefold() in text for term in terms):
            matches.append(item)
    matches.sort(key=lambda r: r["id"])
    counts = Counter(r["kind"] for r in matches)
    # Keep legacy count keys stable until verified knowledge is requested or matched.
    categories = OBSTACLES
    if lean_only:
        categories = lean_knowledge.KINDS
    elif counts.keys() & lean_knowledge.KINDS.keys():
        categories = KINDS
    return dict(schema=1, goal="P vs NP", proof_credit=False, incomplete=incomplete,
                counts={key: counts[key] for key in categories}, items=matches)


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地查询研究障碍和已核 Lean 结果，不计入最终证明进度。")
    parser.add_argument("terms", nargs="*", help="多个关键词取交集")
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument("--direction", help="方向键、直接前提或假设编号")
    parser.add_argument("--trust", choices=TRUST)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = search(args.terms, kind=args.kind, direction=args.direction, trust=args.trust)
    if args.json:
        print(encode(result).decode())
    else:
        print("　".join(f"{KINDS[k]} {n}" for k, n in result["counts"].items()))
        for row in result["items"]:
            source = row["source"]
            print(f"\n{row['id']}　{KINDS[row['kind']]} · {TRUST[row['trust']]} · {row['decision']}")
            print(row["title"], row["context"])
            print(row["finding"])
            print("后续", row["next"], " 判停", row["stop"])
            if row["trust"] == lean_knowledge.TRUST:
                print("同版源码", "python3 -B -m tools.lean_knowledge --show", source["key"])
            else:
                print("依据", source["path"], source.get("audit", ""))
        for path in result["incomplete"]:
            print("证据未核全，未纳入", path)
    return int(bool(result["incomplete"]))


if __name__ == "__main__":
    raise SystemExit(main())
