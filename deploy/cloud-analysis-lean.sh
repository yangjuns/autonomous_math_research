#!/bin/bash
set -euo pipefail
umask 022
readonly run='__RUN__'
readonly expires='__EXPIRES__'
readonly worker_sha='__WORKER_SHA256__'
readonly revision='__MATHLIB_REV__'
readonly base=/srv/analysis
exec 3>/dev/ttyS0
exec >>/var/log/analysis-bootstrap.log 2>&1
trap 'echo "ANALYSIS_LEAN_ERROR $run $LINENO" >&3' ERR
exec 9>/run/analysis-bootstrap.lock
flock -n 9 || exit 0
systemctl mask --now ssh.service ssh.socket || true
install -d -m 0755 "$base"
cd "$base"
remaining=$((expires - $(date +%s)))
if (( remaining <= 0 )); then exit 0; fi
# Stop before the provider's hard deletion deadline. Never power off the VM
# early, which would leave an allocated boot disk on a stopped instance.
if ! systemctl is-active --quiet analysis-expire.timer; then
    systemd-run --unit=analysis-expire --on-active="${remaining}s" --timer-property=AccuracySec=1s \
        /bin/bash -ec 'systemctl stop analysis-worker.service || true
        rm -f /srv/analysis/worker.py /srv/analysis/.worker.part
        if test -d /srv/analysis/work; then find /srv/analysis/work -xdev -mindepth 1 -delete; fi'
fi
if ! test -f .prepared; then
    echo "ANALYSIS_LEAN_PREPARE $run" >&3
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq -o Acquire::Retries=3 update
    apt-get -qq -o Acquire::Retries=3 -o DPkg::Lock::Timeout=120 install -y --no-install-recommends \
        git zstd curl ca-certificates python3 bubblewrap util-linux apparmor
    for account in analysis analysis-build; do
        if ! id "$account" >/dev/null 2>&1; then
            useradd --system --user-group --no-create-home --shell /usr/sbin/nologin "$account"
        fi
        usermod --lock "$account"
    done
    install -d -m 0700 -o analysis -g analysis work
    install -d -m 0755 lean
    install -d -m 0755 -o analysis-build -g analysis-build mathlib build
    chmod u-s,g-s /usr/bin/bwrap
    test -x /usr/bin/prlimit
    # Ubuntu may already ship the bwrap exception. Restrict any fallback
    # to this exact binary, leaving the host-wide user namespace policy intact.
    sandbox_test() {
        runuser -u analysis -- /usr/bin/setpriv --no-new-privs /usr/bin/bwrap \
            --unshare-all --unshare-user --disable-userns --die-with-parent --new-session --clearenv --cap-drop ALL \
            --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 -- /usr/bin/true
    }
    if ! sandbox_test; then
        cat >/etc/apparmor.d/analysis-bwrap <<'PROFILE'
abi <abi/4.0>,
include <tunables/global>
profile bwrap /usr/bin/bwrap flags=(unconfined) {
  userns,
}
PROFILE
        apparmor_parser -r /etc/apparmor.d/analysis-bwrap
        sandbox_test
    fi
    echo "ANALYSIS_LEAN_DOWNLOAD $run" >&3
    # Fetch pinned public sources and dependencies while the Lean archive downloads.
    runuser -u analysis-build -- env HOME="$base/build" GIT_TERMINAL_PROMPT=0 \
        timeout 720 bash -seu -- "$revision" <<'FETCH' &
git -c http.version=HTTP/1.1 clone --depth=1 --single-branch --branch v4.19.0 \
    https://github.com/leanprover-community/mathlib4 mathlib
cd mathlib
test "$(git rev-parse HEAD)" = "$1"
test "$(cat lean-toolchain)" = leanprover/lean4:v4.19.0
echo '5c6421b650bc87a2427a892a39e5522dc44543ca4ac1bd6e9f08d536c044a752  lake-manifest.json' | sha256sum -c
python3 -I -B - <<'DEPENDS'
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess

def fetch(package):
    path = Path(".lake/packages") / package["name"]
    path.mkdir(parents=True, exist_ok=True)
    def git(*args):
        return subprocess.check_output(["git", "-c", "http.version=HTTP/1.1", *args], cwd=path).decode().strip()
    git("init", "--quiet")
    git("remote", "add", "origin", package["url"])
    target = package["rev"]
    if package["name"] == "proofwidgets":
        target = "refs/tags/v0.0.57:refs/tags/v0.0.57"
    git("fetch", "--depth=1", "origin", target)
    git("checkout", "--quiet", "--detach", package["rev"])
    if git("rev-parse", "HEAD") != package["rev"]:
        raise ValueError("dependency mismatch")

with ThreadPoolExecutor(4) as pool:
    list(pool.map(fetch, json.loads(Path("lake-manifest.json").read_bytes())["packages"]))
