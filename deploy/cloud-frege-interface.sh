#!/bin/bash
# One boot, one public snapshot. The VM deletion deadline is set by the controller.
set -Eeuo pipefail
umask 077
readonly run='__RUN__'
readonly expires='__EXPIRES__'
readonly commit=28f4fcd20026866803f4dd465e23a21c1c88f4e0
readonly mathlib=69552756cd8a2d2d48763cf7279fd814d6a1224d
# Pinned from the official release.json snapshot, SHA256
# fc6f476698341782c9916a63a3b55e58e7e9c2840948ec54401b8053ecada74d.
readonly archive=0a0a3208617e9eab92f1041efa83ad94d405e69d172fb654a62dbfa9fbc5313b
readonly base=/srv/frege-interface
readonly project="$base/source/lean"
readonly logs="$base/reports"
readonly objects="$base/objects"
[[ $run =~ ^[0-9a-f]{32}$ && $expires =~ ^[1-9][0-9]{9}$ ]]
# Keep the metadata runner's stderr as an independent error channel.
# Reopen the serial device for each line, including during the error trap.
exec 4>&2
exec >>/var/log/frege-interface.log 2>&1
exec 9>/run/frege-interface.lock
flock -n 9 || exit 0
# A reboot cannot repeat or overwrite a claimed job.
if [[ -e $base ]]; then exit 0; fi
stage=START
watcher=
serial() {
    [[ -c /dev/ttyS0 ]] || return 1
    printf '\n%s\n' "$1" >/dev/ttyS0 || printf '\n%s\n' "$1" >/dev/ttyS0
}
emit() { serial "FREGE_BUILD $run $1 $2"; }
trace() { serial "FREGE_TRACE $run $1" || printf '\nFREGE_TRACE %s %s\n' "$run" "$1" >&4 || :; }
relay() {
    local line
    while IFS= read -r line; do serial "$line" || return 1; done
}
stop_progress() {
    if [[ -n $watcher ]]; then
        kill "$watcher" 2>/dev/null || :
        wait "$watcher" 2>/dev/null || :
        watcher=
    fi
}
finish() {
    trap - EXIT ERR
    set +eu
    stop_progress
    if (( $1 != 0 )); then
        # Publish the bounded diagnostic before the terminal error. The
        # controller may remove this machine on observing the terminal line.
        ( printf '\nFREGE_TRACE %s ERROR_%s_LINE_%s_EXIT_%s\n' "$run" "$stage" "$2" "$1" >&4 ) || :
        if ! python3 -I -B - "$run" "$stage" "$2" "$1" "$logs" 4>&- 9>&- <<'DIAGNOSTIC' | relay
import base64, pathlib, re, sys
run, stage, line, status, directory = sys.argv[1:]
logs = pathlib.Path(directory)
def tail(path, n):
    try:
        with path.open("rb") as f:
            f.seek(max(0, path.stat().st_size-n))
            return f.read(n).decode("utf-8", "replace")
    except OSError:
        return ""
parts = [f"stage={stage} outer_line={line} exit={status}"]
parts.append(tail(pathlib.Path("/var/log/frege-interface.log"), 1536))
if stage == "CHECK":
    parts.extend(tail(logs/(name+".log"), 3400) for name in ("ModularLower","InstanceAudit","INTERFACE"))
else:
    parts.append(tail(logs/(stage+".log"), 10240))
# Only text from this run, no environment dumps, URLs, auth headers or keys.
text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", "\n".join(parts))
text = re.sub(r"(?i)https?://\S+|(?:\d{1,3}\.){3}\d{1,3}", "[address]", text)
text = re.sub(r"(?im)^.*(?:credential|authorization|bearer |cookie|private key|"
              r"access_token|api[_-]?key|password|github_pat_|gh[pousr]_|AIza|sk-).*$", "[redacted]", text)
raw = "".join(c for c in text if c.isprintable() or c in "\n\t").encode()[-12288:]
encoded = base64.b64encode(raw.decode("utf-8","ignore").encode()).decode()
chunks = [encoded[i:i+640] for i in range(0,len(encoded),640)]
for i, chunk in enumerate(chunks, 1):
    print(f"FREGE_BUILD {run} DIAG {stage}:{i}:{len(chunks)}:{chunk}",flush=True)
DIAGNOSTIC
        then
            emit DIAG "$stage:1:1:$(printf 'stage=%s line=%s exit=%s' "$stage" "$2" "$1" | base64 -w0)"
        fi
        emit ERROR "$stage:$2:$1"
        ( printf '\nFREGE_BUILD %s ERROR %s:%s:%s\n' "$run" "$stage" "$2" "$1" >&4 ) || :
    fi
}
trap 'failed_line=$LINENO' ERR
trap 'finish "$?" "${failed_line:-$LINENO}"' EXIT
trap 'exit 143' TERM INT HUP
mkdir -m 0755 "$base"
mkdir -m 0700 "$logs"
emit START "$(date +%s)"
test "$(uname -m)" = x86_64
grep -qx 'VERSION_ID="24.04"' /etc/os-release
trace MASK_SSH
systemctl mask --now ssh.service ssh.socket
trace MASKED
remaining() {
    left=$((expires - $(date +%s) - 10))
    (( left > 0 ))
    if (( left > $1 )); then left=$1; fi
}
export DEBIAN_FRONTEND=noninteractive
trace APT_UPDATE
remaining 420
timeout -k 5 "$left" apt-get -qq -o Acquire::Retries=2 update
trace APT_INSTALL
remaining 420
timeout -k 5 "$left" apt-get -qq -o Acquire::Retries=2 -o DPkg::Lock::Timeout=120 \
    install -y --no-install-recommends git zstd curl ca-certificates python3
