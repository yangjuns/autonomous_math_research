"""Merge reviewed scope notes with the current public feed without promoting new versions."""
import json
from pathlib import Path
from urllib.parse import urlparse

from tools import knowledge_feed, provenance


SOURCES = Path(__file__).resolve().parents[1] / "docs/knowledge-sources.json"


def read():
    data = knowledge_feed.read()
    try:
        notes = json.loads(SOURCES.read_bytes())
        if not isinstance(notes, list):
            notes = []
    except (OSError, ValueError):
        notes = []
    known = {}
    for note in notes:
        if (not isinstance(note, dict) or note.get("reviewed") is not True
                or not all(isinstance(note.get(k), str) and note[k].strip()
                           for k in ("source", "title", "url", "scope"))
                or type(note.get("at")) not in (int, float)):
            continue
        url = urlparse(note["url"])
        if url.scheme == "https" and url.netloc in {"arxiv.org","github.com","eccc.weizmann.ac.il",
                                                     "doi.org","link.springer.com"}:
            known[note["url"]] = dict(note)
    # A matching title or unversioned URL must never sign off a later revision.
    rows = list(known.values())
    for item in data["items"]:
        note = known.get(item["url"])
        if note and (note.get("version") and note["version"] == item.get("version")
                     or item.get("commit") and item["commit"] in note["url"]):
            continue
        rows.append(dict(item, reviewed=False))
    watch = knowledge_feed.watch
    channels = {watch.ARXIV: "web", watch.ECCC: "web", **dict.fromkeys(watch.REPOS, "github")}
    sources = [provenance.tag(row, origin=channels.get(row["name"], "unknown"))
               for row in data.get("sources", [])]
    return dict(data, sources=sources,
                items=[provenance.external(row) for row in sorted(rows, key=lambda r: r["at"], reverse=True)])
