"""Install user timers for a configured pair of math lab repositories."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

from backup import CONFIG, STATE, load, require

UNITS = Path.home() / ".config/systemd/user"
BASE = Path(__file__).resolve().parent


def units():
    for task, schedule in {
        "capture": "OnStartupSec=10s\nOnUnitActiveSec=2min",
        "sync": "OnStartupSec=30s\nOnUnitActiveSec=1min",
        "drill": "OnCalendar=Sun *-*-* 04:00:00\nPersistent=true",
    }.items():
        name = f"math-research-{task}"
        wake = "OnSuccess=math-research-sync.service" if task == "capture" else ""
        yield (
            name + ".service",
            f"""[Unit]
Description=Math research backup {task}
{wake}

[Service]
Type=oneshot
UMask=0077
NoNewPrivileges=yes
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart="{sys.executable}" "{BASE}/backup.py" {task}
TimeoutStartSec=15min
""",
        )
        yield (
            name + ".timer",
            f"""[Unit]
Description=Math research backup {task} schedule

[Timer]
{schedule}
AccuracySec=1s

[Install]
WantedBy=timers.target
""",
        )
    yield (
        "math-research-capture.path",
        """[Unit]
Description=Capture after math research campaign completion

[Path]
PathChanged=%h/.local/share/math-research/request
Unit=math-research-capture.service

[Install]
WantedBy=default.target
""",
    )


def main():
    os.umask(0o077)
    config = load(CONFIG / "backup.json")
    require(config and Path(config["source"]).is_dir(), "configure backup.json first")
    require(
        (STATE / "repo/config").is_file() and (CONFIG / "password").is_file(),
        "initialize repositories first",
    )
    require(shutil.which("restic"), "install restic first")
    UNITS.mkdir(parents=True, exist_ok=True)
    (STATE / "request").touch()
    activate = []
    for name, text in units():
        (UNITS / name).write_text(text)
        if not name.endswith(".service"):
            activate.append(name)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", *activate], check=True)


if __name__ == "__main__":
    main()
