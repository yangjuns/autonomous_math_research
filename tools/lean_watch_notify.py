"""Submit one local Windows toast from the WSL Lean watcher."""
import base64
import os
import subprocess


_POWERSHELL = "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_REPORT = ".lab/cloud-trial/lean-demand/next-verification.json"
_MESSAGES = {
    "passed": "Lean verified. Automatic VM creation and deletion confirmed.",
    "review": "Lean verification needs attention. Check the local report.",
    "released": "VM removed. The full automatic verification cycle was not confirmed.",
}


def _prepare(event):
    return f"""$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
[Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime] | Out-Null
$xml = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime]::new()
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text>Lean verification</text><text>{_MESSAGES[event]}</text><text>{_REPORT}</text></binding></visual></toast>')
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{_APP_ID}')
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
"""


def notify(event: str) -> bool:
    """True means Windows accepted the request. Display depends on local settings."""
    if not isinstance(event, str) or event not in _MESSAGES:
        return False
    script = _prepare(event) + "$notifier.Show($toast)"
    command = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    env = os.environ.copy()
    env.setdefault("WSL_INTEROP", "/run/WSL/1_interop")
    try:
        process = subprocess.run(
            [_POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
             "-EncodedCommand", command], timeout=10, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return process.returncode == 0
