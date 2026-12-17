"""VM-only Lean inbox poller. No credentials, outbound API or raw compiler logs."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, suppress
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import re
import tempfile
import time
import zlib


WORK = "/srv/analysis/work"
ATTRIBUTE = "/computeMetadata/v1/instance/attributes/analysis-lean-inbox"
MAX_BYTES = 256 * 1024
PARALLEL = 3
DIAGNOSTIC = re.compile(
    r"(?:syntax|unknown_name|type_mismatch|unsolved_goals|tactic_failed|resource_limit|"
    r"invalid_binder|unsupported|compile_error)(?: [0-9]{1,5}:[0-9]{1,5})?"
)
AXIOMS = {"Classical.choice", "Quot.sound", "propext"}
REASONS = {"accepted", "invalid_source", "sandbox_unavailable", "timeout",
           "compile_error", "axioms", "inconsistent"}


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def metadata():
    # No redirects, proxies, service account endpoints or user-supplied paths.
    with closing(http.client.HTTPConnection("169.254.169.254", timeout=3)) as conn:
        conn.request("GET", ATTRIBUTE, headers={"Metadata-Flavor": "Google"})
        response = conn.getresponse()
        if response.status != 200 or response.getheader("Metadata-Flavor") != "Google":
            return None
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return None
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def inbox(frame, run):
    """Reject a malformed frame as a unit. An empty valid frame acknowledges all."""
    if (type(frame) is not dict or set(frame) != {"run", "items"} or frame["run"] != run
            or type(frame["items"]) is not list or len(frame["items"]) > 8):
        return None
    items = {}
    for item in frame["items"]:
        if type(item) is not dict or set(item) != {"id", "source"}:
            return None
        key, source = item["id"], item["source"]
        if (type(source) is not str or not 0 < len(source) <= 6000 or not source.strip()
                or re.search(r"[\ud800-\udfff]", source)
                or type(key) is not str or key in items
                or key != hashlib.sha256(source.encode("utf-8")).hexdigest()):
            return None
        items[key] = source
    return items


def valid(receipt, key):
    if type(receipt) is not dict or set(receipt) != {
            "ok", "reason", "diagnostic", "builds", "axioms", "sha256", "theorem"}:
        return False
    tags = receipt["axioms"]
    diagnostic = receipt["diagnostic"]
    return (receipt["sha256"] == key and receipt["theorem"] == "candidate"
            and type(receipt["reason"]) is str and receipt["reason"] in REASONS
            and receipt["ok"] is (receipt["reason"] == "accepted")
            and type(receipt["builds"]) is int and 0 <= receipt["builds"] <= 2
            and type(tags) is list and len(tags) <= len(AXIOMS)
            and all(type(tag) is str and tag in AXIOMS for tag in tags) and len(set(tags)) == len(tags)
            and type(diagnostic) is str and (not diagnostic or DIAGNOSTIC.fullmatch(diagnostic) is not None)
            and (not receipt["ok"] or (receipt["builds"] == 2 and not diagnostic)))


def compile_one(key, source):
    try:
        import analysis_lean_worker
        receipt = analysis_lean_worker.compile(source, WORK)
        if valid(receipt, key):
            return receipt
        reason = "inconsistent"
    except Exception:
        # Exception messages may contain the source or compiler output.
        reason = "sandbox_unavailable"
    return dict(ok=False, reason=reason, diagnostic="", builds=0,
                axioms=[], sha256=key, theorem="candidate")


def packet(snapshot):
    raw = json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode()
    return "ANALYSIS_LEAN_RESULT " + base64.b64encode(zlib.compress(raw)).decode("ascii")


class Daemon:
    def __init__(self, run, expires):
        if (not re.fullmatch("[0-9a-f]{32}", run) or not math.isfinite(expires) or expires <= 0):
            raise ValueError("invalid lease")
        self.run, self.expires = run, expires
        self.cache = Path(WORK) / (".receipts-" + run)
        self.active = {}
        self.done = {}
        self.requested = ()

    def cached(self, key):
        if key not in self.done:
            try:
                path = self.cache / key
                if path.resolve() == path and path.is_file() and path.stat().st_size <= 1024:
                    item = json.loads(path.read_bytes(), object_pairs_hook=unique)
                    if valid(item, key):
                        self.done[key] = item
            except (OSError, ValueError, RuntimeError):
                pass
        return key in self.done

    def remember(self, key, item):
        self.done[key] = item
        pending = None
        try:
            self.cache.mkdir(mode=0o700, exist_ok=True)
            if self.cache.resolve() != self.cache:
                return
            with tempfile.NamedTemporaryFile(dir=self.cache, delete=False) as tmp:
                pending = Path(tmp.name)
                tmp.write(json.dumps(item).encode())
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(pending, self.cache / key)
            pending = None
        except (OSError, RuntimeError):
            pass  # Retain the receipt in memory even on a read-only volume.
        finally:
            if pending:
                with suppress(OSError):
                    pending.unlink()

    def poll(self, pool):
        try:
            items = inbox(metadata(), self.run) if time.time() < self.expires else None
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            items = None
        for key, future in list(self.active.items()):
            if future.done():
                self.remember(key, future.result())
                del self.active[key]
        if items is not None:
            self.requested = tuple(items)
            for key, source in items.items():
                if self.cached(key) or key in self.active:
                    continue
                if len(self.active) < PARALLEL and time.time() < self.expires:
                    self.active[key] = pool.submit(compile_one, key, source)
        # Re-emit completed IDs until acknowledged, even across a transient GET failure.
        return dict(run=self.run, at=time.time(), active=list(self.active),
                    done={k: self.done[k] for k in self.requested if k in self.done})


def main():
    daemon = Daemon(os.environ["ANALYSIS_RUN"], float(os.environ["ANALYSIS_EXPIRES"]))
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        while time.time() < daemon.expires:
            start = time.monotonic()
            print(packet(daemon.poll(pool)), flush=True)
            time.sleep(max(0, min(daemon.expires - time.time(), start + 5 - time.monotonic())))


if __name__ == "__main__":
    main()
