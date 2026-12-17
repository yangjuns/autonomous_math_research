"""Exercise the read-only sample endpoint with isolated local ledgers."""

import json
import sqlite3
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

import monitor
from lab import shift
from tests.test_pool_topics import GOAL, PROPOSAL, RESEARCH, REVIEW, SCREEN
from tools import lean_knowledge, lean_pool, research_pools


class FlowSamples(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", root))
        self.uid = "a" * 64
        self.at = time.time()
        self.pool = self.database(research_pools)
        self.lean = self.database(lean_pool)
        server = self.enterContext(
            monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler)
        )
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/api/research-pools/samples"

    def database(self, module):
        module.home().mkdir()
        db = sqlite3.connect(module.home() / "lab.db", isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(module.SCHEMA)
        return db

    def read(self, stage):
        with urlopen(self.url + "?stage=" + stage, timeout=3) as response:
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertNotIn("X-Lab-Token", response.headers)
            data = json.load(response)
        self.assertEqual(data["stage"], stage)
        self.assertNotRegex(json.dumps(data), "secret|namespace|operation|grant_key")
        return [[f["text"] for f in item["fields"]] for item in data["samples"]]

    def test_publication_is_independent_of_research_availability(self):
        url = self.url.removesuffix("research-pools/samples") + "publication"
        for report in (dict(pool_total=1, pool_counts=dict(hold=1)), None):
            with patch("tools.research_dispatch.snapshot", side_effect=OSError), \
                    patch.object(monitor, "_paper_cycle", return_value=report), \
                    urlopen(url, timeout=3) as response:
                self.assertEqual(json.load(response), report)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertNotIn("X-Lab-Token", response.headers)

    def test_research_and_queues_show_only_questions_and_conclusions(self):
        self.pool.execute(
            """INSERT INTO pool_jobs(uid,seed,depth,stage,state,priority,changed,goal)
            VALUES(?, 'secret',4,'research','waiting',8,?,?)""",
            (self.uid, self.at, GOAL),
        )
        request = json.dumps(
            {"task": "secret", "proposal": PROPOSAL, "previous": RESEARCH}
        )
        for op, answer in [
            ("thinker", PROPOSAL),
            ("screen", SCREEN),
            ("research1", RESEARCH),
            ("review", REVIEW),
        ]:
            result = json.dumps(
                {"state": "done", "answer": answer, "operation": "secret"}
            )
            self.pool.execute(
                "INSERT INTO pool_calls VALUES(?,?,?,?,?)",
                (self.uid, op, request, result, self.at),
            )
        question = ["辅助位", GOAL]
        for stage in ("thinker", "candidates"):
            self.assertEqual(self.read(stage), [question])
        for stage in ("screen", "ready"):
            self.assertEqual(self.read(stage), [question + [SCREEN["claim"]]])
        self.assertEqual(self.read("research"), [question + [RESEARCH["claim"]]])
        self.assertEqual(
            self.read("review"), [question + [RESEARCH["claim"], REVIEW["claim"]]]
        )
        self.pool.execute("UPDATE pool_jobs SET priority=0")
        self.assertEqual(self.read("ready"), [])
        self.pool.execute(
            "UPDATE pool_calls SET result=?",
            (
                json.dumps(
                    {"state": "done", "answer": dict(RESEARCH, claim="/home/secret")}
                ),
            ),
        )
        self.assertEqual(self.read("research"), [])

    def test_verification_nodes_never_return_source_or_proof(self):
        self.lean.execute(
            """INSERT INTO lean_jobs(uid,original,stage,state,fragment,changed)
            VALUES(?, 'secret','audit','busy','secret',?)""",
            (self.uid, self.at),
        )
        request = json.dumps({"goal": GOAL, "research": dict(RESEARCH, proof="secret")})
        self.lean.execute(
            "INSERT INTO lean_calls VALUES(?,?,?,?,?)",
            (self.uid, "formalize", request, "namespace Pool", self.at),
        )
        for stage in ("formalize", "cloud", "audit"):
            self.assertEqual(self.read(stage), [[GOAL, RESEARCH["claim"]]])
        self.assertEqual(self.read("knowledge"), [])
        known = {
            "uid": self.uid,
            "verified_at": self.at,
            "goal": GOAL,
            "claim": RESEARCH["claim"],
            "source": "secret",
        }
        with patch.object(
            lean_knowledge, "search", return_value={"incomplete": [], "items": [known]}
        ):
            self.assertEqual(self.read("knowledge"), [[GOAL, RESEARCH["claim"]]])

    def test_bad_query_and_absent_data(self):
        for query in (
            "",
            "?stage=no",
            "?stage=review&stage=research",
            "?stage=research&uid=abc",
        ):
            with self.assertRaises(HTTPError) as error:
                urlopen(self.url + query, timeout=2)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        self.assertEqual(self.read("review"), [])
