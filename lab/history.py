"""Append-only attempt events and resumable director delivery."""

from uuid import uuid4

WEEK = 7 * 86400


def initialize(s):
    s.db.executescript("""
    CREATE TABLE IF NOT EXISTS model_calls(
      id TEXT PRIMARY KEY, inputs TEXT NOT NULL, bound INTEGER NOT NULL,
      result TEXT, cost INTEGER, settled REAL, breach INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS cohort_leases(
      operation TEXT PRIMARY KEY REFERENCES model_calls(id),
      cohort TEXT NOT NULL, plan TEXT NOT NULL, expiry REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS cohort_throttle(
      cohort TEXT PRIMARY KEY, slots INTEGER NOT NULL, resume_at REAL NOT NULL,
      successes INTEGER NOT NULL, blocked_http INTEGER);
    CREATE TABLE IF NOT EXISTS verifier_reports(
      digest TEXT PRIMARY KEY, at REAL, report TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS research_steps(
      plan TEXT NOT NULL, seq INTEGER NOT NULL, operation TEXT UNIQUE NOT NULL,
      record TEXT NOT NULL, PRIMARY KEY(plan,seq));
    CREATE TABLE IF NOT EXISTS research_attempts(
      plan TEXT NOT NULL, turn INTEGER NOT NULL, attempt INTEGER NOT NULL,
      operation TEXT UNIQUE NOT NULL REFERENCES model_calls(id), role TEXT NOT NULL,
      max_tokens INTEGER NOT NULL, parent TEXT, failure TEXT, decision TEXT,
      PRIMARY KEY(plan,turn,attempt));
    CREATE TABLE IF NOT EXISTS research_checks(
      operation TEXT NOT NULL REFERENCES model_calls(id), slot INTEGER NOT NULL,
      candidate TEXT NOT NULL, result TEXT, PRIMARY KEY(operation,slot));
    CREATE TABLE IF NOT EXISTS history(
      seq INTEGER PRIMARY KEY, attempt TEXT, at REAL, version INTEGER,
      job TEXT, direction TEXT, tactic TEXT, inputs TEXT, parent TEXT,
      outcome TEXT, evidence TEXT, verification TEXT, cents INTEGER, wait REAL,
      actor TEXT, target TEXT);
    CREATE INDEX IF NOT EXISTS history_attempt ON history(attempt,seq);
    CREATE TABLE IF NOT EXISTS proof_checks(
      seq INTEGER PRIMARY KEY, attempt TEXT UNIQUE NOT NULL, at REAL NOT NULL,
      claim TEXT NOT NULL, artifact TEXT NOT NULL, inputs TEXT NOT NULL,
      verifier TEXT NOT NULL, fingerprint TEXT, status TEXT NOT NULL, receipt TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS checks_by_proof ON proof_checks(artifact, seq);
    CREATE INDEX IF NOT EXISTS checks_by_input ON proof_checks(inputs);
    INSERT OR IGNORE INTO proof_checks
      (attempt,at,claim,artifact,inputs,verifier,status,receipt)
      SELECT h.attempt,h.at,a.claim,a.artifact,h.inputs,'legacy','accepted',h.evidence
      FROM history h JOIN arguments a ON h.evidence=a.artifact
      WHERE h.tactic='lean' AND h.outcome='success'
      AND NOT EXISTS(SELECT 1 FROM proof_checks WHERE attempt=h.attempt)
      ORDER BY h.seq;
    CREATE TABLE IF NOT EXISTS director(
      id INTEGER PRIMARY KEY, previous INTEGER, cutoff INTEGER, delivered INTEGER,
      decision TEXT, at REAL);
    CREATE TABLE IF NOT EXISTS workflow(
      id INTEGER PRIMARY KEY, version INTEGER, interval_s REAL, due REAL, last REAL,
      owner TEXT, shared INTEGER, lease TEXT, expiry REAL);
    CREATE TABLE IF NOT EXISTS evaluations(
      id INTEGER PRIMARY KEY, at REAL, cutoff INTEGER, version INTEGER, report TEXT);
    CREATE TABLE IF NOT EXISTS proposals(
      revision TEXT PRIMARY KEY, base INTEGER, status TEXT, decision TEXT, at REAL, applied INTEGER);
    CREATE TABLE IF NOT EXISTS lookups(
      version INTEGER, fingerprint TEXT, attempt TEXT, PRIMARY KEY(version,fingerprint));
    CREATE TABLE IF NOT EXISTS exclusions(item TEXT PRIMARY KEY, rule TEXT, proof TEXT);
    CREATE TABLE IF NOT EXISTS packets(
      claim TEXT PRIMARY KEY, draft TEXT, ready INTEGER, evidence TEXT);
    CREATE TABLE IF NOT EXISTS releases(
      approval TEXT PRIMARY KEY, at REAL, manifest TEXT);
    """)
    now = s.clock()
    s.sql(
        "INSERT OR IGNORE INTO workflow VALUES(1,1,?,?,?,NULL,0,NULL,NULL)",
        (WEEK, now + WEEK, now),
    )


