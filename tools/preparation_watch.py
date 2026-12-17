"""Read-only preparation evidence. No mathematical review, approval or dispatch."""
from contextlib import ExitStack
import os
import re
import stat

from lab.providers import parse
from lab.store import digest, encode
from tools import institute_patrol as patrol, separation_agenda as agenda, study_preflight

ROOT = study_preflight.ROOT
# Bound the work of a patrol, never report partial counts or limit the archive.
MAX_ENTRIES = 256
MAX_FILES = 32
MAX_BYTES = 1024 * 1024


def _history(now, previous):
    """Discard an untrusted or discontinuous baseline. Always recheck current files."""
    if type(previous) is not dict or set(previous) != {"at", "files", "ready", "invalid", "items"}:
        return {}
    at, items = previous["at"], previous["items"]
    if (not patrol.valid_time(at) or not 0 <= now - at <= patrol.FRESH_FOR
            or now // patrol.INTERVAL - at // patrol.INTERVAL > 1
            or any(type(previous[k]) is not int or not 0 <= previous[k] <= MAX_FILES
                   for k in ("files", "ready", "invalid"))
            or previous["ready"] + previous["invalid"] != previous["files"]
            or type(items) is not list or len(items) != previous["ready"]):
        return {}
    result = {}
    for item in items:
        if type(item) is not dict or set(item) != {"digest", "questions", "first_checked"}:
            return {}
        key, count, first = item["digest"], item["questions"], item["first_checked"]
        if (type(key) is not str or not re.fullmatch("[0-9a-f]{64}", key) or key in result
                or type(count) is not int or count < 1 or not patrol.valid_time(first) or first > at):
            return {}
        result[key] = (count, first)
    return result


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _entries(folder, studies):
    registered = {f"{study.name}.json" for study in studies}
    registered.update(name for study in studies for name in getattr(study, "source_files", ()))
    entries = {}
    scanned = total = 0
    with os.scandir(folder) as scan:
        for entry in scan:
            if entry.name in registered:
                continue
            scanned += 1
            if scanned > MAX_ENTRIES:
                raise ValueError("unbounded directory")
            if not entry.name.endswith(".json"):
                continue
            info = entry.stat(follow_symlinks=False)
            entries[entry.name] = info
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
            if len(entries) > MAX_FILES or total > MAX_BYTES:
                raise ValueError("sample too large")
    return entries


def _check(folder, name, info):
    # Never open links, pipes, devices, subdirectories or files with aliases.
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as source:
        if _stamp(os.fstat(fd)) != _stamp(info):
            raise ValueError("candidate replaced")
        raw = source.read(info.st_size + 1)
        if len(raw) != info.st_size or _stamp(os.fstat(fd)) != _stamp(info):
            raise ValueError("candidate edited")
    try:
        data = parse(raw)
    except (ValueError, RecursionError, OverflowError):
        return None
    study = data.get("study") if type(data) is dict else None
    if type(study) is not dict or study.get("name") != name[:-5]:
        return None
    try:
        report = study_preflight.preflight(data)
    except study_preflight.InvalidCandidate:
        return None
    if (report["ok"] is not True or report["preflight_only"] is not True
            or report["candidate_sha256"] != digest(encode(data))
            or type(report["questions"]) is not int or report["questions"] <= 0
            or report["questions"] != len(study["questions"])):
        raise ValueError("inconsistent preflight")
    return report


def _scan(now, history):
    with ExitStack() as stack:
        def directory(name, parent=None):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, fd)
            return fd

        root = directory(ROOT)
        docs = directory("docs", root)
        folder = directory("candidates", docs)
        start = _stamp(os.fstat(folder))
        studies = agenda.STUDIES
        entries = _entries(folder, studies)
        items = []
        for name, info in entries.items():
            report = _check(folder, name, info)
            if report is None:
                continue
            key, count = report["candidate_sha256"], report["questions"]
            old_count, first = history.get(key, (None, now))
            items.append(dict(digest=key, questions=count, first_checked=first if count == old_count else now))

        # Discard the entire sample on a concurrent edit, registration or rename.
        if (studies != agenda.STUDIES
                or any(_stamp(info) != _stamp(os.stat(name, dir_fd=folder, follow_symlinks=False))
                       for name, info in entries.items())
                or start != _stamp(os.stat("candidates", dir_fd=docs, follow_symlinks=False))
                or not os.path.samestat(os.fstat(docs), os.stat("docs", dir_fd=root, follow_symlinks=False))):
            return None
        return dict(at=now, files=len(entries), ready=len(items), invalid=len(entries) - len(items),
                    items=sorted(items, key=lambda item: item["digest"]))


def summary(now, previous=None):
    """First observed preflight per unchanged candidate, or None for an unreliable cut."""
    try:
        if not patrol.valid_time(now):
            return None
        return _scan(now, _history(now, previous))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError):
        return None
