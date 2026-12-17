"""Read-only timing of signed studies. Model audit receipts are not acceptance."""
from copy import deepcopy
from datetime import datetime
import math
import re
import subprocess

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import separation_agenda as agenda, separation_status as status
from tools.capacity_review import terminal_count, valid_question_counts

TTL = 60
_finished = {}
_boundaries = {}


def _seconds(start, end):
    if start is not None and end is not None and start <= end:
        return round((end - start) * 1000) / 1000
    return None


def _time(value):
    return type(value) in (int, float) and 0 <= value < 253402300800


def _union(spans):
    result = []
    for start, stop in sorted(spans):
        if start >= stop:
            continue
        if result and result[-1][1] >= start:
            result[-1] = result[-1][0], max(stop, result[-1][1])
        else:
            result.append((start, stop))
    return result


def _decisions(study, key, end, approved, now):
    """Only dispositions bound to this order's complete receipt chains supply clocks."""
    from tools import hypothesis_cycle as cycle, hypothesis_review_queue as queue, study_receipts

    steps, final = queue._window(study)
    pointer = shift.LAB / study.pointer
    report, rows = study_receipts.load_study(pointer, now=now)
    status._require(status._read(pointer) == key and report["at"] == end
                    and (report.get("review_mode") == "final") == final
                    and tuple(r["question"] for r in rows) == study.questions)
    by_question = {r["question"]: r for r in rows}
    signed = cycle.records(study.name, steps, by_question, final=final, include_failed=True)
    calls = {c["id"]: c for c in report["calls"]}
    status._require(len(calls) == len(report["calls"]))
    stamps = []
    for lane, decision in signed.items():
        at = decision.get("at")
        if not _time(at) or not end <= at <= approved:
            continue
        chain = [by_question[q] for q in steps[lane]]
        failed = cycle.failed_receipt(chain, final=final)
        terminal = failed or (cycle.final_receipt(chain) if final else chain[-1])
        # The terminal question can be the very first one, followed by skipped steps.
        status._require(terminal is not None)
        queue._received_at(calls, key, terminal["question"], "audit", end,
                           expected="failed" if failed else "success")
        stamps.append(at)
    return (min(stamps), max(stamps)) if stamps else None


def _handoff(study, prior, key, end, approved, first):
    """Match the local handoff journal to the approved intake. Never use file mtimes."""
    match = re.fullmatch(r"pursuit-x([1-9]\d*)-y([1-9]\d*)-([a-z0-9-]+)", study.name)
    status._require(match and re.fullmatch("[0-9a-f]{64}", study.manifest))
    path, = agenda.REGISTRY.glob("*-" + study.manifest + ".json")
    raw = path.read_bytes()
    status._require(path.resolve() == path and digest(raw) == study.manifest)
    record = parse(raw)
    check = record["preflight"]
    status._require(check["ok"] is True and check["preflight_only"] is True
                    and check["cap_nusd"] == study.cap and record["candidate"]["study"]["name"] == study.name
                    and check["candidate_sha256"] == digest(encode(record["candidate"])))
    intake = digest(encode({k: v for k, v in record.items() if k != "files"}))
    x, y, suffix = match.groups()
    unit = "math-research-pursuit-" + suffix + ".service"
    command = ["journalctl", "--user", "-u", unit, "--no-pager", "--output=json", "--lines=4",
               "--output-fields=MESSAGE,_COMM,USER_UNIT,_SYSTEMD_USER_UNIT,_SYSTEMD_INVOCATION_ID",
               "--grep=^(Started math-research-pursuit-|registered |activated )",
               f"--since=@{math.floor(end)}", f"--until=@{math.ceil(first)}"]
    output = subprocess.run(command, capture_output=True, timeout=1, check=True)
    status._require(not output.stderr and len(output.stdout) < 65536)
    entries = sorted((parse(line) for line in output.stdout.splitlines()),
                     key=lambda entry: int(entry["__REALTIME_TIMESTAMP"]))
    started, registered, activated = entries
    begin, logged, activation = (int(r["__REALTIME_TIMESTAMP"]) / 1e6 for r in entries)
    status._require(len({r["_BOOT_ID"] for r in entries}) == 1
                    and started["_COMM"] == "systemd" and started["USER_UNIT"] == unit
                    and all(r["_COMM"] == "python3" and r["_SYSTEMD_USER_UNIT"] == unit
                            for r in (registered, activated))
                    and registered["_SYSTEMD_INVOCATION_ID"] == activated["_SYSTEMD_INVOCATION_ID"]
                    and re.fullmatch("[a-f0-9]{32}", registered["_SYSTEMD_INVOCATION_ID"]))
    prefix = (f"Started {unit} - [systemd-run] /usr/bin/python3 -B -u -m tools.hypothesis_handoff "
              f"--prior {prior} --name {study.name} --review ")
    suffix = f" --intake {intake} --cap {study.cap}."
    status._require(re.fullmatch(re.escape(prefix) + "[a-f0-9]{64}" + re.escape(suffix), started["MESSAGE"])
                    and activated["MESSAGE"] == f"activated {key[:12]} {x} {y}")
    tag, manifest, stamp = registered["MESSAGE"].split()
    dt = datetime.fromisoformat(stamp)
    status._require(tag == "registered" and manifest == path.name and dt.tzinfo is not None
                    and end <= begin <= dt.timestamp() <= logged <= approved <= activation <= first)
    return begin, dt.timestamp()


