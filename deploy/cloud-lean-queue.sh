#!/bin/bash
# One handoff from the completed clock checks. Keep all earlier services and files.
set -euo pipefail
umask 022
trap 'echo "LEAN_QUEUE_INSTALL_ERROR_$LINENO" >/dev/ttyS0' ERR
dest=/opt/lean-queue
test -s /srv/verification/reports/done.json
test -s /var/lib/sparse-game/finished
test -x /srv/verification/lean/bin/lean
printf '%s\n' '__AUTHORITY__  /opt/clock-agent/public.pem' | sha256sum -c --quiet
/usr/bin/python3 -I -B - <<'CHECK'
import json
from hashlib import sha256
from pathlib import Path
old = json.loads(Path("/var/lib/clock-agent/state.json").read_bytes())
raw = json.dumps(old["receipt"], ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
if sha256(raw).hexdigest() != "__TERMINAL__" or sorted(old["used"]) != list(range(7)):
    raise SystemExit("clock receipt mismatch")
CHECK
for unit in institute-verification.service institute-feeds.service clock-agent.service; do
  systemctl start "$unit"
  systemctl is-active --quiet "$unit"
done
if test -e "$dest/installed"; then
  test "$(cat "$dest/installed")" = "__DEPLOYMENT__"
  exit 0
fi
test ! -e "$dest"
install -d -m755 "$dest" "$dest/jobs"
cd "$dest"
printf '%s' '__CONFIG__' | base64 -d > config.json
printf '%s' '__SIGNATURE__' | base64 -d > config.sig
openssl dgst -sha256 -verify /opt/clock-agent/public.pem -signature config.sig config.json >/dev/null
printf '%s' '__CODE__' | base64 -d > worker.py
printf '%s\n' '__WORKER__  worker.py' | sha256sum -c --quiet
cat >dispatcher.py <<'CLOCK_DISPATCHER'
"""One signed metadata inbox. The child sees only its fixed, isolated input."""
import base64
from contextlib import closing
from hashlib import sha256
import http.client
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import zlib

BASE = Path("/opt/lean-queue")
ROOT = Path("/var/lib/lean-queue")
CFG = json.loads((BASE/"config.json").read_bytes())
sys.path.insert(0, str(BASE))
import worker


def require(test):
    if not test:
        raise ValueError("invalid queue evidence")


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def metadata(field):
    with closing(http.client.HTTPConnection("169.254.169.254", timeout=2)) as conn:
        conn.request("GET", "/computeMetadata/v1/instance/" + field, headers={"Metadata-Flavor": "Google"})
        resp = conn.getresponse()
        if field.startswith("attributes/") and resp.status == 404:
            return None
        require(resp.status == 200 and resp.getheader("Metadata-Flavor") == "Google")
        data = resp.read(230001)
        require(len(data) <= 230000)
        return data


def accept(db, raw):
    packet = json.loads(raw)
    body = base64.b64decode(packet["body"], validate=True)
    sig = ROOT/"signature"
    sig.write_bytes(base64.b64decode(packet["signature"], validate=True))
    subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", "/opt/clock-agent/public.pem",
                    "-signature", str(sig)], input=body, check=True, timeout=4,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    decoder = zlib.decompressobj()
    payload = decoder.decompress(body, 1048576)
    require(decoder.eof and not decoder.unused_data)
    order = json.loads(payload)
    require(encode(order) == payload and all(order[k] == v for k,v in CFG.items()))
    run = order["run"]
    require(re.fullmatch("[a-f0-9]{64}", run))
    last = db.execute("SELECT run,digest FROM batches ORDER BY rowid DESC LIMIT 1").fetchone()
    checksum = sha256(raw).hexdigest()
    if last == (run, checksum):
        return
    now = time.time()
    require(order["previous"] == (last[0] if last else None) and order["start"] <= now+5
            and now < min(order["start"]+180, CFG["expires"]-120)
            and 1 <= len(order["items"]) <= 128)
    # The acknowledgement cannot precede a fully committed, immutable batch.
    with db:
        db.execute("INSERT INTO batches VALUES(?,?,?)", (run, checksum, now))
        for item in order["items"]:
            task, source = item["task"], item["text"].encode()
            require(worker.validate_source(task, source))
            require(task["fragment"] not in CFG["excluded"])
            db.execute("INSERT INTO jobs(id,run,original,fragment,target,task,source) VALUES(?,?,?,?,?,?,?)",
                       (worker.task_id(task), run, task["source"], task["fragment"],
                        task["target"], worker.encode(task), source))