trace USER
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin frege
usermod --lock frege
install -d -o frege -g frege -m 0755 "$base/source" "$base/toolchain" "$base/cache"
trace PINS
cat >"$base/pins" <<'PINS'
11c697aebe5b539d74f5069e497a588e7dfab1c4eeb74313f28357e351c55ca3  lean-toolchain
a9f6a661e6c0c2dfb7a7e3658b65a18e38dd64865345b7f15036042d9483b195  lakefile.toml
2dd09996436a7951f11d1747f48c8cf813fd2f07d224019728c2d8d775655d10  lake-manifest.json
a61de9476dde160a282337ae64d10f036471cb41aed557be3e77d73efa18f977  ModularLower.lean
76d55e5bfbca784ea8da0bb697f6bd625f3166735e33c230ad1916868bb3991d  InstanceAudit.lean
51ffdbcee2b83c8edbc0b9e4b465bece091ffe34c1b0fba7a865d3c8a8dcfc56  ModFrege/Graph.lean
PINS
chmod 0444 "$base/pins"

# A separate transient unit for each stage. Only the controller owns the serial
# descriptor and report directory. No shell, Git or cloud credentials carry over.
sandbox() {
    local network=$1 dir=$2 writable=$3 log="$logs/$stage.log"
    shift 3
    local -a opts=()
    if [[ $network == offline ]]; then
        opts+=(-p PrivateNetwork=yes -p IPAddressDeny=any -p RestrictAddressFamilies=AF_UNIX)
    else
        opts+=(-p 'IPAddressDeny=169.254.169.254/32 fd20:ce::254/128')
    fi
    if [[ -n $writable ]]; then opts+=(-p "ReadWritePaths=$writable"); fi
    case "$stage" in
        SOURCE|TOOLCHAIN) remaining 900 ;;
        CACHE) remaining 2400 ;;
        BUILD) remaining 8700 ;;
        *) remaining 900 ;;
    esac
    : >"$log"
    python3 -I -B -u - "$run" "$stage" "$log" 4>&- 9>&- <<'PROGRESS' &
