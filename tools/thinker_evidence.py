"""Find local leads for explicit keywords without ranking or enrolling hypotheses.

    python3 -B -m tools.thinker_evidence Frege 秩 LocalOmission Clique --limit 3 --json

search(terms, limit=3) runs one reader per source. Terms are independent literal
substrings. Counts precede the per-source, per-term limit. Repeated references
share a candidate while retaining the scope and trust of each citation.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

from lab.providers import parse
from lab.store import encode
from tools import opengoat, research_outcomes, theorem_library


ROOT = Path(__file__).resolve().parents[1]
ARXIV = re.compile(r"(?:[0-9]{4}\.[0-9]{4,5}|[a-zA-Z.-]+/[0-9]{7})(?:v[0-9]+)?")
ERRORS = (OSError, sqlite3.Error, RuntimeError, ValueError, TypeError, AttributeError,
          LookupError, OverflowError, ImportError)


@dataclass(frozen=True)
class _Entry:
    key: str
    title: str
    text: str
    ref: str
    trust: str
    extra: str = ""


@contextmanager
def _read_db(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError("unavailable local index")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("BEGIN")
        yield db


def _outcomes(info):
    data = research_outcomes.search()
    info["incomplete"] = data["incomplete"]
    for row in data["items"]:
        src = row["source"]
        ref = src.get("audit") or src["path"] + "#" + src["key"]
        text = " ".join((row["finding"], row["stop"], row["next"]))
        extra = " ".join((row["context"], row["direction"], row["decision"],
                          research_outcomes.KINDS[row["kind"]], research_outcomes.TRUST[row["trust"]]))
        yield _Entry(row["id"], row["title"], text, ref, row["trust"] + "/" + row["kind"], extra)


def _library(info):
    data = theorem_library.read(current=True)
    if data["state"] != "ready":
        raise ValueError("unverified release")
    info["version"] = data["version"]
    for paper in data["entries"]:
        for row in paper["records"]:
            ref = data["url"] + row["path"] + "#L" + str(row["line"])
            key = "lean:" + row["canonical"] + "@" + data["version"]
            yield _Entry(key, row["name"], paper["scope"], ref, "audited_" + row["role"], paper["title"])


def _graph(info):
    # theorem_graph._open() can rebuild the graph. Only read an existing snapshot.
    with _read_db(ROOT / ".lab/theorem-graph.sqlite3") as db:
        gaps = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='gap'").fetchone():
            gaps = dict(db.execute("SELECT source, group_concat(reason,' ') FROM gap GROUP BY source"))
        for key, kind, label, statement, scope, source, url in db.execute(
                "SELECT id,kind,label,statement,scope,source,url FROM node ORDER BY id"):
            text = " ".join((scope, gaps.get(key, ""), statement))
            # Different claims can cite the same page. Match Lean declarations
            # to the audited library only within the exact release tag.
            if key.startswith("lean:") and url.startswith(
                    theorem_library.URL.replace(theorem_library.VERSION, theorem_library.CURRENT_VERSION)):
                key += "@" + theorem_library.CURRENT_VERSION
            yield _Entry(key, label, text, url, "graph_" + kind, source)


def _knowledge(info):
    rows = parse((ROOT / "docs/knowledge-sources.json").read_bytes())
    if type(rows) is not list:
        raise ValueError("invalid knowledge notes")
    for i, row in enumerate(rows):
        if (type(row) is not dict or row.get("reviewed") is not True
                or not all(type(row.get(k)) is str and row[k].strip() for k in ("url", "title", "scope", "source"))
                or not row["url"].startswith("https://")):
            info["incomplete"].append(i)
            continue
        url = row["url"]
        version = " v" + str(row["version"]) if row.get("version") else ""
        yield _Entry(url, row["title"], row["scope"], url, "reviewed_scope" + version,
                     row["source"] + " " + url)


def _arxiv(info):
    data = parse((ROOT / "dashboard/arxiv.json").read_bytes())
    info["date"] = data["date"]
    for i, row in enumerate(data["items"]):
        if (type(row) is not list or len(row) != 5 or not all(type(v) is str for v in row[:4])
                or not ARXIV.fullmatch(row[0]) or not row[2].strip() or type(row[4]) is not list
                or not all(type(tag) is str for tag in row[4])):
            info["incomplete"].append(i)
            continue
        key, date, title, authors, tags = row
        url = "https://arxiv.org/abs/" + key
        yield _Entry(url, title, " · ".join((date, authors, *tags)), url, "metadata_only", key)


def _external(info, terms, limit):
    """One parameterized batch, retaining OpenGoat's path-before-preview order."""
    with _read_db(opengoat.ROOT / "sources.sqlite3") as db:
        meta = opengoat.summary(db)
        commit = meta["revision"]
        if not re.fullmatch("[a-f0-9]{40}", commit):
            raise ValueError("unverified snapshot")
        info.update(revision=commit, files=meta["files"])
        # Materialize only the keywords. The large source table is scanned
        # once, then the selected snippets are fetched by rowid.
        rows = db.execute("""
            WITH terms(idx, keyword) AS MATERIALIZED (
                SELECT key, lower(value) FROM json_each(?)
            ), ranked AS (
                SELECT idx, s.rowid AS rid, count(*) OVER (PARTITION BY idx) AS hits,
                       row_number() OVER (PARTITION BY idx ORDER BY instr(lower(s.path),keyword)=0,
                                          s.path) AS pos
                FROM source s CROSS JOIN terms
                WHERE instr(lower(s.path),keyword) OR instr(lower(s.preview),keyword)
            )
            SELECT idx,hits,path,blob,preview FROM ranked r CROSS JOIN source s
            WHERE r.pos<=? AND s.rowid=r.rid ORDER BY idx,pos
        """, (encode(terms).decode(), limit))
        for i, hits, path, blob, hint in rows:
            if (not path.startswith(opengoat.PREFIX) or not path.endswith(".lean")
                    or ".." in Path(path).parts or not re.fullmatch("[0-9a-f]{40}", blob)):
                raise ValueError("invalid source reference")
            info["hits"][terms[i]] = hits
            url = f"{opengoat.URL}/blob/{commit}/{quote(path)}"
            yield terms[i], _Entry("opengoat:" + path, path, hint, url, meta["status"])


