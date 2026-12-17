"""Exercise the real dashboard and scheduler with a private, unpaid queue."""
import json
import os
import unittest
from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import monitor
from lab import shift
from tests.test_research_pools import FakeBilling, Topics
from tools import research_pools


class PoolControl(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(shift, "LAB", lab))
        self.marker = research_pools.home() / "PAUSE"
        self.billing = FakeBilling()
        self.scheduler = research_pools.Scheduler(research_pools.home(), self.billing, Topics())
        self.addCleanup(self.scheduler.close)
        server = self.enterContext(monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler))
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        self.url = self.base + "/api/research-pools"
        self.assertIs(self.read()["dispatch_paused"], False)

    def read(self):
        with urlopen(self.url, timeout=2) as response:
            self.token = response.headers["X-Lab-Token"]
            self.assertTrue(self.token)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return json.load(response)

    def post(self, data, *, headers=None, status=204, url=None):
        auth = {"Origin": self.base, "Content-Type": "application/json", "X-Lab-Token": self.token}
        auth.update(headers or {})
        request = Request(url or self.url, json.dumps(data).encode(), auth)
        try:
            with urlopen(request, timeout=2) as response:
                self.assertEqual(response.status, status)
        except HTTPError as error:
            with error:
                self.assertEqual(error.code, status)

    def tick(self):
        self.scheduler.tick(paused=os.path.lexists(self.marker))
        self.assertFalse(wait(self.scheduler.pending, timeout=2).not_done)

    def test_stop_collects_in_flight_result_and_start_continues_queue(self):
        self.tick()
        for _ in range(2):
            self.post({"action": "stop"})
            self.assertTrue(self.read()["dispatch_paused"])
            self.tick()
        paused = self.read()
        self.assertEqual(paused["state"], "paused")
        self.assertEqual(paused["queue"]["screen"], 1)
        self.assertEqual(len(self.billing.calls), 1)
        self.billing.armed = False
        for _ in range(2):
            self.post({"action": "start"})
            self.assertFalse(self.read()["dispatch_paused"])
            self.tick()
        self.assertEqual(self.read()["state"], "paused")
        self.billing.armed = True
        self.tick()
        self.assertEqual(self.read()["state"], "running")
        self.assertEqual([op for _, op in self.billing.calls], ["thinker", "screen"])

    def test_requires_local_origin_scoped_token_and_exact_action(self):
        for headers in ({"Origin": "https://example.org"}, {"Sec-Fetch-Site": "cross-site"},
                        {"X-Lab-Token": ""}, {"X-Lab-Token": monitor.TOKEN}):
            self.post({"action": "stop"}, headers=headers, status=403)
        self.post({}, url=self.base + "/api/decision", status=403)
        for data in ({"action": "toggle"}, {"action": "stop", "path": "STOP"}, []):
            self.post(data, status=400)
        self.assertFalse(self.marker.exists())

    def test_resume_preserves_independent_stops_and_unrecognized_markers(self):
        other = [shift.LAB / "STOP", shift.LAB / "lean-pool/PAUSE"]
        for path in other:
            path.parent.mkdir(exist_ok=True)
            path.touch()
        self.post({"action": "stop"})
        self.post({"action": "start"}, status=409)  # No heartbeat yet.
        self.assertTrue(self.marker.exists())
        self.tick()
        self.post({"action": "start"})
        self.assertTrue(all(path.exists() for path in other))
        self.marker.symlink_to(other[0])
        self.assertIsNone(self.read()["dispatch_paused"])
        self.post({"action": "start"}, status=409)
        self.assertTrue(self.marker.is_symlink())
