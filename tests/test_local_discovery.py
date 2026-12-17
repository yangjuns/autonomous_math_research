"""Offline two-timer checks using only temporary catalogues and synthetic replies."""
from email.message import Message
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tests.test_literature_watch import commit, feed
from tools import knowledge_feed as knowledge, literature_watch as watch, local_discovery as local


def response(status, body="", mime="application/rss+xml", **headers):
    resp = Mock(status=status)
    resp.headers = Message()
    resp.headers["Content-Type"] = mime
    for key, value in headers.items():
        resp.headers[key] = value
    resp.getheader.side_effect = resp.headers.get
    resp.length = len(body.encode())
    resp.read1.side_effect = [body.encode(), b""]
    return resp


class LocalDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "discovery.json"
        self.ref = self.root / "references.json"
        self.enterContext(patch.object(knowledge, "OUTPUT", self.root / "knowledge.json"))
        self.enterContext(patch.object(watch, "OUTPUT", self.path))
        self.now = self.enterContext(patch.object(knowledge.time, "time", return_value=1000))
        self.http = self.enterContext(patch.object(knowledge.http.client, "HTTPSConnection"))
        self.conn = self.http.return_value
        self.enterContext(patch.object(watch, "_download", side_effect=AssertionError("second collector")))
        desk = local.reference_desk
        real = desk.snapshot
        (self.root/"directions.json").write_text(json.dumps({k: dict(label=k) for k in desk.SEARCH}))
        (self.root/"arxiv.json").write_text('{"items":[]}')
        for name in ("frontier", "literature"):
            (self.root/(name+".tsv")).write_text("name\turl\tknown\tlimit\n")
        self.enterContext(patch.object(desk, "snapshot", side_effect=lambda data: real(data, self.root)))

    def update(self, now, version=1, *, failure=False):
        self.now.return_value = now
        arxiv = feed(("P versus NP", "https://arxiv.org/abs/2612.12345v"+str(version)))
        eccc = feed(("TR26-001 | P versus NP | A. Author", "https://eccc.weizmann.ac.il/report/2026/001"))
        self.conn.getresponse.side_effect = [
            response(503) if failure else response(200, arxiv, ETag='"article"'),
            response(200, eccc),
            *[response(200, json.dumps([commit(name, "feat(Computability): PvsNP")]),
                       "application/json", ETag='"commit"') for name in watch.REPOS]]
        return knowledge.refresh()

    def test_one_reader_boot_repair_and_no_duplicate_download(self):
        self.assertIsNone(local.build(repair=True))
        self.update(1000)
        result = local.build(repair=True)
        self.assertEqual((result["total"], result["added"]), (5, 5))
        self.assertEqual(len(result["sources"]), 6)
        stream = json.loads(self.path.read_bytes())
        self.assertEqual((stream["at"], stream["sources"]), (result["at"], result["sources"]))
        self.assertEqual(stream["collector"], watch.collector_revision())
        self.assertEqual(stream["version_scan"], 1000)
        self.assertEqual(stream["origin"], "local")
        self.assertIsNone(local.build(repair=True))
        knowledge.refresh()
        self.assertEqual(local.build(), result)
        self.assertEqual(self.http.call_count, 6)
        self.ref.unlink()
        self.assertEqual(local.build(repair=True), result)

    def test_revision_seen_between_index_runs_survives_failure_and_downgrade(self):
        self.update(1000)
        self.update(1301, version=3)
        self.update(1602, failure=True)
        result = local.build()
        self.assertEqual((result["at"], result["added"]), (1602, 5))
        src = result["sources"][0]
        self.assertEqual((src["state"], src["last_ok"], src["checked"]), ("failed", 1301, 1602))

        def check():
            stream = json.loads(self.path.read_bytes())
            row, = [i for i in stream["items"] if i["source"] == watch.ARXIV]
            self.assertEqual((row["first_seen"], row["version"], row["changed_at"]), (1000, 3, 1301))
        check()
        self.update(1903, version=2)
        self.assertEqual(local.build()["added"], 0)
        check()
        self.now.return_value = 3000
        self.assertTrue(all(s["state"] == "stale" for s in local.build()["sources"]))
        self.assertEqual(json.loads(self.path.read_bytes())["at"], 1903)

    def test_legacy_cache_and_catalogue_cannot_certify_an_http_success(self):
        self.update(1000)
        local.build()
        saved = json.loads(knowledge.OUTPUT.read_bytes())
        for rec in saved["sources"].values():
            rec.pop("origin")
        knowledge.OUTPUT.write_text(json.dumps(saved))
        self.assertTrue(all(not s["success"] for s in knowledge.read()["sources"]))
        self.assertTrue(knowledge.read()["items"])
        self.assertRaises(ValueError, local.build)
        self.conn.reset_mock()
        self.update(1301)
        for call in self.conn.request.call_args_list:
            self.assertNotIn("If-None-Match", call.kwargs["headers"])
        self.assertTrue(all(x["last_ok"] == 1301 for x in local.build()["sources"]))
        knowledge.OUTPUT.unlink()
        self.assertEqual(knowledge.read()["items"], [])
        self.assertFalse(any(x["success"] for x in knowledge.read()["sources"]))

    def test_conditional_requests_and_shared_github_backoff(self):
        self.update(1000)
        self.now.return_value = 1301
        self.conn.reset_mock()
        self.conn.getresponse.side_effect = [response(304), response(200, feed()),
                                             response(429, **{"Retry-After": "901"})]
        snapshot = knowledge.refresh()
        self.assertEqual(self.conn.request.call_count, 3)
        self.assertEqual(self.conn.request.call_args_list[0].kwargs["headers"]["If-None-Match"], '"article"')
        self.assertEqual(snapshot["sources"][0]["success"], 1301)
        self.assertTrue(all(r["next_check"] >= 2202 for r in snapshot["sources"][2:]))
        self.now.return_value = 1602
        self.conn.getresponse.side_effect = [response(304), response(200, feed())]
        knowledge.refresh()
        self.assertEqual(self.conn.request.call_count, 5)
        self.assertEqual(local.build()["sources"][2]["last_ok"], 1000)

    def test_partial_boot_is_repaired_on_first_success_and_normal_runs_wait(self):
        self.update(1000, failure=True)
        first = local.build(repair=True)
        self.assertEqual(first["sources"][0]["state"], "failed")
        self.update(1301)
        second = local.build(repair=True)
        self.assertTrue(all(r["state"] == "ok" for r in second["sources"]))
        self.update(1602)
        self.assertIsNone(local.build(repair=True))
        self.assertEqual(json.loads(self.ref.read_bytes())["at"], 1301)

    def test_missing_rows_disable_conditional_requests_without_losing_old_catalogue(self):
        self.update(1000)
        local.build()
        data = json.loads(knowledge.OUTPUT.read_bytes())
        data["sources"][watch.ARXIV].pop("items")
        knowledge.OUTPUT.write_text(json.dumps(data))
        self.assertIsNone(knowledge.read()["sources"][0]["success"])
        self.conn.reset_mock()
        self.update(1301, failure=True)
        self.assertNotIn("If-None-Match", self.conn.request.call_args_list[0].kwargs["headers"])
        self.assertEqual(local.build()["total"], 5)

    def test_save_failure_preserves_previous_pair(self):
        self.update(1000)
        local.build()
        self.update(1301, version=2)
        before = [p.read_bytes() for p in (self.path, self.ref)]
        save = local.funding.save

        def fail(path, data):
            if path == self.ref:
                raise OSError("disk error")
            save(path, data)

        with patch.object(local.funding, "save", side_effect=fail):
            self.assertRaises(OSError, local.build)
        self.assertEqual([p.read_bytes() for p in (self.path, self.ref)], before)


if __name__ == "__main__":
    unittest.main()
