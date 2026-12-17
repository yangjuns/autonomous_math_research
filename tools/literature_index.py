"""Refresh the public arXiv discovery index. Sends fixed public queries only."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen
from xml.etree import ElementTree as ET

BASE = Path(__file__).resolve().parents[1]
CACHE = BASE / ".lab/biblio"
OUT = BASE / "dashboard"
QUERIES = {
    "cc": "cat:cs.CC",
    "early": "cat:cs.CC AND submittedDate:[199001010000 TO 201512312359]",
    "backdoor": "(ti:backdoors OR ti:backdoor) AND (abs:SAT OR abs:CNF OR abs:satisfiability OR abs:CSP) ANDNOT cat:cs.CR",
    "cover": 'ti:"covering arrays" OR ti:"covering array" OR ti:"universal sets" OR ti:"cover-free families"',
    "sat": '(ti:"k-SAT" OR ti:"3-SAT" OR ti:"2-SAT" OR ti:"exact satisfiability" OR ti:"PPSZ" OR ti:"SAT solving" OR ti:"SAT solvers") AND (cat:cs.LO OR cat:cs.DS OR cat:cs.AI OR cat:cs.CC)',
    "hit": 'ti:"hitting sets" OR ti:"hitting set" OR ti:"hypergraph transversals"',
    "tensor": '(ti:"tensor rank" OR ti:"tensor subrank" OR ti:"matrix multiplication exponent" OR ti:"matrix multiplication tensor" OR ti:"tensor degeneration") AND (cat:math.AG OR cat:cs.CC OR cat:cs.DS OR cat:math.CO OR cat:math.RA)',
}
PAGE = 1000


def fetch(query, start, refresh=False):
    params = urlencode(
        {
            "search_query": query,
            "start": start,
            "max_results": PAGE,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    target = CACHE / (hashlib.sha256(params.encode()).hexdigest() + ".xml")
    if target.exists() and not refresh:
        return ET.parse(target).getroot()
    url = "https://export.arxiv.org/api/query?" + params
    for delay in (3.2, 10, 30):
        time.sleep(delay)
        try:
            with urlopen(url, timeout=70) as response:
                raw = response.read()
            root = ET.fromstring(raw)
            if not root.findall("{*}entry") or root.findtext("{*}startIndex") != str(
                start
            ):
                raise ValueError("empty or shifted page")
            target.write_bytes(raw)
            return root
        except (OSError, ET.ParseError, ValueError) as exc:
            print("Retry", start, exc, flush=True)
    raise RuntimeError(url)


def collect(refresh=False):
    CACHE.mkdir(exist_ok=True, parents=True)
    pages = {}
    for name, query in QUERIES.items():
        pages[name] = []
        start, total = 0, 1
        while start < min(10000, total):
            root = fetch(query, start, refresh)
            total = int(root.findtext("{*}totalResults"))
            entries = root.findall("{*}entry")
            print(name, start, len(entries), total, flush=True)
            pages[name].extend(entries)
            start += len(entries)
    return pages


# Assign broad reading labels from titles only. Preserve papers that match
# multiple topics. Having an arXiv ID does not validate a claim.
THEMES = {
    "结构与后门": r"backdoors?|treewidth|tree.width|tree decomposition|branchwidth",
    "命中集与覆盖": r"hitting.set|set.cover|hypergraph transversal|covering array|cover.free famil|sunflower|universal sets?",
    "求解算法": r"(?<![a-z])(?:[a-z0-9]+[ -]?)?sat\b|satisfiab|\bcnf\b|ppsz|exponential.time hypothesis|\b[sc]?eth\b",
    "查询与通信": r"decision trees?|query complexity|adaptive quer|certificate complexity|communication complexity|lifting theorem|subcube|disjointness|block sensitivity",
    "张量与算术几何": r"tensor|matrix multiplication|arithmetic circuit|algebraic complexity|geometric complexity|determinant|permanent\b|polynomial identity testing|non.commutative",
    "量子复杂性": r"quantum|\bqma\b|\bbqp\b|\bqac",
    "约束与近似": r"constraint satisfaction|\bcsp|approximation|inapproximability|unique games|vertex cover|sum.of.squares|semidefinite|integrality gap",
    "问题与归约": r"\bnp\b|np.hard|np.complete|reducibilit|polynomial.time reduction",
    "电路与下界": r"circuits?|formula size|formula lower|threshold gates?|lower bounds?|\bac0\b",
    "证明与验证": r"proof complexity|resolution|proof systems?|proof length|refutation|interactive proofs?|probabilistically checkable|\bpcps?\b|cutting planes",
    "方法的局限": r"relativiz|algebriz|natural proofs?|magnification|barriers?|oracle separation",
    "密码与平均难度": r"average.case|one.way function|cryptograph|hardcore predicate|worst.case.to.average",
    "随机性与去随机化": r"derandomi|pseudorandom|randomness|extractors?|randomized algorithm|random restriction|random graphs?",
    "计数与精细复杂性": r"fine.grained|counting|#p\b|#sat|parameterized|parameterised|subexponential|sparsification|kernelization",
    "学习与元复杂性": r"learning|learnab|meta.complexity|kolmogorov|\bmcsp\b|minimum circuit size|hardness of compression",
}
PATTERNS = [
    (name, re.compile(pattern, re.IGNORECASE)) for name, pattern in THEMES.items()
]
ARXIV_ID = re.compile(r"(?:[a-zA-Z.-]+/\d{7}|\d{4}\.\d{4,5})")


def clean(s):
    return " ".join(s.split())


def author_name(text):
    # The cached Atom record for 1009.1208 has a double-encoded surname.
    # Match the exact spelling so other Unicode names pass through unchanged.
    name = clean(text)
    return "Elmar Böhler" if name == "Elmar BÃ¶hler" else name


def build(pages):
    rows = {}
    for key, entries in pages.items():
        for entry in entries:
            identifier = entry.findtext("{*}id").split("/abs/")[-1]
            identifier = re.sub(r"v\d+$", "", identifier)
            if not ARXIV_ID.fullmatch(identifier):
                raise ValueError(identifier)
            title = clean(entry.findtext("{*}title"))
            authors = ", ".join(
                author_name(a.text) for a in entry.findall("{*}author/{*}name")
            )
            date = entry.findtext("{*}published")[:10]
            if not title or not authors or not date:
                raise ValueError(identifier)
            if identifier in rows:
                continue
            # Discard unrelated uses of the term 'backdoor' in ML security.
            if key == "backdoor" and not re.search(
                r"\bSAT\b|satisfiab|\bCSPs?\b|CNF|QBF|boolean", title, re.IGNORECASE
            ):
                continue
            tags = [name for name, pattern in PATTERNS if pattern.search(title)]
            rows[identifier] = [identifier, date, title, authors, tags]
    return sorted(rows.values(), key=lambda row: (row[1], row[0]), reverse=True)


def save(refresh):
    from datetime import date

    pages = collect(refresh)
    result = {
        "date": date.today().isoformat(),
        "queries": QUERIES,
        "counts": {name: len(values) for name, values in pages.items()},
        "items": build(pages),
    }
    target = OUT / "arxiv.json"
    pending = target.with_suffix(".tmp")
    pending.write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n"
    )
    pending.replace(target)
    print(
        "Indexed",
        len(result["items"]),
        "IDs with",
        sum(bool(r[-1]) for r in result["items"]),
        "title matches",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="refetch cached pages")
    save(parser.parse_args().refresh)
