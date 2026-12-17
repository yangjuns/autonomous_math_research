"""Check the exact source released as v1.6.0, without any network or external imports."""
from hashlib import sha256
from pathlib import Path
import re

from lab import isolate

SOURCE = Path(__file__).resolve().parents[1] / "proofs/Preview.lean"
REVISION = "ec521514fed967cbcaa81af51d4c63bf9192012de813549bbf6989c91e7fa364"
NAMES = ("builtPrefix", "fixed", "causalInput", "necessary", "along", "visits", "coordinates",
         "localStep", "serviceRule", "localSelection", "spacing", "serveOne", "priority",
         "recurrent", "exactPreview")


def check():
    raw = SOURCE.read_bytes()
    if sha256(raw).hexdigest() != REVISION or tuple(re.findall(r"^theorem (\w+)", raw.decode(), re.M)) != NAMES:
        raise ValueError("preview revision changed")
    commands = "".join("\n#print axioms Preview." + name for name in NAMES)
    proc = isolate.run(["/lean/bin/lean", "-j1", "-DwarningAsError=true", "--stdin"],
                       [(isolate.LEAN, "/lean")], raw.decode() + commands + "\n", output_limit=8192)
    expected = []
    for name in NAMES:
        deps = ("propext, Quot.sound" if name in {"causalInput", "along", "visits"}
                else "propext, Classical.choice, Quot.sound")
        expected.append(f"'Preview.{name}' depends on axioms: [{deps}]")
    if proc.returncode or proc.stdout.splitlines() != expected:
        raise ValueError("preview axiom or compilation mismatch")
    return dict(theorems=list(NAMES), sha256=REVISION, final_proof=False, release="v1.6.0",
                scope="recurrent hitting and eventual spacing on arbitrary countable arrays")


if __name__ == "__main__":
    print(check())
