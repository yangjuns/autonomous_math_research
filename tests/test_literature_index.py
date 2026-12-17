import json
import unittest
from xml.etree import ElementTree as ET

import monitor
from prior_work import catalog
from tools import literature_index as idx


class DiscoveryIndex(unittest.TestCase):
    def test_author_encoding(self):
        self.assertEqual(idx.author_name("Elmar BÃ¶hler"), "Elmar Böhler")
        for name in ("Elmar Böhler", "João", "张三"):
            self.assertEqual(idx.author_name(name), name)
        entries = json.loads((idx.OUT / "arxiv.json").read_text())["items"]
        self.assertFalse(any("BÃ¶hler" in row[3] for row in entries))

    def test_topic_coverage_and_navigation(self):
        data = json.loads((idx.OUT / "arxiv.json").read_text())
        entries = data["items"]
        self.assertEqual(data["queries"], idx.QUERIES)
        self.assertGreater(len(entries), 10000)
        self.assertEqual(len(entries), len({item[0] for item in entries}))
        self.assertEqual(monitor.ASSETS["/arxiv.json"], "application/json")
        for name, date, title, authors, labels in entries:
            self.assertRegex(name, idx.ARXIV_ID)
            self.assertTrue(title and date and authors)
            self.assertLessEqual(set(labels), idx.THEMES.keys())
        ui = (idx.OUT / "atlas.js").read_text()
        self.assertEqual({r["group"] for r in catalog()}, set(idx.THEMES))
        for label in idx.THEMES:
            self.assertIn(label, ui)
        for key in ("tensor", "guard-exact", "flowers", "rounding3", "reading"):
            self.assertTrue((idx.BASE / "docs" / monitor.NOTES[key]).is_file())

    def test_merge_versions_without_publishing_abstracts(self):
        def article(version):
            return ET.fromstring(f"""
                <entry xmlns="http://www.w3.org/2005/Atom">
                <id>http://arxiv.org/abs/2510.17596v{version}</id>
                <title>Balanced Covering Arrays</title>
                <author><name>A B</name></author>
                <published>2025-10-20T00:00:00Z</published>
                <summary>abstract</summary></entry>""")

        rows = idx.build({"cc": [article(1)], "cover": [article(2)]})
        self.assertEqual(
            rows,
            [
                [
                    "2510.17596",
                    "2025-10-20",
                    "Balanced Covering Arrays",
                    "A B",
                    ["命中集与覆盖"],
                ]
            ],
        )
