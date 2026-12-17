"""Read public leads locally, or run one bounded update with `refresh`.

Only literature_watch's six fixed HTTPS endpoints are contacted. No URL,
credential, query or document from the research workspace enters a request.
Only a local HTTP response can advance a source's success time.
"""
import argparse
from contextlib import contextmanager
from datetime import date
from email.utils import parsedate_to_datetime
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import time
from xml.etree.ElementTree import ParseError

from tools import literature_watch as watch

OUTPUT = watch.OUTPUT.with_name("knowledge.json")
INTERVAL = 300
STALE_AFTER = 3 * INTERVAL
ERRORS = (OSError, http.client.HTTPException, ParseError, ValueError, KeyError,
          TypeError, AttributeError, OverflowError, IndexError, RecursionError)
ETAG = re.compile(r'(?:W/)?"[!#-~]{0,250}"')
HTTP_DATE = re.compile(r'[A-Za-z0-9,: +\-]{15,64}')
PRIVATE = re.compile(r'[\w.+-]+@[\w.-]+\.|(?:javascript|data):|(?:gh[pousr]_|sk-)[A-Za-z0-9_-]{16,}', re.I)


def _time(value, now):
    return value if type(value) in (float, int) and 0 < value <= now else None


def _load(path):
    try:
        if path.resolve() != path or path.stat().st_size > 8 * watch.MAX_BYTES:
            return {}
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except ERRORS:
        return {}


def save_snapshot(path, snapshot):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(snapshot, out, ensure_ascii=False, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _item(name, row, at):
    """Reconstruct public addresses from validated IDs, including on cache reads."""
    if not isinstance(row, dict) or row.get("source", name) != name:
        return
    title = watch._plain(row["title"])
    authors = watch._plain(row.get("authors", ""))[:400]
    text = title + " " + authors
    if (not 3 <= len(title) <= 480 or watch.BLOCKED.search(text)
            or watch.UNSAFE.search(text) or PRIVATE.search(text)):
        return
    ident = row["id"]
    extra = {}
    if name == watch.ARXIV:
        match = re.fullmatch(r"arXiv:([0-9]{4}\.[0-9]{4,5}|[A-Za-z.-]+/[0-9]{7})", ident)
        if not match or match[1].split("/")[0] in (".", ".."):
            return
        url = "https://arxiv.org/abs/" + match[1]
        if "version" in row:
            v = row["version"]
            if type(v) is not int or not 1 <= v <= 999999:
                return
            extra["version"] = v
    elif name == watch.ECCC:
        match = re.fullmatch(r"ECCC:([0-9]{4}/[0-9]{1,5})", ident)
        if not match:
            return
        url = "https://eccc.weizmann.ac.il/report/" + match[1]
    else:
        repo = watch.REPOS[name][0]
        sha = ident.rsplit("/", 1)[-1]
        if not re.fullmatch("[0-9a-f]{40}", sha) or ident != f"GitHub:{repo.split('/')[-1]}/{sha}":
            return
        url = f"https://github.com/{repo}/commit/{sha}"
        extra["commit"] = sha
    if row["url"] != url:
        return
    if authors and name not in watch.REPOS:
        extra["authors"] = authors
    return dict(id=ident, source=name, title=title, url=url, date=date.fromisoformat(row["date"]).isoformat(),
                at=at, review="unreviewed", **extra)


def _merge(current, name, rows, at, *, cached=False):
    items = {row["id"]: row for row in current}
    for row in rows:
        try:
            seen = at
            if cached:
                seen = _time(row.get("at", row.get("changed_at", row.get("first_seen"))), at)
                if not seen:
                    continue
            item = _item(name, row, seen)
        except ERRORS:
            continue
        if item is None:
            continue
        item["first_seen"] = (_time(row.get("first_seen"), seen) if cached else None) or seen
        prior = items.get(item["id"])
        if prior:
            if item.get("version", 0) < prior.get("version", 0):
                continue
            item["first_seen"] = prior.get("first_seen", prior["at"])
            if prior.get("version") == item.get("version"):
                item["at"] = min(prior["at"], seen)
        items[item["id"]] = item
    return sorted(items.values(), key=_sort, reverse=True)[:watch.MAX_ITEMS]


def _sort(item):
    return item["at"], item["date"], item["id"]


def _cache(now):
    data = _load(OUTPUT)
    local = data.get("sources")
    local = local if isinstance(local, dict) else {}
    records = {}
    for name in watch.SOURCES:
        old = local.get(name)
        old = old if isinstance(old, dict) else {}
        # Legacy files could contain success times copied from the cloud.
        # Keep their items and rate limits, but require a local response before
        # using a validator or reporting a successful check.
        checked = _time(old.get("checked"), now) if old.get("origin") == "local" else None
        success = _time(old.get("success"), checked or 0)
        rows = old.get("items")
        items = _merge([], name, rows, success or now, cached=True) if isinstance(rows, list) else []
        if (not isinstance(rows, list) or len(items) != len(rows)
                or (success and success == checked and old.get("status") not in (200, 304))):
            # A truncated cache cannot be certified by an HTTP 304.
            success = None
        records[name] = dict(old, items=items, checked=checked, success=success)
    return records


def _delay(value):
    return value if type(value) in (float, int) and 0 < value < 253402300799 else 0


def _view(records, now):
    sources, items = [], []
    for name, rec in records.items():
        checked, success = rec["checked"], rec["success"]
        stale = bool(success and now - success >= STALE_AFTER)
        state = ("stale" if stale else "unknown" if not checked else
                 "ok" if checked == success else "failed")
        sources.append(dict(name=name, checked=checked, success=success, state=state, stale=stale,
                            count=len(rec["items"]), next_check=_delay(rec.get("next_check")) or None))
        items.extend(rec["items"])
    return dict(at=max((r["checked"] or 0 for r in sources), default=0) or None,
                interval=INTERVAL, stale_after=STALE_AFTER, sources=sources,
                items=sorted(items, key=_sort, reverse=True))


def read():
    """Only read local public metadata. No request, cache write or proof credit."""
    now = time.time()
    return _view(_cache(now), now)


def _http_time(value):
    if isinstance(value, str) and HTTP_DATE.fullmatch(value):
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo:
                return _delay(parsed.timestamp())
        except ERRORS:
            pass
    return 0


def _seconds(value):
    return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,11}", value) else 0


