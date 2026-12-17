"""Read-only topology projection. Never serialize raw records or dynamic labels."""
from functools import lru_cache
import json
import math
import time

import backup
import cloud_office
import funding
from tools import institute_patrol as patrol
from lab import shift
from lab.store import digest, encode
from tools import astra_check, literature_watch, reference_desk, review_integrity, strong_office, watch_status

ERRORS = review_integrity.ERRORS + (ImportError,)
FLOW = ("available paired missing held failed awaiting_resolution returned agreed restored "
        "recent_paired recent_returned")
METRICS = ("cpu vm_queue parallel api_p50 api_p95 review_p50 handoff_p50 cycles "
           "timed_pairs created_together overlap_pairs truncation_mentions extra_p50")
ROLES = strong_office.SLOTS


def _read(fn, *args):
    try:
        value = fn(*args)
        return value if isinstance(value, dict) else {}
    except ERRORS:
        return {}


def _number(n):
    if type(n) in (int, float) and 0 <= n <= 1e12 and math.isfinite(n):
        return n


def _fields(data, names):
    if not isinstance(data, dict):
        data = {}
    return {name: _number(data.get(name)) for name in names.split()}


def _time(value, now):
    at = _number(value)
    return at if at and at <= now + 5 else None


def _clock(at):
    return strong_office.clock(at) if at and at < 253402300800 else ""


def _revision(path):
    if path.is_symlink():
        raise ValueError("unexpected link")
    st = path.stat()
    return st.st_ino, st.st_mtime_ns, st.st_size


@lru_cache(maxsize=4)
def _covered(path, revision):
    # Multi-megabyte inventories are atomically replaced. Cache only the timestamp.
    row = json.loads(path.read_bytes())
    if path.name == "confirmed.json":
        row = backup.latest_confirmed(row)
    return _number(backup.covered_at(row))


def _backup(now, remote):
    path = backup.STATE / ("confirmed.json" if remote else "local.json")
    errors = ("sync.error", "drill.error") if remote else ("capture.error",)
    try:
        at = _covered(path, _revision(path))
    except ERRORS:
        at = None
    age = int(now - at) if at and at <= now else None
    state = ("异常" if any((backup.STATE / f).exists() for f in errors) else
             "无回报" if age is None else "正常" if age < 300 else "延迟" if age < 600 else "异常")
    return dict(state=state, age=age, at=at if age is not None else None)


@lru_cache(maxsize=2)
def _archive(path, revision):
    # The archive changes on deliveries only. Its age is not a heartbeat.
    data = funding.read(path)
    drafts = strong_office.receipts(data)
    analyzed = {r["id"] for r in data["inbox"] if r["kind"] == "task"
                and r["state"] == "analyzed" and str(r.get("reply") or "").strip()}
    return dict(archive_at=_number(data["at"]), analyzed=len(analyzed),
                drafts=len(drafts), reviewed=sum(bool(d["check"]) for d in drafts.values()))


def _vm(now, counts):
    vm = dict(online=False, at=None, expires=None, inbox=0, research=0, qc=0, queued=None,
              waiting=None, oldest=None, archive_at=None, analyzed=None, drafts=None, reviewed=None)
    try:
        folder, _, lease = cloud_office.lease(shift.LAB / "cloud-trial")
        vm["expires"] = _number(lease["expires"])
        vm["retired"] = (folder / "retired-qwen.json").exists()
        mirror = _read(funding.read, folder / "mirror.json")
        at = vm["at"] = _time(mirror.get("at"), now)
        if (not vm["retired"] and at and lease["state"] == "running" and lease.get("instance_id")
                and lease["started"] <= at and now - at <= 35 and now < lease["expires"]):
            pool = mirror.get("pool") or {}
            if not counts:
                counts = _read(watch_status.office_counts, now)
            vm.update(online=True, **_fields(counts, "inbox research waiting oldest"))
            vm["qc"] = _number(counts.get("qc", 0))
            from tools import quality_status
            vm["quality"] = quality_status.measure(mirror.get("sessions", []), lease["started"], at)
            if pool.get("slots") == 10:
                vm["queued"] = _number(pool.get("queued"))
        path = folder / "archive.json"
        archive = _archive(path, _revision(path))
        if lease["started"] <= archive["archive_at"] <= min(now + 5, lease["expires"]):
            vm.update(archive)
    except ERRORS:
        pass
    return vm


