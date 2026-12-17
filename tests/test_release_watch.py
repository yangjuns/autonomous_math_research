"""Only mocked HTTP response headers and private temporary state are used."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import release_watch as release


class ReleaseWatchTest(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "release.json"
        self.enterContext(patch.object(release, "OUTPUT", path))
        self.now = self.enterContext(patch.object(release.time, "time", return_value=1000))
        self.http = self.enterContext(patch.object(release.http.client, "HTTPSConnection"))
        self.conn = self.http.return_value

    def reply(self, status=302, **headers):
        result = Mock(status=status)
        result.getheader.side_effect = headers.get
        self.conn.getresponse.return_value = result
        return result

    def test_release_comparison_no_body_or_redirect_following_and_expiry(self):
        self.assertIsNone(release.read()["changed"])
        resp = self.reply(Location="https://github.com"+release.PATH+"tag/"+release.RELEASE)
        self.assertFalse(release.refresh()["changed"])
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args, ("HEAD", release.PATH+"latest"))
        self.http.assert_called_once_with("github.com", timeout=8)
        resp.read.assert_not_called()
        self.now.return_value = 1119
        self.assertFalse(release.refresh()["changed"])
        self.assertEqual(self.http.call_count, 1)
        self.now.return_value = 1120
        self.reply(Location=release.PATH+"tag/v9.8.7")
        self.assertTrue(release.refresh()["changed"])
        self.assertIsNone(release.read(1400)["changed"])
        self.assertEqual(self.http.call_count, 2)

    def test_http_limit_timeout_and_last_success(self):
        self.reply(Location=release.PATH+"tag/v2.3.4")
        release.refresh()
        self.now.return_value = 1120
        self.reply(429, **{"Retry-After": "600"})
        result = release.refresh()
        self.assertEqual((result["last_ok"], result["changed"], result["next_check"]), (1000, None, 1720))
        self.now.return_value = 1719
        release.refresh()
        self.assertEqual(self.http.call_count, 2)
        self.now.return_value = 1720
        self.conn.getresponse.side_effect = TimeoutError
        self.assertEqual(release.refresh()["state"], "failed")
        self.assertEqual(self.http.call_count, 3)

    def test_reject_foreign_repository_tag_paths_and_html(self):
        for n, target in enumerate(("https://github.com.evil"+release.PATH+"tag/v3",
                                    "/other/repo/releases/tag/v3", release.PATH+"tag/v3?url=bad",
                                    release.PATH+"tag/../../../bad", release.PATH+"tag/v3\n", "")):
            self.now.return_value += 2000
            self.reply(302 if target else 200, Location=target)
            self.assertIsNone(release.refresh()["changed"])
            self.assertEqual(self.http.call_count, n+1)


if __name__ == "__main__":
    unittest.main()
