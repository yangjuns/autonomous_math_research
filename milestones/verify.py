"""Rebuild each reviewed proof in isolation. Semantic review of the paper is manual."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
# The original audits predate the machine-readable target lists.
LEGACY = {
    'projection': ('Projection', 'sharp_lower sharp_upper'),
    'sat': ('Residuals', 'product_count product_zero exact_live exact_zero exact_total'),
    'width': ('GuardCover', 'fixed_of_cover five_cover signed_four'),
}
STANDARD = {'propext', 'Quot.sound', 'Classical.choice'}
FILES = ('Main.lean', 'paper.md', 'AUDIT.md')


def discover(root):
    notes = []
    for folder in sorted(root.iterdir()):
        if folder.name in {'.git', '__pycache__', 'depth-four'}:
            continue
        if folder.is_symlink():
            raise ValueError(f'unexpected symlink {folder}')
        if not folder.is_dir():
            continue
        paths = [folder / f for f in FILES]
        if any(p.is_symlink() or not p.is_file() for p in paths):
            raise ValueError(f'incomplete note or symlink in {folder}')
        notes.append(folder)
    if not LEGACY.keys() <= {p.name for p in notes}:
        raise ValueError('missing original note')
    return notes


def read_note(folder):
    audit = (folder / 'AUDIT.md').read_text(encoding='utf-8').splitlines()
    for file in ('paper.md', 'Main.lean'):
        data = (folder / file).read_bytes()
        hashes = [s for s in audit if re.fullmatch(r'[a-f0-9]{64}  ' + re.escape(file), s)]
        if not data.strip() or hashes != [f'{sha256(data).hexdigest()}  {file}']:
            raise ValueError(f'{folder.name}/{file} differs from the audit')
    source = data.decode('utf-8')
    if re.search(r'\b(sorry|admit|native_decide|axiom|unsafe|extern|run_tac|run_cmd|elab|macro)\b|#eval', source):
        raise ValueError(f'unexpected proof feature in {folder.name}')
    if folder.name in LEGACY:
        namespace, names = LEGACY[folder.name]
        targets = [namespace + '.' + t for t in names.split()]
    else:
        targets = []
        for line in audit:
            if line.strip().startswith('#print'):
                m = re.fullmatch(r"#print axioms (\w+(?:\.\w+)+)", line.strip(), re.ASCII)
                if not m:
                    raise ValueError(f'invalid audit command in {folder.name}')
                targets.append(m[1])
        if not targets or len(targets) != len(set(targets)):
            raise ValueError(f'missing or duplicate audit targets in {folder.name}')
    return data, targets


def check_report(targets, report):
    if not targets:
        raise ValueError('no theorems specified')
    for target, line in zip(targets, report.splitlines(), strict=True):
        if line == f"'{target}' does not depend on any axioms":
            continue
        m = re.fullmatch(r"'([^']+)' depends on axioms: \[([^\]]+)\]", line)
        if not m or m[1] != target or not set(m[2].split(', ')) <= STANDARD:
            raise ValueError(f'unexpected report for {target}: {line}')


def check_source(targets):
    # Load compiler reflection only in this fresh checker, never in the proof.
    return 'import Main\nimport Lean.Elab.Command\n' + ''.join(f'''run_cmd
  let env ← Lean.getEnv
  let n := ``{name}
  let some (.thmInfo _) := env.find? n | throwError "expected theorem {name}"
  unless env.getModuleIdxFor? n == env.getModuleIdx? `Main do
    throwError "expected {name} from Main"
#print axioms {name}
''' for name in targets)


def verify(folder, lean):
    if folder.name == 'depth-four':
        if folder.is_symlink() or (folder / 'verify.sh').is_symlink():
            raise ValueError('unexpected symlink in preprint')
        report = subprocess.check_output(['./verify.sh'], cwd=folder, stderr=subprocess.STDOUT)
        if report != (folder / 'verification.txt').read_bytes():
            raise ValueError('Depth-four verification log differs from the release')
        return report.decode().strip()
    data, targets = read_note(folder)
    with tempfile.TemporaryDirectory() as tmp:
        def run(*args):
            return subprocess.check_output(
                [lean, *args], cwd=tmp, env={'PATH': os.environ['PATH'], 'LEAN_PATH': '.'},
                text=True, stderr=subprocess.STDOUT,
            ).strip()

        shutil.copyfile(folder.parent / 'lean-toolchain', Path(tmp, 'lean-toolchain'))
        Path(tmp, 'Main.lean').write_bytes(data)
        if not run('--version').startswith('Lean (version 4.19.0,'):
            raise ValueError('expected Lean 4.19.0')
        lib = Path(run('--print-prefix')).resolve() / 'lib/lean'
        deps = {Path(tmp, p).resolve() for p in run('--deps', 'Main.lean').splitlines()}
        init = {lib / 'Init.olean'}
        if deps not in (init, init | {lib / 'Std.olean'}):
            raise ValueError(f'unexpected dependencies for {folder.name}: {deps}')
        run('-DwarningAsError=true', '-o', 'Main.olean', 'Main.lean')
        Path(tmp, 'Check.lean').write_text(check_source(targets), encoding='utf-8')
        report = run('-DwarningAsError=true', 'Check.lean')
        check_report(targets, report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs', type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    lean = shutil.which('lean')
    if not lean:
        raise SystemExit('Lean 4.19.0 must be on PATH')
    folders = [ROOT / 'depth-four', *discover(ROOT)]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        builds = {p: pool.submit(verify, p, os.path.abspath(lean)) for p in folders}
        for folder, future in builds.items():
            try:
                print(f'[{folder.name}]\n{future.result()}')
            except subprocess.CalledProcessError as error:
                raise SystemExit(f'{folder.name}: {error.output}') from error


if __name__ == '__main__':
    main()
