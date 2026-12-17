"""Rebuild the theorem and manuscript together from an isolated source set."""
from pathlib import Path
import shutil
import subprocess
import tempfile

import typst

ROOT = Path(__file__).resolve().parent


def main():
    subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d)
        for file in [*ROOT.glob("*.lean"), ROOT/"lean-toolchain", ROOT/"verify.sh", ROOT/"paper.typ"]:
            shutil.copy(file, path / file.name)
        report = subprocess.check_output(["./verify.sh"], cwd=path)
        if report != (ROOT / "verification.txt").read_bytes():
            raise SystemExit("Verification log differs")
        pdf = typst.compile(str(path / "paper.typ"), root=str(path))
        if pdf != (ROOT / "paper.pdf").read_bytes():
            raise SystemExit("PDF differs from the manuscript built with these sources")
        print("Verified Lean proof, matching log and identical PDF")


if __name__ == "__main__":
    main()