import os, sys, time
run, stage, path = sys.argv[1:]
while True:
    time.sleep(120)
    line = (f"FREGE_TRACE {run} INTERFACE_WAIT" if stage == "INTERFACE" else
            f"FREGE_BUILD {run} PROGRESS {stage}:{int(time.time())}:{os.stat(path).st_size}")
    try:
        fd = os.open("/dev/ttyS0", os.O_WRONLY | os.O_NOCTTY)
        try:
            os.write(fd, ("\n"+line+"\n").encode("ascii"))
        finally:
            os.close(fd)
    except OSError:
        continue
PROGRESS
    watcher=$!
    systemd-run --quiet --wait --pipe --collect --unit="frege-$stage" --working-directory="$dir" \
        -p User=frege -p Group=frege -p UMask=0022 -p NoNewPrivileges=yes -p CapabilityBoundingSet= \
        -p PrivateDevices=yes -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes \
        -p ProtectControlGroups=yes -p ProtectKernelTunables=yes -p ProtectKernelModules=yes \
        -p RestrictSUIDSGID=yes -p RestrictNamespaces=yes -p LockPersonality=yes \
        -p CPUQuota=750% -p MemoryMax=27G -p MemorySwapMax=0 -p TasksMax=512 -p LimitCORE=0 -p LimitNOFILE=65536 \
        -p LimitFSIZE=2147483648 -p RuntimeMaxSec="${left}s" -p TimeoutStopSec=5 -p KillMode=control-group \
        "${opts[@]}" -- /usr/bin/env -i HOME=/tmp USER=frege LANG=C.UTF-8 TERM=dumb NO_COLOR=1 \
        PATH="$base/toolchain/bin:/usr/bin:/bin" LEAN_NUM_THREADS=6 MATHLIB_CACHE_DIR="$base/cache" \
        GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0 GIT_ALLOW_PROTOCOL=https \
        GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' GIT_OPTIONAL_LOCKS=0 \
        "$@" >"$log" 2>&1 4>&- 9>&-
    stop_progress
    remaining 8700
}

# Before allowing cache downloads, capture the actual checked-out sources.
# Ignore only Git internals and Lake output directories. A detached HEAD is
# verified during checkout, so verification later requires no git process.
cat >"$base/source-check.py" <<'SOURCE_CHECK'
from hashlib import sha256
from pathlib import Path
import json, os, sys
root = Path.cwd()
packages = json.loads(Path("lake-manifest.json").read_bytes())["packages"]
def check(ok, message):
    if not ok:
        raise ValueError(message)
def detached(path, revision):
    head = path/".git/HEAD"
    check(not head.is_symlink() and head.read_text().strip()==revision,
          "not at requested commit: "+path.name)
def fingerprint(path):
    digest = sha256()
    for parent, dirs, files in os.walk(path):
        dirs[:] = sorted(d for d in dirs if d not in (".git",".lake"))
        for name in sorted(files):
            item = Path(parent)/name
            data = os.fsencode(os.readlink(item)) if item.is_symlink() else item.read_bytes()
            digest.update(os.fsencode(item.relative_to(path))+b"\0"+sha256(data).digest())
    return digest.hexdigest()
detached(root.parent,sys.argv[1])
print("lean", fingerprint(root))
for p in packages:
    path = root/".lake/packages"/p["name"]
    check(path.resolve()==path and path.is_dir(), "indirect dependency "+p["name"])
    detached(path,p["rev"])
    print(p["name"],fingerprint(path))
SOURCE_CHECK
chmod 0444 "$base/source-check.py"

