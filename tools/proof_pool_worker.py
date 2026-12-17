"""Autonomous Lean proof search over the institute's sealed public statement queues."""

import base64
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from hashlib import sha256
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import zlib

SRC = Path("/srv/verification/release")
ROOT = Path("/var/lib/institute-proof-pool")
LEAN = "/srv/verification/lean/bin/lean"
MANIFEST = "0ec15956952417961c219d4173fd5476c111cd043d64e1d8d36ec13ca832afff"
SEATS = 12
DECL = re.compile(r"(?m)^(?:private )?(?:theorem|lemma) ([A-Za-z_][A-Za-z0-9_']*)\b")
SAFE = {"propext", "Quot.sound", "Classical.choice"}
BLOCK = re.compile(
    r"\b(sorry|admit|axiom|unsafe|native_decide|run_tac|run_cmd|extern|elab|macro)\b|#eval"
)
CANDIDATES = {
    "direct": "by\n  first | rfl | assumption | exact True.intro | contradiction",
    "normalize": "by\n  simp_all",
    "arithmetic": "by\n  omega",
    "closure": "by\n  grind",
    "split": "by\n  intros\n  simp_all <;> first | omega | grind",
    "cases": "by\n  intros\n  repeat constructor\n  all_goals first | assumption | omega | simp_all | grind",
}


def ident(data):
    return sha256(data).hexdigest()


def discover(root):
    manifest = (root / "SHA256SUMS").read_bytes()
    if ident(manifest) != MANIFEST:
        raise ValueError("different public release")
    groups = defaultdict(deque)
    used = set()
    for line in manifest.decode().splitlines():
        signature, rel = line.split("  ", 1)
        if not re.fullmatch(r"[a-z-]+/[A-Za-z]+\.lean", rel):
            continue
        path = root / rel
        if path.resolve() != path or not path.is_file() or ident(path.read_bytes()) != signature:
            raise ValueError("source mismatch")
        text = path.read_text()
        if BLOCK.search(text):
            raise ValueError("unsupported input")
        matches = list(DECL.finditer(text))
        for i, match in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            head = text[match.start() : end]
            mark = re.search(r":=\s*by\b", head)
            if not mark or ":=" in head[: mark.start()]:
                continue
            statement = head[: mark.start() + 2]
            name = match[1]
            group = rel.split("/")[0]
            key = ident((rel + "\n" + statement).encode())
            if key in used:
                continue
            used.add(key)
            # Only the prefix before the original proof is ever compiled by the agents.
            groups[group].append(
                dict(
                    id=key,
                    group=group,
                    lemma=name,
                    rel=rel,
                    prefix=text[: match.start()] + statement,
                    statement=statement,
                    original=head[mark.end() - 2 :].strip(),
                )
            )
    return [
        row for round_ in zip_longest(*[groups[g] for g in sorted(groups)]) for row in round_ if row
    ]


# A task may also be a named local assertion or a case branch. Its statement,
# context, sibling goals, and final theorem are immutable.
LOCAL_METHODS = {
    "reflexive": "rfl",
    "premise": "assumption",
    "normalize": "simp_all",
    "arithmetic": "omega",
    "closure": "grind",
    "simplify": "simp",
    "split": "constructor <;> simp_all",
    "derive": "simp_all <;> grind",
}


def local_jobs(parent):
    body = parent["original"]
    # Nothing after this declaration (such as a namespace end) is available.
    body = re.split(r"\n(?=\S)", body, maxsplit=1)[0].rstrip()
    lines = body.splitlines()
    for i, line in enumerate(lines):
        indent = len(line) - len(line.lstrip())
        if indent < 1:
            continue
        text = line.strip()
        if text.startswith("· "):
            cut = line.index("·") + 1
            head = " "
        elif text.startswith("have ") and " : " in line and ":=" in line:
            cut = line.index(":=") + 2
            head = " by "
        elif text.startswith(("case ", "| ")) and "=>" in line:
            cut = line.index("=>") + 2
            head = " "
        else:
            continue
        end = i + 1
        while end < len(lines) and (
            not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent
        ):
            end += 1
        old = "\n".join([line[cut:]] + lines[i + 1 : end]).strip()
        if not old or "/-" in old or "-/" in old:
            continue
        before = "\n".join(lines[:i] + [line[:cut]]) + head
        tail = "\n" + "\n".join(lines[end:])
        key = ident((parent["id"] + "\n" + str(i) + "\n" + old).encode())
        job = dict(
            id=key,
            parent=parent["id"],
            group=parent["group"],
            rel=parent["rel"],
            lemma=parent["lemma"] + "_step" + str(i + 1),
            target=parent["lemma"],
            statement=parent["statement"],
            prefix=parent["prefix"] + " " + before,
            tail=tail,
            original=old,
            step=i + 1,
        )
        if list(portfolio(job)):
            yield job


