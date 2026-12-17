"""Queue tests with local SQLite and a mocked metadata endpoint."""
import base64
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zlib

from tools import queue_node as node


def update(revision, **changes):
    state = dict(run="unit", revision=revision, ready=list(reversed(range(120))),
                 done=[], reviewable=[], reviewed=[], stop=False)
    state.update(changes)
    return state


class QueueNode(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("offline")))

    def queue(self, shard=0, path=":memory:"):
        db = self.enterContext(closing(sqlite3.connect(path)))
        return node.Queue(db, "unit", shard, 200)

    def decode(self, text):
        self.assertTrue(text.isascii())
        prefix, checksum, encoded = text.split()
        self.assertEqual(prefix, "LAB_QUEUE_V1")
        raw = zlib.decompress(base64.b64decode(encoded, validate=True))
        self.assertEqual(hashlib.sha256(raw).hexdigest(), checksum)
        return json.loads(raw)

    def test_two_shards_offer_all_and_only_owned_work(self):
        nodes = [self.queue(i) for i in range(2)]
        for shard, q in enumerate(nodes):
            first = q.snapshot(1)
            self.assertEqual(first["revision"], -1)
            self.assertEqual(first["producers"], list(range(shard, 30, 2)))
            self.assertFalse(first["derive"] or first["verify"])
            self.assertTrue(q.accept(update(0)))
            frame = q.snapshot(2)
            owned = [i for i in range(120) if (i//4)%2 == shard]
            self.assertEqual(frame["derive"], owned)
            self.assertEqual(len(owned), 60)
            self.assertEqual(frame["producers"], first["producers"])
            self.assertEqual(q.db.execute("SELECT count(*) FROM tasks").fetchone(), (60,))
            self.assertTrue(q.accept(update(1, done=list(range(90)), reviewable=list(range(80)),
                                            reviewed=list(range(9)))))
            frame = q.snapshot(3)
            self.assertEqual(frame["verify"], [i for i in owned if 9 <= i < 80][:15])
            self.assertEqual(frame["derive"], [i for i in owned if i >= 90])
            self.assertTrue(q.accept(update(2, done=list(range(90)), reviewable=list(range(80)),
                                            reviewed=list(range(76)))))
            self.assertEqual(q.snapshot(4)["verify"], [i for i in owned if 76 <= i < 80])

    def test_restart_revision_fence_and_terminal_stop(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "queue.sqlite"
        q = self.queue(path=path)
        self.assertTrue(q.accept(update(7, done=[0, 1], reviewable=[0], reviewed=[0])))
        before = q.snapshot(20)
        q.db.close()
        q = self.queue(path=path)
        self.assertEqual(q.snapshot(20), before)
        for change in (dict(done=[]), dict(done=[0, 1]), dict(done=[0, 1], reviewable=[0]),
                       dict(ready=[0, 1], done=[0, 1], reviewable=[0], reviewed=[0])):
            self.assertFalse(q.accept(update(8, **change)))
        self.assertFalse(q.accept(update(6, stop=True)))
        self.assertFalse(q.accept(update(7, stop=True)))
        self.assertEqual(q.snapshot(20), before)
        with self.assertRaises(ValueError):
            self.queue(1, path)
        self.assertTrue(q.accept(update(9, done=[0, 1], reviewable=[0], reviewed=[0], stop=True)))
        q.db.close()
        q = self.queue(path=path)
        self.assertFalse(q.accept(update(10)))
        self.assertEqual(q.snapshot(30), dict(run="unit", shard=0, at=30, revision=9,
                                              producers=[], derive=[], verify=[], stopped=True))

    def test_invalid_inputs_and_lease_deadline(self):
        q = self.queue()
        for changes in (dict(run="wrong"), dict(revision=True), dict(revision=2**63), dict(stop=1),
                        dict(ready=[True]), dict(ready=[-1]), dict(ready=[120]), dict(ready=[1, 1]),
                        dict(ready=[1], done=[0]), dict(reviewable=[0]), dict(reviewed=[0]),
                        dict(ready="0"), dict(command="unexpected")):
            self.assertFalse(q.accept({**update(0), **changes}))
        self.assertEqual(q.snapshot(199)["revision"], -1)
        self.assertTrue(q.snapshot(200)["stopped"])
        self.assertFalse(q.accept(update(1)))

    def test_metadata_is_read_only_and_bounded(self):
        with patch.object(node.http.client, "HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = "Google"
            response.read.return_value = json.dumps(update(0)).encode()
            self.assertEqual(node.metadata(), update(0))
            http.assert_called_once_with("metadata.google.internal", timeout=3)
            http.return_value.request.assert_called_once_with("GET",
                "/computeMetadata/v1/instance/attributes/queue-state", headers={"Metadata-Flavor": "Google"})
            response.read.return_value = b" " * (node.MAX_BYTES+1)
            self.assertIsNone(node.metadata())
            response.read.return_value = b'{"run":"unit","run":"different"}'
            with self.assertRaises(ValueError):
                node.metadata()
            response.status = 404
            self.assertIsNone(node.metadata())

    def test_initial_outage_and_periodic_packets(self):
        stream = io.StringIO()
        q = self.queue()
        with patch.object(node, "metadata", side_effect=[TimeoutError, update(1), None, update(2, stop=True)]), \
             patch.object(node, "time") as clock, redirect_stdout(stream):
            clock.time.side_effect = [10, 10, 18, 18, 26, 26, 34, 34]
            clock.monotonic.return_value = 0
            node.serve(q)
        frames = [self.decode(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([f["revision"] for f in frames], [-1, 1, 1, 2])
        self.assertEqual([f["at"] for f in frames], [10, 18, 26, 34])
        self.assertEqual([v.args for v in clock.sleep.call_args_list], [(8,), (8,), (8,)])
        self.assertTrue(frames[0]["producers"])
        self.assertEqual(frames[1]["derive"], frames[2]["derive"])
        self.assertTrue(frames[-1]["stopped"])
