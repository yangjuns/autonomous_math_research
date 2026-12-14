"""Install the exact Linux x86-64 toolchain used in this repository (Python 3.14)."""

import subprocess
import tarfile
import tempfile
from hashlib import file_digest
from pathlib import Path

tools = Path(__file__).resolve().parent / ".tools"
tools.mkdir(exist_ok=True)
url = "https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst"
expected = "6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe"
with tempfile.TemporaryDirectory(dir=tools) as tmp:
    archive = Path(tmp) / "lean.tar.zst"
    subprocess.run(["curl", "-fsSL", "--retry", "2", url, "-o", archive], check=True)
    with archive.open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != expected:
            raise RuntimeError("Lean archive checksum mismatch")
    with tarfile.open(archive, "r|zst") as bundle:
        bundle.extractall(tmp, filter="data")
    target = "lean-4.19.0-linux"
    (Path(tmp) / target).rename(tools / target)
