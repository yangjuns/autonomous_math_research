"""One bounded local watch pass for the existing 16 December shift."""
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

import cloud_office
import cloud_trial
import director_model
import funding
from lab import shift
from lab.store import digest
from tools import night_report

MONITOR = "math-research-monitor.service"
STRONG = "math-research-strong.service"
UNITS = {
    MONITOR: ("本机监控", "63b20c3cbbb7f9b4e9d5008bcb259ce35b03e070bd643a0b03d225cd08d8ad48"),
    STRONG: ("强模型调度", "1f33e04c00debf7a7783bed5489dd160c98eba6152f3a3e28bf540187a785739"),
}
SHIFT = dict(start=int(night_report.START), end=night_report.SHIFT_END, cap_nusd=night_report.LIMIT)
START = 1797415856
ERRORS = night_report.BAD_DATA + (RuntimeError, sqlite3.Error, subprocess.SubprocessError)
PROPERTIES = ("LoadState,UnitFileState,ActiveState,SubState,Result,MainPID,ExecMainCode,"
              "ExecMainStatus,ExecMainExitTimestampMonotonic,Job,NeedDaemonReload,FragmentPath,DropInPaths")


def unit_status(name):
    if name not in UNITS:
        raise ValueError
    result = subprocess.run(["/usr/bin/systemctl", "--user", "show", "--all", "--property=" + PROPERTIES, name],
                            check=True, capture_output=True, text=True, timeout=5)
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def failure(name, info, now):
    """A stopped unit, pending restart or changed service is never eligible."""
    path = Path.home() / ".config/systemd/user" / name
    required = dict(LoadState="loaded", UnitFileState="enabled", ActiveState="failed",
                    SubState="failed", MainPID="0", NeedDaemonReload="no", FragmentPath=str(path),
                    DropInPaths="")
    if any(info.get(k) != v for k, v in required.items()) or info.get("Job") not in ("", "0"):
        return None
    if path.is_symlink() or digest(path.read_bytes()) != UNITS[name][1]:
        return None
    code, status = info["ExecMainCode"], int(info["ExecMainStatus"])
    if not ((code == "1" and status > 0 and info["Result"] in ("exit-code", "start-limit-hit"))
            or (code in ("2", "3") and status in (4, 6, 7, 8, 11)
                and info["Result"] in ("signal", "core-dump", "start-limit-hit"))):
        return None
    exit_us = int(info["ExecMainExitTimestampMonotonic"])
    age = time.monotonic() - exit_us / 1e6
    return exit_us if exit_us > 0 and 60 <= age <= now - START else None


def checked_shift():
    data = shift.active()
    if not data or data["end"] != SHIFT["end"] or night_report.shift_limit(data) is None:
        raise PermissionError
    return data


def recoverable(name, now):
    """Only the local monitor can recover. Old model services are never started."""
    if name != MONITOR or not START <= now < SHIFT["end"]:
        return False
    if any(os.path.lexists(folder / flag)
           for folder in (shift.LAB, shift.LAB / "night-watch") for flag in ("STOP", "stop")):
        return False
    if not night_report.carbon_retired(shift.LAB, now):
        return False
    checked_shift()
    # monitor.py performs recover_start and auto-approval on startup.
    terminal = {"finished", "partial", "failed", "expired", "stale", "rejected"}
    return all(not item or item["state"] in terminal for item in (
        funding.view(shift.LAB / "funding"), cloud_trial.view(shift.LAB / "cloud-trial")))


def machine(now, alerts):
    folder, _, lease = cloud_office.lease(shift.LAB / "cloud-trial")
    if night_report.qwen_retired(folder, lease, now):
        return False
    if now >= lease["expires"]:
        alerts.append("值守机租期已结束，仅保留回收记录")
        return False
    mirror = funding.read(folder / "mirror.json")
    if (lease["state"] != "running" or not lease.get("instance_id")
            or not lease["started"] <= mirror["at"] <= now + 5 or now - mirror["at"] > 35):
        alerts.append("值守机断线或回报超过 35 秒")
        return False
    if now >= lease["expires"] - 1200:
        return False
    queue = (mirror.get("pool") or {}).get("queued")
    if type(queue) is not int or queue < 0:
        alerts.append("值守机共用队列缺少有效心跳")
        return False
    running = [r for r in mirror["sessions"] if r["state"] == "running"
               and r.get("end") is None and "/attempt/" not in r["id"]]
    resident = [r for r in running if r["id"].startswith("resident/")]
    inbox = [r for r in running if r["id"].startswith("inbox/")]
    qc = [r for r in resident if r["id"].startswith(director_model.QC_PREFIX)]
    if any(not director_model.quality_post(r) for r in qc):
        alerts.append("值守机质控会话与登记岗位不符，待核对")
    if any(now - r["start"] > 1235 for r in inbox):
        alerts.append("值守机交办会话已超时")
    if any(now - r["start"] > 1235 for r in qc):
        alerts.append("值守机质控会话已超时")
    if any(now - r["start"] > 1235 for r in resident if not r["id"].startswith(director_model.QC_PREFIX)):
        alerts.append("值守机研究会话已超时")
    if queue and not resident:
        alerts.append("值守机共用队列有待派任务但没有常驻会话在岗")
    return not queue and not resident and not inbox


