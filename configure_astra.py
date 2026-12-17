"""Pass a one-use OpenAI key to the local Astra worker without echo or shell history."""

import getpass
import os
import resource
import tempfile
import warnings
from pathlib import Path

DIRECTORY = Path.home() / ".config" / "math-research"
KEY = DIRECTORY / "astra-once.key"


def configure():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DIRECTORY.is_symlink() or DIRECTORY.stat().st_uid != os.getuid() or DIRECTORY.stat().st_mode & 0o077:
        raise SystemExit("Expected a private, owner-only configuration directory.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    key = getpass.getpass("OpenAI API Key (输入不显示，粘贴后按回车): ").strip()
    if not key.startswith("sk-") or not key.isascii() or not key.isprintable() or " " in key or not 25 <= len(key) <= 1024:
        raise SystemExit("密钥格式不正确，请重新运行。")
    with tempfile.NamedTemporaryFile(dir=DIRECTORY) as tmp:
        tmp.write(key.encode("ascii"))
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, KEY)
        except FileExistsError:
            raise SystemExit("已有密钥等待本次任务读取，未覆盖。") from None
    print("密钥已就绪。Astra 任务读取后会删除本次密钥文件。")


if __name__ == "__main__":
    configure()