def _approval_marks(older, newer, end, approved, first, now):
    """Keep only millisecond offsets. Review and service clocks fail independently."""
    if not all(getattr(s, "manifest", None) for s in (older, newer)):
        return {}
    paths = [shift.LAB / s.pointer for s in (older, newer)]
    prior, key = (status._read(p) for p in paths)
    cache_key = (prior, key, end, approved, first)
    cached = _boundaries.get(cache_key)
    if cached and 0 <= now - cached[0] < TTL:
        return cached[1].copy()
    marks = {}
    for names, fn, args in (
            (("first_decision", "last_decision"), _decisions, (older, prior, end, approved, now)),
            (("handoff", "registered"), _handoff, (newer, prior, key, end, approved, first))):
        try:
            clocks = fn(*args)
            if clocks:
                marks.update({name: round((t - end) * 1000) for name, t in zip(names, clocks, strict=True)})
        except (*status.analysis_status.ERRORS, subprocess.SubprocessError):
            continue
    status._require([status._read(p) for p in paths] == [prior, key])
    _boundaries[cache_key] = now, marks.copy()
    return marks


def _timing(data, first, end):
    """Partition the batch by active stages, never by adding request durations."""
    calls = data.get("calls")
    # Intermediate answers are already in drafts. A rejection has a measured
    # span, while skipped steps have neither a call nor an audit duration.
    rejected = data.get("rejected", 0)
    if not (first is not None and end is not None and isinstance(calls, list) and calls
            and len(calls) == data["drafts"] + data["reviews"] + data["failed"] + rejected):
        return None
    stages = (status.STAGES["draft"], status.STAGES["audit"])
    events, successes, audits, endings = [], [0, 0], [], []
    for call in calls:
        if not isinstance(call, dict) or call.get("confirmed_span") is not True:
            return None
        start, finish = call.get("start"), call.get("end")
        if not (_time(start) and _time(finish) and first <= start <= finish <= end
                and call.get("state") in ("success", "failed", "rejected") and call.get("stage") in stages):
            return None
        stage = stages.index(call["stage"])
        if call["state"] == "success":
            successes[stage] += 1
            if stage == 1:
                audits.append(finish)
        elif call["state"] == "rejected":
            rejected -= 1
        events.extend(((start, stage, 1), (finish, stage, -1)))
        if start < finish:
            endings.append((finish, start, call["state"] == "failed"))
    events.sort()
    if rejected or events[0][0] != first or successes != [data["drafts"], data["reviews"]]:
        return None

    # Round boundary offsets once so the four durations add to elapsed_s
    # exactly at millisecond precision. Uncovered time has no inferred cause.
    active, spans, prior = [0, 0], [0, 0, 0, 0], 0
    for stamp, stage, delta in events:
        current = round((stamp - first) * 1000)
        mask = bool(active[0]) + 2 * bool(active[1])
        spans[mask] += current - prior
        active[stage] += delta
        prior = current
    spans[0] += round((end - first) * 1000) - prior
    # Only the final call's uninterrupted exclusive portion qualifies.
    # A gap before it started or reconciliation after its end is not work.
    solo_tail = solo_failed = None
    endings.sort()
    if len(endings) >= 2 and endings[-2][0] < endings[-1][0] == end:
        _, start, solo_failed = endings[-1]
        solo_tail = _seconds(max(start, endings[-2][0]), end)
    return dict(draft_only_s=spans[1] / 1000, audit_only_s=spans[2] / 1000,
                overlap_s=spans[3] / 1000, uncovered_s=spans[0] / 1000,
                tail_s=_seconds(min(audits, default=None), end),
                solo_tail_s=solo_tail, solo_failed=solo_failed)