def observe(now, alerts):
    live = {}
    api = night_report.local_api("status")
    live[MONITOR] = type(api.get("time")) in (int, float) and -5 <= now-api["time"] <= 60
    if not live[MONITOR]:
        alerts.append("本机监控无有效心跳")
    if api.get("request") or api.get("cloud"):
        alerts.append("有预算申请尚未获批")
    try:
        approved = checked_shift()["claims"]
        if live[MONITOR]:
            caps = sorted(b["cap"] for b in api["finances"]["batches"] if b["at"] >= SHIFT["start"])
            if caps != sorted(approved.values()):
                alerts.append("班次审批与预算占用不一致")
    except ERRORS:
        alerts.append("无法核对班次审批记录")
    for label, line in zip(("本地", "云端"), night_report.backups(night_report.BACKUPS, now)):
        if not line.endswith("，正常。"):
            alerts.append(label + "备份延迟、缺失或报错")
    empty = {}
    try:
        empty["vm"] = machine(now, alerts)
    except ERRORS:
        alerts.append("值守机租约或回执异常")
    try:
        if not night_report.carbon_retired(shift.LAB, now):
            alerts.append("Carbon 停用回执缺失，禁止恢复旧调度服务")
        # Continue reconciling the original approved cap and unsettled calls.
        try:
            night_report.strong_status()
        except ValueError:
            alerts.append("Carbon 停用批次的额度和账本不一致")
    except ERRORS:
        alerts.append("Carbon 停用回执、授权或账本无法通过核对")
    return live, empty


def check(previous, save, now):
    alerts, actions = [], []
    attempts = previous.get("attempts", {})
    record = dict(at=now, checks=previous.get("checks", 0)+1, alerts=alerts, actions=actions,
                  history=previous.get("history", [])[-99:], attempts=attempts, empty={})
    live, empty = observe(now, alerts)
    if empty.get("vm"):
        since = now
        if 0 <= now - previous.get("at", 0) <= 180:
            since = previous.get("empty", {}).get("vm", now)
        record["empty"]["vm"] = since
        if now - since >= 600:
            alerts.append("值守机连续十分钟无在途或待派任务")
    for name, (label, _) in UNITS.items():
        try:
            info = unit_status(name)
            if name == STRONG:
                if info.get("ActiveState") in ("active", "activating", "reloading"):
                    alerts.append("Carbon 已停用但调度服务仍在运行，请核对停用回执")
                continue
            if info.get("ActiveState") == "active":
                continue
            alerts.append(label + "服务未运行或正在切换状态")
            if live[name] or not START <= now < SHIFT["end"]:
                continue
            event = failure(name, info, now)
            prior = attempts.get(name, {})
            if (not event or event == prior.get("event") or now - prior.get("at", 0) < 1800
                    or prior.get("count", 0) >= 2 or not recoverable(name, now)):
                continue
            # Recheck in case a human stopped the service or systemd recovered it.
            if failure(name, unit_status(name), time.time()) != event:
                continue
            attempts[name] = dict(event=event, at=now, count=prior.get("count", 0)+1)
            save(record)  # A lost reply must not cause another start request.
            if not recoverable(name, time.time()):
                continue
            actions.append(label + "异常退出，已请求按原班次启动")
            subprocess.run(["/usr/bin/systemctl", "--user", "--no-block", "--job-mode=fail", "start", name],
                           capture_output=True, check=True, timeout=5)
        except ERRORS:
            alerts.append(label + "状态核对或启动请求异常，仅保留告警")
    old = previous.get("alerts", [])
    changes = [x for x in alerts if x not in old] + ["已解除 · " + x for x in old if x not in alerts]
    record["history"] = (record["history"] + [dict(at=now, text=t) for t in changes + actions])[-100:]
    save(record)
    return record


def main():
    folder = shift.LAB / "night-watch"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "guard.json"
    lock = os.open(folder / "guard.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = funding.read(path) if path.exists() else {}
        check(previous, lambda data: night_report.publish(path, json.dumps(data, ensure_ascii=False)), time.time())
    finally:
        os.close(lock)


if __name__ == "__main__":
    main()