def next_jobs(parents, receipts):
    # Use only exhausted parents. Successful and interrupted work is never replayed.
    by_id = {row["id"]: row["state"] for row in receipts}
    if len(by_id) != len(receipts) or set(by_id) != {p["id"] for p in parents}:
        raise ValueError("parent coverage mismatch")
    grouped = defaultdict(list)
    for parent in parents:
        if by_id[parent["id"]] == "exhausted":
            group = list(local_jobs(parent))
            if group:
                grouped[parent["group"]].append(group)
    # Interleave source queues, then interleave parents within each source.
    ready = []
    for name in sorted(grouped):
        ready.append([t for row in zip_longest(*grouped[name]) for t in row if t])
    return [task for row in zip_longest(*ready) for task in row if task]


def local_methods(task):
    original = " ".join(re.sub(r"--[^\n]*", "", task["original"]).split())
    if original.startswith("by "):
        original = original[3:].strip()
    order = [
        "normalize",
        "closure",
        "arithmetic",
        "simplify",
        "premise",
        "reflexive",
        "derive",
        "split",
    ]
    if "omega" in original or "≤" in original:
        order.insert(0, "arithmetic")
    if "exact" in original:
        order.insert(0, "premise")
    for key in dict.fromkeys(order):
        # Never accept a spelling-only change or a longer local derivation.
        if len(LOCAL_METHODS[key]) < len(original):
            yield key


def portfolio(task):
    if "parent" in task:
        for method in local_methods(task):
            if task.get("only", method) == method:
                yield method
        return
    # No grammar expansion or code from outside the frozen task corpus.
    statement = task["statement"]
    order = []
    if re.search(r"[≤≥<>+]|\b(?:Int|Nat)\b", statement):
        order.append("arithmetic")
    if "↔" in statement or "∧" in statement:
        order.append("cases")
    order += ["normalize", "closure", "direct", "split"]
    if definitions(task):
        order.extend(["expand", "deduce"])
    if "→" in statement:
        order.append("cases")
    # Skip any verbatim reuse, including an original single tactic in one branch.
    old = " ".join(task["original"].split())
    for key in dict.fromkeys(order):
        body = " ".join(strategy(task, key).split())
        if old.startswith(body) or (
            key == "direct" and re.match(r"by (rfl|assumption|contradiction)\b", old)
        ):
            continue
        yield key


def definitions(task):
    # Select only definitions that actually occur in this statement.
    symbols = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", task["statement"]))
    prior = re.findall(
        r"(?m)^(?:private )?(?:def|abbrev) ([A-Za-z_][A-Za-z0-9_]*)\b", task["prefix"]
    )
    return list(dict.fromkeys(name for name in prior if name in symbols))[:5]


def strategy(task, method):
    if method in ("expand", "deduce"):
        suffix = " <;> grind" if method == "deduce" else ""
        return "by\n  simp_all [" + ", ".join(definitions(task)) + "]" + suffix
    return CANDIDATES[method]


def candidate(task, method):
    if "parent" in task:
        return (
            task["prefix"]
            + LOCAL_METHODS[method]
            + task["tail"]
            + "\n#print axioms "
            + task["target"]
            + "\n"
        )
    return task["prefix"] + " " + strategy(task, method) + "\n#print axioms " + task["lemma"] + "\n"


