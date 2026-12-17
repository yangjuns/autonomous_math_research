"""Record the full amount of each independent approval during a dated shift.

Charge each new approval at its maximum, even on timeout or controller crash.
Settlement never replenishes this allowance. Existing VM collection is free to
continue. No process here schedules work or reopens a past approval.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import time

LAB = Path(__file__).resolve().parents[1] / ".lab"
INVOICE = re.compile(r"(funding|cloud-trial)/[a-f0-9]{64}")
PER_INVOICE = "per-invoice-20261216"


class Limit(PermissionError):
    pass


def _envelope_limit(data):
    """Separately account for the one authorized cloud migration. Original API grants stay frozen."""
    supplement = data.get("cloud_verification")
    if supplement is None:
        return data["cap_nusd"]
    invoice = supplement["invoice"]
    if not (data["start"] == 1797414204 and data["end"] == 1797502256
            and data["cap_nusd"] == 916_000_000_000 and data.get("extension") == "pro-review-20261216"
            and re.fullmatch(r"cloud-trial/[a-f0-9]{64}",invoice)
            and supplement["cap_nusd"] == 60_000_000_000
            and data["claims"].get(invoice) == supplement["cap_nusd"]):
        raise ValueError("invalid cloud authorization")
    limit = data["cap_nusd"] + supplement["cap_nusd"]
    replacement = data.get("verification_30cpu")
    if replacement is None:
        return limit
    key = replacement["invoice"]
    if not (re.fullmatch(r"cloud-trial/[a-f0-9]{64}", key) and key != invoice
            and data["claims"].get(key) == replacement["cap_nusd"] == 40_000_000_000):
        raise ValueError("invalid verification grant")
    limit += replacement["cap_nusd"]
    study = data.get("growth_study")
    if study is None:
        return limit
    key = study["invoice"]
    if not (re.fullmatch(r"funding/[a-f0-9]{64}", key)
            and data["claims"].get(key) == study["cap_nusd"] == 15_000_000_000):
        raise ValueError("invalid growth study grant")
    return limit + study["cap_nusd"]


def total_limit(data):
    """Return the shared ceiling, or None for the one authorized per-invoice window."""
    limit = _envelope_limit(data)
    if "aggregate_policy" not in data:
        return limit
    # Require the complete chain validated above, including all three matching
    # claims. No change to the signed base cap or any individual grant.
    if (data["aggregate_policy"] != PER_INVOICE
            or not all(type(data[k]) is int for k in ("start", "end", "cap_nusd"))
            or not all(isinstance(data.get(k), dict) and type(data[k]["cap_nusd"]) is int
                       for k in ("cloud_verification", "verification_30cpu", "growth_study"))):
        raise ValueError("invalid aggregate policy")
    return None


def _over_limit(data, extra=0):
    limit = total_limit(data)
    return limit is not None and sum(data["claims"].values()) + extra > limit


def active():
    path = LAB / "shift-budget.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw)
        start, end, cap, claims = (data[k] for k in ("start", "end", "cap_nusd", "claims"))
        if not (all(type(n) is int and n > 0 for n in (start, end, cap))
                and start < end and isinstance(claims, dict)
                and all(INVOICE.fullmatch(k) and type(v) is int and v > 0
                        for k, v in claims.items()) and not _over_limit(data)):
            raise ValueError
    except (ValueError, TypeError, KeyError) as err:
        raise Limit("invalid research allowance") from err
    if time.time() < start:
        raise Limit("check research allowance clock")
    return data if time.time() < end else None


def require_mission(folder):
    # Limit this project policy to real dispatch. Sandboxed ledgers never use the live review.
    if folder.is_relative_to(LAB) and LAB == Path(__file__).resolve().parents[1] / ".lab":
        from lab import mission
        if not mission.admissible(folder):
            raise Limit("research assignment is not linked to the current P vs NP review")


def claim(folder, amount, *, cloud_verification=False, growth_study=False):
    """Called while holding the individual controller lock, before approval."""
    folder = folder.resolve()
    require_mission(folder)
    if not folder.is_relative_to(LAB) or not active():
        return
    key = str(folder.relative_to(LAB))
    if not INVOICE.fullmatch(key) or type(amount) is not int or amount <= 0:
        raise Limit("unknown research cost")
    with (LAB / "shift-budget.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = active()
        if not data:
            return
        claims = data["claims"]
        if growth_study:
            if (cloud_verification or "growth_study" in data or "verification_30cpu" not in data
                    or key in claims or amount != 15_000_000_000):
                raise Limit("duplicate or invalid growth study")
            data["growth_study"] = dict(invoice=key, cap_nusd=amount)
            claims[key] = amount
            if _over_limit(data):
                raise Limit("over study allowance")
        elif cloud_verification:
            field = "verification_30cpu" if amount == 40_000_000_000 else "cloud_verification"
            if (field in data or key in claims or amount not in (40_000_000_000,60_000_000_000)
                    or (field == "verification_30cpu" and "cloud_verification" not in data)):
                raise Limit("duplicate or invalid cloud migration")
            data[field] = dict(invoice=key, cap_nusd=amount)
            claims[key] = amount
            if _over_limit(data):
                raise Limit("over migration allowance")
        elif key in claims or _over_limit(data, amount):
            raise Limit("duplicate or over the shared research allowance")
        claims[key] = amount
        with tempfile.NamedTemporaryFile(mode="w", dir=LAB, delete=False) as out:
            json.dump(data, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, LAB / "shift-budget.json")
        fd = os.open(LAB, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def check(folder, amount):
    folder = folder.resolve()
    if folder.is_relative_to(LAB):
        data = active()
        if data and data["claims"].get(str(folder.relative_to(LAB))) != amount:
            raise Limit("no matching research allowance")


def check_api(root, bound):
    """Other live campaigns cannot draw on a batch's allowance."""
    root = root.resolve()
    if bound and root.parent.parent == LAB / "funding":
        require_mission(root.parent)
    if root.is_relative_to(LAB) and (data := active()):
        cap = data["claims"].get(str(root.parent.relative_to(LAB))) if root != LAB else None
        if not (root.name == "trial" and root.parent.parent == LAB / "funding"
                and cap and 0 < bound <= cap):
            raise Limit("paid research requires an approved batch")
        budget = json.loads((root / "budget.json").read_bytes())
        if budget.get("total_nusd") != cap:
            raise Limit("batch budget changed")
