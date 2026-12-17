"""Offline tests. No metadata request or compiler process may escape the mocks."""
import base64
from concurrent.futures import Future
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zlib

from tools import analysis_lean_daemon as daemon


RUN = "1a" * 16


def task(source):
    return dict(id=hashlib.sha256(source.encode()).hexdigest(), source=source)


def answer(key, **changes):
    return dict(dict(ok=True, builds=2, theorem="candidate", reason="accepted",
                     diagnostic="", sha256=key, axioms=["propext"]), **changes)


class DaemonTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(daemon, "WORK", str(Path(tmp.name).resolve())))
        self.worker = Mock()
        self.enterContext(patch.dict(sys.modules, analysis_lean_worker=self.worker))
        self.http = self.enterContext(patch.object(daemon.http.client, "HTTPConnection"))
        self.reply = self.http.return_value.getresponse.return_value
        self.reply.status = 200
        self.reply.getheader.return_value = "Google"
        self.time = self.enterContext(patch.object(daemon.time, "time", return_value=100))
        self.daemon = daemon.Daemon(RUN, 200)
        self.pool = Mock()
        self.pool.submit.side_effect = lambda *args: Future()
        self.items = [task("mock input " + str(i)) for i in range(8)]

    def poll(self, items):
        self.reply.read.return_value = json.dumps(dict(run=RUN, items=items)).encode()
        return self.daemon.poll(self.pool)

    def test_strict_frame_and_lease(self):
        good = task("λ" * 6000)
        self.assertEqual(daemon.inbox(dict(run=RUN, items=[good]), RUN), {good["id"]: good["source"]})
        for items in ([good, good], [good, task("")], [task(" " * 20)], [task("x" * 6001)],
                      self.items + [good], [dict(good, source="changed")], [dict(good, extra=True)],
                      [dict(good, id=good["id"].upper())], [dict(good, source=5)],
                      [dict(good, source="\ud800")], None):
            self.assertIsNone(daemon.inbox(dict(run=RUN, items=items), RUN))
        self.assertIsNone(daemon.inbox(dict(run="0" * 32, items=[good]), RUN))
        self.assertIsNone(daemon.inbox(dict(run=RUN, items=[], extra=1), RUN))
        for run, end in (("x"*32, 200), (RUN[:-1], 200), (RUN, float("inf")), (RUN, float("nan"))):
            with self.assertRaises(ValueError):
                daemon.Daemon(run, end)

    def test_metadata_rejects_redirects_truncation_duplicate_fields_and_missing_header(self):
        for code, flavor, raw in ((302, "Google", b"{}"), (200, None, b"{}"),
                                  (200, "Google", b" " * daemon.MAX_BYTES + b"{}"),
                                  (200, "Google", b'{"items":[],"items":[]}'),
                                  (200, "Google", b"\xff")):
            self.reply.status, self.reply.getheader.return_value, self.reply.read.return_value = code, flavor, raw
            self.assertEqual(self.daemon.poll(self.pool), dict(run=RUN, at=100, active=[], done={}))
        self.http.assert_called_with("169.254.169.254", timeout=3)
        self.http.return_value.request.assert_called_with(
            "GET", "/computeMetadata/v1/instance/attributes/analysis-lean-inbox",
            headers={"Metadata-Flavor": "Google"})
        self.reply.read.assert_called_with(daemon.MAX_BYTES + 1)
        self.pool.submit.assert_not_called()

    def test_three_in_flight_refill_repeat_ack_and_restart(self):
        active = self.poll(self.items)["active"]
        self.assertEqual(active, [i["id"] for i in self.items[:3]])
        self.assertEqual(self.poll(self.items)["active"], active)
        self.assertEqual(self.pool.submit.call_count, 3)
        key = active[1]
        self.daemon.active[key].set_result(answer(key))
        snapshot = self.poll(self.items)
        self.assertEqual(snapshot["done"], {key: answer(key)})
        self.assertEqual(snapshot["active"], [active[0], active[2], self.items[3]["id"]])
        self.reply.read.side_effect = TimeoutError()
        self.assertEqual(self.daemon.poll(self.pool), snapshot)
        self.reply.read.side_effect = None
        self.assertEqual(self.poll([])["done"], {})
        self.assertEqual(self.poll([self.items[1]])["done"], snapshot["done"])
        self.daemon = daemon.Daemon(RUN, 200)
        self.assertEqual(self.poll([self.items[1]])["done"], snapshot["done"])
        self.assertEqual(self.pool.submit.call_count, 4)
        (self.daemon.cache / key).write_text(json.dumps(answer(key, diagnostic="unexpected")))
        self.daemon = daemon.Daemon(RUN, 200)
        self.assertEqual(self.poll([self.items[1]])["active"], [key])

    def test_no_dispatch_after_expiry_during_get(self):
        def expire(limit):
            self.time.return_value = 201
            return json.dumps(dict(run=RUN, items=self.items)).encode()
        self.reply.read.side_effect = expire
        self.assertEqual(self.daemon.poll(self.pool)["active"], [])
        self.daemon.poll(self.pool)
        self.http.assert_called_once()
        self.pool.submit.assert_not_called()

    def test_disk_error_keeps_receipt_in_memory_and_next_run_is_independent(self):
        key = self.items[0]["id"]
        self.poll(self.items[:1])
        self.daemon.active[key].set_result(answer(key))
        with patch.object(daemon.os, "replace", side_effect=OSError()):
            self.assertEqual(self.poll(self.items[:1])["done"], {key: answer(key)})
        self.assertEqual(list(self.daemon.cache.iterdir()), [])
        self.assertEqual(self.poll(self.items[:1])["active"], [])
        self.assertEqual(self.pool.submit.call_count, 1)
        self.daemon.remember(key, answer(key))
        self.assertFalse(daemon.Daemon("0" * 32, 200).cached(key))

    def test_only_safe_compiler_fields_reach_serial(self):
        source = "DO NOT ECHO"
        key = task(source)["id"]
        failure = answer(key, ok=False, reason="compile_error", builds=0, diagnostic="syntax 4:12")
        self.worker.compile.return_value = failure
        self.assertEqual(daemon.compile_one(key, source), failure)
        self.worker.compile.assert_called_once_with(source, daemon.WORK)
        for bad in (dict(failure, diagnostic=source), answer(key, builds=1), answer(key, extra=source),
                    answer(key, axioms=[source]), answer(key, theorem=source), answer("0"*64), Exception(source)):
            self.worker.compile.side_effect = bad if isinstance(bad, Exception) else None
            self.worker.compile.return_value = bad
            result = daemon.compile_one(key, source)
            self.assertFalse(result["ok"])
            snap = dict(run=RUN, active=[], at=100, done={key: result})
            header, blob = daemon.packet(snap).split(" ")
            self.assertEqual(header, "ANALYSIS_LEAN_RESULT")
            raw = zlib.decompress(base64.b64decode(blob, validate=True))
            self.assertNotIn(source.encode(), raw)
            self.assertEqual(json.loads(raw), snap)

    def test_five_second_heartbeats_and_stop(self):
        self.reply.status = 404
        def advance(seconds):
            self.time.return_value += seconds
        with patch.dict(daemon.os.environ, ANALYSIS_RUN=RUN, ANALYSIS_EXPIRES="112"), \
                patch.object(daemon.time, "monotonic", return_value=0), \
                patch.object(daemon.time, "sleep", side_effect=advance) as sleep, \
                patch("builtins.print") as output:
            daemon.main()
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [5, 5, 2])
        self.assertEqual(output.call_count, 3)
        self.assertTrue(all(c.kwargs["flush"] for c in output.call_args_list))
        self.worker.compile.assert_not_called()
