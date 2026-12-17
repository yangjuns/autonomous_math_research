"""One bounded Responses request. Only numeric and allowlisted telemetry leaves the stream."""
from contextlib import closing, contextmanager
import errno
import http.client
from queue import Empty, SimpleQueue
import re
import socket
import ssl
from threading import Event, Thread
import time

import funding
from lab.providers import parse
from lab.store import encode
from tools import astra_budget as api, growth_study as study

RATE = study.RATE
FRAME_LIMIT = 1 << 20
STREAM_LIMIT = 8 << 20
LIMITS = ("limit-requests", "remaining-requests", "limit-tokens", "remaining-tokens")
START = ("response.created", "response.in_progress")
END = ("response.completed", "response.failed", "response.incomplete")
ERRORS = api.ERROR_CODES | {"authentication_error", "rate_limit_error", "billing_error",
                            "billing_not_active", "invalid_authentication", "quota_exceeded"}
INCOMPLETE = {"max_output_tokens", "content_filter"}
INVALID = (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError)
DISCONNECT = (http.client.RemoteDisconnected, ConnectionResetError, ConnectionAbortedError,
              BrokenPipeError, ssl.SSLEOFError)
CONNECT_BACKOFF = 0.2


def _connect_errno(exc):
    """Only fixed numeric codes for transient failures of an explicit connect()."""
    # RemoteDisconnected also inherits from ConnectionResetError.
    if isinstance(exc, (ssl.SSLError, http.client.HTTPException)):
        return None
    if isinstance(exc, socket.gaierror):
        return socket.EAI_AGAIN if exc.errno == socket.EAI_AGAIN else None
    for kind, code in ((ConnectionResetError, errno.ECONNRESET),
                       (ConnectionRefusedError, errno.ECONNREFUSED),
                       (ConnectionAbortedError, errno.ECONNABORTED),
                       (TimeoutError, errno.ETIMEDOUT)):
        if isinstance(exc, kind) and exc.errno in (None, code):
            return code
    return None