def launch(ident, task, source):
    require(re.fullmatch("[0-9a-f]{64}", ident))
    path = BASE/"jobs"/ident
    path.mkdir(mode=0o755)
    (path/"Main.lean").write_bytes(source)
    (path/"task.json").write_bytes(task)
    props = ("DynamicUser=yes", "WorkingDirectory=/tmp", "PrivateTmp=yes", "PrivateNetwork=yes",
             "PrivateDevices=yes", "ProtectHome=yes", "NoNewPrivileges=yes", "ProtectSystem=strict",
             "RestrictAddressFamilies=AF_UNIX", "CPUQuota=100%", "TasksMax=48", "MemoryMax=4G",
             "InaccessiblePaths=/var/lib/lean-queue /var/lib/clock-agent /var/lib/institute-proof-pool /srv/verification/reports",
             "RuntimeMaxSec=75", "TimeoutStopSec=5", "Restart=no", "LimitCORE=0")
    args = ["/usr/bin/systemd-run", "--quiet", "--collect", "--wait", "--pipe", "--unit=lean-queue-" + ident,
            *("--property=" + prop for prop in props), "/usr/bin/python3", "-I", "-B", str(BASE/"worker.py"),
            str(path/"Main.lean"), str(path/"task.json")]
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def service(db, active, allow_start):
    changed = set()
    for ident, (proc, run, task, start) in list(active.items()):
        if proc.poll() is None:
            continue
        output = proc.stdout.read(8193)
        try:
            require(len(output) <= 8192 and len(output.splitlines()) == 1)
            result = json.loads(output)
            require(worker.validate(task, result))
            require(proc.returncode == {"verified":0,"rejected":2,"failed":1,"timeout":1}[result["state"]])
        except (ValueError, TypeError, KeyError):
            result = None  # An infrastructure failure is never a Lean result.
            allow_start = False
            (ROOT/"STOP").touch(exist_ok=True)
        with db:
            db.execute("UPDATE jobs SET end=?,result=? WHERE id=?", (time.time(), encode(result), ident))
        del active[ident]
        changed.add(run)
    while allow_start and len(active) < CFG["seats"]:
        row = db.execute("SELECT id,run,task,source FROM jobs WHERE start IS NULL ORDER BY rowid LIMIT 1").fetchone()
        if not row:
            break
        ident, run, task, source = row
        now = time.time()
        if now >= CFG["expires"]-100:
            raise ValueError("lease cutoff")
        # Claim transaction is durable before systemd sees the launch.
        with db:
            db.execute("UPDATE jobs SET start=? WHERE id=? AND start IS NULL", (now, ident))
        active[ident] = (launch(ident, task, source), run, json.loads(task), now)
        changed.add(run)
    return changed


def emit(**fields):
    raw = encode(dict(deployment=CFG["deployment"], at=time.time(), **fields))
    print("LEAN_QUEUE_V1 " + sha256(raw).hexdigest() + " " + base64.b64encode(zlib.compress(raw)).decode(), flush=True)


def publish(db, run):
    checksum, ack = db.execute("SELECT digest,ack FROM batches WHERE run=?", (run,)).fetchone()
    active, ended = [], []
    for ident, start, end, result in db.execute(
            "SELECT id,start,end,result FROM jobs WHERE run=? AND start IS NOT NULL ORDER BY rowid", (run,)):
        if end is None:
            active.append(dict(id=ident,start=start))
        else:
            ended.append(dict(id=ident,start=start,end=end,result=json.loads(result)))
    emit(run=run, order=checksum, accepted=ack, active=active, ended=ended)


def main():
    db = sqlite3.connect(ROOT/"queue.sqlite")
    db.executescript("""
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS batches(run TEXT PRIMARY KEY, digest TEXT UNIQUE, ack REAL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,run TEXT,original TEXT,fragment TEXT,target TEXT,
            task BLOB,source BLOB,start REAL,end REAL,result BLOB,UNIQUE(fragment,target),UNIQUE(original,target));
    """)
    # A process lost after claim remains uncertain. Never run its input again.
    blocked = bool(db.execute("SELECT 1 FROM jobs WHERE start IS NOT NULL AND end IS NULL").fetchone())
    active = {}
    previous = None
    authorized = False
    poll = report = rotation = 0
    while time.time() < CFG["expires"]:
        blocked = blocked or (ROOT/"STOP").exists()
        now = time.monotonic()
        changed = set()
        try:
            if not blocked and now >= poll:
                poll = now + 3
                authorized = False
                require(metadata("id").decode() == CFG["instance"])
                raw = metadata("attributes/lean-queue-order")
                if raw and raw != previous:
                    accept(db, raw)
                    previous = raw
                    report = 0
                authorized = True
        except (OSError, http.client.HTTPException):
            poll = now + 10
        except Exception:
            blocked = True
        if any(time.time()-row[3] >= 90 for row in active.values()):
            blocked = True  # Systemd already enforces 75s. Never reuse an uncertain slot.
        if not blocked or active:
            try:
                changed = service(db, active, authorized and not blocked)
                blocked = blocked or (ROOT/"STOP").exists()
            except Exception:
                blocked = True
        if changed or now >= report:
            runs = [r[0] for r in db.execute("SELECT run FROM batches ORDER BY rowid")]
            if runs:
                # Repeat the newest ACK and rotate older snapshots so a lost
                # serial frame can be collected without resubmitting work.
                changed.update((runs[-1], runs[rotation % len(runs)]))
                rotation += 1
            changed.update(row[1] for row in active.values())
            for run in changed:
                publish(db, run)
            emit(head=runs[-1] if runs else None, blocked=blocked)
            report = now + (3 if active else 10)
        time.sleep(0.25 if active else 1)


if __name__ == "__main__":
    main()
CLOCK_DISPATCHER
/usr/bin/python3 -I -B -c 'import ast; ast.parse(open("dispatcher.py").read())'
cat >/etc/systemd/system/lean-queue.service <<'UNIT'
[Unit]
Description=Signed Lean task queue for the existing verification lease
After=network-online.target institute-verification.service institute-feeds.service clock-agent.service
[Service]
ExecStart=/usr/bin/python3 -I -B -u /opt/lean-queue/dispatcher.py
StateDirectory=lean-queue
StateDirectoryMode=0700
WorkingDirectory=/opt/lean-queue
UMask=0022
ProtectSystem=strict
ReadWritePaths=/opt/lean-queue/jobs
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX AF_INET
IPAddressDeny=any
IPAddressAllow=169.254.169.254/32
MemoryMax=512M
TasksMax=96
LimitCORE=0
StandardOutput=tty
StandardError=null
TTYPath=/dev/ttyS0
Restart=on-failure
RestartSec=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now lean-queue.service
printf '%s\n' '__DEPLOYMENT__' >installed
