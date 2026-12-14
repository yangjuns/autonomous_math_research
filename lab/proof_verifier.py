"""Local proof verifier profiles and the isolated Math Verifier JSON interface."""

import hashlib
import platform
import re
import sys
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .isolate import LEAN, ROOT, run
from .providers import parse
from .store import digest, encode

BUILTIN = "builtin-v1"
PROTOCOL = "math-verifier/1"


@lru_cache(maxsize=4096)
def _file_hash(path, stat_key):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def environment():
    """Fingerprint the local Lean executable, runtime and imported Init modules."""
    lib = LEAN / "lib/lean"
    files = [
        LEAN / "bin/lean",
        lib / "Init.olean",
        *lib.glob("*.so"),
        *(lib / "Init").rglob("*.olean"),
    ]
    hashes = {}
    for path in files:
        try:
            st = path.stat()
            key = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            hashes[str(path.relative_to(LEAN))] = _file_hash(path, key)
        except FileNotFoundError:
            hashes[str(path.relative_to(LEAN))] = None
    return {
        "platform": [sys.platform, platform.machine(), platform.python_version()],
        "lean_files": digest(encode(hashes)),
        "sandbox": digest((ROOT / "isolate.py").read_bytes()),
    }


@dataclass(frozen=True)
class Verifier:
    version: str
    identity: dict
    script: bytes | None

    @property
    def fingerprint(self):
        return digest(encode(self.identity))

    def review(self, request):
        if self.script is None:
            return {
                "decision": "accept",
                "reason": "Reused the bound reader attestation.",
            }
        # Mount a private copy of the bytes already fingerprinted, never a live checkout.
        data = encode(request)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "verify.py"
            script.write_bytes(self.script)
            result = run(
                ["/usr/bin/python3", "-I", "-B", "/verify.py"],
                [(script, "/verify.py")],
                data.decode(),
                output_limit=65536,
            )
        if result.returncode:
            raise RuntimeError(f"verifier exited with status {result.returncode}")
        response = parse(result.stdout)
        if (
            not isinstance(response, dict)
            or response.get("protocol") != PROTOCOL
            or response.get("version") != self.version
            or response.get("request_hash") != digest(data)
            or response.get("decision") not in ("accept", "reject", "abstain")
            or not isinstance(response.get("reason"), str)
            or not response["reason"].strip()
        ):
            raise RuntimeError("malformed or mismatched verifier response")
        return response


def selected_version(root, requested):
    """Read an operator-installed default once per invocation."""
    if requested is not None:
        return requested
    path = root / "verifiers/default"
    return path.read_text().strip() if path.exists() else None


def load(root, version=BUILTIN):
    from . import formal

    if (
        not isinstance(version, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", version)
        or version == "legacy"
    ):
        raise ValueError("invalid verifier version")
    script = None
    if version != BUILTIN:
        path = root / "verifiers" / (version + ".py")
        if not path.is_file():
            raise ValueError(f"unknown verifier {version}, expected {path}")
        script = path.read_bytes()
    identity = {
        "version": version,
        "protocol": PROTOCOL,
        "adapter": digest(script) if script is not None else None,
        "interface": digest(Path(__file__).read_bytes()),
        "checker": digest(Path(formal.__file__).read_bytes()),
        "lean": formal.VERSION,
        "allowed_axioms": sorted(formal.ALLOWED),
        "environment": environment(),
    }
    return Verifier(version, identity, script)