class _Trace:
    """The caller alone writes snapshots. A late network worker can never replace its verdict."""

    def __init__(self):
        self.start = time.monotonic()
        self.deadline = self.start + RATE.timeout
        self.metrics = dict(at=time.time(), lines=0, bytes=0, events=0)
        self.updates = SimpleQueue()
        self.cancelled = Event()
        self.sock = None
        self.fatal = None

    def check(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or self.cancelled.is_set():
            raise TimeoutError()
        return remaining

    def ms(self):
        return int((time.monotonic() - self.start) * 1000)

    def mark(self, state, receipt=None):
        m = self.metrics
        m.update(state=state, ms=self.ms())
        trace = m.get("trace", [])
        if not trace or trace[-1][1] != state:
            m["trace"] = (trace + [[m["ms"], state]])[-12:]
        self.updates.put((m.copy(), receipt))

    def receive(self, size):
        m = self.metrics
        if size:
            m["bytes"] += size
            m["last_byte_ms"] = self.ms()
            m.setdefault("first_byte_ms", m["last_byte_ms"])
        if size > FRAME_LIMIT or m["bytes"] > STREAM_LIMIT:
            self.fatal = "oversize"
            raise ValueError()

    def interrupt(self):
        self.cancelled.set()
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def failure(self, reason):
        # Once an HTTP or provider error was observed, a later timeout reading
        # its details can never turn it into an ordinary broken connection.
        m = self.metrics
        if self.fatal:
            reason = self.fatal
        m["reason"] = reason
        state = "timeout" if reason == "timeout" else "connection_or_protocol_error"
        if reason in ("timeout", "disconnect", "incomplete_read", "eof"):
            return state, (dict(error="transport"), None, False)
        result = dict(error="unverified response")
        if reason == "http":
            result = dict(error="http", http_status=m["status"])
        if reason in ("http", "provider"):
            state = m.get("terminal", "error")
            for name in ("error_code", "param"):
                if name in m:
                    result[name] = m[name]
        return state, (result, None, True)


def _error_fields(metrics, obj):
    if not isinstance(obj, dict):
        return
    for key in ("code", "type"):
        value = obj.get(key)
        if isinstance(value, str) and value in ERRORS:
            metrics["error_code"] = value
            break
    param = obj.get("param")
    if isinstance(param, str) and param in api.ERROR_PARAMS:
        metrics["param"] = param


def _terminal(data, kind, t):
    """Never extract a reply from deltas or persist provider error descriptions."""
    m = t.metrics
    m["terminal"] = kind
    if kind == "error" or data.get("error"):
        _error_fields(m, data)
        _error_fields(m, data.get("error"))
        if m.get("prompt_refusal") == 1:
            # The explicit validated code outranks a generic nested type.
            m["error_code"] = "invalid_prompt"
        t.fatal = "provider"
        raise ValueError()
    status = data.get("status")
    if kind != "json" and kind != "response." + str(status):
        t.fatal = "protocol"
        raise ValueError()
    if status == "incomplete":
        reason = (data.get("incomplete_details") or {}).get("reason")
        if isinstance(reason, str) and reason in INCOMPLETE:
            m["incomplete_reason"] = reason
        elif isinstance(reason, str) and reason in ERRORS:
            m["error_code"] = reason
            t.fatal = "provider"
            raise ValueError()
    if status not in ("completed", "incomplete", "failed"):
        t.fatal = "protocol"
        raise ValueError()
    t.fatal = "usage"
    usage = api._usage(data)
    if usage["input_tokens"] > RATE.input_limit or usage["cost_nusd"] > RATE.bound:
        raise ValueError()
    return data, usage


def _stream(response, t):
    m = t.metrics
    declared = None
    while True:
        t.check()
        line = response.readline(FRAME_LIMIT + 1)
        t.receive(len(line))
        if not line:
            raise EOFError()
        m["lines"] += 1
        if line.startswith(b"event:"):
            declared = line[6:].strip()
            if declared in (b"error", b"response.failed", b"response.incomplete"):
                t.fatal = "provider"
            continue
        if not line.startswith(b"data:"):
            if not line.strip():
                declared = None
            elif not line.startswith((b":", b"id:", b"retry:")):
                raise ValueError()
            continue
        raw = line[5:].strip()
        try:
            obj = parse(raw)
        except ValueError:
            if not line.endswith((b"\n", b"\r")):
                raise http.client.IncompleteRead(b"") from None
            raise
        kind = obj.get("type")
        if not isinstance(kind, str) or declared not in (None, b"message", kind.encode()):
            raise ValueError()
        declared = None
        m["events"] += 1
        m["last_event_ms"] = t.ms()
        m.setdefault("first_event_ms", m["last_event_ms"])
        if kind == "error" or obj.get("error"):
            # Only an explicit SSE error with an unambiguous *code* can
            # isolate a prompt. Diagnostic fallback to 'type' is insufficient.
            nested = obj.get("error")
            if kind == "error" and (nested is None or isinstance(nested, dict)):
                parts = (obj, nested) if nested is not None else (obj,)
                codes = [part["code"] for part in parts if "code" in part]
                if (codes and all(code == "invalid_prompt" for code in codes)
                        and all(part.get("param") is None and "usage" not in part
                                and "response" not in part and "status" not in part for part in parts)
                        and (nested is None or nested.get("type") in
                             (None, "error", "invalid_request_error", "invalid_prompt"))):
                    m["prompt_refusal"] = 1
            return _terminal(obj, "error", t)
        if kind in END:
            return _terminal(obj["response"], kind, t)
        if not kind.startswith("response."):
            raise ValueError()
        if kind in START and kind not in m:
            m[kind] = m["last_event_ms"]
            t.mark(kind)
        elif m["last_event_ms"] - m["ms"] >= 10000:
            t.mark("data")


@contextmanager
def _connection(t, *, retry_connect):
    """Yield at most once. The caller's POST and reads are outside the retry handler."""
    for attempt in range(2 if retry_connect else 1):
        with closing(http.client.HTTPSConnection(api.HOST, timeout=t.check())) as conn:
            conn.auto_open = False
            t.check()
            try:
                conn.connect()
            except OSError as exc:
                code = _connect_errno(exc)
                if not retry_connect or attempt or code is None or t.check() <= CONNECT_BACKOFF:
                    raise
            else:
                # DNS or TLS may have returned after the caller timed out.
                t.sock = conn.sock
                t.check()
                t.metrics["connected_ms"] = t.ms()
                yield conn
                return
        # Close the failed socket first. Cancellation and both connects share
        # the original trace, worker and absolute deadline.
        if t.cancelled.wait(min(CONNECT_BACKOFF, t.check())):
            raise TimeoutError()
        t.check()
        t.metrics.update(connect_retries=1, connect_retry_errno=code, connect_retry_ms=t.ms())
        t.mark("connecting")


def _post(conn, body, secret, t):
    m = t.metrics
    t.sock.settimeout(t.check())
    t.check()
    conn.request("POST", api.PATH, body, {"Authorization": "Bearer " + secret,
                                          "Content-Type": "application/json", "Accept": "text/event-stream"})
    m["sent_ms"] = t.ms()
    t.mark("sent")
    t.sock.settimeout(t.check())
    response = conn.getresponse()
    try:
        status = response.status
        if type(status) is not int or not 100 <= status <= 599:
            raise ValueError()
        m.update(status=status, headers_ms=t.ms())
        if status != 200:
            t.fatal = "http"
        for key in LIMITS:
            value = response.getheader("x-ratelimit-" + key)
            if isinstance(value, str) and re.fullmatch("[0-9]{1,15}", value):
                m[key] = int(value)
        t.mark("headers")
        t.check()
        if status != 200:
            error = api._http_error(response)
            _error_fields(m, vars(error))
            raise ValueError()
        stream = (response.getheader("Content-Type") or "").split(";")[0].strip().lower() == "text/event-stream"
        length = response.getheader("Content-Length")
        if length is not None:
            if not re.fullmatch("[0-9]{1,15}", length):
                raise ValueError()
            if int(length) > (STREAM_LIMIT if stream else FRAME_LIMIT):
                t.fatal = "oversize"
                raise ValueError()
        if stream:
            return _stream(response, t)
        raw = response.read(FRAME_LIMIT + 1)
        t.receive(len(raw))
        if length and len(raw) < int(length):
            raise http.client.IncompleteRead(b"")
        if not raw:
            raise EOFError()
        return _terminal(parse(raw), "json", t)
    finally:
        response.close()


def _charged(data, usage, secret):
    result = dict(model=RATE.model, usage=usage)
    try:
        message, = [item for item in data["output"] if item["type"] != "reasoning"]
        part, = message["content"]
        if (data["status"] != "completed" or message["type"] != "message"
                or message["role"] != "assistant" or message["status"] != "completed"
                or part["type"] != "output_text"):
            raise ValueError()
        answer = parse(part["text"])
        text = encode(answer).decode()
        if (not isinstance(answer, dict) or set(answer) != {"claim", "proof", "limit"}
                or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 6000 for v in answer.values())
                or secret in text or api.PRIVATE.search(text)):
            raise ValueError()
        result["text"] = text
    except INVALID:
        result["error"] = "invalid answer"
    return result, usage["cost_nusd"], False