trace SOURCE_READY
stage=SOURCE
emit SOURCE "$commit"
sandbox online "$base/source" "$base/source" /bin/bash -seu -o pipefail -- "$commit" "$mathlib" <<'SOURCE'
trap 'echo "source check failed at line $LINENO" >&2' ERR
git init -q
git remote add origin https://github.com/CAIMEOX/AC0P-Frege.git
git config remote.origin.promisor true
git config remote.origin.partialclonefilter blob:none
git sparse-checkout set --no-cone '/lean/'
git -c http.version=HTTP/1.1 fetch -q --no-tags --depth=1 --filter=blob:none origin "$1"
git -c http.version=HTTP/1.1 checkout -q --detach "$1"
test "$(git rev-parse HEAD)" = "$1"
test ! -L lean
cd lean
sha256sum --check --strict ../../pins
test ! -e .lake
test "$(cat lean-toolchain)" = leanprover/lean4:v4.36.0-rc2
python3 -I -B - "$2" <<'PACKAGES'
from concurrent.futures import ThreadPoolExecutor
import json, pathlib, re, subprocess, sys
packages = json.loads(pathlib.Path("lake-manifest.json").read_bytes())["packages"]
if len(packages) != 9 or [p["rev"] for p in packages if p["name"] == "mathlib"] != [sys.argv[1]]:
    raise ValueError("wrong packages")
def fetch(p):
    name, url, rev = p["name"], p["url"], p["rev"]
    if not (p["type"] == "git" and p["subDir"] is None and re.fullmatch("[A-Za-z0-9_-]+", name)
            and re.fullmatch(r"https://github[.]com/(leanprover|leanprover-community)/[A-Za-z0-9._-]+", url)
            and re.fullmatch("[a-f0-9]{40}", rev)):
        raise ValueError("unrecognised package")
    path = pathlib.Path(".lake/packages")/name
    path.mkdir(parents=True)
    def git(*args):
        return subprocess.check_output(["git","-c","http.version=HTTP/1.1",*args], cwd=path,
                                       timeout=420, text=True).strip()
    git("init","-q")
    git("remote","add","origin",url)
    git("fetch","-q","--no-tags","--depth=1","origin",rev)
    git("checkout","-q","--detach",rev)
    if git("rev-parse","HEAD") != rev or git("diff","--name-only","HEAD"):
        raise ValueError("changed package")
with ThreadPoolExecutor(4) as pool:
    list(pool.map(fetch, packages))
