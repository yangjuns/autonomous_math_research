"""Bounded Responses SSE client. Persist only timings, numeric limits and lifecycle labels."""
import http.client
import re
import time

import funding
from lab.providers import HTTPStatusError, parse
from lab.store import encode
from tools import astra_budget as api, growth_study as study

RATE = study.RATE
EVENTS = frozenset(("response.created", "response.in_progress", "response.completed",
                    "response.failed", "response.incomplete", "error"))
LIMITS = ("limit-requests", "remaining-requests", "limit-tokens", "remaining-tokens")


def read_stream(response, mark, start):
    size = 0
    last = start
    while time.monotonic() - start < RATE.timeout:
        line = response.readline(1024*1024 + 1)
        size += len(line)
        if not line or len(line) > 1024*1024 or size > 8*1024*1024:
            raise ValueError("missing terminal response")
        if not line.startswith(b"data:"):
            continue
        obj = parse(line[5:].strip())
        kind = obj.get("type")
        if kind in EVENTS:
            mark(kind)
            if kind in ("response.completed","response.incomplete","response.failed"):
                return obj["response"]
            if kind == "error":
                raise ValueError("stream error")
        elif time.monotonic()-last > 10:
            mark("data")
            last = time.monotonic()
    raise TimeoutError()


def _post(body, secret, folder, op):
    if not api.ID.fullmatch(op) or parse(body).get("stream") is not True:
        raise ValueError("invalid stream")
    base = folder/"timing"
    base.mkdir(mode=0o700,exist_ok=True)
    start = time.monotonic()
    metrics = dict(at=time.time())
    def mark(event):
        metrics["state"] = event
        metrics["ms"] = int((time.monotonic()-start)*1000)
        if event in EVENTS:
            metrics.setdefault("first_event_ms",metrics["ms"])
        try:
            funding.save(base/op,metrics)
        except OSError:
            pass
    conn = http.client.HTTPSConnection(api.HOST,timeout=RATE.timeout)
    try:
        mark("connecting")
        conn.request("POST",api.PATH,body,{"Authorization":"Bearer "+secret,"Content-Type":"application/json"})
        mark("sent")
        r = conn.getresponse()
        metrics.update(status=r.status,headers_ms=int((time.monotonic()-start)*1000))
        for name in LIMITS:
            value = r.getheader("x-ratelimit-"+name)
            if value and re.fullmatch("[0-9]{1,15}",value):
                metrics[name] = int(value)
        mark("headers")
        if r.status != 200:
            raise api._http_error(r)
        if "text/event-stream" in (r.getheader("Content-Type") or ""):
            return read_stream(r,mark,start)
        raw = r.read(2**20+1)
        if len(raw) > 2**20:
            raise ValueError("oversize")
        mark("json")
        return parse(raw)
    except TimeoutError:
        mark("timeout")
        raise
    except (OSError,http.client.HTTPException,ValueError):
        mark("connection_or_protocol_error")
        raise
    finally:
        conn.close()


def _request(body, secret, folder, op):
    try:
        data = _post(body, secret, folder, op)
        usage = api._usage(data)
        if usage["input_tokens"] > RATE.input_limit or usage["cost_nusd"] > RATE.bound:
            raise ValueError("outside authorized limits")
    except HTTPStatusError as exc:
        result = dict(error="http", http_status=exc.status)
        if getattr(exc, "code", None) in api.ERROR_CODES:
            result["error_code"] = exc.code
        if getattr(exc, "param", None) in api.ERROR_PARAMS:
            result["param"] = exc.param
        return result, None, True
    except (OSError, http.client.HTTPException, KeyError, AttributeError, TypeError, ValueError, RecursionError):
        return dict(error="unverified response"), None, True
    result = dict(model=data["model"], usage=usage)
    try:
        message, = [item for item in data["output"] if item["type"] != "reasoning"]
        part, = message["content"]
        if (data["status"] != "completed" or data.get("error") or message["type"] != "message"
                or message["role"] != "assistant" or message["status"] != "completed"
                or part["type"] != "output_text"):
            raise ValueError
        answer = parse(part["text"])
        text = encode(answer).decode()
        if (not isinstance(answer, dict) or set(answer) != {"claim", "proof", "limit"}
                or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 6000 for v in answer.values())
                or secret in text or api.PRIVATE.search(text)):
            raise ValueError
        result["text"] = text
    except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
        result["error"] = "invalid answer"
    return result, usage["cost_nusd"], False
