import json
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock, patch

import monitor


class ReportSharing(unittest.TestCase):
    def test_overlap_shares_encoded_bytes_but_next_poll_rebuilds(self):
        waiting = Event()

        class ObservedFuture(Future):
            def result(self, timeout=None):
                if not self.done():
                    waiting.set()
                return super().result(timeout)

        def build():
            self.assertTrue(waiting.wait(5))
            return {"name": "测试"}

        key = ("/api/calls", "24")
        with patch.object(monitor, "Future", ObservedFuture), ThreadPoolExecutor(2) as pool:
            requests = [pool.submit(monitor._report_bytes, key, build) for _ in range(2)]
            first, second = [request.result(10) for request in requests]
        self.assertIs(first, second)
        self.assertEqual(json.loads(first), {"name": "测试"})
        self.assertEqual(monitor._report_bytes(key, lambda: {}), b"{}")

    def test_encoding_error_releases_key(self):
        build = Mock(side_effect=[{"value": float("nan")}, {"value": 1}])
        with self.assertRaises(ValueError):
            monitor._report_bytes("/api/architecture", build)
        self.assertEqual(json.loads(monitor._report_bytes("/api/architecture", build)), {"value": 1})