PACKAGES
python3 -I -B ../../source-check.py "$1" > ../source-state
SOURCE
# Only ignored Lake build products are writable. The sticky parent prevents
# replacing the root-owned packages tree. No lake update or local lakefile edits.
chown -hR root:root "$base/source"
chmod -R go-w,a+rX "$base/source"
test "$(realpath -e "$project/.lake/packages")" = "$project/.lake/packages"
chgrp frege "$project/.lake"
chmod 1775 "$project/.lake"
for package in "$project"/.lake/packages/*; do
    test ! -L "$package"
    test ! -e "$package/.lake"
    test ! -L "$package/.lake"
    install -d -o frege -g frege -m 0755 "$package/.lake"
done

stage=TOOLCHAIN
emit TOOLCHAIN "$archive"
sandbox online "$base/toolchain" "$base/toolchain" /bin/bash -seu -o pipefail -- "$archive" <<'TOOLCHAIN'
trap 'echo "toolchain check failed at line $LINENO" >&2' ERR
curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 --max-time 600 \
    https://github.com/leanprover/lean4/releases/download/v4.36.0-rc2/lean-4.36.0-rc2-linux.tar.zst \
    -o lean.tar.zst
echo "$1  lean.tar.zst" | sha256sum --check --strict
tar --zstd --no-same-owner -xf lean.tar.zst --strip-components=1
rm -- lean.tar.zst
test -x bin/leantar
bin/lean --version | grep -F 'Lean (version 4.36.0-rc2,'
TOOLCHAIN
chown -hR root:root "$base/toolchain"
chmod -R go-w,a+rX "$base/toolchain"

stage=CACHE
emit CACHE "$mathlib"
sandbox online "$project" "$base/cache $project/.lake" /bin/bash -seu -o pipefail <<'CACHE'
trap 'echo "cache check failed at line $LINENO" >&2' ERR
sha256sum --check --strict ../../pins
lake exe cache get
test -s .lake/packages/mathlib/.lake/build/lib/lean/Mathlib.olean
# lake exe can create empty directories, but must not supply project objects.
if test -e .lake/build; then
    test ! -L .lake/build
    found=$(find .lake/build -name '*.olean*' -print -quit)
    test -z "$found"
fi
CACHE

# The project is not a cache source. In the networkless units, give Lean
# only a fresh output tree, the exact external package libraries and its
# own bundled libraries. Lake is not run during this part of the job.
stage=BUILD
emit BUILD "$(date +%s)"
install -d -o frege -g frege -m 0755 "$objects"
cat >"$base/replay.py" <<'REPLAY'
from collections import deque
from graphlib import TopologicalSorter
from hashlib import sha256
from pathlib import Path
import json, os, re, subprocess, sys, time

project = Path.cwd()
base = project.parent.parent
out = base/"objects"
lean = base/"toolchain/bin/lean"
stdlib = base/"toolchain/lib/lean"
audits = {"ModularLower","InstanceAudit"}
mode = sys.argv[1]
def check(ok, message):
    if not ok:
        raise ValueError(message)

check(out.resolve()==out and out.is_dir(), "indirect output directory")
# Digest of all 48 source files in the pinned lean/ subtree. Order by
# dotted module name and hash "<SHA256>  <relative source path>\n" rows.
files = {}
for path in [*project.glob("*.lean"), *project.glob("[A-Z]*/**/*.lean")]:
    rel = path.relative_to(project)
    name = ".".join(rel.with_suffix("").parts)
    check(path.resolve()==path and path.is_file() and name not in files, "indirect or duplicate source "+name)
    files[name] = rel
rows = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.as_posix()}\n"
               for name,p in sorted(files.items()))
check(len(files)==48 and sha256(rows.encode()).hexdigest()==
      "3b6287835e2d11da24d760c1cf50a55aa96ed7817163a616165b63eb39361ef0", "source tree mismatch")
packages = json.loads(Path("lake-manifest.json").read_bytes())["packages"]
libraries = []
for package in packages:
    lib = project/".lake/packages"/package["name"]/".lake/build/lib/lean"
    if lib.is_dir():
        check(lib.resolve()==lib, "indirect package library "+package["name"])
        libraries.append(lib)
for lib in [*libraries,stdlib]:
    for namespace in {name.partition(".")[0] for name in files}:
        check(not (lib/namespace).exists() and not (lib/(namespace+".olean")).exists(),
              "unexpected cached project namespace: "+namespace)
def artifact(name):
    return out/(name.replace(".","/")+".olean")
def require_object(name):
    path = artifact(name)
    check(path.resolve()==path and path.is_file() and path.stat().st_size>0,"missing compiled module "+name)
deps = {}
for name, source in files.items():
    seen = deps[name] = set()
    for line in source.read_text().splitlines():
        if not line.startswith("import "):
            continue
        match = re.fullmatch(r"import ([A-Za-z][\w.]*)",line)
        check(match, "unsupported import in "+name)
        ref = match[1]
        if ref in files:
            seen.add(ref)
            continue
        obj = ref.replace(".","/")+".olean"
        search = [stdlib] if ref=="Lean.Util.CollectAxioms" else libraries
        check((ref.startswith("Mathlib.") or ref=="Mathlib" or ref=="Lean.Util.CollectAxioms")
              and any((lib/obj).is_file() for lib in search), "uncached external import "+ref)
reachable = set(audits)
while any(not deps[name] <= reachable for name in reachable):
    reachable |= set.union(*(deps[name] for name in reachable))
check(reachable==files.keys() and all(not refs & audits for refs in deps.values()),
      "unexpected audit dependency closure")
for name in audits:
    del deps[name]
env = dict(os.environ, LEAN_PATH=os.pathsep.join(map(str,[out,*libraries,stdlib])))
if mode in audits or mode=="INTERFACE":
    for name in deps:
        require_object(name)
    # All project outputs are read-only in the three audit units.
    if mode=="INTERFACE":
        os.chdir(base)
        spec = Path("Interface.lean")
        check(sha256(spec.read_bytes()).hexdigest()==
              "3d03c9b86f8b1e4a83de840d905ce0dfb692e830dea82f9bdc232f62f00ea7dc", "interface changed")
        os.execve(lean,[str(lean),"-j4","-o","/tmp/Interface.olean",str(spec)],env)
    os.execve(lean,[str(lean),"-j4","-o","/tmp/"+mode+".olean",str(files[mode])],env)

check(mode=="BUILD" and not any(out.iterdir()), "build directory not fresh")
order = TopologicalSorter(deps)
order.prepare()
ready, active = deque(), {}
print("Pinned tree accepted. Starting 46 project modules.",flush=True)
try:
    while order.is_active():
        ready.extend(sorted(order.get_ready()))
        while ready and len(active)<2:
            name = ready.popleft()
            for parent in deps[name]:
                require_object(parent)
            output = artifact(name)
            output.parent.mkdir(parents=True,exist_ok=True)
            check(not output.exists(), "duplicate project module "+name)
            print("compile",name,flush=True)
            active[name] = subprocess.Popen([str(lean),"-j3","-o",str(output),str(files[name])],
                                            env=env,stdin=subprocess.DEVNULL)
        check(active, "stalled module graph")
        for name, process in list(active.items()):
            status = process.poll()
            if status is None:
                continue
            del active[name]
            check(status==0, f"Lean module {name} exited {status}")
            require_object(name)
            order.done(name)
            print("compiled",name,flush=True)
        time.sleep(0.15)
finally:
    for process in active.values():
        if process.poll() is None:
            process.kill()
    for process in active.values():
        process.wait()
for name in deps:
    require_object(name)
print("All project dependencies compiled.",flush=True)
REPLAY
chmod 0444 "$base/replay.py"
sandbox offline "$project" "$objects" /bin/bash -seu -o pipefail -- "$commit" <<'BUILD'
trap 'echo "offline build failed at line $LINENO" >&2' ERR
sha256sum --check --strict ../../pins
echo 'Checking detached source snapshots after cache preparation'
python3 -I -B ../../source-check.py "$1" > /tmp/source-state
cmp ../source-state /tmp/source-state
echo 'Source snapshots match'
python3 -I -B -u ../../replay.py BUILD
sha256sum --check --strict ../../pins
BUILD
chown -hR root:root "$objects"
chmod -R go-w,a+rX "$objects"
for stage in ModularLower InstanceAudit; do
    emit AUDIT "$stage"
    sandbox offline "$project" "" /usr/bin/python3 -I -B -u "$base/replay.py" "$stage"
done
# Probe only the named declarations in Graph. The original module tree and
# both upstream audits remain untouched. The new source is outside lean/.
stage=INTERFACE
trace INTERFACE
cat >"$base/Interface.lean" <<'INTERFACE_SOURCE'
import ModFrege.Graph
#check ModFrege.Ports.logarithmic
#check ModFrege.Ports.lower
#print axioms ModFrege.Ports.logarithmic
#print axioms ModFrege.Ports.lower
INTERFACE_SOURCE
chmod 0444 "$base/Interface.lean"
sandbox offline "$project" "" /usr/bin/python3 -I -B -u "$base/replay.py" "$stage"

stage=CHECK
trace CHECK
(cd "$project" && sha256sum --check --strict ../../pins)
python3 -I -B - "$project" "$logs" "$run" "$expires" 4>&- 9>&- <<'CHECK' | relay
import base64, hashlib, pathlib, re, sys, time, zlib
project, logs = map(pathlib.Path, sys.argv[1:3])
run, expires = sys.argv[3:]
def require(ok, code):
    if not ok:
        raise SystemExit(code)
def emit(stage, payload):
    require(time.time() < int(expires), 70)
    print(f"FREGE_BUILD {run} {stage} {payload}", flush=True)
allowed = {"propext", "Classical.choice", "Quot.sound"}
groups = "RankApprox PhaseCheck SpectrumCheck ModFrege Rademacher GUEModel GUEBarrier GUEStein GUEWindow ModTree".split()
reports = {}
for name, qty in (("ModularLower",14), ("InstanceAudit",1)):
    path = logs/(name+".log")
    require(0 < path.stat().st_size <= 1048576, 64)
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    require(not re.search(r"\b(?:sorry|sorryAx|native_decide)\b|\berror:", text), 65)
    expected = re.findall(r"^#print axioms ([\w.]+)$", (project/(name+".lean")).read_text(), re.M)
    axioms = re.findall(r"'([\w.]+)'\s+(?:depends on axioms:\s*\[([^\]]*)\]|does not depend on any axioms)", text)
    require(len(axioms)==len(set(expected))==qty and [k for k,_ in axioms]==expected, 66)
    for _, deps in axioms:
        items = [d.strip() for d in deps.split(",")] if deps else []
        require(len(items)==len(set(items)) and set(items)<=allowed, 67)
    if name=="ModularLower":
        counts = re.findall(r"(?:^|\s)("+"|".join(groups)+r"):\s*([1-9]\d*)\s*$", text, re.M)
        require([k for k,_ in counts]==groups, 68)
        total = sum(int(n) for _,n in counts)
        checked = re.findall(r"Axiom check passed for\s+(\d+)\s+project theorems", text)
        require(total==1459 and checked==[str(total)], 69)
    reports[name] = raw

# Validate the two #checks and their axiom reports in source order. Retain
# exact CLI bytes. Remove only location and info labels from the working copy.
path = logs/"INTERFACE.log"
require(0 < path.stat().st_size <= 64*480, 71)
interface = path.read_bytes()
text = interface.decode("utf-8").replace("\r\n","\n")
require(not re.search(r"(?i)\b(error|panic|sorry|sorryAx|admit|native_decide|unsafeCast|ofReduceBool|ofReduceNat)\b"
                      r"|[\x00-\x08\x0b-\x1f\x7f-\x9f]", text), 72)
text = re.sub(r"(?m)^[ \t]*(?:info:[ \t]*)?(?:(?:[./\w-]+/)?Interface\.lean:"
              r"[0-9]+:[0-9]+:[ \t]*(?:info:[ \t]*)?)?", "", text)
names = ["ModFrege.Ports.logarithmic", "ModFrege.Ports.lower"]
checks = list(re.finditer(r"(?m)^(ModFrege\.Ports\.(?:logarithmic|lower))(?=\s|$)", text))
axioms = list(re.finditer(r"(?m)^'([\w.]+)'\s+(?:does\s+not\s+depend\s+on\s+any\s+axioms|"
                          r"depends\s+on\s+axioms:\s*\[([A-Za-z0-9_.,\s]+)\])[ \t]*$", text))
require([m[1] for m in checks]==names and [m[1] for m in axioms]==names
        and checks[-1].end()<axioms[0].start(), 73)
require(not text[:checks[0].start()].strip() and not text[axioms[0].end():axioms[1].start()].strip()
        and not text[axioms[1].end():].strip() and not re.search(r"\baxioms?\b", text[:axioms[0].start()]), 74)
for match in axioms:
    items = [d.strip() for d in match[2].split(",")] if match[2] is not None else []
    require(len(items)==len(set(items)) and set(items)<=allowed, 75)
for name, raw in reports.items():
    data = base64.b64encode(zlib.compress(raw,9)).decode("ascii")
    chunks = [data[i:i+640] for i in range(0,len(data),640)]
    require(len(chunks)<=256, 64)
    for i, chunk in enumerate(chunks,1):
        emit("DATA",f"{name}:{i}:{len(chunks)}:{chunk}")
encoded = base64.b64encode(interface).decode("ascii")
chunks = [encoded[i:i+640] for i in range(0,len(encoded),640)]
require(1 <= len(chunks) <= 64, 76)
for i, chunk in enumerate(chunks,1):
    emit("INTERFACE",f"{i}:{len(chunks)}:{chunk}")
emit("INTERFACE_SHA",hashlib.sha256(interface).hexdigest())
emit("OK",str(total)+":"+":".join(hashlib.sha256(raw).hexdigest() for raw in reports.values()))
CHECK
