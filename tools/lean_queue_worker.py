"""One offline, unprivileged consumer of a signed Lean dependency closure.

The dispatcher verifies the order signature, enforces three unique job keys
and commits the one-shot claim before starting the private systemd unit.
Only data crosses that boundary. No manuscript-supplied verifier is loaded.
"""
from hashlib import sha256
import json
from itertools import combinations
import os
from pathlib import Path
import re
import resource
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile


JOBS = Path("/opt/lean-queue/jobs")
LEAN = Path("/srv/verification/lean/bin/lean")
# Linux x86-64 executable from the verified Lean 4.19.0 release.
LEAN_SHA = "92c3d35b5bfaa5e0fea413a775d504cf46cd95e1345df61c2274f76779e7e023"
TIMEOUT = 60
SOURCE_LIMIT = 128 * 1024
OUTPUT_LIMIT = 64 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
NAME = r"[A-Za-z][A-Za-z_0-9]{0,63}"
TARGET = re.compile(rf"{NAME}\.{NAME}")
AXIOMS = ("propext", "Classical.choice", "Quot.sound")
POOL_TARGET = "Pool.result"
EXIT = {"verified": 0, "failed": 1, "timeout": 1, "rejected": 2}
DIAGNOSTICS = {"verified": {"ok"}, "failed": {"lean", "inspection", "output_limit", "process"},
               "timeout": {"timeout"}, "rejected": {"input", "isolation", "toolchain"}}

# An additional syntax gate on the authenticated source. No strings, comments,
# command escapes, antiquotations, attributes, directives or imports.
TEXT = re.compile(r"[A-Za-z0-9_'.\n ()+,;:<=>?{}\[\]|^*¬·×→↔∀∃∈∧∨≠≤⊢▸⟨⟩]+")
BLOCK = re.compile(
    r"\b(?:import|prelude|module|namespace|section|end|open|set_option|export|def|abbrev|"
    r"theorem|lemma|example|constant|axiom|sorry|sorryAx|admit|native_decide|unsafe|unsafeCast|"
    r"extern|implemented_by|opaque|partial|meta|elab|elab_rules|macro|macro_rules|notation|"
    r"syntax|attribute|initialize|builtin_initialize|run_tac|run_cmd|run_elab|eval|"
    r"IO|Lean|System|loadDynlib|loadPlugin|password|api_key|access_token|authorization)\b"
    r"|(?<![A-Za-z0-9_])'|[A-Za-z0-9_]{65}|gh[pousr]_|github_pat_|AIza")
DECL = re.compile(rf"(?:abbrev|def|theorem) ({NAME})\b")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()


def task_id(task):
    return sha256(encode(task)).hexdigest()


def _require(test):
    if not test:
        raise ValueError("unverified Lean task")


def _task(task):
    _require(type(task) is dict and set(task) == {"source", "fragment", "target", "axioms"})
    for field in ("source", "fragment"):
        _require(type(task[field]) is str and SHA.fullmatch(task[field]))
    target, deps = task["target"], task["axioms"]
    _require(task["source"] != task["fragment"] and type(target) is str and TARGET.fullmatch(target))
    # Already checked sources can be dependencies, never a new queue target.
    _require(not target.startswith(("Preview.", "ClockTargets.")) and target != "Masked.exactMask")
    _require(type(deps) is list and deps == [a for a in AXIOMS if a in deps])


def check(task, data):
    """Check signed metadata against the bytes and the exact final theorem, without running Lean."""
    _task(task)
    _require(type(data) is bytes and 0 < len(data) <= SOURCE_LIMIT
             and sha256(data).hexdigest() == task["fragment"])
    text = data.decode().replace("«prefix»", "prefix")
    _require(TEXT.fullmatch(text) and text.startswith("set_option autoImplicit false\n"))
    scope = last = None
    closed, declared = set(), set()
    in_body = False
    for line in text.splitlines()[1:]:
        if not line.strip():
            continue
        if line.startswith(" "):
            _require(in_body and not BLOCK.search(line))
            continue
        in_body = False
        if line.startswith("namespace "):
            name = line[10:]
            _require(scope is None and re.fullmatch(NAME, name))
            scope = name
        elif line.startswith("end "):
            _require(scope and line == "end " + scope)
            closed.add(scope)
            scope = None
        elif line.startswith("open "):
            _require(scope and line[5:] in closed)
        else:
            decl = DECL.match(line)
            _require(scope and decl and not BLOCK.search(line[decl.end():]))
            name = scope + "." + decl[1]
            _require(name not in declared)
            declared.add(name)
            last = name if line.startswith("theorem ") else None
            in_body = True
    _require(scope is None and last == task["target"])


def validate_source(task, data):
    try:
        check(task, data)
        return True
    except (TypeError, ValueError):
        return False


def _expected(task):
    deps = task["axioms"]
    suffix = "depends on axioms: [" + ", ".join(deps) + "]" if deps else "does not depend on any axioms"
    return ("'" + task["target"] + "' " + suffix + "\n").encode()


