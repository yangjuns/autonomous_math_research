"""Private mathematical methods. Records are leads, never proof authority."""

import re

from . import history


def initialize(s):
    s.db.executescript("""
    CREATE TABLE IF NOT EXISTS math_tools(
      version TEXT PRIMARY KEY, name TEXT NOT NULL, revision INTEGER NOT NULL,
      search_text TEXT NOT NULL, UNIQUE(name,revision));
    CREATE TABLE IF NOT EXISTS math_records(
      record TEXT PRIMARY KEY, version TEXT NOT NULL REFERENCES math_tools,
      attempt TEXT NOT NULL, kind TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS math_by_version ON math_records(version);
    CREATE INDEX IF NOT EXISTS math_by_attempt ON math_records(attempt);
    """)


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonempty tool text")
    return value


def _strings(values):
    if not isinstance(values, list):
        raise TypeError("expected a list")
    return [_text(v) for v in values]


def _artifacts(s, keys):
    for key in keys:
        try:
            s.read(key)
        except FileNotFoundError as exc:
            raise ValueError("unknown tool artifact") from exc


def _proposal(s, data, attempt):
    fields = {"id", "obstacle", "rule", "inputs", "output", "example", "limits", "gap"}
    lists = {"hypotheses", "claims", "sources", "artifacts"}
    if not isinstance(data, dict) or data.keys() - fields - lists - {
        "predecessor",
        "parameters",
    }:
        raise ValueError("invalid tool fields")
    for field in ("id", "obstacle", "rule"):
        _text(data.get(field))
    for field in data.keys() & fields:
        _text(data[field])
    for field in data.keys() & lists:
        _strings(data[field])
    if "parameters" in data and not isinstance(data["parameters"], dict):
        raise ValueError("expected a parameter object")
    name = data["id"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", name):
        raise ValueError("invalid tool ID")
    head = s.sql(
        "SELECT * FROM math_tools WHERE name=? ORDER BY revision DESC LIMIT 1",
        (name,),
    ).fetchone()
    body = {k: v for k, v in data.items() if k != "predecessor"}
    if head and s.read(head["version"])["tool"] == body:
        return head["version"], "rediscovered"
    if data.get("predecessor") != (head["version"] if head else None):
        raise ValueError("missing or stale predecessor for tool revision")
    for claim in data.get("claims", []):
        s.claim(claim)
    _artifacts(s, data.get("artifacts", []))
    revision = head["revision"] + 1 if head else 1
    version = s.put(
        {
            "tool": body,
            "revision": revision,
            "origin": attempt,
            "predecessor": data.get("predecessor"),
        }
    )
    text = " ".join(
        body.get(k, "") for k in ("id", "obstacle", "inputs", "output", "rule")
    )
    s.sql(
        "INSERT INTO math_tools VALUES(?,?,?,?)",
        (version, name, revision, text.casefold()),
    )
    return version, "revised" if head else "proposed"


def _application(s, data, visible):
    required = {"version", "mapping", "checks", "outcome", "reason"}
    if (
        not isinstance(data, dict)
        or not required <= data.keys()
        or data.keys() - required - {"artifacts"}
    ):
        raise ValueError("invalid tool application")
    for key in required - {"checks"}:
        _text(data[key])
    version = data["version"]
    if visible is not None and version not in visible:
        raise ValueError("tool version outside worker context")
    if not s.sql("SELECT 1 FROM math_tools WHERE version=?", (version,)).fetchone():
        raise ValueError("unknown tool version")
    tool = s.read(version)["tool"]
    checks = _strings(data["checks"])
    if len(checks) != len(tool.get("hypotheses", [])):
        raise ValueError("give one check per hypothesis")
    if data["outcome"] not in ("applied", "failed", "inconclusive"):
        raise ValueError("invalid application outcome")
    _artifacts(s, _strings(data.get("artifacts", [])))
    return version, data["outcome"]


def record(s, attempt, target, *, tools, applications, visible):
    """Called inside the checkpoint transaction with controller-supplied provenance."""
    if not isinstance(tools, list) or not isinstance(applications, list):
        raise TypeError("expected tool and application lists")
    result = []
    for data in tools:
        version, kind = _proposal(s, data, attempt)
        result.append(_link(s, attempt, target, version, kind))
    for data in applications:
        version, kind = _application(s, data, visible)
        result.append(_link(s, attempt, target, version, kind, data))
    return result


def _link(s, attempt, target, version, kind, application=None):
    key = s.put(
        {
            "attempt": attempt,
            "target": target,
            "spec": s.claim(target)["spec"] if target else None,
            "version": version,
            "kind": kind,
            "application": application,
        }
    )
    s.sql(
        "INSERT OR IGNORE INTO math_records VALUES(?,?,?,?)",
        (key, version, attempt, kind),
    )
    return key


def submit(s, data, *, application=False):
    """Record a local operator contribution as its own attempt."""
    if not isinstance(data, dict):
        raise TypeError("expected JSON object")
    data = dict(data)
    target = data.pop("target", None)
    if application and not target:
        raise ValueError("application requires a frozen target")
    if target is not None:
        _text(target)
    with s.transaction():
        spec = s.claim(target)["spec"] if target else None
        attempt = history.start(
            s,
            "library-" + (target or "research"),
            "apply-tool" if application else "save-tool",
            s.put(data),
            actor="operator",
            direction="Mathematical tools",
            target=spec,
        )
        keys = record(
            s,
            attempt,
            target,
            tools=[] if application else [data],
            applications=[data] if application else [],
            visible=None,
        )
        history.outcome(s, attempt, "recorded", keys[0])
        return s.read(keys[0])


def search(s, query="", *, name=None, all_versions=False):
    """Match all query terms across the obstacle, interface and rule."""
    words = query.casefold().split()
    rows = s.sql(
        """
        SELECT t.* FROM math_tools t WHERE (? IS NULL OR name=?)
        AND (? OR revision=(SELECT max(revision) FROM math_tools WHERE name=t.name))
        ORDER BY t.name,t.revision""",
        (name, name, all_versions),
    )
    matches = []
    for row in rows:
        if not all(w in row["search_text"] for w in words):
            continue
        version = row["version"]
        item = s.read(version)
        item["version"] = version
        item["guarantees"] = {}
        for claim in item["tool"].get("claims", []):
            c = s.sql("SELECT * FROM claims WHERE id=?", (claim,)).fetchone()
            item["guarantees"][claim] = c["verdict"] if c["current"] else "superseded"
        item["records"] = [
            {"record": r[0], **s.read(r[0])}
            for r in s.sql(
                "SELECT record FROM math_records WHERE version=? ORDER BY rowid",
                (version,),
            )
        ]
        matches.append(item)
    return matches


def context(s, job, spec, data):
    """Only ordinary research roles receive proposals. Never load a blind/review index."""
    if job["kind"] not in ("propose", "repair", "proof", "transfer") or any(
        x.get("blind") or x.get("independent") for x in (spec, data)
    ):
        return {}
    obstacle = data.get("obstacle") or spec.get("obstacle")
    if not obstacle:
        if job["kind"] == "repair" or "slope" in data:
            obstacle = "paths fixed set"
        elif job["kind"] == "propose":
            obstacle = "qualifying fixed set"
        elif data.get("family") == "core-pair":
            obstacle = "adaptive active clauses"
    methods = search(s, obstacle) if obstacle else []
    return {
        "instructions": "Reuse matching methods after checking each hypothesis. Propose missing methods in tools, even on unfinished attempts. Record transfers in applications. All are exploratory.",
        "methods": methods,
    }


def report(s):
    items = search(s, all_versions=True)
    if not items:
        return []
    lines = [
        "",
        "## Mathematical tools",
        "",
        "Exploratory records only. Check each guarantee and application separately.",
    ]
    for item in items:
        tool = item["tool"]
        status = (
            ", ".join(f"{k} · {v}" for k, v in item["guarantees"].items())
            or "no linked guarantee"
        )
        lines.append(
            f"- [{tool['id']} v{item['revision']}](objects/{item['version']}) · {tool['obstacle']} · {status}"
        )
        for r in item["records"]:
            if app := r["application"]:
                lines.append(
                    f"  - [{r['kind']} · {r['target']}](objects/{r['record']}) · {app['reason']}"
                )
    return lines
