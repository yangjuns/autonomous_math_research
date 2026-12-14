import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEAN = ROOT.parent / ".tools/lean-4.19.0-linux"


def run(command, mounts, data, timeout=30, output_limit=None):
    args = [
        "prlimit",
        "--cpu=30",
        "--as=4294967296",
        "--",
        "bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/tmp",
    ]
    for source, dest in mounts:
        args.extend(["--ro-bind", str(source), dest])
    if output_limit:
        args[1:1] = [f"--fsize={output_limit}"]
        with tempfile.TemporaryFile() as output:
            proc = subprocess.run(
                args + command,
                check=False,
                input=data,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                text=True,
            )
            output.seek(0)
            proc.stdout = output.read(output_limit).decode()
            if len(proc.stdout.encode()) >= output_limit:
                raise ValueError("worker output exceeded limit")
            return proc
    return subprocess.run(
        args + command,
        check=False,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        text=True,
    )
