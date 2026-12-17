"""Exercise a rendered disposable guest entirely offline with a temporary RSA key."""
import base64
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

from lab.store import digest, encode
from tools import lean_queue_deploy as queue, lean_queue_worker as worker


TEMPLATE = Path(__file__).resolve().parents[1] / "deploy/cloud-lean-on-demand.sh"
DEPLOYMENT = "a" * 64
INSTANCE = "12345678901234567890"
ARCHIVE = "6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe"


def item(n):
    source = ("set_option autoImplicit false\nnamespace Fixture\n"
              f"theorem test{n} : True := True.intro\nend Fixture\n")
    return dict(text=source, task=dict(source="b"*64, fragment=digest(source.encode()),
                                       target=f"Fixture.test{n}", axioms=[]))


class Clock:
    now = 1000.0

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, delay):
        self.now += delay


class GuestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        key = cls.keys/"private.pem"
        queue.old._openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048", "-out", key)
        key.chmod(0o600)
        cls.public = queue.old._openssl("pkey", "-in", key, "-pubout")
        cls.code = Path(worker.__file__).read_bytes()
        cls.script = TEMPLATE.read_bytes()
        for name, value in dict(AUTHORITY=digest(cls.public), PUBLIC=queue.old._b64(cls.public),
                                WORKER=queue.WORKER, CODE=queue.old._b64(cls.code), DEPLOYMENT=DEPLOYMENT).items():
            cls.script = cls.script.replace(("__" + name + "__").encode(), value.encode())
        queue.old._syntax(cls.script)

    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.base, self.root = self.tmp/"guest", self.tmp/"state"
        (self.base/"jobs").mkdir(parents=True)
        self.root.mkdir()
        (self.base/"manifest").write_text(f"{DEPLOYMENT}\n{digest(self.public)}\n{queue.WORKER}\n")
        (self.base/"public.pem").write_bytes(self.public)
        (self.base/"worker.py").write_bytes(self.code)
        self.dispatcher = self.script.decode().split("<<'CLOCK_DISPATCHER'\n")[1].split("\nCLOCK_DISPATCHER\n")[0]
        self.dispatcher = self.dispatcher.replace("/opt/lean-queue", str(self.base)).replace(
            "/var/lib/lean-queue", str(self.root))
        self.guest = self.load()
        self.clock = self.guest.time = Clock()
        self.guest.metadata = Mock(side_effect=AssertionError("offline only"))
        self.order = dict(deployment=DEPLOYMENT, worker=queue.WORKER, seats=30, previous=None, excluded=[],
                          instance=INSTANCE, run="c"*64, start=1001.0, expires=1132.0, items=[item(0), item(1)])
        self.db = self.enterContext(closing(sqlite3.connect(self.root/"queue.sqlite")))

    def load(self):
        guest = ModuleType("guest")
        with patch.object(sys, "path", list(sys.path)), patch.dict(sys.modules, worker=worker):
            exec(self.dispatcher, guest.__dict__)
        return guest

    def packet(self, order=None, body=None):
        body = zlib.compress(encode(order or self.order), 9) if body is None else body
        return encode(dict(body=queue.old._b64(body), signature=queue.old._b64(queue.old._sign(self.keys, body))))

    def run_guest(self, raw, launch, instance=INSTANCE):
        out = io.StringIO()
        self.guest.metadata = Mock(side_effect=lambda key: {
            "id": instance.encode(), "attributes/lean-queue-order":raw}[key])
        with redirect_stdout(out), patch.object(self.guest, "launch", side_effect=launch):
            self.guest.serve(self.db, INSTANCE)
        self.output = out.getvalue()
        return [queue.sync.unpack(row) for row in queue.FRAME.findall(self.output)]

    def fake_child(self, ident, job):
        with closing(sqlite3.connect(self.root/"queue.sqlite")) as db:
            # A second connection sees both committed claims before any launch.
            self.assertIsNotNone(db.execute("SELECT raw FROM batch").fetchone())
            self.assertEqual(db.execute("SELECT end FROM jobs WHERE id=?", (ident,)).fetchone(), (None,))
        task = job["task"]
        result = worker._receipt(task, "verified", "ok", worker._expected(task))
        return SimpleNamespace(poll=Mock(side_effect=[None, 0]), returncode=0,
                               stdout=io.BytesIO(worker.encode(result) + b"\n"))

    def test_full_queue_matches_controller_and_reboot_cannot_accept_a_second_order(self):
        items = [item(n) for n in range(30)]
        record = dict(at=990.0, **{key: self.order[key] for key in queue.FIELDS})
        plan = dict(start=self.order["start"], tasks=[j["task"] for j in items], previous=None,
                    incremental_nusd=0, **{key: self.order[key] for key in queue.FIELDS})
        plan["run"] = digest(encode(plan))
        self.order.update(run=plan["run"], items=items)
        folder = self.tmp/plan["run"]
        folder.mkdir()
        (folder/"plan.json").write_bytes(encode(plan))
        raw = self.packet()
        (folder/"order.json").write_bytes(raw)
        launch = Mock(side_effect=self.fake_child)
        frames = self.run_guest(raw, launch)
        self.assertEqual(launch.call_count, 30)
        self.assertIn(f"LEAN_READY_V1 {DEPLOYMENT} {INSTANCE}\n", self.output)
        self.assertNotIn("BLOCKED", self.output)
        self.assertNotIn("True.intro", self.output)
        self.assertEqual(frames[0]["accepted"], self.order["start"])
        self.assertEqual(len(frames[1]["active"]), 30)
        self.assertEqual(len(frames[-1]["ended"]), 30)
        self.assertEqual(frames[-1]["order"], digest(raw))
        for i, frame in enumerate(frames):
            queue._validate(folder, record, frame, self.clock.now)
            if i and frame["at"] > frames[i-1]["at"]:
                queue._advance(frames[i-1], frame)
        self.clock.now = 1120.0
        self.db.close()
        self.db = self.enterContext(closing(sqlite3.connect(self.root/"queue.sqlite")))
        repeated = self.run_guest(self.packet(dict(self.order, run="d"*64)), self.fail)
        self.guest.metadata.assert_not_called()
        self.assertNotIn("READY", self.output)
        self.assertGreaterEqual(len(repeated), 2)
        self.assertEqual(repeated[0], dict(frames[-1], at=1120.0))

    def test_partial_failures_and_interrupted_claim_are_never_replayed(self):
        self.order["items"].append(item(2))
        def launch(ident, job):
            if job == item(2):
                raise OSError
            proc = self.fake_child(ident, job)
            if job == item(1):
                proc.returncode = 2
            return proc
        raw = self.packet()
        final = self.run_guest(raw, launch)[-1]
        self.assertEqual([r["id"] for r in final["ended"]], [worker.task_id(item(0)["task"])])
        self.assertEqual(len(final["active"]), 2)
        self.assertIn("LEAN_QUEUE_BLOCKED_V1", self.output)
        self.clock.now = 1120.0
        self.assertEqual(self.run_guest(raw, self.fail)[0], dict(final, at=1120.0))

    def test_worker_failures_retain_their_validated_diagnostics(self):
        self.order["items"].append(item(2))
        outcomes = [("rejected", "isolation"), ("timeout", "timeout"), ("failed", "process")]

        def launch(ident, job):
            state, code = outcomes[self.order["items"].index(job)]
            result = worker._receipt(job["task"], state, code)
            proc = self.fake_child(ident, job)
            proc.stdout = io.BytesIO(worker.encode(result))
            proc.returncode = worker.EXIT[state]
            return proc

        final = self.run_guest(self.packet(), launch)[-1]
        self.assertEqual(final["active"], [])
        self.assertNotIn("BLOCKED", self.output)
        self.assertEqual([(r["result"]["state"], r["result"]["diagnostic"]["code"])
                          for r in final["ended"]], outcomes)

    def test_metadata_requests_require_google_header_and_bounded_body(self):
        metadata = self.load().metadata
        for status, header, data, expected in ((404, None, b"", None), (200, "Google", b"packet", b"packet"),
                                                (200, None, b"packet", False), (200, "Google", b"x"*230001, False),
                                                (500, "Google", b"packet", False)):
            with patch.object(self.guest.http.client, "HTTPConnection") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = status
                response.getheader.return_value = header
                response.read.return_value = data
                if expected is False:
                    with self.assertRaises(ValueError):
                        metadata("attributes/lean-queue-order")
                else:
                    self.assertEqual(metadata("attributes/lean-queue-order"), expected)
                connection.assert_called_once_with("169.254.169.254", timeout=2)
                connection.return_value.request.assert_called_once_with(
                    "GET", "/computeMetadata/v1/instance/attributes/lean-queue-order",
                    headers={"Metadata-Flavor": "Google"})

    def test_bad_signature_noncanonical_or_oversize_body_and_changed_identity(self):
        raw = self.packet()
        data = json.loads(raw)
        sig = base64.b64decode(data["signature"])
        data["signature"] = queue.old._b64(bytes([sig[0] ^ 1]) + sig[1:])
        for invalid in (encode(data), raw + b"\n", self.packet(body=zlib.compress(b"A" * 1048577)),
                        self.packet(body=zlib.compress(encode(self.order)) + b"x"),
                        self.packet(body=zlib.compress(encode(self.order) + b"\n"))):
            with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                self.guest.unpack(invalid, INSTANCE)
        with self.assertRaises(ValueError):
            self.run_guest(raw, self.fail, instance="9876")
        self.assertIsNone(self.db.execute("SELECT * FROM batch").fetchone())

    def test_whole_order_validated_before_acceptance(self):
        jobs = self.order["items"]
        for change in (dict(start=1006), dict(start=810), dict(expires=1100.0), dict(expires=1602.0),
                       dict(deployment="b"*64), dict(worker="f"*64), dict(instance=123),
                       dict(previous="e"*64), dict(seats=31), dict(run="bad"), dict(unknown=1),
                       dict(items=[]), dict(items=[item(i) for i in range(31)]), dict(items=jobs+jobs),
                       dict(excluded=[jobs[1]["task"]["fragment"]]), dict(items=jobs+[dict(item(3), text="")])):
            with self.subTest(field=next(iter(change))), self.assertRaises(ValueError):
                self.run_guest(self.packet(dict(self.order, **change)), self.fail)
        self.assertIsNone(self.db.execute("SELECT * FROM batch").fetchone())
        self.assertIsNone(self.db.execute("SELECT * FROM jobs").fetchone())

    def test_signing_and_code_pins_verified_before_ready(self):
        self.assertEqual(digest(self.code), queue.WORKER)
        for file in ("worker.py", "public.pem"):
            path = self.base/file
            prior = path.read_bytes()
            path.write_bytes(prior + b"\n")
            with self.assertRaises(ValueError):
                self.load()
            path.write_bytes(prior)
        with patch.object(worker, "_read", return_value=b"invalid"), self.assertRaises(ValueError):
            self.guest.main()
        self.guest.metadata.assert_not_called()

    def test_no_order_bounded_wait_and_repeated_ready(self):
        out = io.StringIO()
        self.guest.metadata = Mock(side_effect=lambda key: INSTANCE.encode() if key == "id" else None)
        with patch.object(worker, "_read", return_value=b"fixture"), patch.object(worker, "LEAN_SHA", digest(b"fixture")), \
                patch.object(self.guest, "launch", side_effect=self.fail), redirect_stdout(out):
            self.guest.main()
        self.assertEqual(self.clock.now, 1480)
        self.assertEqual(set(out.getvalue().splitlines()), {f"LEAN_READY_V1 {DEPLOYMENT} {INSTANCE}"})
        self.assertGreater(len(out.getvalue().splitlines()), 1)

    def test_launch_is_isolated_and_inputs_are_data_only(self):
        job = item(1)
        ident = worker.task_id(job["task"])
        folder = self.base/"jobs"/ident
        with patch.object(self.guest.subprocess, "Popen") as popen:
            self.guest.launch(ident, job)
            with self.assertRaises(FileExistsError):
                self.guest.launch(ident, job)
            popen.assert_called_once()
        args = popen.call_args.args[0]
        self.assertEqual(args[0], "/usr/bin/systemd-run")
        for prop in ("PrivateNetwork=yes", "DynamicUser=yes", "PrivateDevices=yes", "PrivateTmp=yes",
                     "ProtectHome=yes", "NoNewPrivileges=yes", "ProtectSystem=strict", "RuntimeMaxSec=75",
                     "RestrictAddressFamilies=AF_UNIX", "MemoryMax=4G", "CPUQuota=100%", "TasksMax=48",
                     "Restart=no", "LimitCORE=0", "TimeoutStopSec=5"):
            self.assertIn("--property="+prop, args)
        self.assertEqual(args[-6:], ["/usr/bin/python3", "-I", "-B", str(self.base/"worker.py"),
                                     str(folder/"Main.lean"), str(folder/"task.json")])
        self.assertEqual((folder/"Main.lean").read_bytes(), job["text"].encode())
        self.assertEqual((folder/"task.json").read_bytes(), worker.encode(job["task"]))

    def test_two_bootstraps_offline_install_once_and_refuse_changed_deployment(self):
        script = self.script.decode()
        self.assertNotRegex(script, r"__[A-Z]+__")
        self.assertIn(ARCHIVE, script)
        self.assertIn("v4.19.0/lean-4.19.0-linux.tar.zst", script)
        self.assertNotRegex(script, r"systemctl enable|(?:feeds|clock-agent|verification)\.service|git clone")
        self.assertIn("IPAddressAllow=169.254.169.254/32", script)
        self.assertIn("IPAddressDeny=any", script)
        self.assertIn("StateDirectoryMode=0700", script)
        # Only these ordinary local programs and our recording stand-ins are on PATH.
        path = self.tmp/"bin"
        path.mkdir()
        for name in ("timeout", "mktemp", "base64", "cat", "sed", "sha256sum", "install", "cmp", "rm", "mv", "chmod"):
            (path/name).symlink_to(shutil.which(name))
        commands = {"systemctl":"true", "zstd":"true", "curl":"printf fixture >lean.zst",
                    "tar":"install -d lean/bin\ninstall -m755 /dev/null lean/bin/lean"}
        for name, action in commands.items():
            program = path/name
            program.write_text('#!/bin/bash\necho "' + name + ' $*" >> "$LOG"\n' + action + '\n')
            program.chmod(0o755)
        for prefix in ("opt", "srv", "etc/systemd/system", "dev"):
            (self.tmp/prefix).mkdir(parents=True)
            script = script.replace("/" + prefix + "/", str(self.tmp/prefix) + "/")
        # Undo the test's /dev relocation for ordinary output redirection.
        script = script.replace(str(self.tmp/"dev/null"), "/dev/null").replace(ARCHIVE, digest(b"fixture"))
        log = self.tmp/"log"
        def boot(contents):
            return subprocess.run(["/bin/bash"], input=contents.encode(), env={"PATH":str(path), "LOG":str(log)},
                                  timeout=10, capture_output=True)
        interrupted = script.replace('mv -T "$stage" "$dest"', "exit 37")
        self.assertEqual(boot(interrupted).returncode, 37)
        self.assertFalse((self.tmp/"opt/lean-queue").exists())
        self.assertNotEqual(boot(script.replace(DEPLOYMENT, "d"*64)).returncode, 0)
        for _ in range(2):
            result = boot(script)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual(boot(script.replace(DEPLOYMENT, "d"*64)).returncode, 0)
        self.assertEqual(log.read_text().count("curl "), 1)
        self.assertEqual(log.read_text().count("systemctl start lean-queue.service"), 2)
        self.assertEqual((self.tmp/"opt/lean-queue/worker.py").read_bytes(), self.code)
        self.assertEqual((self.tmp/"opt/lean-queue/public.pem").read_bytes(), self.public)
        self.assertEqual(list((self.tmp/"etc/systemd/system").iterdir()),
                         [self.tmp/"etc/systemd/system/lean-queue.service"])
