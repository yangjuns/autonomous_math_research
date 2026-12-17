"""Check the source chain of the first general proof-system questions offline."""
from pathlib import Path

from lab.providers import parse
from lab.store import digest, encode
from tools import separation_agenda

DOCS = Path(__file__).resolve().parents[1] / "docs"
WINDOW = "pursuit-x10-y4-prooffront"
MANIFEST = "52eea42e3307b7c4c5e054c2c4895975ca6e0b89a59416e029cf08570504e9bd"


def check():
    study, = (s for s in separation_agenda.STUDIES if s.name == WINDOW)
    raw = (DOCS / "study-batches" / (WINDOW + ".window")).read_bytes()
    plan = parse(raw)
    record, = (DOCS / "study-registry").glob("*-" + MANIFEST + ".json")
    data = record.read_bytes()
    if study.manifest != MANIFEST or digest(data) != MANIFEST or plan["name"] != WINDOW:
        raise ValueError("unrecognized proof systems study")
    sources = {row["url"]: digest(encode(row))
               for row in parse((DOCS / "knowledge-sources.json").read_bytes())
               if row.get("reviewed") is True}
    gates = parse(data)["candidate"]["gates"]
    pairs = [(item, question) for item in plan["items"] for question in item["steps"]]
    for (lane, text), question, name, gate in zip(pairs, study.questions, study.lanes, gates, strict=True):
        if text != question or lane["id"] != name or lane["basis"] != "PROOF_DIAGONAL.md":
            raise ValueError("unmatched problem or scope")
        hashes = [digest(raw), digest((DOCS / lane["basis"]).read_bytes()),
                  *(sources[url] for url in lane["references"])]
        if (gate["evidence"] != lane["evidence"] + " " + " ".join(hashes)
                or gate["decision"] != lane["title"] or gate["stop"] != lane["stop"]):
            raise ValueError("scope, source or stop condition changed")
    return dict(lanes=len(set(study.lanes)), planned=len(pairs), final_proof=False)


if __name__ == "__main__":
    print(check())
