"""The institute has one research objective. Admission and proof credit are independent."""
from pathlib import Path
import json

GOAL = "P vs NP"
PROOF = Path(__file__).resolve().parents[1] / "dashboard" / "proof.json"


def focus(now, record=None):
    if record is None:
        record = json.loads(PROOF.read_bytes())
    review = record["reviews"][-1]
    plans = record["proof_plans"]
    evidence = review["verified"]
    if not isinstance(plans,dict) or not isinstance(evidence,dict) or evidence.keys()-plans.keys():
        raise ValueError("unknown proof plan")
    steps = passed = 0
    for key, weights in plans.items():
        seen = evidence.get(key,{})
        if (not isinstance(weights,dict) or "conclusion" not in weights
                or any(type(w) is not int or w<=0 for w in weights.values()) or sum(weights.values())!=100
                or not isinstance(seen,dict) or seen.keys()-weights.keys()
                or any(type(s) is not str or not s.strip() for s in seen.values())
                or ("conclusion" in seen and len(seen)!=len(weights))):
            raise ValueError("invalid proof plan or review")
        steps += len(weights)
        passed += len(seen)
    if not plans:
        blocker = "尚无经过复核、能推出 P vs NP 结论的完整证明方案。"
        action = "核对候选命题与最终结论的关系，列清尚未证明的假设。"
    elif steps>passed:
        blocker = "已登记方案中还有未通过独立核验的步骤。"
        action = "逐项核对未结步骤的原命题、证明与复核证据。"
    else:
        blocker = "登记步骤均有复核记录。"
        action = "独立复核最终定理及全部依赖。"
    return dict(goal=GOAL,plans=len(plans),step_count=steps,verified=passed,remaining=steps-passed,
                blocker=blocker,next=action,at=now,reviewed_at=review["at"])


def related(plan, record):
    """A new dispatch must identify its link to the proof or to an open review finding.
    Exploratory work need not belong to a scored plan. A topic label alone proves nothing.
    """
    link = plan.get("proof_scope")
    if not isinstance(link,dict) or link.get("goal") != GOAL:
        return False
    if not all(isinstance(link.get(field),str) and link[field].strip()
               for field in ("question","connection","stop")):
        return False
    # A proposal cannot be made relevant by changing an existing batch's title.
    if (plan.get("queue_node") or plan.get("analysis_mathlib") or
            any(x in str(plan.get("title", "")) for x in ("实分析", "有限样本外推"))):
        return False
    if "plan" in link or "step" in link:
        name, step=link.get("plan"),link.get("step")
        if not isinstance(name,str) or not isinstance(step,str):
            return False
        return (step in record["proof_plans"].get(name,{}) and
                step not in record["reviews"][-1]["verified"].get(name,{}))
    return link.get("reviewed_at")==record["reviews"][-1]["at"]


def admissible(folder):
    """Match actual content-addressed proposals to the live project's research scope."""
    import hashlib
    from lab.store import encode
    path=folder/"plan.json"
    try:
        if path.resolve()!=path:
            return False
        plan=json.loads(path.read_bytes())
        record=json.loads(PROOF.read_bytes())
        focus(0,record)
        if folder.name!=hashlib.sha256(encode(plan)).hexdigest():
            return False
        if "proof_scope" not in plan:
            # Older producers cannot change a signed proposal. The project can
            # bind its exact digest in the ordinary director record instead.
            orders=json.loads((PROOF.parents[1]/"docs"/"director.json").read_bytes())
            binding=next((entry for entry in reversed(orders)
                          if entry.get("invoice")==str(folder.parent.name)+"/"+folder.name),None)
            if not binding or binding.get("direction")!="p-vs-np":
                return False
            plan=dict(plan,proof_scope=binding.get("proof_scope"))
        return related(plan,record)
    except (TypeError,KeyError,IndexError,AttributeError,OSError,ValueError):
        return False
