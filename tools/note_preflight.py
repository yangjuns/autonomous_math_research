"""Read-only file checks for one new note. Run python3 -B -m tools.note_preflight preview.

The fingerprint hashes the sorted SHA256SUMS rows for this note, each LF terminated.
Never import the release's verifier or execute its proof, audit commands or PDF.
"""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat

if __package__:
    from .proof_pool_worker import BLOCK, ident
else:
    from proof_pool_worker import BLOCK, ident


ROOT = Path(__file__).resolve().parents[1] / ".lab" / "separation-release"
REQUIRED = {"Main.lean", "paper.md", "AUDIT.md"}
ALLOWED = REQUIRED | {"paper.pdf"}
NAME = r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*"
# Basic plaintext checks only, including raw PDF bytes. No PDF extraction.
PRIVATE = re.compile(
    rb"/(?:home|root|Users|mnt|tmp|var/lib)/|~/[\w.-]{4}|(?:\.lab|\.codex|\.ssh|math_research)[/\\]|"
    rb"[a-z]:\\Users\\|file://|https?://(?:localhost|127\.0\.0\.1)\b|"
    rb"-----BEGIN [A-Z ]*PRIVATE KEY|Bearer\s+\S+|\bsk-[a-z0-9_-]{12,}|AIza[\w-]{32}|"
    rb"gh[pousr]_[\w-]{10,}|github_pat_[\w-]+|"
    rb"(?:api[_-]?key|access_token|refresh_token|password|client_secret|authorization)[\"']?\s*[:=]",
    re.I,
)


@contextmanager
def _directory(path, parent=None):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _read(parent, name):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"expected a regular file without hard links for {name}")

    def opener(path, flags):
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)

    with open(name, "rb", opener=opener) as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError(f"{name} was replaced while opening")
        data = stream.read()
        if info.st_ctime_ns != os.fstat(stream.fileno()).st_ctime_ns:
            raise ValueError(f"{name} changed while reading")
    if not data.strip() or PRIVATE.search(data):
        raise ValueError(f"empty file or possible private data in {name}")
    if name == "paper.pdf":
        if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
            raise ValueError("invalid PDF header or trailer")
    elif b"\0" in data or not data.decode("utf-8").strip():
        raise ValueError(f"expected nonempty UTF-8 text in {name}")
    return data


def _code(source):
    """Strip nested Lean comments without accepting declarations inside them."""
    depth = 0
    for line in source.splitlines():
        code = []
        for part in re.split(r'(/-|-/|--|")', line):
            if part == "/-":
                depth += 1
                code.append(" ")
            elif part == "-/" and depth:
                depth -= 1
            elif not depth:
                if part == "--":
                    break
                if part == '"':
                    raise ValueError("unsupported string in Main.lean")
                code.append(part)
        yield "".join(code).strip()
    if depth:
        raise ValueError("unterminated Lean comment")


def _declarations(source):
    """Recognize the collection's simple, line-oriented public theorem format."""
    if BLOCK.search(source) or re.search(r"\b(sorryAx|run_elab|initialize)\b", source):
        raise ValueError("unexpected proof feature")
    scopes = []
    names = []
    for line in _code(source):
        if re.fullmatch(r"import (?:Init|Std)", line):
            continue
        start = re.fullmatch(rf"(namespace|section)(?:\s+({NAME}))?", line, re.ASCII)
        end = re.fullmatch(rf"end(?:\s+({NAME}))?", line, re.ASCII)
        decl = re.match(rf"(?:theorem|lemma)\s+({NAME})(?=\s|:|$)", line, re.ASCII)
        if start and (start[2] or start[1] == "section"):
            scopes.append(start.groups())
        elif end:
            if not scopes or end[1] and end[1] != scopes[-1][1]:
                raise ValueError("unmatched end in Main.lean")
            scopes.pop()
        elif decl and not re.search(r"\b(theorem|lemma|import)\b", line[decl.end():]):
            prefix = [name for kind, name in scopes if kind == "namespace"]
            names.append(".".join([*prefix, decl[1]]))
        elif re.search(r"\b(namespace|section|end|theorem|lemma|import)\b|^#", line):
            raise ValueError("unsupported declaration, command or import in Main.lean")
    if scopes or not names or len(set(names)) != len(names) or any("." not in n for n in names):
        raise ValueError("expected balanced scopes and unique qualified theorems")
    return names


def _audit(data, hashes):
    lines = data["AUDIT.md"].decode().splitlines()
    rows = [line for line in lines if re.match(r"\s*[0-9a-fA-F]{64}\s", line)]
    expected = [f"{hashes[name]}  {name}" for name in ("Main.lean", "paper.md")]
    if sorted(rows) != sorted(expected):
        raise ValueError("AUDIT.md must contain the exact Main.lean and paper.md digests once")
    names = _declarations(data["Main.lean"].decode())
    commands = [line.strip() for line in lines if re.match(r"\s*#\w", line)]
    if commands != [f"#print axioms {name}" for name in names]:
        raise ValueError("AUDIT.md commands must match every theorem in declaration order")
    return len(names)


def _fingerprint(manifest, slug, hashes):
    rows = []
    for line in manifest.decode().splitlines():
        match = re.fullmatch(r"[0-9a-f]{64}  ([\w.-]+(?:/[\w.-]+)*)", line, re.ASCII)
        if not match or {".", ".."}.intersection(match[1].split("/")):
            raise ValueError("malformed SHA256SUMS entry or unsafe path")
        if match[1] == slug or match[1].startswith(slug + "/"):
            rows.append(line)
    expected = [f"{hashes[name]}  {slug}/{name}" for name in sorted(hashes)]
    if sorted(rows) != sorted(expected):
        raise ValueError("SHA256SUMS must match every note file exactly once")
    return ident(("\n".join(expected) + "\n").encode())


def check(slug, root=None):
    root = ROOT if root is None else Path(root)
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("expected one lowercase note slug")
    if root.resolve() != root.absolute():
        raise ValueError("indirect release root")
    with _directory(root) as release, _directory(slug, release) as folder:
        files = set(os.listdir(folder))
        if not REQUIRED <= files <= ALLOWED:
            raise ValueError("missing or unlisted note files")
        data = {name: _read(folder, name) for name in sorted(files)}
        manifest = _read(release, "SHA256SUMS")
    hashes = {name: ident(raw) for name, raw in data.items()}
    return dict(slug=slug, file_count=len(files), target_count=_audit(data, hashes),
                fingerprint_sha256=_fingerprint(manifest, slug, hashes), files=hashes,
                scope="仅做离线预检，未运行 Lean 编译，未作独立语义复核或公开回读")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    args = parser.parse_args(argv)
    try:
        result = check(args.slug)
    except (OSError, UnicodeError) as exc:
        parser.error(f"unreadable local release or invalid text ({type(exc).__name__})")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