def active_cohort(s, now):
    return s.sql(
        "SELECT l.*,m.bound FROM cohort_leases l JOIN model_calls m ON m.id=l.operation WHERE l.expiry>?",
        (now,),
    ).fetchall()


def config(s):
    return s.sql("SELECT * FROM workflow").fetchone()


def start(
    s,
    job,
    tactic,
    inputs,
    *,
    direction="SAT calibration",
    parent=None,
    actor="worker",
    target=None,
    wait=0,
    token=None,
):
    token = token or uuid4().hex
    if parent is None:
        prior = s.sql(
            "SELECT attempt FROM history WHERE job=? AND tactic=? ORDER BY seq DESC LIMIT 1",
            (job, tactic),
        ).fetchone()
        if prior:
            parent = prior[0]
    s.sql(
        """INSERT INTO history VALUES(NULL,?,?,?,?,?,?,?,?, 'started',NULL,'unchecked',0,?,?,?)""",
        (
            token,
            s.clock(),
            config(s)["version"],
            job,
            direction,
            tactic,
            inputs,
            parent,
            max(0, wait),
            actor,
            target,
        ),
    )
    return token


def outcome(s, token, status, evidence=None, verification="unchecked", cents=0):
    if type(cents) is not int or cents < 0 or status == "started":
        raise ValueError("invalid completion")
    s.sql(
        """INSERT INTO history
        SELECT NULL,attempt,?,version,job,direction,tactic,inputs,parent,?,?,?,?,wait,actor,target
        FROM history WHERE attempt=? AND outcome='started'
        AND NOT EXISTS(SELECT 1 FROM history WHERE attempt=? AND outcome!='started')""",
        (s.clock(), status, evidence, verification, cents, token, token),
    )
    if status != "success":
        s.sql("DELETE FROM lookups WHERE attempt=?", (token,))


def lookup(s, job, fingerprint, tactic="literature"):
    """Reserve one synthetic search per exact frozen input, never merge reviews."""
    with s.transaction():
        cfg = config(s)
        share = cfg["shared"] and tactic == "literature"
        if share:
            row = s.sql(
                "SELECT attempt FROM lookups WHERE version=? AND fingerprint=?",
                (cfg["version"], fingerprint),
            ).fetchone()
            if row:
                linked = start(s, job, tactic, fingerprint, parent=row[0])
                outcome(s, linked, "shared", row[0])
                return row[0], False
        token = start(s, job, tactic, fingerprint)
        if share:
            s.sql(
                "INSERT INTO lookups VALUES(?,?,?)",
                (cfg["version"], fingerprint, token),
            )
        return token, True


