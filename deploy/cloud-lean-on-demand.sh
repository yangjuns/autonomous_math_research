#!/bin/bash
# Fresh VM only. A boot can re-publish the receipts of its single signed order.
set -euo pipefail
umask 022
trap 'echo "LEAN_QUEUE_INSTALL_ERROR_$LINENO" >/dev/ttyS0' ERR
timeout 10 systemctl stop ssh.socket ssh.service || true
dest=/opt/lean-queue
stage=$(mktemp -d /opt/.lean-queue.XXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cd "$stage"
printf '%s\n' '__DEPLOYMENT__' '__AUTHORITY__' '__WORKER__' >manifest
printf '%s' '__PUBLIC__' | base64 -d >public.pem
printf '%s' '__CODE__' | base64 -d >worker.py
printf '%s  public.pem\n%s  worker.py\n' "$(sed -n 2p manifest)" "$(sed -n 3p manifest)" | sha256sum -c --quiet
cat >dispatcher.py <<'CLOCK_DISPATCHER'
"""One immutable signed order per deployment. Reboots only repeat saved frames."""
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
DEPLOYMENT, AUTHORITY, WORKER = (BASE/"manifest").read_text().splitlines()
PUBLIC = BASE/"public.pem"


def require(test):
    if not test:
        raise ValueError("invalid queue evidence")


require(re.fullmatch("[0-9a-f]{64}", DEPLOYMENT))
require(sha256(PUBLIC.read_bytes()).hexdigest() == AUTHORITY)
require(sha256((BASE/"worker.py").read_bytes()).hexdigest() == WORKER)
sys.path.insert(0, str(BASE))
import worker


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def metadata(field):
    with closing(http.client.HTTPConnection("169.254.169.254", timeout=2)) as conn:
        conn.request("GET", "/computeMetadata/v1/instance/" + field, headers={"Metadata-Flavor": "Google"})
        resp = conn.getresponse()
        if field == "attributes/lean-queue-order" and resp.status == 404:
            return None
        require(resp.status == 200 and resp.getheader("Metadata-Flavor") == "Google")
        data = resp.read(230001)
        require(0 < len(data) <= 230000)
        return data


def unpack(raw, instance):
    packet = json.loads(raw)
    require(len(raw) <= 230000 and set(packet) == {"body", "signature"} and raw == encode(packet))
    body = base64.b64decode(packet["body"], validate=True)
    signature = base64.b64decode(packet["signature"], validate=True)
    require(base64.b64encode(body).decode() == packet["body"]
            and base64.b64encode(signature).decode() == packet["signature"])
    sig = ROOT/"signature"
    sig.write_bytes(signature)
    subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", str(PUBLIC),
                    "-signature", str(sig)], input=body, check=True, timeout=4,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    decoder = zlib.decompressobj()
    payload = decoder.decompress(body, 1048576)
    require(decoder.eof and not decoder.unused_data)
    order = json.loads(payload)
    require(encode(order) == payload and set(order) == {
        "deployment", "instance", "worker", "seats", "expires", "excluded", "previous", "run", "start", "items"})
    require(order["instance"] == instance and order["deployment"] == DEPLOYMENT and order["worker"] == WORKER
            and type(order["seats"]) is int and order["seats"] == 30 and order["previous"] is None
            and re.fullmatch("[a-f0-9]{64}", order["run"]) and type(order["expires"]) is float
            and type(order["start"]) in (int, float) and 0 < order["expires"]-order["start"] <= 600)
    excluded = order["excluded"]
    require(type(excluded) is list and all(worker.SHA.fullmatch(h) for h in excluded)
            and len(set(excluded)) == len(excluded))
    require(type(order["items"]) is list and 1 <= len(order["items"]) <= 30)
    seen = set()
    for item in order["items"]:
        require(set(item) == {"task", "text"})
        task, source = item["task"], item["text"].encode()
        require(worker.validate_source(task, source) and task["fragment"] not in excluded)
        keys = {worker.task_id(task), (task["source"], task["target"]), (task["fragment"], task["target"])}
        require(seen.isdisjoint(keys))
        seen.update(keys)
    return order


def launch(ident, item):
    require(worker.SHA.fullmatch(ident))
    path = BASE/"jobs"/ident
    path.mkdir(mode=0o755)
    (path/"Main.lean").write_bytes(item["text"].encode())
    (path/"task.json").write_bytes(worker.encode(item["task"]))
    props = ("DynamicUser=yes", "WorkingDirectory=/tmp", "PrivateTmp=yes", "PrivateNetwork=yes",
             "PrivateDevices=yes", "ProtectHome=yes", "NoNewPrivileges=yes", "ProtectSystem=strict",
             "RestrictAddressFamilies=AF_UNIX", "CPUQuota=100%", "TasksMax=48", "MemoryMax=4G",
             "InaccessiblePaths=/var/lib/lean-queue -/var/lib/clock-agent -/var/lib/institute-proof-pool -/srv/verification/reports",
             "RuntimeMaxSec=75", "TimeoutStopSec=5", "Restart=no", "LimitCORE=0")
    args = ["/usr/bin/systemd-run", "--quiet", "--collect", "--wait", "--pipe", "--unit=lean-queue-" + ident,
            *("--property=" + prop for prop in props), "/usr/bin/python3", "-I", "-B", str(BASE/"worker.py"),
            str(path/"Main.lean"), str(path/"task.json")]
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def publish(db, batch):
    active, ended = [], []
    for ident, start, end, result in db.execute("SELECT id,start,end,result FROM jobs ORDER BY rowid"):
        if end is None:
            active.append(dict(id=ident, start=start))
        else:
            ended.append(dict(id=ident, start=start, end=end, result=json.loads(result)))
    raw = encode(dict(batch, at=time.time(), active=active, ended=ended))
    print("LEAN_QUEUE_V1 " + sha256(raw).hexdigest() + " " + base64.b64encode(zlib.compress(raw)).decode(), flush=True)
    return len(ended)


