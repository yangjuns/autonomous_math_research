"""Optional CPU reviewer for Linux x86-64. Download pinned public artifacts only."""

import subprocess
import tarfile
import tempfile
from hashlib import file_digest
from pathlib import Path

tools = Path(__file__).resolve().parent / ".tools" / "reviewer"
tools.mkdir(parents=True, exist_ok=True)


def fetch(name, url, checksum):
    destination = tools / name
    with tempfile.TemporaryDirectory(dir=tools) as tmp:
        path = destination if destination.exists() else Path(tmp) / name
        if not path.exists():
            subprocess.run(
                ["curl", "-fsSL", "--retry", "2", url, "-o", path], check=True
            )
        with path.open("rb") as f:
            if file_digest(f, "sha256").hexdigest() != checksum:
                raise RuntimeError(f"{name} checksum mismatch")
        if path != destination:
            path.rename(destination)
    return destination


archive = fetch(
    "llama.tar.gz",
    "https://github.com/ggml-org/llama.cpp/releases/download/b8033/llama-b8033-bin-ubuntu-x64.tar.gz",
    "c25c3f118665dc2984b489b58c1a7f6c3275669f65ee3cf37f39232d6b8cab4f",
)
if not (tools / "llama-b8033").exists():
    with tempfile.TemporaryDirectory(dir=tools) as tmp, tarfile.open(archive) as bundle:
        bundle.extractall(tmp, filter="data")
        (Path(tmp) / "llama-b8033").rename(tools / "llama-b8033")

# Local copy for minimal Ubuntu installations, no change to system packages.
gomp = fetch(
    "libgomp.deb",
    "https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-16/libgomp1_16-20260322-1ubuntu1_amd64.deb",
    "add19738c63794d2aa9ac529d3b8aebe2e88980faecb6c1c59f07aefd6c3c314",
)
if not (tools / "gomp").exists():
    subprocess.run(["dpkg-deb", "-x", gomp, tools / "gomp"], check=True)

fetch(
    "reviewer.gguf",
    "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/"
    "a06e946bb6b655725eafa393f4a9745d460374c9/Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597",
)
