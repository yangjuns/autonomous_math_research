"""Read-only hypothesis counts. A draft/audit pair records an attempt, never a proof."""
from pathlib import Path
import re
import sqlite3
import time

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools.astra_budget import PRIVATE


PLAN = Path(__file__).resolve().parents[1] / "docs/hypotheses.json"
GAPS = ("draft_failed", "audit_failed", "inadmissible", "held")
ROLES = ("thinker_draft", "thinker_audit", "research_draft", "research_audit")
ERRORS = (ImportError, OSError, ValueError, TypeError, KeyError, AttributeError,
          IndexError, OverflowError, RuntimeError, sqlite3.Error)
LOCAL_PATH = re.compile(
    r"://|(?:\.lab|docs|tools|proofs|dashboard|funding|[A-Za-z]:|~|\.\.)[/\\]|"
    r"[/\\](?:home|root|tmp|mnt|Users|var|etc|opt|workspace)[/\\]|lab\.db\b")


def _require(ok):
    if not ok:
        raise ValueError("unverified hypothesis data")


def _targets(values):
    _require(type(values) is list and all(type(v) is str and re.fullmatch(r"\w+(?:\.\w+)+", v)
                                          for v in values))
    return list(values)


def _library():
    from tools import theorem_library
    data = theorem_library.read(current=True)
    _require(data["state"] == "ready" and all(type(data[k]) is int and data[k] >= 0
                                               for k in ("works", "theorems")))
    library = []
    for entry in data["entries"]:
        # Only paths within the independently checked public release are linkable.
        _require(re.fullmatch(r"[a-z0-9_-]+/Main\.lean", entry["path"])
                 and entry["path"].split("/")[0] == entry["id"])
        library.append(dict(title=entry["title"], path=entry["path"], version=data["version"], targets=_targets(entry["targets"])))
    return dict(library=library, works=data["works"], verified=data["theorems"])


def _metadata(raw):
    data = parse(raw)
    name, x, y = data["name"], data["x"], data["y"]
    _require(type(x) is int and 1 <= x <= 100 and type(y) is int and y >= 1
             and re.fullmatch(fr"pursuit-x{x}-y{y}-[a-z0-9]+(?:-[a-z0-9]+)*", name)
             and type(data["items"]) is list and data["items"])
    steps, items = {}, []
    for entry in data["items"]:
        lane, questions = entry["id"], entry["steps"]
        limit = entry.get("y", y)
        _require(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", lane) and lane not in steps
                 and type(limit) is int and limit > 0
                 and type(questions) is list and len(questions) == limit
                 and all(type(q) is str and q.strip() for q in questions))
        steps[lane] = questions
        public = {k: entry[k] for k in ("title", "evidence", "next")}
        if public['next'] in questions:
            public['next'] = '检验判停条件。' + entry['stop']
        _require(all(type(v) is str and v.strip() for v in public.values()))
        items.append(dict(public, id=lane, state="未知", step=None, limit=limit,
                          rejected=None, skipped=None, targets=_targets(entry["targets"])))
    private = {q for group in steps.values() for q in group}
    _require(len(private) == sum(item["limit"] for item in items))
    for item in items:
        for key in ("title", "evidence", "next"):
            text = item[key]
            if PRIVATE.search(text) or LOCAL_PATH.search(text) or any(q in text for q in private):
                item[key] = "未知"
    return name, steps, dict(x=x, y=y, items=items)


def _bytes(path):
    _require(path.resolve() == path and path.is_file())
    return path.read_bytes()


def _check_order(study, steps):
    _require(tuple(q for group in steps.values() for q in group) == study.questions
             and tuple(lane for lane, group in steps.items() for _ in group) == study.lanes)


def _unsigned(pointer):
    try:
        pointer.lstat()
    except FileNotFoundError:
        # An old activation lock without its pointer is lost evidence.
        _require(not any((shift.LAB / "funding").glob("*/" + pointer.with_suffix(".lock").name)))
        return True
    return False


