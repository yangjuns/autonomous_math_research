"""Provenance for read-only knowledge views, independent of review status.

Origin records who supplied the work. Channel records where it was collected.
Only trusted lab importers may mark a record as lab-authored.
"""
from urllib.parse import urlsplit

ORIGINS = frozenset({"lab", "web", "github", "opengoat", "unknown"})


def tag(row, *, origin, channel=None):
    """Keep the original citation, author, URL and version fields unchanged."""
    if origin not in ORIGINS:
        origin = "unknown"
    if channel is None:
        channel = "github" if origin == "opengoat" else origin
    if channel not in ORIGINS:
        channel = "unknown"
    authorship = origin if origin in {"lab", "unknown"} else "external"
    return {**row, "origin": origin, "channel": channel, "authorship": authorship}


def external(row):
    """Classify an external citation by its source URL, never by its local mirror."""
    link = row.get("url")
    if isinstance(link, str) and link.isprintable():
        try:
            url = urlsplit(link)
            if url.scheme == "https" and url.hostname and url.username is None and url.port in (443, None):
                host = url.hostname.casefold().rstrip(".")
                if host in {"github.com", "www.github.com", "raw.githubusercontent.com"}:
                    repo = url.path.strip("/").casefold().split("/")[:2]
                    if repo == ["open-goat", "pequalnp-proofs"]:
                        return tag(row, origin="opengoat")
                    return tag(row, origin="github")
                return tag(row, origin="web")
        except ValueError:
            pass
    return tag(row, origin="unknown")
