"""One sealed Lean check. The offline scheduler owns the lease and durable one-shot claim."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


SOURCE = Path(__file__).resolve().parents[1] / "proofs/ClockTargets.lean"
REVISION = "a5c6100c9278eab24302714dc05b277c1a03443e3fe938cfbda078b356cc21c9"
LEAN = "/srv/verification/lean/bin/lean"
REQUIRED = frozenset(("propext", "Quot.sound"))

# New approvals must pin both the full text and each dependency closure here.
# Hashes cover source bytes before the fixed inspection commands are appended.
APPROVED = {
    REVISION: ("ClockTargets", {
        "noUniformDegree": (("Often", "FiniteIntersection"),
                            "6bbed873d24b32888852ceed0266d6868156118813d82982df73e3468438dcca"),
        "conditionalExclusion": (("Often", "FiniteIntersection", "noUniformDegree"),
                                 "efaee4a90eac6e2a6b13823cf0015a7dccb66ace092bc306b9dbaae7df9ff756"),
        "pairBounds": (("pairLength",),
                       "9b7c6fb8e1d09314f4c3a0a4850b98bf263ceded75eb4630ace27461cee1e83b"),
        "clockBound": (("pairLength", "pairBounds"),
                       "a882b0a37d112525d5561cb2b5cec3526a4377472a3b91ebc4db9dcc4984298b"),
        "pairLinear": (("pairLength",),
                       "1bac3ddba4109fcc6c87a6feab3883b90acd35a8300fffc58224349fb6de4374"),
        "rowDegree": (("pairLength", "pairBounds", "pairLinear"),
                      "dba392697cfb90282bd20f408366712f0d19be3c064b73452d715f541234154e"),
    }, frozenset(("noUniformDegree", "conditionalExclusion"))),
}


def _task(revision, index):
    _, targets, _ = APPROVED[revision]
    if type(index) is not int or not 0 <= index <= len(targets):
        raise ValueError("unapproved target")
    names = list(targets) if not index else [list(targets)[index - 1]]
    fragment = targets[names[0]][1] if index else revision
    return dict(index=index, source=revision, fragment=fragment, theorems=names)


def _units(source):
    revision = sha256(source).hexdigest()
    if revision not in APPROVED:
        raise ValueError("unapproved source")
    namespace, targets, _ = APPROVED[revision]
    header, *blocks, footer = source.split(b"\n\n")
    if not header.endswith(b"namespace " + namespace.encode()) or footer != b"end " + namespace.encode() + b"\n":
        raise ValueError("unexpected namespace")
    declarations, names = {}, []
    for block in blocks:
        (kind, name), = re.findall(r"^(def|theorem) (\w+)\b", block.decode(), re.MULTILINE)
        declarations[name] = block
        if kind == "theorem":
            names.append(name)
    if names != list(targets) or len(declarations) != len(blocks):
        raise ValueError("unexpected declarations")
    units = [(_task(revision, 0), source)]
    for i, name in enumerate(names, 1):
        # Rebuild dependencies from their actual definitions and proofs, in
        # source order. No prior theorem is introduced as a new assumption.
        required = (*targets[name][0], name)
        text = b"\n\n".join([header, *(declarations[n] for n in required), footer])
        task = _task(revision, i)
        if sha256(text).hexdigest() != task["fragment"]:
            raise ValueError("unexpected dependency closure")
        units.append((task, text))
    return units


def catalog(source: bytes):
    """Public task identities only. The local controller can compute these without Lean."""
    return [task for task, _ in _units(source)]


def validate(task, result):
    """Validate identity and receipt shape. Only state='verified' denotes a successful check."""
    try:
        expected = _task(task["source"], task["index"])
        state, axioms = result["state"], result["axioms"]
        if (type(result["index"]) is not int or task != expected
                or result != dict(expected, state=state, axioms=axioms)):
            return False
        if state in ("failed", "timeout"):
            return axioms == {}
        if state != "verified" or not isinstance(axioms, dict) or set(axioms) != set(expected["theorems"]):
            return False
        independent = APPROVED[task["source"]][2]
        return all(isinstance(deps, list) and len(set(deps)) == len(deps)
                   and set(deps) == (frozenset() if name in independent else REQUIRED)
                   for name, deps in axioms.items())
    except (KeyError, TypeError, ValueError):
        return False


def _inspect(namespace, names, output):
    lines = output.decode().splitlines()
    if len(lines) != len(names):
        raise ValueError("missing or extra Lean output")
    axioms = {}
    for name, line in zip(names, lines):
        prefix = f"'{namespace}.{name}' "
        if not line.startswith(prefix):
            raise ValueError("unexpected theorem")
        tail = line[len(prefix):]
        if tail == "does not depend on any axioms":
            axioms[name] = []
        else:
            match = re.fullmatch(r"depends on axioms: \[([A-Za-z., ]+)\]", tail)
            if not match:
                raise ValueError("unexpected axiom report")
            axioms[name] = match[1].split(", ")
    return axioms


def _run(task, text):
    namespace = APPROVED[task["source"]][0]
    names = task["theorems"]
    commands = "".join(f"#print axioms {namespace}.{name}\n" for name in names)
    failed = dict(task, state="failed", axioms={})
    try:
        with TemporaryDirectory(dir=Path.cwd()) as cwd:
            proc = subprocess.run(
                [LEAN, "-j1", "-DwarningAsError=true", "--stdin"],
                input=text + b"\n" + commands.encode(), cwd=cwd, timeout=60,
                env={"HOME": cwd, "TMPDIR": cwd, "PATH": "/nonexistent",
                     "LANG": "C.UTF-8", "LEAN_NUM_THREADS": "1"},
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode:
            return failed
        result = dict(task, state="verified", axioms=_inspect(namespace, names, proc.stdout))
        return result if validate(task, result) else failed
    except subprocess.TimeoutExpired:
        return dict(failed, state="timeout")
    except (ValueError, OSError):
        return failed


def main():
    try:
        path, arg = sys.argv[1:]
        if not re.fullmatch(r"/opt/clock-agent/jobs/[a-f0-9]{64}/Main\.lean", path) or not re.fullmatch(r"0|[1-9]\d?", arg):
            raise ValueError("invalid job")
        source = Path(path)
        if source.resolve(strict=True) != source or not source.is_file() or source.stat().st_size > 1048576:
            raise ValueError("invalid source path")
        task, text = _units(source.read_bytes())[int(arg)]
    except (OSError, ValueError, IndexError, KeyError, RuntimeError):
        print('{"index":-1,"state":"failed","source":"","fragment":"","theorems":[],"axioms":{}}')
        return 2
    result = _run(task, text)
    print(json.dumps(result, separators=(",", ":")), flush=True)
    return 0 if result["state"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
