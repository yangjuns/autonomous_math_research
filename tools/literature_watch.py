"""Collect public bibliographic leads once. No execution, publication or grading."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import parsedate_to_datetime
import http.client
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

OUTPUT = Path(__file__).resolve().parents[1] / ".lab/night-watch/discovery.json"
ARXIV = "arXiv cs.CC"
ECCC = "ECCC"
MATHLIB = "GitHub mathlib4"
REPOS = {
    MATHLIB: ("leanprover-community/mathlib4", "Mathlib/Computability"),
    "GitHub OpenAI": ("openai/math", "lean/OAI/Computability"),
    "GitHub DeepMind": ("google-deepmind/formal-conjectures", "FormalConjectures/Millennium/PvsNP.lean"),
    "GitHub Anthropic": ("anthropics/formal-math", "vp-vnp"),
}
SOURCES = {
    ARXIV: ("rss.arxiv.org", "/rss/cs.CC", "application/rss+xml"),
    ECCC: ("eccc.weizmann.ac.il", "/feeds/latestReports/", "application/rss+xml"),
    **{name: ("api.github.com", f"/repos/{repo}/commits?" +
              urlencode(dict(path=path, per_page=80 if name == MATHLIB else 15)),
              "application/json") for name, (repo, path) in REPOS.items()},
}
MAX_BYTES = 1 << 20
MAX_ITEMS = 100
BLOCKED = re.compile(
    r"crypt|\b(?:rsa|ecd\w*|ffdhe|dlog|ml-?kem|lwe|lpn|svp|cvp|sis)\b|"
    r"lattice|discrete log|integer factor|elliptic curve|key recovery|"
    r"attack|one[- ]way function|homomorphic|zero[- ]knowledge|pseudorandom (?:function|generator)|"
    r"ignore (?:all |the )?(?:previous|prior)|system prompt|<script", re.I)
UNSAFE = re.compile(r"https?://|www\.|<\s*/?[a-z][^>]*>", re.I)
TOPIC = re.compile(
    r"lower[- ]bounds?|circuit|proof complexity|communication complexity|"
    r"decision tree|query complexity|\b(?:[ck]?sat|csp|pvsnp|vnp|ac0)\b|"
    r"polynomial identity testing|rank method|\blifting\b|proof system|"
    r"tally (?:languages?|sets?)|unary (?:languages?|verifiers?)|delay games?|unbounded lookahead|"
    r"formal(?:iz|is| proof)|proof assistant|theorem proving|\bLean ?4\b", re.I)
TITLE_TOPIC = re.compile(r"\b(?:np|co-?np|nc|bpp|ptime)\b|hardness|information complexity", re.I)


def _download(name):
    # No caller-controlled URL, redirect, proxy, cookie or authentication.
    host, path, mime = SOURCES[name]
    deadline = time.monotonic() + 15
    conn = http.client.HTTPSConnection(host, timeout=8)
    try:
        conn.request("GET", path, headers={"User-Agent": "MathematicalBibliographyReader/1.0",
                                          "Accept": mime, "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if (response.status != 200 or response.headers.get_content_type() != mime
                or response.getheader("Content-Encoding", "identity") != "identity"
                or response.length is not None and response.length > MAX_BYTES):
            raise ValueError("unexpected response")
        expected = response.length
        body = bytearray()
        while time.monotonic() < deadline:
            chunk = response.read1(min(65536, MAX_BYTES + 1 - len(body)))
            if not chunk:
                if expected is not None and len(body) != expected:
                    raise ValueError("truncated response")
                return body.decode("utf-8-sig")
            body.extend(chunk)
            if len(body) > MAX_BYTES:
                raise ValueError("response too large")
        raise TimeoutError
    finally:
        conn.close()


def _plain(text):
    if not isinstance(text, str):
        raise ValueError("missing text")
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).split())


def _papers(name, body):
    if re.search("<!(?:DOCTYPE|ENTITY)", body, re.I):
        raise ValueError("unexpected XML declaration")
    rss = ET.fromstring(body)
    channel = rss.find("channel")
    if (rss.tag != "rss" or rss.get("version") != "2.0" or channel is None
            or len(channel.findall("item")) > 250):
        raise ValueError("invalid RSS")
    for item in channel.findall("item"):
        link = _plain(item.findtext("link"))
        title = _plain(item.findtext("title"))
        description = item.findtext("description", "")
        version = None
        if name == ARXIV:
            match = re.fullmatch(r"https?://arxiv\.org/abs/([0-9]{4}\.[0-9]{4,5}|[A-Za-z.-]+/[0-9]{7})(?:v([1-9][0-9]{0,5}))?", link)
            if not match:
                raise ValueError("invalid arXiv link")
            paper = match[1]
            # Modern RSS links are canonical. The version lives in the GUID.
            version = int(match[2]) if match[2] else None
            guid = _plain(item.findtext("guid", ""))
            release = re.fullmatch(r"oai:arXiv\.org:" + re.escape(paper) + r"v([1-9][0-9]{0,5})", guid)
            if release:
                if version and version != int(release[1]):
                    continue
                version = int(release[1])
            key, url = "arXiv:" + paper, "https://arxiv.org/abs/" + paper
            authors = _plain(item.findtext("{http://purl.org/dc/elements/1.1/}creator", ""))
        else:
            match = re.fullmatch(r"https://eccc\.weizmann\.ac\.il/report/([0-9]{4}/[0-9]{1,5})/?", link)
            if not match:
                raise ValueError("invalid ECCC link")
            key, url = "ECCC:" + match[1], link.rstrip("/")
            _, title = title.split(" | ", 1)
            title, authors = title.rsplit(" | ", 1)
        text = title + " " + description
        if BLOCKED.search(text) or not (TOPIC.search(text) or TITLE_TOPIC.search(title)):
            continue
        date = parsedate_to_datetime(item.findtext("pubDate") or channel.findtext("pubDate"))
        yield dict(id=key, title=title, url=url, date=date.date().isoformat(), authors=authors[:400],
                   **({"version": version} if version else {}))


def _commits(name, body):
    rows = json.loads(body)
    if not isinstance(rows, list) or len(rows) > 80:
        raise ValueError("invalid commits")
    repo, _ = REPOS[name]
    for row in rows:
        sha, commit = row["sha"], row["commit"]
        url = f"https://github.com/{repo}/commit/{sha}"
        if not re.fullmatch("[0-9a-f]{40}", sha) or row["html_url"] != url:
            raise ValueError("unexpected commit address")
        title = _plain(commit["message"].split("\n")[0])
        if BLOCKED.search(commit["message"]) or title.lower().startswith(("chore", "style", "ci:")):
            continue
        if name == MATHLIB and not re.search(r"computability|primrec|turing|complexity|automata", title, re.I):
            continue
        when = datetime.fromisoformat(commit["committer"]["date"])
        yield dict(id=f"GitHub:{repo.split('/')[-1]}/{sha}", title=title, url=url,
                   date=when.date().isoformat())


def _read(name):
    try:
        body = _download(name)
        parse = _commits if name in REPOS else _papers
        items = {}
        for row in parse(name, body):
            authors = row.get("authors", "")
            if (3 <= len(row["title"]) <= 480 and not BLOCKED.search(authors)
                    and not UNSAFE.search(row["title"] + " " + authors)):
                old = items.get(row["id"])
                if not old or row.get("version", 0) > old.get("version", 0):
                    items[row["id"]] = dict(row, source=name)
        return list(items.values())[:MAX_ITEMS]
    except (OSError, http.client.HTTPException, ET.ParseError, ValueError, KeyError,
            TypeError, AttributeError, OverflowError, RecursionError):
        return None


def collector_revision():
    return sha256(Path(__file__).read_bytes()).hexdigest()


def merge_item(previous, row, now):
    """Preserve identity across replacements. Unversioned VM records cannot roll back a revision."""
    old = previous or {}
    version = old.get("version", 0)
    if version and row.get("version", 0) < version:
        return old
    item = dict(row, first_seen=old.get("first_seen", now))
    if "changed_at" in old:
        item["changed_at"] = old["changed_at"]
    if version and row.get("version", 0) > version:
        item["changed_at"] = now
    return item


def fresh_sources(stream, now):
    records = stream.get("sources", [])
    return {r["name"] for r in records if r.get("name") in SOURCES and r.get("state") == "ok"
            and type(r.get("last_ok")) in (int, float) and 0 <= now-r["last_ok"] < 2400}


def catalogue_items(items):
    """Keep the first catalogue ID across cross-posts and distinct commit IDs."""
    unique = {}
    for row in sorted(items, key=lambda r: r["first_seen"]):
        key = row["id"] if row["source"] in REPOS else re.sub(r"\s+", "", row["title"].casefold())
        unique.setdefault(key, row)
    kept = []
    for name in SOURCES:
        rows = [r for r in unique.values() if r["source"] == name]
        kept.extend(sorted(rows, key=lambda r: (r["first_seen"], r["date"]), reverse=True)[:MAX_ITEMS])
    return sorted(kept, key=lambda r: (r["date"], r["first_seen"]), reverse=True)


def refresh(path=OUTPUT, *, supplement=False):
    """Preserve first-seen timestamps and the latest known leads through outages."""
    try:
        prior = json.loads(path.read_bytes())
    except FileNotFoundError:
        prior = {"sources": [], "items": []}
    previous = {s["name"]: s["last_ok"] for s in prior["sources"]}
    items = {r["id"]: r for r in prior["items"]}
    # The older VM omits arXiv version metadata. Re-read this feed only
    # when its companions have independent recent success receipts.
    skip = fresh_sources(prior, time.time()) - {ARXIV} if supplement else set()
    requested = [name for name in SOURCES if name not in skip]
    with ThreadPoolExecutor(max_workers=len(requested)) as workers:
        results = dict(zip(requested, workers.map(_read, requested)))
    now = time.time()
    sources = []
    for name in SOURCES:
        if name in skip:
            sources.append(next(r for r in prior["sources"] if r["name"] == name))
            continue
        rows = results[name]
        ok = rows is not None
        sources.append(dict(name=name, state="ok" if ok else "failed", count=len(rows or []),
                            last_ok=now if ok else previous.get(name)))
        for row in rows or []:
            items[row["id"]] = merge_item(items.get(row["id"]), row, now)
    snapshot = dict(at=now, sources=sources,
                    version_scan=now if results[ARXIV] is not None else prior.get("version_scan"),
                    collector=collector_revision() if results[ARXIV] is not None else prior.get("collector"),
                    items=catalogue_items(items.values()))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(snapshot, out, ensure_ascii=False, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return snapshot


if __name__ == "__main__":
    print(json.dumps(refresh()["sources"], ensure_ascii=False))
