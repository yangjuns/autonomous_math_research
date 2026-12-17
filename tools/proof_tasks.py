"""Task generation for the sealed proof corpus. Statements never change."""
from collections import defaultdict
from itertools import zip_longest
import re

from tools import proof_pool_worker as lean


def signature(task):
    return lean.ident((task["prefix"].rstrip() + "\x00" + task["tail"].strip()).encode())


def body(parent):
    return re.split(r"\n(?=\S)", parent["original"], maxsplit=1)[0].rstrip()


def cuts(parent):
    """Can the remainder of this goal close earlier after an intermediate step?"""
    lines = body(parent).splitlines()

    def indent(k):
        return len(lines[k]) - len(lines[k].lstrip())

    for i, line in enumerate(lines):
        level = indent(i)
        if i < 2 or level < 2 or not re.match(
            r"(?:have|apply|rw|simp|obtain|rcases|cases|induction|refine|let|"
            r"intro|by_cases|constructor|unfold|change|subst|revert|split)\b", line.lstrip()
        ):
            continue
        prev = next((k for k in range(i-1, 0, -1) if lines[k].strip() and indent(k) <= level), 0)
        if indent(prev) != level or lines[prev].lstrip().startswith(("·", "|", "case ", "--")):
            continue
        end = next((k for k in range(i+1, len(lines)) if lines[k].strip() and indent(k) < level), len(lines))
        if not any(lines[k].strip() and indent(k) == level for k in range(i+1, end)):
            continue
        original = "\n".join(lines[i:end]).strip()
        if any(mark in original for mark in ("/-", "-/", "--")):
            continue
        before = parent["prefix"] + " " + "\n".join(lines[:i]) + "\n" + " "*level
        task = dict(parent=parent["id"], group=parent["group"], rel=parent["rel"],
                    lemma=parent["lemma"] + "_close" + str(i+1), target=parent["lemma"],
                    statement=parent["statement"], prefix=before, tail="\n" + "\n".join(lines[end:]),
                    original=original, step=i+1)
        task["id"] = signature(task)
        if list(lean.portfolio(task)):
            yield task


def fair(buckets):
    for batch in zip_longest(*buckets):
        yield from (job for job in batch if job is not None)


def validated(task, row):
    if (row["method"] not in lean.portfolio(task)
            or lean.ident(lean.candidate(task, row["method"]).encode()) != row["proof"]):
        raise ValueError("unbound proof")


class Catalog:
    """Fair across sources and declarations. One follow-up per accepted edit at most."""

    def __init__(self, parents, first, previous):
        by_id = {r["id"]: r for r in previous}
        prior = lean.next_jobs(parents, first)
        if set(by_id) != {t["id"] for t in prior} or len(by_id) != len(previous):
            raise ValueError("incomplete prior batch")
        used = {signature(t) for t in prior}
        self.edits = defaultdict(list)
        for task in prior:
            row = by_id[task["id"]]
            if row["state"] == "verified":
                validated(task, row)
                self.edits[task["parent"]].append((task, row["method"]))
        exhausted = {r["id"] for r in first if r["state"] == "exhausted"}
        groups = defaultdict(list)
        self.original = {}
        for parent in parents:
            if parent["id"] not in exhausted:
                continue
            batch = []
            self.original[parent["id"]] = parent["prefix"] + " " + body(parent) + "\n"
            for task in cuts(parent):
                if task["id"] not in used:
                    used.add(task["id"])
                    batch.append(task)
            if batch:
                groups[parent["group"]].append(batch)
        self.base = {t["id"]: t for t in fair([fair(groups[k]) for k in sorted(groups)])}

    def follow(self, row):
        """Can an independently verified edit coexist with the new shorter ending?"""
        task = self.base.get(row["id"])
        if not task or row["state"] != "verified":
            return None
        validated(task, row)
        original = self.original[task["parent"]]
        for prior, tactic in self.edits[task["parent"]]:
            # Prior edit must end before this one starts. Keep all sibling branches.
            if not prior["tail"].strip() or not original.endswith(prior["tail"] + "\n"):
                continue
            offset = len(original) - len(prior["tail"]) - 1
            if offset >= len(task["prefix"]) or not original.startswith(task["prefix"]):
                continue
            prefix = prior["prefix"] + lean.LOCAL_METHODS[tactic] + task["prefix"][offset:]
            if prefix == task["prefix"]:
                continue
            job = dict(task, prefix=prefix, lemma=task["lemma"] + "_merge",
                       requires=task["id"], only=row["method"])
            job["id"] = lean.ident((signature(job) + ":" + row["method"]).encode())
            return job
        return None

    def tasks(self, ended):
        tasks = self.base.copy()
        for row in ended:
            child = self.follow(row)
            if child is not None:
                tasks[child["id"]] = child
        return tasks
