"""Count only independent live VM sessions, never API requests or stale heartbeats."""
import hashlib

import cloud_trial
from tools.vm_registry import validate


def count(now):
    import director_model
    from tools.experiment_status import sessions
    office = director_model.agents(cloud_trial.ROOT, now)
    experiments = sessions(cloud_trial.ROOT, now)
    if office is None or experiments is None:
        return None
    live = [a for a in office if a["state"] == "running" and a["department"] == "效率部"
            and a.get("qc") is not True]
    seen = {a.get("id") for a in live}
    extra = {a["id"] for a in experiments
             if a.get("id") and a.get("location") == "cloud_vm" and a.get("role") == "子 Agent"
             and a.get("department") == "效率部" and a.get("work") == "research"
             and a.get("state") == "running" and a.get("end") is None and not a.get("qc")}
    batch = trial_count(now, exclude=seen | extra)
    return None if batch is None else len(live) + len(extra - seen) + batch


def trial_count(now, *, exclude=()):
    plan = cloud_trial.view()
    if not plan or plan.get("reviewers") or not plan["agents"] or plan["state"] not in ("starting", "running"):
        return 0
    folder = cloud_trial.ROOT / plan["key"]
    job = cloud_trial.read(folder / "job.json")
    if job.get("decision") != "approved" or job.get("key") != plan["key"]:
        return None
    path = folder / "sessions.json"
    if not path.exists():
        return 0
    data = cloud_trial.read(path)
    if not job.get("instance_id") or not validate(data, job["started"], now, limit=plan["sessions"], max_calls=6 if plan["sessions"]==20 else 3):
        return None
    if now - data["at"] > 35 and any(r[3] is None for r in data["rows"]):
        return None
    # Match the public session ID emitted by tools.vm_registry.sessions.
    ids = {hashlib.sha256(f"vm:{plan['key']}:{row[0]}".encode()).hexdigest()[:8]
           for row in data["rows"] if row[3] is None}
    return len(ids.difference(exclude))
