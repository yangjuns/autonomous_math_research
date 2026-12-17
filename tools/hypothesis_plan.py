"""Prepare one ranked window of hypotheses. Does not sign a grant or send requests."""
from pathlib import Path
import json
import os
import sys
import time

from lab.store import digest, encode
from tools import hypothesis_status, study_intake, theorem_library, study_preflight


ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FINAL_PREFIX = '整链复审。'


def check_depth(plan):
    """A new lane has a complete fallback path. Actual calls can stop earlier."""
    if (plan.get('review_mode') != 'final' or not plan['context'].startswith(FINAL_PREFIX)
            or plan['y'] != 4 or any(item.get('y', 4) not in (4, 8) for item in plan['items'])):
        raise ValueError('expected a four- or eight-question lane with one final review')


def _create(path, body, created):
    with path.open('xb') as f:
        f.write(body)
        if created is not None:
            f.flush()
            created.append((path, os.fstat(f.fileno()), body))


def pin(path, value, *, created=None):
    body = encode(value)
    if path.exists():
        if path.is_symlink() or path.read_bytes() != body:
            raise ValueError("reviewed input already exists with other content")
    else:
        _create(path, body, created)


def prepare(path=hypothesis_status.PLAN, *, created=None):
    if path not in (hypothesis_status.PLAN, DOCS/'hypothesis-next.json'):
        raise ValueError('unrecognized local window')
    raw = path.read_bytes()
    name, steps, _ = hypothesis_status._metadata(raw)
    plan = json.loads(raw)
    check_depth(plan)
    # A warning must never modify a question, receipt, authorization, or the
    # intake digest. A historical cost lookup cannot block independent work.
    try:
        from tools import billing_review
        warning = billing_review.candidate_notice(plan["context"], time.time())
    except hypothesis_status.ERRORS:
        warning = "历史费用对照暂不可用。"
    if warning and sys.stderr is not None:
        try:
            print(warning, file=sys.stderr)
        except (OSError, ValueError):
            pass  # A closed diagnostic stream cannot block preparation.
    policy = json.loads((DOCS/'hypothesis-policy.json').read_bytes())
    if any(plan[key]!=policy[key] for key in ('x','y')) or policy.get('deep_y') != 8:
        raise ValueError('new window differs from effective policy')
    library = theorem_library.read(current=True)
    revisions = {t: e['sha256'] for e in library['entries'] for t in e['targets']}
    if library['state'] != 'ready' or library['version'] != plan['version']:
        raise ValueError('missing verified sources or independent hypotheses')
    batch = DOCS / 'study-batches'
    checkpoint = digest(encode(plan))
    files = {}
    externals = {r['url']:r for r in json.loads((DOCS/'knowledge-sources.json').read_bytes())
                 if r['reviewed'] is True and r.get('scope')}
    for item in plan['items']:
        lane = item['id']
        if (not item['targets'] or [revisions[t] for t in item['targets']] != item['source_hashes']
                or not item['stop'].strip()):
            raise ValueError('missing source or stop condition')
        sources = [checkpoint]
        if item.get('basis'):
            page = DOCS / item['basis']
            if page.resolve().parent != DOCS or page.suffix != '.md':
                raise ValueError('invalid scope note')
            sources.append(digest(page.read_bytes()))
        for url in item.get('references', []):
            sources.append(digest(encode(externals[url])))
        title = item['title']
        # Evidence fields are private review metadata. Only math in the statement
        # and the common context can enter the transport.
        evidence = item['evidence']+' '+' '.join(sources)
        questions = steps[lane]
        gates = [dict(evidence=evidence,decision=title,stop=item['stop']) for q in questions]
        study = dict(name=name+'-'+lane,title=title,context=plan['context'],questions=questions,
                     basis=item['evidence'],cap=750_000_000*(len(questions)+1))
        candidate = dict(study=study,gates=gates)
        study_preflight.preflight(candidate)
        filename = study['name']+'.json'
        pin(DOCS/'candidates'/filename, candidate, created=created)
        files[lane] = filename
    descriptor = dict(name=name,files=files,title='从已核验知识提出假设并逐步反驳',
                      basis=plan['rationale'])
    item = study_intake.prepare(**descriptor)
    # Leave room for a fully escaped previous summary plus task instructions.
    if item['preflight']['peak_draft_bytes'] + 3900 > item['preflight']['input_limit_bytes']:
        raise ValueError('insufficient context space')
    pin(batch/(name+'.window'), plan, created=created)
    # Keep insertion order. The order is the priority decision, including reserves.
    path = batch/(name+'.json')
    if path.exists():
        if list(json.loads(path.read_bytes())['files']) != list(files) or json.loads(path.read_bytes()) != descriptor:
            raise ValueError('cannot change the order of an existing window')
    else:
        body = json.dumps(descriptor, ensure_ascii=False, indent=2) + '\n'
        _create(path, body.encode(), created)
    print(json.dumps(dict(review=digest(encode(item)),**item['preflight'])))


if __name__ == '__main__':
    import argparse
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--next", action="store_true")
    prepare(DOCS/'hypothesis-next.json' if args.parse_args().next else hypothesis_status.PLAN)