def _inventory(studies):
    """A marker associates a grant with the pool. It never establishes activity."""
    pool = shift.LAB / "hypothesis-pool"
    _require(pool.resolve() == pool)
    markers = {}
    try:
        entries = list(pool.iterdir())
    except FileNotFoundError:
        entries = []
    for path in entries:
        if not re.fullmatch(r"[0-9a-f]{64}", path.name):
            continue  # seat files can exist indefinitely, even without a worker
        pointer = _bytes(path).decode("ascii")
        _require(pointer in studies and pointer not in markers)
        markers[pointer] = path.name
    signed = {}
    for filename in studies:
        pointer = shift.LAB / filename
        if _unsigned(pointer):
            _require(filename not in markers)
            continue
        key = parse(_bytes(pointer))
        _require(re.fullmatch(r"[0-9a-f]{64}", key) and markers.get(filename, key) == key)
        signed[filename] = key, filename in markers
    _require(len({key for key, _ in signed.values()}) == len(signed))
    return signed


def _roles(study, report):
    """Use only the stages already checked against this signed window's receipts."""
    from tools.thinker_inbox import is_proposal

    roles = dict.fromkeys(ROLES, 0)
    role = "thinker" if is_proposal(study.name, study.context) else "research"
    for stage in ("draft", "audit"):
        count = report["stages"][stage]
        _require(type(count) is int and count >= 0)
        roles[role + "_" + stage] = count
    _require(sum(roles.values()) == report["active"])
    return roles


def _window(study, key, pooled, now, current=None):
    from tools import study_queue_status, study_receipts

    raw = _bytes(PLAN.parent / "study-batches" / (study.name + ".window"))
    name, steps, metadata = _metadata(raw)
    _require(name == study.name and (current is None or raw == current))
    _check_order(study, steps)
    # The signed manifest binds the complete frozen display metadata through
    # the digest in every admission gate, including those for reserve lanes.
    manifest, = (PLAN.parent / "study-registry").glob("*-" + study.manifest + ".json")
    record = _bytes(manifest)
    _require(digest(record) == study.manifest)
    gates = parse(record)["candidate"]["gates"]
    checkpoint = digest(raw)
    _require(len(gates) == len(study.questions)
             and all(checkpoint in g["evidence"].split() for g in gates))
    pointer = shift.LAB / study.pointer
    _require(parse(_bytes(pointer)) == key)
    report, rows = study_receipts.load_study(pointer, now=now)
    _require(rows and parse(_bytes(pointer)) == key)
    window = parse(raw)
    mode = window.get("review_mode")
    final = mode == "final"
    _require(mode in (None, "final") and mode == report.get("review_mode")
             and final == getattr(study, "context", "").startswith("整链复审。")
             and (not final or window["context"] == study.context))
    buckets = study_queue_status._classify(study.questions, rows, report)
    groups = study_queue_status._group(study.lanes, buckets, rows=rows)
    # A signed order waits for a vacancy before it creates the pool marker.
    # An empty ledger certifies zero activity, never the presence of a worker.
    awaiting_first = (current is not None and report["state"] == "ready"
                      and not report["calls"] and all(b == "ready" for b in buckets))
    if not pooled and not awaiting_first and (report["active"] or report["state"] != "stopped"):
        # A legacy worker can share the capacity only after its final possible
        # launch. Every outstanding call must be a lane's last audit.
        terminal = study_queue_status.TERMINAL
        _require(all(b in terminal for group in groups.values() for b in group[:-1])
                 and all(group[-1] in (*terminal, "audit_active") for group in groups.values()))
    can_send = False
    if current is None and not report["active"]:
        # A live controller can be between calls or waiting for a shared seat.
        # An abandoned marker alone must not revive an earlier order.
        from tools import hypothesis_pool
        can_send = (pooled and report["state"] == "ready" and not report["held"]
                    and any(b in ("ready", "audit_ready") for b in buckets)
                    and hypothesis_pool._owner(hypothesis_pool.POOL / key))
        # A later grant can take the released seat before the independent
        # disposition arrives. Keep the older evidence visible until reviewed.
        if not can_send and not final:
            metadata["items"] = []
    # Keep or retire an order as a unit. Completed lanes still need their own
    # independent decisions while other lanes from that order are running.
    chains = {lane: [] for lane in groups}
    for lane, row in zip(study.lanes, rows, strict=True):
        chains[lane].append(row)
    counts = _counts(metadata, groups, report["state"], final=final, chains=chains)
    _require(counts["live"] == report["active"])
    counts["roles"] = _roles(study, report)
    if counts["items"]:
        from tools import hypothesis_cycle
        hypothesis_cycle.apply(name, steps, rows, counts, final=final)
        # apply removes already registered dispositions. Only an unreviewed
        # terminal audit failure remains available for reassignment.
        counts["replace_only"] = 0
        for item in counts["items"]:
            if item["state"] == "失败待复核":
                item["state"] = "复审失败待复核，仅可改派"
                counts["replace_only"] += 1
        if final and current is None and not report["active"] and not can_send and not counts["review"]:
            # Keep unresolved gaps out of the live roster and registration total.
            counts["inactive"] = [{k: item[k] for k in ("id", "state", *GAPS)}
                                  for item in counts["items"] if any(item[k] for k in GAPS)
                                  and item["state"] not in hypothesis_cycle.ACTIONS.values()]
            counts["items"] = []
    else:
        counts["decisions"] = 0
    return metadata, counts