def accepted(result):
    if result.returncode or "sorry" in result.stdout:
        return False
    lines = re.findall(
        r"(?m)^'.+' (?:does not depend on any axioms|depends on axioms: \[([^\]]+)\])$",
        result.stdout,
    )
    return len(lines) == 1 and (not lines[0] or set(lines[0].split(", ")) <= SAFE)


def store(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")))
    tmp.replace(path)


def broadcast(obj):
    raw = json.dumps(obj, separators=(",", ":")).encode()
    wire = b"PROOF_POOL_V1 " + ident(raw).encode() + b" " + base64.b64encode(zlib.compress(raw, 5))
    os.write(1, b"\n" + wire + b"\n")


def compile_lean(tmp, src, cache, output=None):
    (tmp / "Attempt.lean").write_text(src)
    args = [LEAN, "-j1", "-DmaxHeartbeats=400000", "Attempt.lean"]
    if output is not None:
        args += ["-o", str(output)]
    return subprocess.run(
        args,
        env=dict(os.environ, LEAN_PATH=str(cache), LEAN_NUM_THREADS="1"),
        cwd=tmp,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=35,
        text=True,
        errors="replace",
    )


def build_imports(path):
    path.mkdir(exist_ok=True)
    for unit in ("Reduction", "Model", "Semantics", "Upper", "Trees", "Lower", "Sets"):
        name = unit + ".lean"
        # Compile under the original name so imported module names agree.
        (path / name).write_bytes((SRC / "depth-four" / name).read_bytes())
        done = subprocess.run(
            [LEAN, "-j1", "-o", unit + ".olean", name],
            cwd=path,
            timeout=120,
            env=dict(os.environ, LEAN_PATH=str(path), LEAN_NUM_THREADS="1"),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if done.returncode:
            raise RuntimeError("import failed " + unit)


class Pool:
    def __init__(self, cfg, work):
        self.run = cfg["run"]
        self.until = cfg["expires"] - 120
        self.lock = threading.Lock()
        self.current = {}
        self.closed = {}
        self.peak = 0
        self.total = len(work)
        self.groups = len({t["group"] for t in work})
        self.pending = deque()
        self.halt = threading.Event()
        self.by_id = {t["id"]: t for t in work}
        self.register(work)

    def register(self, work):
        for task in work:
            path = ROOT / (task["id"] + ".json")
            if path.exists():
                prior = json.loads(path.read_text())
                if prior["run"] != self.run or prior["id"] != task["id"]:
                    raise ValueError("receipt mismatch")
                if prior["state"] in ("search", "candidate"):
                    prior.update(state="interrupted", end=time.time())
                    store(path, prior)
                self.closed[task["id"]] = prior
                self.expand(prior)
            else:
                self.pending.append(task)

    def expand(self, receipt):
        task = self.by_id[receipt["id"]]
        if "parent" in task or receipt["state"] != "exhausted":
            return
        additions = [t for t in local_jobs(task) if t["id"] not in self.by_id]
        self.by_id.update({t["id"]: t for t in additions})
        self.register(additions)

    def ready(self):
        return not self.halt.is_set() and time.time() < self.until and not (ROOT / "STOP").exists()

    def record(self, row):
        store(ROOT / (row["id"] + ".json"), row)

    def step(self, row, method):
        with self.lock:
            row.update(steps=row["steps"] + 1, progress=time.time(), method=method)
            self.current[row["seat"]] = row.copy()
            self.peak = max(self.peak, len(self.current))

    def search(self, seat, task):
        row = {k: task[k] for k in ("id", "group", "lemma")}
        row.update(run=self.run, start=time.time(), seat=seat, state="search", steps=0)
        self.record(row)
        try:
            with TemporaryDirectory(dir=ROOT) as temp:
                remaining = list(portfolio(task))
                while remaining and self.ready():
                    action = remaining.pop(0)
                    source = candidate(task, action)
                    self.step(row, action)
                    try:
                        result = compile_lean(Path(temp), source, ROOT / "research")
                    except subprocess.TimeoutExpired:
                        row["timeouts"] = row.get("timeouts", 0) + 1
                        if row["timeouts"] >= 2 or not remaining:
                            raise
                        continue
                    if accepted(result):
                        row.update(state="candidate", proof=ident(source.encode()))
                        break
                    # Pick the next tactic from feedback on this exact goal.
                    if (
                        "unknown module" in result.stdout
                        or "object file" in result.stdout
                        and "does not exist" in result.stdout
                    ):
                        raise ValueError("unsupported environment")
                    action = "closure" if "unsolved goals" in result.stdout else "normalize"
                    if action in remaining:
                        remaining.remove(action)
                        remaining.insert(0, action)
                if row["state"] == "search":
                    row["state"] = "exhausted" if not remaining else "interrupted"
        except Exception as exc:
            row.update(state="failed", error=type(exc).__name__)
        finally:
            row["end"] = time.time()
            self.record(row)
            with self.lock:
                self.current.pop(seat, None)
                self.closed[row["id"]] = row.copy()
        return row

    def review(self, row):
        # Separate worker, clean directory and independently built import cache.
        candidate_text = candidate(self.by_id[row["id"]], row["method"])
        try:
            with TemporaryDirectory(dir=ROOT) as tmp:
                result = compile_lean(
                    Path(tmp), candidate_text, ROOT / "review", Path(tmp) / "Audit.olean"
                )
                ok = (
                    accepted(result)
                    and ident(candidate_text.encode()) == row["proof"]
                    and (Path(tmp) / "Audit.olean").stat().st_size > 0
                )
            row.update(state="verified" if ok else "rejected", reviewed=time.time())
        except Exception as exc:
            row.update(state="rejected", error=type(exc).__name__)
        self.record(row)
        with self.lock:
            self.closed[row["id"]] = row.copy()

    def emit(self, drained=False):
        with self.lock:
            live = list(self.current.values())
            completed = list(self.closed.values())

        def compact(r):
            return {k: v for k, v in r.items() if k not in ("run", "progress", "group", "lemma")}

        broadcast(
            dict(
                run=self.run,
                at=time.time(),
                peak=self.peak,
                pending=len(self.pending),
                drained=drained,
                active=live,
                ended=[compact(r) for r in completed],
            )
        )

    def run_all(self):
        free = deque(range(SEATS))
        running = {}
        checks = set()
        tick = 0
        with (
            ThreadPoolExecutor(max_workers=SEATS) as pool,
            ThreadPoolExecutor(max_workers=3) as audit,
        ):
            while True:
                while self.pending and free and self.ready():
                    seat = free.popleft()
                    running[pool.submit(self.search, seat, self.pending.popleft())] = seat
                if not running and not checks:
                    break
                ready, _ = wait(set(running) | checks, timeout=1, return_when=FIRST_COMPLETED)
                for finished in ready:
                    if finished in checks:
                        checks.remove(finished)
                        finished.result()
                        continue
                    seat = running.pop(finished)
                    free.append(seat)
                    receipt = finished.result()
                    self.expand(receipt)
                    if receipt["state"] == "candidate":
                        checks.add(audit.submit(self.review, receipt))
                    if (
                        receipt["state"] == "failed"
                        and sum(r["state"] == "failed" for r in list(self.closed.values())) >= 5
                    ):
                        self.halt.set()
                if time.monotonic() - tick > 7:
                    self.emit()
                    tick = time.monotonic()
        self.emit(drained=not self.pending)


if __name__ == "__main__":
    if Path.cwd() != ROOT:
        raise SystemExit(2)
    config = json.loads(Path("/opt/institute-proof-pool/run.json").read_text())
    if time.time() < config["expires"] - 120:
        jobs = discover(SRC)
        if config.get("parent_run"):
            receipts = [json.loads((ROOT / (t["id"] + ".json")).read_bytes()) for t in jobs]
            if any(r.get("run") != config["parent_run"] for r in receipts):
                raise ValueError("unexpected parent run")
            jobs = next_jobs(jobs, receipts)
        if len(jobs) != config["count"]:
            raise ValueError("different work list")
        with ThreadPoolExecutor(2) as setup:
            list(setup.map(build_imports, [ROOT / "research", ROOT / "review"]))
        Pool(config, jobs).run_all()