DEPENDS
mkdir -p "$HOME/cache"
curl -fsSL --proto '=https' --retry 3 --max-time 120 \
    https://github.com/digama0/leangz/releases/download/v0.1.15/leantar-v0.1.15-x86_64-unknown-linux-musl.tar.gz \
    -o "$HOME/leantar.tar.gz"
cd "$HOME"
echo '87ea796fb4a6cc9a7b7548b392ba19e7da509324ecced9579692fe299d1516df  leantar.tar.gz' | sha256sum -c
tar -xzf leantar.tar.gz --strip-components=1 --no-same-owner -C cache
mv cache/leantar cache/leantar-0.1.15
FETCH
    fetch_pid=$!
    curl -fsSL --proto '=https' --retry 3 --max-time 480 \
        https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst -o lean.zst
    echo '6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe  lean.zst' | sha256sum -c
    tar --zstd -xf lean.zst --strip-components=1 --no-same-owner -C lean
    rm lean.zst
    wait "$fetch_pid"
    echo "ANALYSIS_LEAN_CACHE $run" >&3
    runuser -u analysis-build -- env HOME="$base/build" MATHLIB_CACHE_DIR="$base/build/cache" \
        PATH="$base/lean/bin:/usr/bin:/bin" LEAN_NUM_THREADS=6 GIT_TERMINAL_PROMPT=0 \
        timeout 1200 bash -seu <<'CACHE'
cd /srv/analysis/mathlib
lake exe cache get
git diff --exit-code -- lake-manifest.json lean-toolchain lakefile.lean
test -s .lake/build/lib/lean/Mathlib.olean
lake env printenv LEAN_PATH >"$HOME/path"
CACHE
    chown -R root:root lean mathlib
    chmod -R go-w,a+rX lean mathlib
    python3 -I -B - <<'PATHS'
from pathlib import Path
import re

root = Path("/srv/analysis/mathlib")
paths = []
for item in Path("build/path").read_text().strip().split(":"):
    if not item:
        continue
    path = (root / item).resolve()
    if not re.fullmatch(r"/srv/analysis/(lean/lib/lean|mathlib/(?:\.lake/packages/[A-Za-z0-9_-]+/)?\.lake/build/lib/lean)", str(path)):
        raise ValueError("unrecognized library directory")
    if path.is_dir() and path not in paths:
        paths.append(path)
if root / ".lake/build/lib/lean" not in paths:
    raise ValueError("missing Mathlib")
value = ":".join(map(str, paths))
Path("lean-path").write_text(value + "\n")
Path("runtime.env").write_text("LEAN_PATH=" + value + "\n")
PATHS
    rm -rf -- "$base/build"
    printf 'ANALYSIS_RUN=%s\nANALYSIS_EXPIRES=%s\n' "$run" "$expires" >>runtime.env
    printf 'import Mathlib\n' > ImportCheck.lean
    runuser -u analysis -- env LEAN_PATH="$(cat lean-path)" timeout 180 \
        "$base/lean/bin/lean" -j2 ImportCheck.lean
    printf '%s  %s/worker.py\n' "$worker_sha" "$base" >worker.sha256
    cat >/etc/systemd/system/analysis-worker.service <<'SERVICE'
[Unit]
Description=Isolated analysis compilation worker
After=network-online.target
[Service]
User=analysis
Group=analysis
WorkingDirectory=/srv/analysis/work
Environment=PATH=/srv/analysis/lean/bin:/usr/bin:/bin HOME=/srv/analysis/work
EnvironmentFile=/srv/analysis/runtime.env
ExecStartPre=/usr/bin/sha256sum --check --status /srv/analysis/worker.sha256
ExecStart=/usr/bin/python3 -I -B -u /srv/analysis/worker.py
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/srv/analysis/work
IPAddressDeny=any
IPAddressAllow=169.254.169.254/32
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
Restart=on-failure
RestartSec=10
TimeoutStopSec=15
SERVICE
    systemctl daemon-reload
    touch .prepared
fi
test "$(date +%s)" -lt "$expires"
echo "ANALYSIS_LEAN_READY $run" >&3
# The worker is installed once. Never source, import or execute the metadata itself.
if ! test -f worker.py; then
    while (( $(date +%s) < expires )); do
        if curl --noproxy '*' --silent --fail --max-time 5 --max-filesize 196608 \
                -H 'Metadata-Flavor: Google' \
                http://169.254.169.254/computeMetadata/v1/instance/attributes/analysis-worker \
                -o .worker.part; then
            test "$(stat -c %s .worker.part)" -le 196608
            echo "$worker_sha  .worker.part" | sha256sum -c
            chmod 0444 .worker.part
            mv -T .worker.part worker.py
            break
        fi
        sleep 3
    done
fi
test "$(date +%s)" -lt "$expires"
sha256sum --check --status worker.sha256
systemctl start analysis-worker.service
echo "ANALYSIS_WORKER_STARTED $run" >&3