def _exchange(body, secret, t, *, retry_connect=False):
    try:
        with _connection(t, retry_connect=retry_connect) as conn:
            data, usage = _post(conn, body, secret, t)
        receipt = _charged(data, usage, secret)
        state = t.metrics["terminal"]
    except TimeoutError:
        state, receipt = t.failure("timeout")
    except http.client.IncompleteRead as exc:
        try:
            t.receive(len(exc.partial))
        except ValueError:
            pass  # receive() already marked oversize as fatal.
        state, receipt = t.failure("incomplete_read")
    except EOFError:
        state, receipt = t.failure("eof")
    except DISCONNECT:
        state, receipt = t.failure("disconnect")
    except (OSError, http.client.HTTPException):
        state, receipt = t.failure("connection")
    except INVALID:
        state, receipt = t.failure("protocol")
    except Exception:
        # Never allow a worker traceback to disclose the provider response.
        state, receipt = t.failure("internal")
    t.mark(state, receipt)


def _request(body, secret, folder, op, *, retry_connect=False):
    """One POST at most. Only opt-in callers may reconnect before any HTTP request."""
    try:
        if (type(retry_connect) is not bool or not api.ID.fullmatch(op) or parse(body).get("stream") is not True
                or not isinstance(secret, str) or not secret or secret.encode() in body):
            raise ValueError()
        base = folder / "timing"
        if base.resolve() != base or (base / op).is_symlink():
            raise ValueError()
        base.mkdir(mode=0o700, exist_ok=True)
        t = _Trace()
        t.mark("connecting")
        Thread(target=_exchange, args=(body, secret, t), kwargs={"retry_connect": retry_connect},
               daemon=True).start()
    except (OSError, RuntimeError, *INVALID):
        return dict(error="unverified response"), None, True
    while True:
        try:
            snapshot, receipt = t.updates.get(timeout=max(0, t.deadline - time.monotonic()))
        except Empty:
            t.interrupt()
            state, receipt = t.failure("timeout")
            snapshot = dict(t.metrics, state=state, ms=t.ms())
        try:
            funding.save(base / op, snapshot)
        except OSError:
            pass
        if receipt is not None:
            return receipt
