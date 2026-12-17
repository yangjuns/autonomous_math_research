"""Build and query the local, derived SQLite graph. Run with python3 -m tools.theorem_graph."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Lock

from tools import graph_claims, graph_lean, graph_pool, graph_research, graph_verified, provenance, theorem_library

DATABASE = Path(__file__).resolve().parents[1] / ".lab" / "theorem-graph.sqlite3"
PAPERS = {
    "omission": "短证书的局部缺陷与见证条件",
    "sparse": "稀疏对角选择", "preview": "预读与间距", "masks": "可读列与冲突集",
    "diagonal": "稳健对角选择", "affine": "仿射证书误差", "reveal": "揭示计数",
    "matching": "三维匹配", "subset": "子集和余数", "projection": "正交子句",
    "width": "固定查询覆盖", "sat": "剩余函数计数", "depth-four": "四次自适应查询",
    "hitting": "可数命中与统一间距", "negative": "无相邻选点与负证书",
}
SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE topic (id TEXT PRIMARY KEY, label TEXT NOT NULL, category TEXT NOT NULL);
CREATE TABLE node (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('theorem','hypothesis')),
  label TEXT NOT NULL, statement TEXT NOT NULL, scope TEXT NOT NULL,
  source TEXT NOT NULL, url TEXT NOT NULL, home TEXT NOT NULL REFERENCES topic,
  origin TEXT NOT NULL CHECK(origin IN ('lab','web','github','opengoat','unknown')),
  channel TEXT NOT NULL CHECK(channel IN ('lab','web','github','opengoat','unknown')),
  authorship TEXT NOT NULL CHECK(authorship IN ('lab','external','unknown'))
);
CREATE TABLE member (
  topic TEXT REFERENCES topic, node TEXT REFERENCES node,
  PRIMARY KEY(topic, node)
) WITHOUT ROWID;
CREATE TABLE edge (
  source TEXT REFERENCES node, target TEXT REFERENCES node,
  kind TEXT CHECK(kind IN ('implies','uses','reference')),
  reason TEXT NOT NULL CHECK(length(reason)>0), via TEXT REFERENCES node,
  PRIMARY KEY(source, target, kind), CHECK(source <> target)
) WITHOUT ROWID;
CREATE INDEX incoming ON edge(target,source,kind);
CREATE INDEX evidence ON edge(via) WHERE via IS NOT NULL;
CREATE TABLE gap (
  source TEXT REFERENCES node, target TEXT REFERENCES node,
  reason TEXT NOT NULL CHECK(length(reason)>0),
  PRIMARY KEY(source, target), CHECK(source <> target)
) WITHOUT ROWID;
CREATE TABLE route (
  name TEXT PRIMARY KEY, criterion TEXT REFERENCES node,
  explanation TEXT NOT NULL, gap TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE research (
  question TEXT PRIMARY KEY REFERENCES node, route TEXT NOT NULL REFERENCES route,
  purpose TEXT NOT NULL
) WITHOUT ROWID;
CREATE INDEX by_route ON research(route);
CREATE VIRTUAL TABLE lookup USING fts5(text, tokenize='trigram');
CREATE TABLE totals (kind TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""
_lock = Lock()
_cached = None


def _key(text):
    return "".join(text.lower().split()).replace("!=", "≠").replace("==", "=")


def populate(db):
    """Compile small topic views from the same canonical objects and directed edges."""
    db.executescript(SCHEMA)
    nodes, edges = graph_claims.load()
    nodes = [provenance.external(n) for n in nodes]
    topics = [(graph_claims.GROUPS, "经典命题")]
    try:
        formal, citations = graph_lean.load()
    except ValueError:
        formal, citations = [], []
    if formal:
        topics.append((PAPERS, "Lean 定理"))
        # dashboard/directions.json, unary-diagonal. The research direction
        # cites these results but neither constructs the required verifier.
        for name, limit in [
            ("SparseWitness.logDiagonal", "稀疏对角选择仍要求预算内各行有无界且最终可靠的认证"),
            ("Masked.exactMask", "可读列判据给出避冲突的选点条件，未给出多项式时间界"),
        ]:
            edges.append(dict(source="lean:" + name, target="unary", kind="reference",
                              reason=f"一元对角化方向的研究背景。{limit}，不能据此断定验证器存在。"))
    pool, references = graph_pool.load({n["id"] for n in formal})
    topics.append((graph_pool.GROUPS, "假设池"))
    # These are the lab's own audited release and frozen question windows.
    # Do not infer authorship from the machine storing the local checkout.
    nodes.extend(provenance.tag(n, origin="lab", channel="github") for n in formal)
    nodes.extend(provenance.tag(n, origin="lab") for n in pool)
    edges.extend(citations + references)
    db.executemany("INSERT INTO topic VALUES (?,?,?)",
                   ((slug, name, section) for groups, section in topics for slug, name in groups.items()))
    by_id = {n["id"]: n for n in nodes}
    for n in nodes:
        if not n["statement"].strip() or not n["source"].strip() or not (
                n["url"].startswith("https://") or n["url"] == "/architecture#research-flow"):
            raise ValueError("missing graph statement or source")
        row = db.execute("""INSERT INTO node VALUES
            (:id,:kind,:label,:statement,:scope,:source,:url,:group,:origin,:channel,:authorship)""", n)
        fields = [n[k] for k in ("label", "id", "statement", "source", "scope")]
        db.execute("INSERT INTO lookup(rowid,text) VALUES (?,?)", (row.lastrowid, _key(" · ".join(fields))))
    members = {(n["group"], n["id"]) for n in nodes}
    for group, shared in graph_claims.ALSO.items():
        members.update((group, key) for key in shared)
    for group in graph_pool.GROUPS:
        members.update((group, key) for key in ("eq", "neq", "sat", "tally"))
    for edge in edges:
        a, b = edge["source"], edge["target"]
        via = edge.get("via")
        if via and by_id[via]["kind"] != "theorem":
            raise ValueError("only a theorem can justify an implication")
        if edge["kind"] != "implies":
            # Show a cited theorem in the topic where it is used as well as its own.
            members.add((by_id[b]["group"], a))
        db.execute("INSERT INTO edge VALUES (?,?,?,?,?)", (a, b, edge["kind"], edge["reason"], via))
    # Keep missing steps out of edge, including the two unproved converses
    # whose forward directions already have independent arguments.
    gaps = [
        ("co-eq", "eq", "NP = coNP 允许用短证书核验补语言的成员资格。"
         "尚未证明如何据此用确定性多项式时间算法判定 SAT。"),
        ("nonuniform", "eq", "NP ⊆ P/poly 允许每个输入长度使用不同电路。"
         "尚未证明这能给出适用于所有输入长度的统一确定性多项式时间 SAT 算法。"),
    ]
    for name, criterion, explanation, gap, questions in graph_research.ROUTES:
        db.execute("INSERT INTO route VALUES (?,?,?,?)", (name, criterion, explanation, gap))
        for lane, purpose in questions.items():
            key = "pool:" + lane
            db.execute("INSERT INTO research VALUES (?,?,?)", (key, name, purpose))
            affine = lane in {"signed-cover", "affine-moment"}
            if criterion != (None if affine else "tally"):
                raise ValueError("unreviewed research gap target")
            reason = purpose + gap
            if affine:
                # This is a comparison, not a sufficient condition for separation.
                members.add((by_id[key]["group"], "hard-sat"))
                reason += "从受限仿射表示的下界到排除所有判定 SAT 的确定性多项式时间算法，尚无推导。"
            gaps.append((key, "hard-sat" if affine else criterion, reason))
    if db.execute("SELECT count(*) FROM research").fetchone()[0] != len(pool):
        raise ValueError("each historical question needs a reviewed explanation")
    db.executemany("INSERT INTO gap VALUES (?,?,?)", gaps)
    db.executemany("INSERT INTO member VALUES (?,?)", sorted(members))
    # No whole-graph scans on topic changes.
    db.execute("INSERT INTO totals SELECT kind,count(*) FROM node GROUP BY kind")
    db.execute("INSERT INTO totals SELECT kind,count(*) FROM edge GROUP BY kind")
    db.execute("INSERT INTO totals SELECT 'questions',count(*) FROM research")
    db.commit()


def build(path):
    """Atomically replace the derived index, leaving in-flight readers on their snapshot."""
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
    try:
        with closing(sqlite3.connect(tmp)) as db:
            populate(db)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _version(p):
    try:
        s = p.lstat()
        return s.st_ino, s.st_ctime_ns
    except OSError:
        return None


def _stamp():
    # Only track files in the pinned manifest. The importer checks every
    # digest on rebuild, including on same-length edits and replacements.
    root = theorem_library.CURRENT_ROOT
    try:
        with theorem_library._directory(root) as fd:
            raw = theorem_library._file(fd, "SHA256SUMS")
        if sha256(raw).hexdigest() != theorem_library.CURRENT_MANIFEST:
            return None
        files = theorem_library._manifest(raw)
        return (root, _version(root), *(_version(root / p) for p in theorem_library.CURRENT_PAPERS),
                *(_version(root / p) for p in files))
    except (OSError, ValueError):
        return None


def _open():
    global _cached
    with _lock:
        stamp = _stamp()
        if _cached != (DATABASE, _version(DATABASE), stamp):
            build(DATABASE)
            if stamp != _stamp():
                raise OSError("release changed while indexing")
            _cached = DATABASE, _version(DATABASE), stamp
        db = sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        return db


def _rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def search(db, query):
    key = _key(query)
    if not key:
        return []
    # Quote FTS metacharacters as text. Single symbols and Chinese bigrams
    # are shorter than a trigram and need a literal substring fallback.
    if len(key) < 3:
        predicate, value = "instr(lookup.text, ?)", key
    else:
        predicate, value = "lookup MATCH ?", '"' + key.replace('"', '""') + '"'
    return _rows(db, f"""SELECT n.id,n.label,n.kind,n.home AS 'group',t.label AS topic,
                         n.origin,n.channel,n.authorship,n.source,n.url
        FROM lookup JOIN node n ON n.rowid=lookup.rowid JOIN topic t ON t.id=n.home
        WHERE {predicate}
        ORDER BY replace(lower(n.label),' ','')=? DESC,
                 instr(replace(lower(n.label),' ',''),?)>0 DESC, n.rowid LIMIT 30""", value, key, key)


def _consequences(db, key):
    """One shortest implication chain per indirect target, bounded even for cyclic graphs."""
    paths = {key: []}
    frontier = [key]
    for _ in range(5):
        if not frontier or len(paths) >= 65:
            break
        following = []
        for source in frontier:
            if len(paths) >= 65:
                break
            for node in db.execute("""SELECT n.id,n.label,n.home AS 'group',n.origin,n.channel,n.authorship
                    FROM edge e JOIN node n ON n.id=e.target
                    WHERE e.source=? AND e.kind='implies' ORDER BY e.target LIMIT 64""", (source,)):
                if node["id"] not in paths:
                    paths[node["id"]] = paths[source] + [dict(node)]
                    following.append(node["id"])
                    if len(paths) >= 65:
                        break
        frontier = following
    return [steps for steps in paths.values() if len(steps) > 1]


def details(db, key):
    record = db.execute("SELECT *,home AS 'group' FROM node WHERE id=?", (key,)).fetchone()
    if not record:
        raise LookupError
    # A theorem can justify an arrow between two *other* nodes. Keep this
    # third role distinct from predecessors and successors.
    links = _rows(db, """SELECT e.*, a.label AS from_label,b.label AS to_label,
            a.home AS from_group,b.home AS to_group,v.label AS evidence,v.home AS via_group
        FROM edge e JOIN node a ON a.id=e.source JOIN node b ON b.id=e.target
        LEFT JOIN node v ON v.id=e.via
        WHERE e.source=? OR e.target=? OR e.via=?
        ORDER BY e.kind, a.rowid,b.rowid""", key, key, key)
    result = dict(record, links=links, paths=_consequences(db,key))
    if key.startswith("pool:"):
        result["research"] = dict(db.execute("""SELECT r.*, d.criterion, d.explanation, d.gap
            FROM research r JOIN route d ON d.name=r.route WHERE r.question=?""", (key,)).fetchone())
    if key in {"neq", "tally"}:
        # One entry point per topic, with no claim that any question implies the criterion.
        result["topics"] = _rows(db, """SELECT t.id AS 'group', t.label, first.id, q.questions
            FROM (SELECT n.home, min(n.rowid) AS first_id, count(*) AS questions
                  FROM research r JOIN node n ON n.id=r.question JOIN route d ON d.name=r.route
                  WHERE d.criterion='tally' GROUP BY n.home) q
            JOIN topic t ON t.id=q.home JOIN node first ON first.rowid=q.first_id ORDER BY t.rowid""")
    return result


def _pool_context(db, group):
    """Return question purposes. Comparison nodes and edges belong to the topic."""
    questions = _rows(db, """SELECT r.*, d.criterion FROM member m JOIN research r ON r.question=m.node
        JOIN route d ON d.name=r.route
        WHERE m.topic=?""", group)
    return dict(questions={q["question"]: q for q in questions})


def view(db, group):
    nodes = _rows(db, """SELECT n.id,n.kind,n.label,n.home AS 'group',n.origin,n.channel,n.authorship
        FROM member m
        JOIN node n ON n.id=m.node WHERE m.topic=? ORDER BY n.rowid""", group)
    if not nodes:
        raise LookupError
    edges = _rows(db, """SELECT e.*,v.label AS evidence,v.home AS via_group
        FROM member m JOIN edge e ON e.source=m.node
        JOIN member t ON t.topic=m.topic AND t.node=e.target
        LEFT JOIN node v ON v.id=e.via WHERE m.topic=?""", group)
    edges.extend(_rows(db, """SELECT g.source,g.target,'gap' AS kind,g.reason
        FROM member m JOIN gap g ON g.source=m.node
        JOIN member t ON t.topic=m.topic AND t.node=g.target WHERE m.topic=?""", group))
    groups = _rows(db, "SELECT * FROM topic ORDER BY rowid")
    counts = dict(uses=0, reference=0)
    counts.update(db.execute("SELECT kind,n FROM totals"))
    questions = counts.pop("questions")
    result = dict(group=group, groups=groups, nodes=nodes, edges=edges, counts=counts, questions=questions,
                  release=theorem_library.CURRENT_VERSION if counts["uses"] else None)
    if group in graph_pool.GROUPS:
        result["context"] = _pool_context(db, group)
    return result


def query(params):
    if (len(params) > 1 or set(params) - {"node", "q", "group", "external"} or
            any(len(v) != 1 or len(v[0]) > 150 or "\x00" in v[0] for v in params.values())):
        raise ValueError("invalid graph query")
    if "external" in params:
        from tools import opengoat
        return opengoat.search(params["external"][0])
    with closing(_open()) as db:
        if "node" in params:
            key = params["node"][0]
            if key.startswith(graph_verified.PREFIX):
                for node in graph_verified.nodes():
                    if node["id"] == key:
                        return dict(node, links=[], paths=[])
                raise LookupError
            return details(db, key)
        if "q" in params:
            query_text = params["q"][0]
            matches = search(db, query_text)
            key = _key(query_text)
            if key and len(matches) < 30:
                for node in graph_verified.nodes():
                    if any(key in _key(node[k]) for k in ("id", "label", "statement", "scope", "source")):
                        matches.append(graph_verified.summary(node))
                        if len(matches) == 30:
                            break
            return dict(results=matches)
        group = params.get("group", ["core"])[0]
        live_topic = group == graph_verified.TOPIC["id"]
        data = view(db, "core" if live_topic else group)
        verified = graph_verified.nodes()
        # Release totals have a fixed audit scope. Report the live cohort separately.
        data["verified_count"] = len(verified)
        if verified:
            data["groups"].append(graph_verified.TOPIC.copy())
        if live_topic:
            if not verified:
                raise LookupError
            data.update(group=group, nodes=[graph_verified.summary(n) for n in verified], edges=[])
        return data


if __name__ == "__main__":
    print(json.dumps(query({})["counts"], ensure_ascii=False))
