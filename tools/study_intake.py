"""Merge reviewed candidate files in memory. Registration remains a separate action."""
import os
from pathlib import Path
import re

from lab.store import digest, encode
from tools import separation_agenda as agenda, study_preflight as check


CANDIDATES = Path("docs/candidates")


def _source_path(filename):
    if type(filename) is not str:
        raise check.InvalidCandidate("invalid_source_path")
    path = Path(filename)
    if path.parent == Path("."):
        path = CANDIDATES / path
    if not path.is_relative_to(CANDIDATES) or ".." in path.parts or path.suffix != ".json":
        raise check.InvalidCandidate("invalid_source_path")
    return path


def _read(path):
    try:
        if (check.ROOT / path).lstat().st_nlink != 1:
            raise check.InvalidCandidate("linked_source")
        return check._read(path)
    except check.InvalidCandidate:
        raise
    except (OSError, ValueError, OverflowError, RecursionError):
        raise check.InvalidCandidate("unreadable_source") from None


def prepare(files: dict[str, str], name: str, title: str, basis: str) -> dict:
    """Preserve mapping order and question/gate positions within each file.

    Source paths are project-relative under docs/candidates or basenames there.
    All hashes cover canonical candidate JSON, including the gates. No files,
    reservations or grant decisions are created by this function.
    """
    if type(files) is not dict or not files:
        raise check.InvalidCandidate("invalid_sources")
    paths, sources = {}, {}
    questions, gates, lanes = [], [], []
    context = None
    cap = 0
    names = {study.name for study in agenda.STUDIES}
    for lane, filename in files.items():
        if (type(lane) is not str or len(lane) > 64
                or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", lane)):
            raise check.InvalidCandidate("invalid_lane")
        path = _source_path(filename)
        if path.stem in names or path in paths.values():
            raise check.InvalidCandidate("reused_source")
        source = _read(path)
        report = check.preflight(source)
        study = source["study"]
        if study["name"] in names or study["name"] == name:
            raise check.InvalidCandidate("reused_study")
        if context is not None and context != study["context"]:
            raise check.InvalidCandidate("context_mismatch")
        context = study["context"]
        names.add(study["name"])
        paths[lane] = path
        sources[lane] = report["candidate_sha256"]
        cap += study["cap"]
        for question, gate in zip(study["questions"], source["gates"], strict=True):
            questions.append(question)
            gates.append(gate)
            lanes.append(lane)

    candidate = dict(study=dict(name=name, title=title, context=context, questions=questions,
                                basis=basis, cap=cap), gates=gates)
    # Apply duplicate detection and the exclusive per-invoice limit to the
    # complete batch, even when every source passed in isolation.
    report = check.preflight(candidate, lanes=lanes)
    if os.path.lexists(check.ROOT / CANDIDATES / (name + ".json")):
        raise check.InvalidCandidate("existing_candidate")
    for lane, path in paths.items():
        if digest(encode(_read(path))) != sources[lane]:
            raise check.InvalidCandidate("changed_source")
    return dict(candidate=candidate, lanes=lanes, sources=sources, preflight=report)
