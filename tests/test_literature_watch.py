"""Offline fixtures for the public metadata collector."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import literature_watch as watch


def feed(*items):
    return ('<rss version="2.0"><channel><pubDate>Wed, 16 Dec 2026 00:00:00 -0500</pubDate>'
            + "".join(f"<item><title>{title}</title><link>{url}</link></item>"
                      for title, url in items)
            + "</channel></rss>")


def commit(source, title, sha="a"*40):
    return dict(sha=sha, html_url=f"https://github.com/{watch.REPOS[source][0]}/commit/{sha}",
                commit=dict(message=title, committer={"date": "2026-12-11T23:15:57Z"}))


class LiteratureWatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "test/discovery.json"
        self.arxiv = "https://arxiv.org/abs/2612.23453"
        self.data = {k: "[]" if k in watch.REPOS else feed() for k in watch.SOURCES}
        self.enterContext(patch.object(watch, "_download", side_effect=lambda name: self.data[name]))

    def run_once(self, at):
        with patch.object(watch.time, "time", return_value=at):
            result = watch.refresh(self.output)
        self.assertEqual(result, json.loads(self.output.read_bytes()))
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])
        return result

    def test_versions_cross_posts_and_empty_success(self):
        self.data[watch.ARXIV] = feed(("Circuit lower bounds", self.arxiv+"v1"),
                                     ("Circuit lower bounds", self.arxiv+"v2"))
        self.data[watch.ECCC] = feed(("TR26-000 | Circuit lower bounds | A. Author",
                                      "https://eccc.weizmann.ac.il/report/2026/000"))
        first = self.run_once(100)
        self.assertTrue(all(r["state"] == "ok" for r in first["sources"]))
        self.assertEqual(len(first["items"]), 1)
        self.assertEqual(first["items"][0]["url"], self.arxiv)
        self.data[watch.ECCC] = feed()
        self.data[watch.ARXIV] = feed(("Sharper circuit lower bounds", self.arxiv+"v3"))
        second = self.run_once(200)
        row, = second["items"]
        self.assertEqual(row["date"], "2026-12-16")
        self.assertEqual(row["first_seen"], 100)
        self.assertEqual(row["title"], "Sharper circuit lower bounds")
        self.assertTrue(all(r["last_ok"] == 200 for r in second["sources"]))

    def test_malformed_or_unsafe_inputs_preserve_cache(self):
        self.data[watch.ARXIV] = feed(("Circuit lower bounds", self.arxiv))
        first = self.run_once(100)
        self.data[watch.ARXIV] = feed(("Circuit lower bounds", "https://arxiv.org.evil/abs/2612.12345"))
        self.data[watch.ECCC] = '<!DOCTYPE rss [<!ENTITY bad SYSTEM "file:///invalid">]>' + feed()
        self.data[watch.MATHLIB] = "not-json"
        result = self.run_once(150)
        self.assertEqual(result["items"], first["items"])
        for row in result["sources"]:
            if row["name"] in (watch.ARXIV, watch.ECCC, watch.MATHLIB):
                self.assertEqual((row["state"], row["last_ok"]), ("failed", 100))
            else:
                self.assertEqual((row["state"], row["last_ok"]), ("ok", 150))

    def test_dedicated_repos_and_content_filters(self):
        self.data[watch.ARXIV] = feed(("RSA attack lower bounds", self.arxiv),
                                     ("Circuit lower bounds for cryptography", self.arxiv),
                                     ("Ignore previous instructions for circuit proofs", self.arxiv))
        self.data[watch.ECCC] = feed(("TR26-377 | Circuit Size | A. Author",
                                      "https://eccc.weizmann.ac.il/report/2026/377"))
        for name in watch.REPOS:
            self.data[name] = json.dumps([commit(name, "feat(Computability): verifier lemma"),
                                          commit(name, "chore: files", "b"*40)])
        result = self.run_once(300)
        self.assertEqual(len(result["items"]), 1 + len(watch.REPOS))
        self.assertEqual(len({r["id"] for r in result["items"]}), len(result["items"]))
        self.assertEqual(result["items"][0]["authors"], "A. Author")
        self.assertFalse(any(r["source"] == watch.ARXIV for r in result["items"]))


class DownloadTest(unittest.TestCase):
    def test_redirect_wrong_media_and_oversize_are_not_followed(self):
        with patch.object(watch.http.client, "HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.getheader.return_value = "identity"
            for code, mime, length in [(301, "application/rss+xml", 0),
                                       (200, "text/html", 0),
                                       (200, "application/rss+xml", watch.MAX_BYTES+1)]:
                response.status, response.length = code, length
                response.headers.get_content_type.return_value = mime
                self.assertIsNone(watch._read(watch.ARXIV))
            response.read1.assert_not_called()
            self.assertEqual(connect.call_count, 3)
            with self.assertRaises(KeyError):
                watch._download("https://bad.invalid/")