def _active(stages):
    return "draft_active" in stages or "audit_active" in stages


def _registration(chain, final):
    """Use the same complete-chain test as hypothesis_verdict on the verified rows."""
    from tools import hypothesis_cycle as cycle

    if not chain:
        return None
    if final:
        complete = cycle.final_receipt(chain) is not None
    else:
        complete = all(cycle._received(row, stage) for row in chain for stage in ("draft", "audit"))
    if complete:
        return "pending"
    if cycle.failed_receipt(chain, final=final) is not None:
        return "replace_only"
    return None


def _counts(metadata, groups, state, *, final=False, chains=None):
    live = ready = review = replace_only = rounds = rejected = skipped = 0
    gaps = dict.fromkeys(GAPS, 0)
    items = []
    for item in metadata["items"]:
        stages = groups[item["id"]]
        chain = chains[item["id"]] if chains is not None else []
        if chains is not None:
            _require(len(chain) == len(stages) == item["limit"])
        eligible = _registration(chain, final)
        missing = dict(draft_failed=sum(r["draft_state"] == "failed" for r in chain),
                       audit_failed=sum(r["audit_state"] == "failed" for r in chain),
                       inadmissible=sum(r["audit_state"] == "inadmissible" for r in chain),
                       held=stages.count("held"))
        for field in GAPS:
            gaps[field] += missing[field]
        step = sum(stages.count(k) for k in ("done", "intermediate", "concluded", "cut_short"))
        asked = step + stages.count("audit_active") + stages.count("audit_ready")
        concluded = "concluded" in stages
        active = _active(stages)
        refused = stages.count("rejected")
        omitted = stages.count("skipped")
        waiting = all(s == "ready" for s in stages) and state != "stopped"
        live += active
        ready += waiting
        review += eligible is not None
        replace_only += eligible == "replace_only"
        rounds += asked
        rejected += refused
        skipped += omitted
        if refused:
            label = "单题拒绝，已隔离"
        elif final and "audit_active" in stages:
            label = "在途，独立复审中"
        elif active:
            label = "在途，前步初稿缺件" if missing["draft_failed"] else "在途"
        elif missing["held"]:
            label = "未结"
        elif eligible == "replace_only":
            label = "失败待复核"
        elif eligible == "pending":
            label = "待复核"
        elif missing["draft_failed"]:
            label = "初稿缺件"
        elif missing["inadmissible"]:
            label = "复审输入不合格"
        elif missing["audit_failed"] or "cut_short" in stages or "failed" in stages:
            label = "复审缺件"
        elif concluded or step == item["limit"]:
            label = "稿审缺件"
        elif waiting:
            label = "候补，待签批" if state == "pending" else "候补"
        elif state == "stopped":
            label = "已暂停"
        else:
            label = "待复审" if "audit_ready" in stages else "待续"
        items.append(dict(item, step=asked, state=label, rejected=refused, skipped=omitted, **missing))
    _require(live <= metadata["x"])
    return dict(live=live, vacant=metadata["x"] - live, ready=ready, review=review,
                rounds=rounds, rejected=rejected, skipped=skipped, items=items,
                replace_only=replace_only, inactive=[], **gaps)