def _watch(now, snapshot):
    data = _read(watch_status.report, snapshot)
    guard = _read(watch_status.load, "guard.json")
    refs = _read(reference_desk.read)
    now = max(now, time.time())
    at = _time(guard.get("at"), now)
    scanned = _time(refs.get("at"), now)
    recent = bool(scanned and 0 <= now - scanned < 2400)
    feeds = refs.get("sources")
    feeds = feeds if isinstance(feeds, list) else []
    sources = []
    for name in literature_watch.SOURCES:
        row = next((r for r in feeds if isinstance(r, dict) and r.get("name") == name), None)
        if row:
            last_ok = _time(row.get("last_ok", scanned), now)
            sources.append(dict(name=name, count=_number(row.get("count")),
                                ok=bool(recent and row.get("state") == "ok" and last_ok
                                        and 0 <= now-last_ok < 2400)))
    alerts = data.get("alerts")
    return dict(at=at, checked=_clock(at), online=bool(at and 0 <= now-at <= 150),
                checks=_number(guard.get("checks")), alert_count=len(alerts) if isinstance(alerts, list) else None,
                discovery_at=_clock(scanned), discovery_ts=scanned, sources=sources,
                discovery_online=any(s["ok"] for s in sources),
                vm=_vm(now, data.get("vm")), flow=_fields(data.get("flow"), FLOW),
                **_fields(refs, "total fresh matches"), **_fields(data, "added average utilization peak overlap"))


def _strong(now, raw=None):
    if raw is None:
        raw = _read(watch_status.load, "strong.json")
    data = _read(strong_office.status, raw)
    state = data.get("state")
    if state not in ("在线", "已停派", "已到期", "回报过期"):
        state = "无回报"
    # A heartbeat can be replaced after the HTTP request has begun.
    now = max(now, time.time())
    at = _time(raw.get("at"), now)
    try:
        key, _, plan = strong_office.grant()
        end = _number(plan["expires"])
        if not end or raw.get("key") != key:
            raise ValueError
        if now >= end:
            state = "已到期"
        elif state == "在线" and not (at and plan["start"] <= at <= now and now-at < 60):
            state = "回报过期"
    except ERRORS:
        at, end, state = None, None, "无回报"
    online = state == "在线"
    # A stop blocks new work. An already registered call can still be in flight.
    live = online or (state == "已停派" and at is not None and plan["start"] <= at <= now and now-at < 60)
    rows = data.get("roles")
    rows = rows if isinstance(rows, list) else []
    roles = []
    for name, slots in ROLES.items():
        role = next((r for r in rows if isinstance(r, dict) and r.get("name") == name), {})
        roles.append(dict(name=name, slots=slots, active=_number(role.get("active")) if live else 0,
                          completed=_number(role.get("completed"))))
    return dict(model="Gemini 4 Carbon", effort="高", retired=data.get("retired") is True, state=state, online=online, live=live,
                at=at, last_check=_clock(at), until=_clock(end), expires=end,
                active=_number(data.get("active")) if live else 0,
                standby=_number(data.get("standby")) if online else 0,
                roles=roles, capacity=sum(ROLES.values()), metrics=_fields(data.get("metrics"), METRICS),
                **_fields(data, "completed failed held queued disputes spent reserved cap"))


def _review(now):
    # Project the stored two-minute rollup directly. No monitoring endpoint
    # or review process should be started as a side effect of loading the page.
    record = _read(watch_status.load, "organization.json")
    latest = record.get("latest")
    latest = latest if isinstance(latest, dict) else {}
    at = _time(record.get("at"), now)
    checks = latest.get("integrity")
    control = checks.get("astra_control") if isinstance(checks, dict) else None
    delivery = latest.get("delivery")
    delivery = delivery if isinstance(delivery, dict) else {}
    return dict(at=_clock(at), timestamp=at, online=bool(at and now-at <= patrol.FRESH_FOR),
                patrol=_read(patrol.project, record) or None,
                rounds=_number(record.get("rounds")),
                integrity=dict(**_fields(checks, "total verified original"),
                               astra_control=control if type(control) is bool else None),
                delivery={k: _fields(delivery.get(k), "n duration queue total busy_per_item")
                          for k in ("before", "after")})


