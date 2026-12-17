import json
import unittest
from urllib.parse import urlsplit

import monitor
import prior_work


class LiteratureTest(unittest.TestCase):
    def test_links_and_objective(self):
        rows = prior_work.catalog()
        self.assertTrue(
            all(all(r.values()) and urlsplit(r["url"]).scheme == "https" for r in rows)
        )
        self.assertEqual(len({r["url"] for r in rows}), len(rows))
        obj = prior_work.objective()
        self.assertLessEqual(len(obj["question"]), 4096)
        self.assertIn("Meagher", obj["question"])
        self.assertIn("Ordyniak", obj["question"])
        self.assertEqual(
            obj, json.loads((prior_work.BASE / "research.width-five.json").read_bytes())
        )

    def test_bounds_and_page(self):
        self.assertEqual(
            monitor.bounds(r"\frac{26}{5} \le \sup_F \frac{b(F)}{h(F)} \le 10."),
            ["26/5", "10"],
        )
        self.assertIn(b'"/atlas.js"', monitor.dashboard_page("/atlas"))
        self.assertIn(b'"/atlas"', monitor.dashboard_page("/"))
