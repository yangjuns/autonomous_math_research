#!/bin/bash
# One installation on the idle verification lease. Orders contain no executable code.
set -euo pipefail
umask 022
trap 'echo "CLOCK_AGENT_INSTALL_ERROR_$LINENO" >/dev/ttyS0' ERR
dest=/opt/clock-agent
test -s /srv/verification/reports/done.json
systemctl start institute-verification.service institute-feeds.service
systemctl is-active --quiet institute-verification.service
systemctl is-active --quiet institute-feeds.service
if test -e "$dest/installed"; then
  test "$(cat "$dest/installed")" = "__DEPLOYMENT__"
  exit 0
fi
test ! -e "$dest"
test -x /srv/verification/lean/bin/lean
test -x /usr/bin/openssl
test -x /usr/bin/systemd-run
test "$(cut -d' ' -f2 /var/lib/sparse-game/finished)" = "__GAME__"
for unit in sparse-game.service institute-proof-pool.service institute-proof-job@producer.service \
    institute-proof-job@search-{0..11}.service institute-proof-job@review-{0..2}.service; do
  # A completed static oneshot reports success from "is-enabled" on systemd.
  state=$(systemctl show -p ActiveState --value "$unit")
  enabled=$(systemctl is-enabled "$unit" 2>/dev/null || true)
  if [[ "$state" != inactive && "$state" != failed ]] ||
     [[ "$enabled" != disabled && "$enabled" != static && "$enabled" != masked ]]; then
    echo CLOCK_AGENT_INSTALL_BUSY >/dev/ttyS0
    exit 1
  fi
done
install -d -m755 "$dest" "$dest/jobs"
cd "$dest"
printf '%s' '__AUTHORITY__' | base64 -d > public.pem
printf '%s' '__SIGNATURE__' | base64 -d > config.sig
printf '%s' '__CONFIG__' | base64 -d > config.json
openssl dgst -sha256 -verify public.pem -signature config.sig config.json >/dev/null
printf '%s' '__WORKER_BYTES__' | base64 -d > worker.py
printf '%s' '__SOURCE_BYTES__' | base64 -d > Main.lean
printf '%s\n' '__WORKER__  worker.py' '__SOURCE__  Main.lean' | sha256sum -c --quiet
cat > dispatcher.py <<'CLOCK_DISPATCHER'
"""Poll a single instance attribute. Never execute metadata or worker output."""
import base64
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import zlib

BASE = Path("/opt/clock-agent")
STATE = Path("/var/lib/clock-agent/state.json")
CONFIG = json.loads((BASE / "config.json").read_bytes())
sys.path.insert(0, str(BASE))
import worker


def require(value):
    if not value:
        raise ValueError("invalid order or response")


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def save(state):
    tmp = STATE.with_suffix(".new")
    with tmp.open("wb") as out:
        out.write(canonical(state))
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(STATE)
    fd = os.open(STATE.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def emit(state, status):
    beat = dict(at=time.time(), deployment=CONFIG["deployment"], instance=CONFIG["instance"],
                expires=CONFIG["expires"], run=state["run"], state=status)
    raw = canonical(dict(heartbeat=beat, receipt=state["receipt"]))
    frame = base64.b64encode(zlib.compress(raw)).decode()
    print("CLOCK_AGENT_V1 " + hashlib.sha256(raw).hexdigest() + " " + frame, flush=True)


def metadata(field):
    with closing(http.client.HTTPConnection("169.254.169.254", timeout=3)) as conn:
        conn.request("GET", "/computeMetadata/v1/instance/" + field,
                     headers={"Metadata-Flavor": "Google"})
        resp = conn.getresponse()
        if field == "attributes/clock-agent-order" and resp.status == 404:
            return None
        require(resp.status == 200 and resp.getheader("Metadata-Flavor") == "Google")
        data = resp.read(16385)
        require(len(data) <= 16384)
        return data


def order(raw, state, catalog):
    packet = json.loads(raw)
    body = base64.b64decode(packet["body"], validate=True)
    sig = STATE.with_suffix(".sig")
    sig.write_bytes(base64.b64decode(packet["signature"], validate=True))
    subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", str(BASE/"public.pem"),
                    "-signature", str(sig)], input=body, timeout=4, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    job = json.loads(body)
    require(canonical(job) == body and all(job[k] == v for k, v in CONFIG.items()))
    require(re.fullmatch("[a-f0-9]{64}", job["run"]))
    if job["run"] == state["run"]:
        return None
    require(job["previous"] == state["run"] and job["start"] <= time.time() + 5
            and time.time() < min(job["start"] + 180, CONFIG["expires"] - 120))
    ids = job["indices"]
    require(isinstance(ids, list) and 0 < len(ids) <= len(catalog)
            and all(type(i) is int and 0 <= i < len(catalog) for i in ids)
            and sorted(set(ids)) == ids and not set(ids).intersection(state["used"]))
    return job


