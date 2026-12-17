"""Index one local six-source snapshot. This command performs no HTTP requests."""
import argparse
import json
import time

import funding
from tools import knowledge_feed as feed, literature_watch as watch, reference_desk


def catalogue(records, prior, now):
    view = feed._view(records, now)
    stamp = view["at"]
    if not stamp or stamp < prior.get("at", 0):
        raise ValueError("no current local checks")
    sources = []
    items = {r["id"]: r for r in prior["items"]}
    for src in view["sources"]:
        name = src["name"]
        ok = src["state"] == "ok"
        sources.append(dict(name=name, state=src["state"], last_ok=src["success"],
                            checked=src["checked"], count=src["count"] if ok else 0))
        if not src["success"]:
            continue
        # A failed attempt can follow a successful five-minute observation
        # between two catalogue runs. Preserve that observation and its time.
        for row in records[name]["items"]:
            old = items.get(row["id"])
            item = {k: row[k] for k in ("id", "source", "title", "url", "date", "authors", "version")
                    if k in row}
            merged = watch.merge_item(old, item, row["at"])
            if old is None:
                merged["first_seen"] = row["first_seen"]
                merged["first_indexed"] = stamp
                if row["at"] > row["first_seen"] and row.get("version"):
                    merged["changed_at"] = row["at"]
            elif "first_indexed" in old:
                merged["first_indexed"] = old["first_indexed"]
            items[row["id"]] = merged
    arxiv = records[watch.ARXIV]
    return dict(at=stamp, origin="local", sources=sources, items=watch.catalogue_items(items.values()),
                version_scan=arxiv["success"], collector=arxiv.get("collector") if arxiv["success"] else None)


def index(stream):
    # The reference desk counts additions by catalogue run. Preserve the
    # earlier actual observation time in discovery.json across revisions.
    rows = [dict(r, first_seen=r.get("first_indexed", r["first_seen"])) for r in stream["items"]]
    result = reference_desk.snapshot(dict(stream, items=rows))
    result["origin"] = "local"
    return result


def build(*, repair=False):
    with feed.locked() as folder:
        path = folder / "discovery.json"
        ref = folder / "references.json"
        prior = funding.read(path) if path.exists() else {"items": []}
        now = time.time()
        records = feed._cache(now)
        # On boot or after an interrupted update, wait for the first real
        # local check. Ordinary five-minute runs leave the half-hour cadence.
        if repair:
            saved = feed._load(ref)
            healthy = {r["name"] for r in prior.get("sources", []) if r["state"] == "ok"}
            recovered = any(r["name"] not in healthy and r["state"] == "ok"
                            for r in feed._view(records, now)["sources"])
            if (prior.get("origin") == saved.get("origin") == "local"
                    and prior.get("at") == saved.get("at")
                    and prior.get("sources") == saved.get("sources")
                    and not recovered
                    and 0 <= now - prior["at"] < 2400):
                return
            if not any(r["checked"] and r["checked"] >= prior.get("at", 0) for r in records.values()):
                return
        stream = catalogue(records, prior, now)
        result = index(stream)
        # Build both documents before touching the last usable pair. A later
        # repair also detects a process interruption between atomic replaces.
        funding.save(path, stream)
        try:
            funding.save(ref, result)
        except OSError:
            if "at" in prior:
                funding.save(path, prior)
            else:
                path.unlink(missing_ok=True)
            raise
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="bootstrap or repair an incomplete catalogue")
    result = build(repair=parser.parse_args().repair)
    if result:
        print(json.dumps({k: result[k] for k in ("at", "sources", "total", "added")}, ensure_ascii=False))
