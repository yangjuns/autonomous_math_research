"""Read the public latest release redirect. Never follow it or download code."""
import fcntl
import http.client
import json
import os
import re
import time

from tools import knowledge_feed as feed
from tools.cloud_verification_worker import RELEASE

OUTPUT = feed.OUTPUT.with_name("release.json")
HOST = "github.com"
PATH = "/yangjuns/lean-complexity-notes/releases/"
TAG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._+-]{0,127}")
INTERVAL = 120
STALE_AFTER = 280


def read(now=None):
    """Return a local notice only. Failed and expired checks have no verdict."""
    now = time.time() if now is None else now
    data = feed._load(OUTPUT)
    at = feed._time(data.get("at"), now)
    last = feed._time(data.get("last_ok"), at or 0)
    tag = data.get("tag")
    if not isinstance(tag, str) or not TAG.fullmatch(tag) or not last:
        tag = last = None
    state = ("unknown" if not at else "stale" if now-at >= STALE_AFTER
             else "ok" if last == at and data.get("failures") == 0 else "failed")
    return dict(at=at, last_ok=last, tag=tag, pinned=RELEASE, state=state,
                changed=(tag != RELEASE) if state == "ok" else None,
                next_check=feed._delay(data.get("next_check")) or None)


def _check(record):
    conn = http.client.HTTPSConnection(HOST, timeout=8)
    try:
        conn.request("HEAD", PATH + "latest", headers={"User-Agent": "MathematicalReleaseReader/1.0"})
        response = conn.getresponse()
        now = time.time()
        retry = response.getheader("Retry-After")
        record["next_check"] = max(now + INTERVAL, feed._http_time(retry), now + feed._seconds(retry),
                                   now + feed._seconds(response.getheader("X-Poll-Interval")))
        if response.status in (403, 429):
            record["next_check"] = max(record["next_check"], now + 300)
        if response.status not in (301, 302, 303, 307, 308):
            raise ValueError("missing release redirect")
        location = response.getheader("Location", "").removeprefix("https://" + HOST)
        prefix = PATH + "tag/"
        if not location.startswith(prefix) or not TAG.fullmatch(location[len(prefix):]):
            raise ValueError("unexpected release address")
        return location[len(prefix):]
    finally:
        conn.close()


def refresh():
    OUTPUT.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(OUTPUT.with_suffix(".lock"), os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        old = read()
        if time.time() < (old["next_check"] or 0):
            return old
        record = dict(last_ok=old["last_ok"], tag=old["tag"])
        try:
            tag = _check(record)
        except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError):
            previous = feed._load(OUTPUT).get("failures")
            failures = min(5, previous+1) if type(previous) is int and previous >= 0 else 1
            now = time.time()
            retry = now + min(1800, INTERVAL * 2 ** (failures-1))
            record.update(at=now, failures=failures, next_check=max(record.get("next_check", 0), retry))
        else:
            now = time.time()
            record.update(at=now, last_ok=now, tag=tag, failures=0)
        feed.save_snapshot(OUTPUT, record)
        return read()
    finally:
        os.close(fd)


if __name__ == "__main__":
    print(json.dumps(refresh()))