def execute(db, batch, order):
    active = {}
    for item in order["items"]:
        ident = worker.task_id(item["task"])
        start = time.time()
        if start < batch["accepted"] or start >= order["expires"] - 100:
            break
        # A committed claim with no trusted result stays unresolved, including on reboot.
        with db:
            db.execute("INSERT INTO jobs(id,start) VALUES(?,?)", (ident, start))
        try:
            active[ident] = launch(ident, item), item["task"], start
        except OSError:
            break
    report = 0
    while active and time.time() < order["expires"]:
        for ident, (proc, task, start) in list(active.items()):
            if time.time() - start >= 90:
                del active[ident]
                continue
            if proc.poll() is None:
                continue
            del active[ident]
            try:
                with proc.stdout as stream:
                    output = stream.read(8193)
                require(len(output) <= 8192 and len(output.splitlines()) == 1)
                result = json.loads(output)
                require(worker.validate(task, result) and proc.returncode == worker.EXIT[result["state"]])
                end = time.time()
                require(start < end <= start + 90)
            except (ValueError, KeyError, OSError, TypeError):
                continue
            with db:
                db.execute("UPDATE jobs SET end=?,result=? WHERE id=?", (end, encode(result), ident))
            report = 0
        if active and time.monotonic() >= report:
            publish(db, batch)
            report = time.monotonic() + 3
        if active:
            time.sleep(0.25)


def serve(db, instance):
    db.executescript("""
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS batch(slot INTEGER PRIMARY KEY CHECK(slot=1), raw BLOB, accepted REAL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,start REAL NOT NULL,end REAL,result BLOB);
    """)
    prior = db.execute("SELECT raw,accepted FROM batch").fetchone()
    if prior:
        raw, accepted = prior
        order = unpack(raw, instance)
    else:
        deadline = time.monotonic() + 480
        report = 0
        while time.monotonic() < deadline:
            if time.monotonic() >= report:
                print("LEAN_READY_V1", DEPLOYMENT, instance, flush=True)
                report = time.monotonic() + 3
            try:
                raw = metadata("attributes/lean-queue-order")
                if raw:
                    require(metadata("id").decode() == instance)
                    break
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(1)
        else:
            return
        order = unpack(raw, instance)
        delay = order["start"] - time.time()
        require(delay <= 5)
        if delay > 0:
            time.sleep(delay)
        accepted = time.time()
    require(order["start"] <= accepted < min(order["start"] + 180, order["expires"] - 100))
    batch = dict(run=order["run"], order=sha256(raw).hexdigest(), deployment=DEPLOYMENT, accepted=accepted)
    if not prior:
        with db:
            db.execute("INSERT INTO batch VALUES(1,?,?)", (raw, accepted))
        publish(db, batch)
        execute(db, batch, order)
    # Keep the full cumulative snapshot available to the controller until deletion.
    while accepted <= time.time() < order["expires"]:
        if publish(db, batch) != len(order["items"]):
            print("LEAN_QUEUE_BLOCKED_V1", DEPLOYMENT, instance, flush=True)
        time.sleep(5)


def main():
    require(sha256(worker._read(worker.LEAN, 1 << 20)).hexdigest() == worker.LEAN_SHA)
    for _ in range(10):
        try:
            instance = metadata("id").decode()
            require(re.fullmatch("[0-9]{1,20}", instance))
            break
        except (OSError, http.client.HTTPException):
            time.sleep(1)
    else:
        raise TimeoutError
    try:
        with closing(sqlite3.connect(ROOT/"queue.sqlite")) as db:
            serve(db, instance)
    except Exception:
        print("LEAN_QUEUE_BLOCKED_V1", DEPLOYMENT, instance, flush=True)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("LEAN_QUEUE_ERROR_V1", DEPLOYMENT, flush=True)
        raise
CLOCK_DISPATCHER
/usr/bin/python3 -I -B -c 'import ast; ast.parse(open("dispatcher.py").read())'
cat >lean-queue.service <<'UNIT'
[Unit]
Description=One signed Lean order on a disposable VM
After=network-online.target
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
RuntimeMaxSec=590
TimeoutStopSec=5
Restart=no
UNIT
if test -e "$dest"; then
  for file in manifest public.pem worker.py dispatcher.py lean-queue.service; do
    cmp "$file" "$dest/$file"
  done
else
  export DEBIAN_FRONTEND=noninteractive
  if ! command -v zstd >/dev/null; then
    timeout -k 5 45 apt-get -qq update
    timeout -k 5 45 apt-get -qq install -y --no-install-recommends zstd
  fi
  if ! test -e /srv/verification/lean; then
    install -d /srv/verification lean
    timeout -k 5 210 curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 12 --max-time 150 \
      https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst -o lean.zst
    echo '6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe  lean.zst' | sha256sum --check
    timeout -k 5 90 tar --zstd -xf lean.zst --strip-components=1 --no-same-owner -C lean
    rm lean.zst
    install -m644 manifest lean/.queue-manifest
    mv -T lean /srv/verification/lean
  fi
  # A boot interrupted between the two atomic renames may reuse only its own archive.
  cmp manifest /srv/verification/lean/.queue-manifest
  install -d -m755 jobs
  chmod 755 "$stage"
  mv -T "$stage" "$dest"
fi
cmp "$dest/manifest" /srv/verification/lean/.queue-manifest
test -x /srv/verification/lean/bin/lean
install -m644 "$dest/lean-queue.service" /etc/systemd/system/lean-queue.service
timeout 15 systemctl daemon-reload
timeout 15 systemctl start lean-queue.service