def _pool(raw, name, steps, metadata):
    from tools import separation_agenda
    studies = {s.pointer: s for s in separation_agenda.REGISTERED if s.name.startswith("pursuit-")}
    signed = _inventory(studies)
    pointer = f"separation-{name}.json"
    now = time.time()
    if pointer in signed:
        _, result = _window(studies[pointer], *signed[pointer], now, current=encode(parse(raw)))
    else:
        # An unsigned plan may be visible before admission. Never infer sends.
        _require(_unsigned(shift.LAB / pointer))
        if pointer in studies:
            _check_order(studies[pointer], steps)
        result = _counts(metadata, {k: ["ready"] * len(v) for k, v in steps.items()}, "pending")
        result["decisions"] = 0
        result["roles"] = dict.fromkeys(ROLES, 0)
    for filename, grant in signed.items():
        if filename == pointer:
            continue
        older, extra = _window(studies[filename], *grant, now)
        result["inactive"].extend(extra["inactive"])
        if not extra["items"]:
            continue
        _require(older["x"] == metadata["x"])
        result["items"].extend(extra["items"])
        for role in ROLES:
            result["roles"][role] += extra["roles"][role]
        for field in ("live", "ready", "rounds", "review", "decisions", "rejected", "skipped",
                      "replace_only", *GAPS):
            result[field] += extra[field]
    _require(sum(result["roles"].values()) == result["live"] <= metadata["x"]
             and _inventory(studies) == signed and _bytes(PLAN) == raw)
    if not signed:
        result["roles"] = dict.fromkeys(ROLES)
    result["vacant"] = metadata["x"] - result["live"]
    return result


def shared_usage(batch, now):
    """Capacity for the current order and other controllers with live pool locks."""
    if not batch or not batch.get('study') or not batch.get('independent'):
        return None
    from tools import hypothesis_pool as pool, separation_status as status
    try:
        pointer = status._pointer()
        if pointer is None or not pointer.name.startswith('separation-pursuit-'):
            return None
        key = status._read(pointer)
        _, plan, _ = status._approval(pointer, key, now)
        limit = plan['parallel']
        _require(len(plan['questions']) == batch['total'] and limit == batch['workers'])
        live = batch['active']
        studies = {s.pointer: s for s in status.grant.agenda.REGISTERED if s.name.startswith('pursuit-')}
        signed = _inventory(studies)
        _require(signed[pointer.name][0] == key)
        for filename, (other, marked) in signed.items():
            if other == key or not marked:
                continue
            marker = pool.POOL / other
            owner = pool._owner(marker)
            if owner is None:
                continue
            # A lock only identifies a controller to inspect. Count actual sends.
            prior = status._report(shift.LAB / filename, other, now)
            _require(prior['workers'] == limit and pool._owner(marker) == owner)
            live += prior['active']
        _require(live <= limit and _inventory(studies) == signed and status._pointer() == pointer)
        return dict(x=limit, live=live, vacant=limit-live)
    except ERRORS:
        return {}


def read():
    """Return only display fields. Unknown counts stay null if either source fails."""
    result = dict(x=None, y=None, live=None, vacant=None, ready=None, review=None, roles=dict.fromkeys(ROLES),
                  rejected=None, skipped=None, replace_only=None, inactive=[], **dict.fromkeys(GAPS),
                  decisions=None, verified=None, works=None, rounds=None, items=[], library=[])
    try:
        policy = parse(PLAN.with_name('hypothesis-policy.json').read_bytes())
        if all(type(policy[k]) is int and policy[k]>0 for k in ('x','y')) and policy['x']<=100:
            result['policy'] = {k:policy[k] for k in ('x','y')}
            if policy.get('review_mode') == 'final' and policy.get('deep_y') == 8:
                result['policy'].update(deep_y=8, review_mode='final')
    except ERRORS:
        pass
    try:
        result.update(_library())
    except ERRORS:
        pass
    try:
        raw = _bytes(PLAN)
        name, steps, metadata = _metadata(raw)
        result.update(metadata)
        try:
            counts = _pool(raw, name, steps, metadata)
        except ERRORS:
            # A receipt can settle while several ledgers are being read.
            counts = _pool(raw, name, steps, metadata)
        result.update(counts)
    except ERRORS:
        pass
    return result
