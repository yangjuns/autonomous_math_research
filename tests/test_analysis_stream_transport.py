"""Synthetic wire traffic only. Never read a credential or open a connection."""
from dataclasses import replace
import http.client
from io import BytesIO
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest
from unittest.mock import patch

import funding
from lab.store import encode
from tools import analysis_stream_transport as client

OP = "1" * 64
SECRET = "fake-private-token"
HIDDEN = "do-not-record-this-string"
HOLD = ({"error": "transport"}, None, False)


def event(kind, **fields):
    return b"data: " + encode(dict(type=kind, **fields)) + b"\n\n"


def response(**more):
    result = dict(model=client.RATE.model, service_tier="default", status="completed",
                  usage=dict(input_tokens=10, output_tokens=3, total_tokens=13,
                             input_tokens_details=dict(cached_tokens=2, cache_write_tokens=4)),
                  output=[dict(type="reasoning", summary=HIDDEN),
                          dict(type="message", role="assistant", status="completed", content=[
                              dict(type="output_text", text='{"claim":"a","proof":"b","limit":"c"}')])])
    return dict(result, **more)


class Wire(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.factory = self.enterContext(patch.object(client.http.client, "HTTPSConnection"))
        self.conn = self.factory.return_value
        self.resp = self.conn.getresponse.return_value
        self.headers = {"Content-Type": "text/event-stream; charset=utf-8",
                        "x-ratelimit-limit-requests": "543",
                        "x-ratelimit-remaining-requests": "0",
                        "x-ratelimit-remaining-tokens": HIDDEN}
        self.resp.getheader.side_effect = self.headers.get
        self.resp.status = 200

    def exchange(self, data=b""):
        if self.resp.readline.side_effect is None:
            self.resp.readline.side_effect = BytesIO(data).readline
        self.resp.read.return_value = data
        receipt = client._request(encode(dict(stream=True)), SECRET, self.folder, OP)
        self.factory.assert_called_once()
        self.assertLessEqual(self.conn.request.call_count, 1)
        path = self.folder / "timing" / OP
        self.assertLessEqual(path.stat().st_size, 2048)
        m = funding.read(path)
        for token in (SECRET, HIDDEN):
            self.assertNotIn(token, str((m, receipt)))
        self.assertNotIn("remaining-tokens", m)
        self.assertNotIn("text", m)
        if "status" in m:
            self.assertEqual(m["limit-requests"], 543)
            self.assertEqual(m["remaining-requests"], 0)
        return receipt, m

    def test_completed_with_comments_and_deltas(self):
        wire = (b": ping\r\n\r\nevent: response.created\n" + event("response.created")
                + event("response.in_progress") + event("response.output_text.delta", delta=HIDDEN)
                + event("response.completed", response=response()) + b"data: [DONE]\n\n")
        (result, cost, breach), m = self.exchange(wire)
        self.assertFalse(breach)
        self.assertEqual(cost, 4 * 8000 + 2 * 400 + 4 * 10000 + 3 * 40000)
        self.assertEqual(result["usage"], client.api._usage(response()))
        self.assertEqual(result["text"], encode(dict(claim="a", limit="c", proof="b")).decode())
        self.assertEqual((m["events"], m["state"]), (4, "response.completed"))
        times = [m[k] for k in ("connected_ms", "sent_ms", "headers_ms", "first_byte_ms",
                                "first_event_ms", "last_event_ms", "ms")]
        self.assertEqual(times, sorted(times))
        self.assertEqual(m["trace"][-1][1], "response.completed")
        self.conn.close.assert_called_once()
        self.resp.close.assert_called_once()

    def test_nonstream_fallback_still_requires_verified_usage(self):
        self.headers["Content-Type"] = "application/json"
        (result, cost, breach), m = self.exchange(encode(response()))
        self.assertEqual(cost, result["usage"]["cost_nusd"])
        self.assertFalse(breach)
        self.assertEqual(m["state"], "json")

    def test_sse_interrupted_after_headers(self):
        receipt, m = self.exchange()
        self.assertEqual(receipt, HOLD)
        self.assertEqual((m["status"], m["reason"], m["bytes"]), (200, "eof", 0))
        self.assertNotIn("first_event_ms", m)

    def test_disconnect_after_data(self):
        data = event("response.created") + event("response.output_text.delta", delta=HIDDEN)
        receipt, m = self.exchange(data)
        self.assertEqual(receipt, HOLD)
        self.assertEqual(m["bytes"], len(data))
        self.assertEqual((m["reason"], m["events"]), ("eof", 2))
        self.assertIn("last_event_ms", m)

    def test_partial_chunk(self):
        self.resp.readline.side_effect = http.client.IncompleteRead(HIDDEN.encode())
        receipt, m = self.exchange()
        self.assertEqual(receipt, HOLD)
        self.assertEqual(m["reason"], "incomplete_read")
        self.assertEqual(m["bytes"], len(HIDDEN))

    def test_remote_disconnect_before_headers(self):
        self.conn.getresponse.side_effect = http.client.RemoteDisconnected(HIDDEN)
        receipt, m = self.exchange()
        self.assertEqual(receipt, HOLD)
        self.assertEqual(m["reason"], "disconnect")
        self.assertNotIn("status", m)

    def test_timeout_during_stream(self):
        self.resp.readline.side_effect = TimeoutError(HIDDEN)
        receipt, m = self.exchange()
        self.assertEqual(receipt, HOLD)
        self.assertEqual((m["reason"], m["state"]), ("timeout", "timeout"))

    def test_total_deadline_includes_hanging_connect_and_prevents_late_send(self):
        release, closed = Event(), Event()
        self.conn.connect.side_effect = lambda: release.wait(2)
        self.conn.close.side_effect = closed.set
        try:
            with patch.object(client, "RATE", replace(client.RATE, timeout=0.08)):
                start = time.monotonic()
                receipt, m = self.exchange()
                self.assertLess(time.monotonic() - start, 1)
                self.assertEqual(receipt, HOLD)
                self.assertEqual(m["reason"], "timeout")
        finally:
            release.set()
        self.assertTrue(closed.wait(1))
        self.conn.request.assert_not_called()

    def test_slow_read_cannot_extend_deadline_or_overwrite_timing(self):
        release, closed = Event(), Event()
        self.resp.readline.side_effect = lambda _: (release.wait(2), event("response.completed", response=response()))[1]
        self.conn.close.side_effect = closed.set
        try:
            with patch.object(client, "RATE", replace(client.RATE, timeout=0.08)):
                receipt, m = self.exchange()
                self.assertEqual(receipt, HOLD)
                self.assertEqual(m["reason"], "timeout")
                self.conn.sock.shutdown.assert_called_once()
        finally:
            release.set()
        self.assertTrue(closed.wait(1))
        self.assertEqual(funding.read(self.folder / "timing" / OP), m)

    def test_http_rate_limit_is_fatal(self):
        self.resp.status = 429
        diagnostic = dict(error=dict(code="rate_limit_exceeded", message=HIDDEN, param=SECRET))
        (result, cost, breach), m = self.exchange(encode(diagnostic))
        self.assertEqual(result, dict(error="http", http_status=429, error_code="rate_limit_exceeded"))
        self.assertIsNone(cost)
        self.assertTrue(breach)
        self.assertEqual(m["reason"], "http")

    def test_auth_failure_wins_even_when_body_disconnects(self):
        self.resp.status = 401
        self.resp.read.side_effect = ConnectionResetError(SECRET)
        receipt, _ = self.exchange()
        self.assertEqual(receipt, (dict(error="http", http_status=401), None, True))

    def test_nested_failed_with_quota_and_usage_is_fatal(self):
        failed = response(status="failed", error=dict(code="insufficient_quota", message=HIDDEN))
        (result, cost, breach), m = self.exchange(event("response.failed", response=failed))
        self.assertIsNone(cost)
        self.assertTrue(breach)
        self.assertEqual(result["error_code"], "insufficient_quota")
        self.assertEqual(m["state"], "response.failed")

    def test_sse_error_with_auth(self):
        receipt, m = self.exchange(event("error", code="invalid_api_key", param=HIDDEN, message=SECRET))
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual((m["state"], m["error_code"]), ("error", "invalid_api_key"))

    def test_unknown_sse_error_has_no_free_text(self):
        receipt, m = self.exchange(event("error", code=HIDDEN, param=HIDDEN, message=SECRET))
        self.assertEqual(receipt[1:], (None, True))
        self.assertNotIn("error_code", m)

    def test_explicit_error_event_name_cannot_be_downgraded(self):
        receipt, m = self.exchange(b"event: error\n")
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "provider")

    def test_incomplete_answer_still_charged_with_valid_usage(self):
        obj = response(status="incomplete", incomplete_details=dict(reason="max_output_tokens", message=SECRET))
        (result, cost, breach), m = self.exchange(event("response.incomplete", response=obj))
        self.assertEqual(cost, result["usage"]["cost_nusd"])
        self.assertFalse(breach)
        self.assertEqual(result["error"], "invalid answer")
        self.assertNotIn("text", result)
        self.assertEqual(m["incomplete_reason"], "max_output_tokens")

    def test_private_final_answer_is_never_retained(self):
        obj = response()
        obj["output"][1]["content"][0]["text"] = encode(dict(claim=SECRET, proof="b", limit="c")).decode()
        (result, cost, breach), _ = self.exchange(event("response.completed", response=obj))
        self.assertEqual(result["error"], "invalid answer")
        self.assertEqual(cost, result["usage"]["cost_nusd"])
        self.assertFalse(breach)

    def test_false_token_total_halts(self):
        obj = response()
        obj["usage"]["total_tokens"] = 99
        receipt, m = self.exchange(event("response.completed", response=obj))
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "usage")

    def test_usage_exceeds_smaller_study_limit(self):
        obj = response()
        obj["usage"].update(input_tokens=client.RATE.input_limit + 1, total_tokens=client.RATE.input_limit + 4)
        receipt, m = self.exchange(event("response.completed", response=obj))
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "usage")

    def test_bad_stream_frame_is_protocol_failure(self):
        receipt, m = self.exchange(b"data: broken\n\n")
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "protocol")

    def test_excessive_line_is_fatal(self):
        with patch.object(client, "FRAME_LIMIT", 16):
            receipt, m = self.exchange(event("response.created"))
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "oversize")

    def test_excessive_total_size_is_fatal(self):
        with patch.object(client, "STREAM_LIMIT", 32):
            receipt, m = self.exchange(b": x\n" * 50)
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "oversize")

    def test_certificate_failure_is_not_quarantined_as_a_disconnect(self):
        self.conn.connect.side_effect = ssl.SSLCertVerificationError(SECRET)
        receipt, m = self.exchange()
        self.assertEqual(receipt[1:], (None, True))
        self.assertEqual(m["reason"], "connection")
        self.conn.request.assert_not_called()

    def test_invalid_inputs_and_timing_symlink_are_blocked(self):
        for op, stream in (("../bad", True), (OP, False), (OP, 1)):
            self.assertEqual(client._request(encode(dict(stream=stream)), SECRET, self.folder, op)[1:], (None, True))
        (self.folder / "timing").symlink_to(self.folder)
        self.assertEqual(client._request(encode(dict(stream=True)), SECRET, self.folder, OP)[1:], (None, True))
        self.factory.assert_not_called()
