"""Retired pages cannot start an assessment or change proof credit."""
from datetime import datetime, timedelta
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import monitor


class DashboardRetirement(unittest.TestCase):
    def test_retired_pages_and_apis_are_unavailable(self):
        with monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                for page in monitor.PAGES:
                    html = monitor.dashboard_page(page)
                    if isinstance(html, bytes):
                        html = html.decode()
                    self.assertNotRegex(html, r'href="/(?:agents|inbox|director)\b')
                request = Request(base + "/api/inbox", b'{}', headers={
                    "Content-Type": "application/json", "Origin": base, "X-Lab-Token": monitor.TOKEN})
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=2)
                self.assertEqual(error.exception.code, 403)
                for path in ("/director", "/api/director", "/tenures.json", "/director.js",
                             "/agents", "/api/agents?hours=24", "/agents.js", "/building.js",
                             "/inbox", "/api/inbox", "/inbox.js", "/inbox.css", "/workflow.js",
                             "/api/workflow", "/.lab/director/inbox.sqlite"):
                    with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                        urlopen(base + path, timeout=2)
                    self.assertEqual(error.exception.code, 404)
            finally:
                server.shutdown()
                thread.join()

    def test_speed_target_is_independent_of_appointments(self):
        start = datetime.fromisoformat("2026-12-16T00:00:00-08:00")
        for seconds, label in [(9450000, "0.998 分"), (9434881, "不足 1 分"), (9434880, "1.0 分")]:
            review = dict(at=(start + timedelta(seconds=seconds)).isoformat(), points=1, spent_nusd=0)
            proof = monitor.proof_snapshot(dict(started=start.isoformat(), reviews=[review]))
            self.assertEqual(proof["display"]["proof-speed"], label)
            self.assertEqual(proof["display"]["speed-value"], label)