def _astra(now):
    # Only the one-shot, fixed process controls. Do not infer a live request
    # from a previous API batch, a status string or an unanswered reservation.
    total = len(astra_check.CASES)
    missing = dict(state="无回报", at=None, active=0, total=total, completed=None, passed=None, held=None)
    try:
        pointer = shift.LAB / astra_check.POINTER
        if pointer.is_symlink():
            return missing
        key = funding.read(pointer)
        folder, plan = funding.load(shift.LAB / "funding", key)
        receipt = funding.read(folder / "decision.json")
        if not (receipt["key"] == key and receipt["state"] == "approved"
                and receipt["cap"] == plan["cap"] == astra_check.CAP
                and receipt["expires"] == plan["expires"]
                and plan["questions"] == [q for _, q in astra_check.CASES]):
            return missing
        root = folder / "trial"
        at = _time(receipt["time"], now)
        completed = passed = active = held = failed = 0
        with review_integrity._ledger(root) as db:
            claim = db.execute("SELECT spec FROM claims WHERE id=? AND current=1", (astra_check.LABEL,)).fetchone()
            if not claim or claim[0] != digest(encode(receipt)):
                return missing
            for index, (_, question) in enumerate(astra_check.CASES):
                op = digest(encode([key, index]))
                row = db.execute("""SELECT m.cost,m.settled,m.result,w.expiry FROM model_calls m
                                     LEFT JOIN workflow w ON w.lease=m.id WHERE m.id=?""", (op,)).fetchone()
                if not row:
                    continue
                cost, settled, result, expiry = row
                at = max(at or 0, _time(settled, now) or 0) or None
                if cost is None:
                    live = bool(not result and expiry and now < min(expiry, plan["expires"]))
                    active += int(live)
                    held += int(not live)
                    continue
                body = json.loads(astra_check.api._body(astra_check.PROMPT, dict(control=question)))
                body.update(max_output_tokens=astra_check.RATE.max_tokens, reasoning={"effort": "medium"})
                proof = digest(encode(dict(digest=digest(encode(body)))))
                try:
                    answer = review_integrity._answer(db, root, op, {proof}, astra_check.RATE.model)
                    passed += int(answer.get("supported") is astra_check.EXPECTED[index])
                    completed += 1
                except ERRORS:
                    failed += 1
        state = ("已完成" if completed == total else "执行中" if active else "待核验" if held or failed
                 else "已到期" if now >= plan["expires"] else "已停派" if completed else "待启动")
        return dict(state=state, at=at, active=active, total=total, completed=completed,
                    passed=passed, held=held)
    except ERRORS:
        return missing


def standby():
    """An active lease alone cannot distinguish an empty queue from a lost heartbeat."""
    vm = _vm(time.time(), None)
    if not vm["online"] or any(vm[k] != 0 for k in ("inbox", "research", "qc", "waiting", "queued")):
        return None
    result = dict(at=vm["at"], empty=True)
    state = _read(watch_status.load, "strong.json")
    try:
        key, _, plan = strong_office.grant()
        now = time.time()
        if (key == state["key"] and plan["start"] <= state["at"] <= now < plan["expires"]
                and now - state["at"] < 60):
            flow = watch_status.review_flow(state)
            result.update(_fields(flow, "available paired returned missing awaiting_resolution"))
    except ERRORS:
        pass
    return result


def report():
    # Read private job data once per response, never cache it across requests.
    snapshot = _read(watch_status.load, "strong.json")
    now = time.time()
    return dict(watch=_watch(now, snapshot), strong=_strong(now, snapshot), review=_review(now), astra=_astra(now),
                backup=dict(local=_backup(now, False), cloud=_backup(now, True)), at=time.time())
