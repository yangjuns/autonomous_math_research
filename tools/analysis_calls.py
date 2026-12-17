"""Allowlisted provider telemetry, separate from model replies and verified billing."""
import math
import funding

EVENTS = {"sent","headers","connecting","response.created","response.in_progress","response.completed",
          "data","response.incomplete","response.failed","error","connection_or_protocol_error","timeout","json"}


def add(calls, limits, folder, row, stage, index, refill, state, now):
    child = stage != "propose"
    number = index if refill or not child else index // 4
    seat = number % 30 + 1
    generation = number // 30 + 2 if refill else 1
    tag = f"P{seat:02}-R{generation}"
    if child:
        tag += f"-{stage[0].upper()}{1 if refill else index%4+1}"
    start, end = row["start"], row["settled"]
    entry = dict(id=tag, stage=stage, seat=seat, round=generation, state=state,
                 start=start,end=end,status=None,event="unobserved",last=None,
                 headers_ms=None, first_event_ms=None)
    calls.append(entry)
    if not refill and stage in ("propose","derive","verify"):
        if state=="held" and end is not None and end-start >= 899:
            entry["event"]="timeout"
        return
    try:
        path=folder/"timing"/row["id"]
        if path.is_symlink() or path.resolve()!=path or path.stat().st_size>2048:
            return
        metrics=funding.read(path)
        def number(key,cap=10**15):
            n=metrics.get(key)
            return n if type(n) is int and 0<=n<=cap else None
        sent=metrics["at"]
        last=sent + number("ms", 1000000)/1000
        if (not math.isfinite(sent) or not start<=sent<=last<=min(now+1,(end or now)+1)
                or metrics["state"] not in EVENTS):
            return
        entry.update(event=metrics["state"],status=number("status",599),last=last,
                     headers_ms=number("headers_ms",1000000), first_event_ms=number("first_event_ms",1000000))
        if entry["headers_ms"] is not None:
            at=sent+entry["headers_ms"]/1000
            if at > limits.get("at",0) and number("limit-requests") and number("limit-tokens"):
                limits.update(at=at,requests=number("limit-requests"),tokens=number("limit-tokens"),
                              requests_remaining=number("remaining-requests"),tokens_remaining=number("remaining-tokens"))
    except (ValueError,TypeError,KeyError,OSError,AttributeError,OverflowError):
        return