def page(s, size=100):
    if size < 1:
        raise ValueError("invalid page size")
    with s.transaction():
        latest = s.sql("SELECT * FROM director ORDER BY id DESC LIMIT 1").fetchone()
        if not latest or latest["decision"]:
            previous = latest["cutoff"] if latest else 0
            cutoff = s.sql("SELECT coalesce(max(seq),0) FROM history").fetchone()[0]
            if previous == cutoff:
                return []
            s.sql(
                "INSERT INTO director VALUES(NULL,?,?,?,NULL,NULL)",
                (previous, cutoff, previous),
            )
            latest = s.sql("SELECT * FROM director ORDER BY id DESC LIMIT 1").fetchone()
        return [
            dict(r)
            for r in s.sql(
                "SELECT * FROM history WHERE seq>? AND seq<=? ORDER BY seq LIMIT ?",
                (latest["delivered"], latest["cutoff"], size),
            )
        ]


def acknowledge(s, rows):
    with s.transaction():
        r = s.sql("SELECT * FROM director WHERE decision IS NULL").fetchone()
        if not rows or not r or rows[-1]["seq"] > r["cutoff"]:
            raise ValueError("no matching page")
        expected = [
            dict(x)
            for x in s.sql(
                "SELECT * FROM history WHERE seq>? AND seq<=? ORDER BY seq",
                (r["delivered"], rows[-1]["seq"]),
            )
        ]
        if rows != expected:
            raise ValueError("incomplete or stale page")
        s.sql("UPDATE director SET delivered=? WHERE id=?", (rows[-1]["seq"], r["id"]))


def direct(s):
    """Deterministic SAT pilot policy. Reconstruct acknowledged pages after interruption."""
    if s.sql("SELECT paused FROM control").fetchone()[0]:
        return
    while rows := page(s):
        acknowledge(s, rows)
    with s.transaction():
        review = s.sql("SELECT * FROM director WHERE decision IS NULL").fetchone()
        if not review or review["delivered"] != review["cutoff"]:
            return
        data = s.sql(
            "SELECT * FROM history WHERE seq<=? AND outcome!='started' ORDER BY seq",
            (review["cutoff"],),
        ).fetchall()
        negative = [
            r["attempt"]
            for r in data
            if r["outcome"] in ("failed", "rejected", "refuted")
        ]
        positive = [
            r["attempt"] for r in data if r["outcome"] in ("success", "refuted")
        ]
        pivot = any(
            r["outcome"] == "refuted" and r["verification"] == "replayed witness"
            for r in data
        )
        repaired = any(
            r["tactic"] == "mine" and r["outcome"] == "success" for r in data
        )
        citation = " ".join(
            f"{r['attempt']} ({r['outcome']})"
            for r in data
            if r["attempt"] in negative or r["parent"] and r["outcome"] == "success"
        )
        decision = {
            "cited_evidence": citation,
            "action": "pivot" if pivot else "continue",
            "rationale": "Replay refuted equality. Keep the ratio question."
            if pivot
            else "Retain the current question. Operational failures provide no refutation.",
            "next": "Test the repaired inequality on fresh families"
            if pivot
            else "Check the next unresolved proof obligation",
            "supporting": positive,
            "contrary": negative,
        }
        if repaired:
            decision["next"] = (
                "Independently review the fitted bound and formalize the remaining argument."
            )
        decision["tool_records"] = [
            r[0]
            for r in s.sql(
                """SELECT m.record FROM math_records m JOIN history h ON h.attempt=m.attempt
                   WHERE h.seq>? AND h.seq<=? AND h.outcome!='started' ORDER BY h.seq,m.rowid""",
                (review["previous"], review["cutoff"]),
            )
        ]
        decision["reviewed_history"] = s.put(
            [
                dict(r)
                for r in s.sql(
                    "SELECT * FROM history WHERE seq>? AND seq<=? ORDER BY seq",
                    (review["previous"], review["cutoff"]),
                )
            ]
        )
        s.sql(
            "UPDATE director SET decision=?,at=? WHERE id=?",
            (s.put(decision), s.clock(), review["id"]),
        )
        return decision
