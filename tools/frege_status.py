"""Read only local cloud receipts. Never dispatch, approve or restart a job."""
import json

from tools import frege_baseline as build
from lab.store import digest, encode


def report(mode):
    pointer, script = build.JOBS[mode]
    if not pointer.is_file():
        return dict(mode=mode, state="absent")
    key = build.vm.read(pointer)
    directory, plan = build.vm._load(build.vm.ROOT, key)
    job = build.vm.read(directory / "job.json")
    build.check(job["key"] == key and plan["commit"] == build.COMMIT and
                plan.get("mode", "replay" if plan.get("frege_replay") else "baseline") == mode
                and plan["frege_baseline"] is True and job["decision"] == "approved"
                and job["authorized_usd"] == plan["budget_usd"], "cloud order mismatch")
    build.check(plan["controller"][script.name] == digest(script.read_bytes()) and
                digest(plan["script"].encode()) == plan["script_sha256"] and
                script.read_text().replace("__RUN__",plan["run"]).replace(
                    "__EXPIRES__",str(plan["expires"])) == plan["script"], "startup changed")
    result = dict(mode=mode, order=key[:12], state=job["state"], cleanup=job["cleanup"],
                  baseline_verified=False, estimate_usd=plan["estimate_usd"], cap_usd=plan["budget_usd"])
    events = directory / "events.json"
    if not events.is_file():
        build.check(job["state"] != "done", "terminal event record missing")
        return result
    lines = build.vm.read(events)
    build.check(all(line.startswith("FREGE_BUILD " + plan["run"] + " ") for line in lines),
                "wrong build run")
    stages = [line.split()[2] for line in lines if line.split()[2] not in
              ("DIAG", "DATA", "INTERFACE", "INTERFACE_SHA", "PROGRESS")]
    result["stage"] = stages[-1]
    result["progress_frames"] = sum(line.split()[2] == "PROGRESS" for line in lines)
    if job["state"] != "done":
        return result
    for parser in (build.PARSER, build.INTERFACE_PARSER) if mode == "interface" else (build.PARSER,):
        build.check(plan["controller"][parser.name] == digest(parser.read_bytes()), "verifier changed")
    checked = build.verifier(mode)(lines, plan["run"])
    stored = build.vm.read(directory / "receipt.json")
    received = stored["received"]
    build.check(job["instance_id"] and job["started"] <= received < plan["expires"]
                and received <= job["ended"]
                and encode(stored) == encode(dict(checked, received=received, plan_sha256=key,
                    instance_id=job["instance_id"], events_sha256=digest(encode(lines)))),
                "receipt binding changed")
    result.update(baseline_verified=True, theorem_count=checked["theorem_count"],
                  receipt_sha256=digest(encode(stored)))
    if mode == "interface":
        result["interface_sha256"] = checked["interface"]["sha256"]
    return result


if __name__ == "__main__":
    for name in build.JOBS:
        print(json.dumps(report(name), ensure_ascii=False))