def _receipt(task, state, code, output=None):
    location = re.search(rb"(?m)^(?:<stdin>|stdin):(\d{1,7}):(\d{1,7}):", output or b"")
    diagnostic = dict(code=code, line=int(location[1]) if location else None,
                      column=int(location[2]) if location else None,
                      digest=sha256(output).hexdigest() if output is not None else None)
    return dict(id=task_id(task), source=task["source"], fragment=task["fragment"], target=task["target"],
                state=state, axioms=task["axioms"] if state == "verified" else [], diagnostic=diagnostic)


def _inspections(task):
    """Only the new single-theorem pool format permits a subset of the standard axioms.

    Preserve exact, predeclared dependencies for the reviewed manuscript closures.
    Bind both the actual list and the hash of Lean's complete output to the receipt.
    """
    if task["target"] == POOL_TARGET and task["axioms"] == list(AXIOMS):
        for count in range(len(AXIOMS) + 1):
            for actual in combinations(AXIOMS, count):
                yield list(actual), _expected(dict(task, axioms=list(actual)))
    else:
        yield task["axioms"], _expected(task)


def _inspect(task, output):
    for deps, expected in _inspections(task):
        if output == expected:
            return dict(_receipt(task, "verified", "ok", output), axioms=deps)
    return _receipt(task, "failed", "inspection", output)


def validate(task, result):
    """Accept only a redacted receipt bound to this task. Check state separately for success."""
    try:
        _task(task)
        state, diag = result["state"], result["diagnostic"]
        code = diag["code"]
        _require(code in DIAGNOSTICS[state])
        if state == "verified":
            return any(result == dict(_receipt(task, "verified", "ok", raw), axioms=deps)
                       for deps, raw in _inspections(task))
        expected = _receipt(task, state, code)
        if code in ("lean", "inspection", "output_limit"):
            _require(SHA.fullmatch(diag["digest"]))
            if diag["line"] is not None or diag["column"] is not None:
                _require(all(type(diag[k]) is int and 0 <= diag[k] < 10**7 for k in ("line", "column")))
            expected["diagnostic"].update({k: diag[k] for k in ("digest", "line", "column")})
        return result == expected
    except (KeyError, TypeError, ValueError):
        return False


def _read(path, limit):
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == 0
             and not info.st_mode & 0o022 and 0 < info.st_size <= limit and path.resolve() == path)
    with path.open("rb") as stream:
        _require(os.path.samestat(info, os.fstat(stream.fileno())))
        raw = stream.read(limit + 1)
        _require(len(raw) == info.st_size and info.st_ctime_ns == os.fstat(stream.fileno()).st_ctime_ns)
    return raw


def _load(args):
    source, order = map(Path, args)
    folder = order.parent
    _require(folder.parent == JOBS and SHA.fullmatch(folder.name) and order.name == "task.json"
             and source == folder / "Main.lean" and folder.resolve() == folder)
    for directory in (JOBS.parent, JOBS, folder):
        st = directory.lstat()
        _require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
    raw = _read(order, 1024)
    task = json.loads(raw)
    _task(task)
    _require(raw == encode(task) and folder.name == task_id(task))
    return task, source


def _limits():
    _require(os.geteuid() != 0 and "NoNewPrivs:\t1" in Path("/proc/self/status").read_text())
    for kind, value in ((resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, OUTPUT_LIMIT),
                        (resource.RLIMIT_AS, 4 << 30), (resource.RLIMIT_CPU, TIMEOUT)):
        _, hard = resource.getrlimit(kind)
        cap = value if hard == resource.RLIM_INFINITY else min(hard, value)
        resource.setrlimit(kind, (cap, cap))


def _run(task, source):
    code = "input"
    try:
        data = _read(source, SOURCE_LIMIT)
        check(task, data)
        code = "isolation"
        _limits()
        code = "toolchain"
        _require(sha256(_read(LEAN, 1 << 20)).hexdigest() == LEAN_SHA)
    except (OSError, ValueError, RuntimeError):
        return _receipt(task, "rejected", code)
    command = ("\n#print axioms " + task["target"] + "\n").encode()
    try:
        with TemporaryDirectory(dir="/tmp") as cwd, TemporaryFile(dir=cwd) as log:
            proc = subprocess.run(
                [str(LEAN), "-j1", "-DwarningAsError=true", "--stdin"],
                cwd=cwd, input=data + command, timeout=TIMEOUT, stdout=log, stderr=subprocess.STDOUT,
                env={"PATH": "/nonexistent", "LANG": "C.UTF-8", "HOME": cwd,
                     "TMPDIR": cwd, "LEAN_NUM_THREADS": "1"})
            log.seek(0)
            raw = log.read(OUTPUT_LIMIT)
    except subprocess.TimeoutExpired:
        return _receipt(task, "timeout", "timeout")
    except OSError:
        return _receipt(task, "failed", "process")
    if len(raw) == OUTPUT_LIMIT:
        return _receipt(task, "failed", "output_limit", raw)
    if proc.returncode:
        return _receipt(task, "failed", "lean", raw)
    return _inspect(task, raw)


def main():
    try:
        task, source = _load(sys.argv[1:])
    except (OSError, TypeError, ValueError, RuntimeError):
        # No trusted identity exists to which a receipt could be attached.
        print('{"state":"rejected","diagnostic":{"code":"input"}}', flush=True)
        return 2
    result = _run(task, source)
    print(encode(result).decode(), flush=True)
    return EXIT[result["state"]]


if __name__ == "__main__":
    raise SystemExit(main())