READERS = dict(research_outcomes=_outcomes, theorem_library=_library, theorem_graph=_graph,
               knowledge=_knowledge, arxiv=_arxiv, opengoat=_external)


def _scan(reader, info, terms, limit):
    matches = {term: {} for term in terms}
    keys = {term: term.casefold() for term in terms}
    for row in reader(info):
        title = row.title.casefold()
        index = "\n".join((row.title, row.key, row.text, row.extra)).casefold()
        for term, key in keys.items():
            if key in index:
                priority = (key != title, key not in title, row.key)
                existing = matches[term].get(row.key)
                if existing is None or priority < existing[0]:
                    matches[term][row.key] = (priority, row)
    for term, found in matches.items():
        info["hits"][term] = len(found)
        for _, row in sorted(found.values(), key=lambda pair: pair[0])[:limit]:
            yield term, row


def _lookup(reader, terms, limit):
    info = dict(state="ready", incomplete=[], hits=dict.fromkeys(terms, 0))
    try:
        rows = list(reader(info, terms, limit) if reader is _external else _scan(reader, info, terms, limit))
        if info["incomplete"]:
            info["state"] = "partial"
        info["returned"] = len({row.key for _, row in rows})
        return info, rows
    except ERRORS:
        return dict(state="unavailable", incomplete=[], hits=dict.fromkeys(terms), returned=0), []


def _clip(value, term, limit=160):
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    at = text.casefold().find(term.casefold())
    start = min(max(0, at - 36), len(text) - limit + 2)
    return ("…" if start else "") + text[start:start+limit-2] + ("…" if start+limit-2 < len(text) else "")


def search(terms, *, limit=3):
    """Search all six local sources once. Missing sources have null hit counts."""
    if type(limit) is not int or not 1 <= limit <= 30:
        raise ValueError("limit must be between 1 and 30")
    unique = {}
    for term in (terms,) if isinstance(terms, str) else terms:
        if not isinstance(term, str) or not 1 <= len(term.strip()) <= 150 or "\0" in term:
            raise ValueError("invalid search term")
        unique.setdefault(term.strip().casefold(), term.strip())
    if not unique:
        raise ValueError("at least one explicit keyword is required")
    terms = list(unique.values())
    sources, candidates, gaps = {}, {}, {}
    with ThreadPoolExecutor(max_workers=len(READERS), thread_name_prefix="thinker-read") as pool:
        jobs = {name: pool.submit(_lookup, reader, terms, limit) for name, reader in READERS.items()}
        for name, job in jobs.items():
            info, rows = job.result()
            sources[name] = info
            missing = [t for t, count in info["hits"].items() if count == 0]
            if missing or info["state"] != "ready":
                gaps[name] = dict(state=info["state"], no_match=missing)
            for term, row in rows:
                item = candidates.setdefault(row.key, dict(id=row.key, title=_clip(row.title, term, 120),
                                                           terms=[], citations=[]))
                if term not in item["terms"]:
                    item["terms"].append(term)
                if not any(c["source"] == name and c["ref"] == row.ref for c in item["citations"]):
                    item["citations"].append(dict(source=name, trust=row.trust, ref=row.ref,
                                                   excerpt=_clip(row.text, term)))
    return dict(terms=terms, limit=limit, sources=sources, gaps=gaps, candidates=list(candidates.values()),
                proof_credit=False, auto_select=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description="并行检索本地证据，各关键词独立匹配，未命中不能证明选题新颖。")
    parser.add_argument("terms", nargs="+", help="原样匹配的关键词")
    parser.add_argument("--limit", type=int, default=3, help="每个库每个关键词最多返回条数，范围 1 至 30")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = search(args.terms, limit=args.limit)
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        print(encode(data).decode())
    else:
        for name, info in data["sources"].items():
            print(name, info["state"], info["hits"], "缺件", len(info["incomplete"]))
        for row in data["candidates"]:
            print("\n", row["title"], " · ".join(row["terms"]))
            for ref in row["citations"]:
                print(ref["source"], ref["trust"], ref["ref"], ref["excerpt"])
    return int(all(s["state"] == "unavailable" for s in data["sources"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
