"""Read only the approved historical office lease for receipts and cost reports."""
import cloud_trial as trial
from funding import read

ROOT = trial.ROOT


def lease(root=ROOT):
    key = read(root / "office.json")
    folder, plan = trial._load(root, key)
    job = read(folder / "job.json")
    if not plan.get("office") or job["key"] != key or job["decision"] != "approved":
        raise ValueError("no matching office")
    return folder, plan, job


if __name__ == "__main__":
    raise SystemExit("旧云机终端已停用。")