def _limits(name, status, headers, now, rec):
    retry = headers.get("Retry-After")
    wait = max(_http_time(retry), now + _seconds(retry))
    if name in watch.REPOS:
        # The unauthenticated budget is shared across repositories.
        remaining = headers.get("X-RateLimit-Remaining")
        if remaining is not None and _seconds(remaining) <= len(watch.REPOS):
            wait = max(wait, _seconds(headers.get("X-RateLimit-Reset")) + 1, now + INTERVAL)
        if status in (403, 429):
            wait = max(wait, now + INTERVAL)
        if wait > now:
            rec["shared"] = wait
    rec["next_check"] = max(wait, now + _seconds(headers.get("X-Poll-Interval")), now + INTERVAL)


def _request(name, rec):
    host, path, mime = watch.SOURCES[name]
    headers = {"User-Agent": "MathematicalBibliographyReader/1.0",
               "Accept": mime, "Accept-Encoding": "identity"}
    if rec["success"] and isinstance(rec.get("etag"), str) and ETAG.fullmatch(rec["etag"]):
        headers["If-None-Match"] = rec["etag"]
    if rec["success"] and _http_time(rec.get("modified")):
        headers["If-Modified-Since"] = rec["modified"]
    conn = http.client.HTTPSConnection(host, timeout=7)
    deadline = time.monotonic() + 15
    try:
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        rec["status"] = resp.status
        _limits(name, resp.status, resp.headers, time.time(), rec)
        if resp.status == 304 and ("If-None-Match" in headers or "If-Modified-Since" in headers):
            return
        length = resp.length
        if (resp.status != 200 or resp.headers.get_content_type() != mime
                or resp.getheader("Content-Encoding", "identity") != "identity"
                or length is not None and length > watch.MAX_BYTES):
            raise ValueError("invalid feed")
        body = bytearray()
        while time.monotonic() < deadline:
            part = resp.read1(min(65536, watch.MAX_BYTES + 1 - len(body)))
            if not part:
                if length is not None and length != len(body):
                    raise ValueError("incomplete feed")
                break
            body.extend(part)
            if len(body) > watch.MAX_BYTES:
                raise ValueError("oversize feed")
        else:
            raise TimeoutError
        parser = watch._commits if name in watch.REPOS else watch._papers
        rows = list(parser(name, body.decode("utf-8-sig")))
        items = _merge(rec["items"], name, rows, time.time())
        etag, modified = resp.getheader("ETag", ""), resp.getheader("Last-Modified", "")
        rec.update(items=items, etag=etag if ETAG.fullmatch(etag) else None,
                   modified=modified if _http_time(modified) else None)
    finally:
        conn.close()


@contextmanager
def locked():
    """Serialize due checks and catalogue publication, including boot catch-up."""
    folder = OUTPUT.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield folder
    finally:
        os.close(fd)


def refresh():
    """Update due sources once, in series. Failures keep the previous items."""
    with locked():
        records = _cache(time.time())
        revision = watch.collector_revision()
        attempted = False
        for name, rec in records.items():
            now = time.time()
            if now < _delay(rec.get("next_check")):
                continue
            attempted = True
            rec.update(status=None, shared=0, origin="local")
            if rec.get("collector") != revision:
                rec.update(etag=None, modified=None)
            try:
                _request(name, rec)
            except ERRORS:
                failures = rec.get("failures", 0)
                failures = min(6, failures + 1) if type(failures) is int and failures >= 0 else 1
                retry = time.time() + INTERVAL * 2 ** (failures - 1)
                rec.update(checked=time.time(), failures=failures,
                           next_check=max(_delay(rec.get("next_check")), retry))
                if rec["status"] in (403, 429):
                    rec["shared"] = max(rec["shared"], retry)
            else:
                checked = time.time()
                rec.update(checked=checked, success=checked, failures=0, collector=revision)
            if name in watch.REPOS and rec["shared"]:
                for peer in watch.REPOS:
                    other = records[peer]
                    other["next_check"] = max(rec["shared"], _delay(other.get("next_check")))
        snapshot = _view(records, time.time())
        if not attempted:
            return snapshot
        save_snapshot(OUTPUT, dict(at=snapshot["at"], sources=records))
        return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="read", choices=("read", "refresh"))
    parser.add_argument("--summary", action="store_true", help="omit titles and links from the journal")
    args = parser.parse_args()
    result = refresh() if args.action == "refresh" else read()
    if args.summary:
        result["count"] = len(result.pop("items"))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