def launch(path, index):
    # Only this fixed program can start. Every invocation has its own user,
    # private working directory, network namespace, cgroup and time limit.
    props = ("DynamicUser=yes", "WorkingDirectory=/tmp", "PrivateTmp=yes",
             "PrivateNetwork=yes", "PrivateDevices=yes", "ProtectHome=yes",
             "NoNewPrivileges=yes", "ProtectSystem=strict", "RestrictAddressFamilies=AF_UNIX",
             "InaccessiblePaths=/var/lib/clock-agent /var/lib/institute-proof-pool /srv/verification/reports",
             "CPUQuota=125%", "TasksMax=48", "MemoryMax=4G", "LimitCORE=0",
             "RuntimeMaxSec=75", "TimeoutStopSec=5", "Restart=no")
    unit = "clock-proof-" + path.name + "-" + str(index)
    args = ["/usr/bin/systemd-run", "--quiet", "--collect", "--wait", "--pipe", "--unit=" + unit,
            *("--property=" + p for p in props), "/usr/bin/python3", "-I", "-B", str(BASE/"worker.py"),
            str(path/"Main.lean"), str(index)]
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def run(job, state, catalog):
    path = BASE / "jobs" / job["run"]
    path.mkdir(mode=0o755)
    (path / "Main.lean").write_bytes((BASE / "Main.lean").read_bytes())
    # Claim before launching even the first worker. An interruption never
    # frees an index or silently starts the remainder on the next boot.
    state.update(run=job["run"], used=state["used"] + job["indices"], receipt=None)
    save(state)
    processes, ended = {}, []
    for i in job["indices"]:
        start = time.time()
        processes[i] = (start, launch(path, i))
    while True:
        for i, (start, proc) in list(processes.items()):
            if proc.poll() is None:
                require(time.time() < start + 90)
                continue
            output = proc.stdout.read(8193)
            require(len(output) <= 8192 and len(output.splitlines()) == 1)
            result = json.loads(output)
            require(worker.validate(catalog[i], result)
                    and proc.returncode == (0 if result["state"] == "verified" else 1))
            ended.append(dict(result, start=start, end=time.time()))
            del processes[i]
        state["receipt"] = dict(run=job["run"], instance=CONFIG["instance"], expires=CONFIG["expires"],
                                source=CONFIG["source"], worker=CONFIG["worker"], at=time.time(),
                                active=[dict(index=i, start=p[0]) for i, p in processes.items()],
                                ended=ended, drained=not processes)
        save(state)
        emit(state, "running" if processes else "done")
        if not processes:
            return
        time.sleep(0.5)


def main():
    state = json.loads(STATE.read_bytes()) if STATE.exists() else dict(run=None, receipt=None, used=[])
    blocked = bool(state["run"] and not (state["receipt"] or {}).get("drained"))
    catalog = worker.catalog((BASE / "Main.lean").read_bytes())
    previous = None
    while time.time() < CONFIG["expires"]:
        try:
            require(metadata("id").decode() == CONFIG["instance"])
            raw = metadata("attributes/clock-agent-order")
            if raw is not None and raw != previous and not blocked:
                job = order(raw, state, catalog)
                if job:
                    run(job, state, catalog)
                previous = raw
            emit(state, "blocked" if blocked else "done" if state["run"] else "idle")
        except (OSError, http.client.HTTPException):
            if state["run"] and not (state["receipt"] or {}).get("drained"):
                blocked = True
            emit(state, "blocked")
        except Exception:
            blocked = True
            emit(state, "blocked")
        time.sleep(10)


if __name__ == "__main__":
    main()
CLOCK_DISPATCHER
/usr/bin/python3 -I -B -c 'import ast; ast.parse(open("dispatcher.py").read())'
cat >/etc/systemd/system/clock-agent.service <<'UNIT'
[Unit]
Description=One-shot signed Lean task dispatcher on the original verification lease
After=network-online.target institute-verification.service institute-feeds.service
[Service]
ExecStart=/usr/bin/python3 -I -B -u /opt/clock-agent/dispatcher.py
StateDirectory=clock-agent
StateDirectoryMode=0700
WorkingDirectory=/opt/clock-agent
UMask=0022
ProtectSystem=strict
ReadWritePaths=/opt/clock-agent/jobs
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX AF_INET
IPAddressDeny=any
IPAddressAllow=169.254.169.254/32
MemoryMax=256M
TasksMax=32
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
systemctl enable --now clock-agent.service
printf '%s\n' '__DEPLOYMENT__' > installed
