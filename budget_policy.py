"""Standing delegation for this institute's frozen research proposals only."""

from lab import shift

LIMIT_USD = 1000


def current():
    """Attribution for new receipts only. Existing receipts retain their signer."""
    return {"name": "主 Agent"}


def eligible(plan, *, cloud):
    if not plan or plan.get("state") != "pending":
        return False
    if cloud:
        amount = plan.get("budget_usd")
        estimate = plan.get("estimate_usd")
        return (type(amount) in (float, int) and 0 < amount < LIMIT_USD
                and type(estimate) in (float, int) and 0 <= estimate <= amount)
    amount = plan.get("cap")
    return type(amount) is int and 0 < amount < LIMIT_USD * 1_000_000_000


def receipt(plan, *, cloud):
    if not eligible(plan, cloud=cloud):
        raise ValueError("outside standing budget authorization")
    return dict(approved_by=current()["name"], automatic=True, exclusive_limit_usd=LIMIT_USD,
                authorized_usd=plan["budget_usd"] if cloud else plan["cap"] / 1e9)


def approve_pending(trial, *, cloud):
    plan = trial.view()
    if eligible(plan, cloud=cloud):
        try:
            trial.action(plan["key"], "approved", automatic=True)
        except shift.Limit:
            # Keep the monitor and return channel available even if funds run out.
            return