def _study(study, now, *, coverage=None):
    pointer = shift.LAB / study.pointer
    key = status._read(pointer)
    cached = _finished.get(pointer)
    if cached and cached[0] == key and 0 <= now - cached[1] < TTL:
        if coverage is not None:
            coverage.extend(cached[3])
        return cached[2]

    _, plan, receipt = status._approval(pointer, key, now)
    data = status._report(pointer, key, now, cadence=True)
    status._require(status._read(pointer) == key and valid_question_counts(data))
    approved, first = receipt.get("time"), data["first_sent"]
    if not (_time(approved) and _time(first) and _time(data["at"]) and approved <= first <= data["at"] <= now):
        approved = first = None
    # A paused or expired grant may still have live calls or unissued work.
    rejected, skipped = data.get("rejected", 0), data.get("skipped", 0)
    closed = (data["state"] in ("done", "stopped") and not data["active"] and not data["held"]
              and terminal_count(data) == data["total"])
    timing = _timing(data, first, data["at"]) if closed else None
    if closed and not timing:
        approved = first = None
    end = data["at"] if timing else None
    latency = data["latency"]
    pair_ms = latency.get("pair", {}).get("median_ms")
    row = dict(title=study.title, total=data["total"], drafts=data["drafts"],
               reviews=data["reviews"], failed=data["failed"], peak=data["peak"],
               elapsed_s=_seconds(first, end), gap_s=None, preapproval_s=None,
               pair_median_s=pair_ms / 1000 if pair_ms is not None else None,
               handoff_ms=latency.get("handoff", {}).get("median_ms"),
               approval_to_start_s=_seconds(approved, first))
    if rejected or skipped:
        row.update(rejected=rejected, skipped=skipped)
    if data.get("review_mode") == "final" or any(data.get(k) for k in ("early_finished", "intermediate", "cut_short")):
        row.update(early_finished=data.get("early_finished", 0), intermediate=data.get("intermediate", 0),
                   cut_short=data.get("cut_short", 0), inadmissible=data.get("inadmissible", 0))
    if timing:
        row["timing"] = timing
    reviewed = (plan or {}).get("proof_scope", {}).get("reviewed_at")
    result = (approved, first, end, row, reviewed)
    spans = _union((c["start"], c["end"]) for c in data.get("calls", ())
                   if isinstance(c, dict) and c.get("confirmed_span") is True
                   and _time(c.get("start")) and _time(c.get("end")) and c["end"] <= now)
    if coverage is not None:
        coverage.extend(spans)
    if timing:
        # Re-read the pointer on every request. Other historical evidence is
        # revalidated within one minute. Never cache calls, text or open trials.
        _finished[pointer] = (key, now, result, spans)
    return result


def summary(now):
    """Return four recent studies and use at most one older neighbour for the last gap."""
    if not _time(now):
        return dict(at=None, recent=[])
    recent, coverage, gaps = [], [], []
    newer = newer_approval = newer_start = newer_review = None
    try:
        cuts = {v["at"] for v in status.funding.read(status.mission.PROOF)["reviews"]}
    except status.analysis_status.ERRORS:
        cuts = set()
    for study in reversed(agenda.STUDIES):
        try:
            approved, first, end, row, reviewed = _study(study, now, coverage=coverage)
        except status.analysis_status.ERRORS:
            newer_approval = newer_start = None  # Missing or invalid evidence breaks adjacency.
            if len(recent) == 4:
                break
            continue
        if newer_start is not None and first is not None:
            recent[-1]["gap_s"] = _seconds(end, newer_start)
            recent[-1]["preapproval_s"] = _seconds(end, newer_approval)
            # It is a time boundary, not evidence of continuous review work.
            if end is not None and isinstance(newer_review, str) and newer_review in cuts:
                try:
                    cut = datetime.fromisoformat(newer_review)
                    if cut.tzinfo and end <= cut.timestamp() <= newer_approval:
                        recent[-1]["to_review_s"] = _seconds(end, cut.timestamp())
                except (ValueError, OSError, OverflowError):
                    pass
            if recent[-1]["preapproval_s"] is not None and "timing" in recent[-1]:
                gaps.append((recent[-1], end, newer_approval))
                if "to_review_s" not in recent[-1]:
                    try:
                        marks = _approval_marks(study, newer, end, newer_approval, newer_start, now)
                        if marks:
                            recent[-1]["approval_marks_ms"] = marks
                    except status.analysis_status.ERRORS:
                        pass
        if len(recent) == 4:
            break
        recent.append(deepcopy(row))
        newer, newer_approval, newer_start, newer_review = study, approved, first, reviewed
    # An adjacent pair can have a gap while a third order still has calls.
    # This is a lower bound over confirmed intervals in the observed orders.
    for row, start, stop in gaps:
        overlap = _union((max(start, a), min(stop, b)) for a, b in coverage)
        if overlap:
            row["other_busy_s"] = round(sum(b - a for a, b in overlap), 3)
    return dict(at=now, recent=recent)
