"""Assemble Frege and disjunction cards without changing ranks or issuing work.

    python3 -B -m tools.thinker_cards docs/header.json docs/team-*.json
    python3 -B -m tools.thinker_cards docs/header.json docs/team-*.json --prepare SHA256

Use project-local JSON files. Supply one spec, or a shared name/context/rationale
object and any number of single cards, card lists or partial specs with a cards
array. Repeated headers must agree. Use window_sha256 to prepare the same selection.
"""
import argparse
from pathlib import Path
import re

from lab.providers import parse
from lab.store import digest, encode
from tools import (hypothesis_plan, hypothesis_status, study_preflight, theorem_library,
                   thinker_inbox, thinker_queue)


HEADER = {'name', 'context', 'rationale'}
RANK = ('id', 'rank', 'thinker', 'independent', 'reason')
TEXT = ('title', 'basis', 'baseline', 'delta', 'stop', 'goal')
FIELDS = {*RANK, *TEXT, 'checks', 'targets', 'references'}


def _require(ok, code):
    if not ok:
        raise ValueError(code)


def _merge(paths):
    spec = dict(cards=[])
    for path in paths:
        data = study_preflight._read(path)
        if type(data) is list:
            spec['cards'].extend(data)
        elif type(data) is dict and 'id' in data:
            spec['cards'].append(data)
        else:
            _require(type(data) is dict and data and data.keys() <= HEADER | {'cards'}, 'invalid_header')
            for key in HEADER.intersection(data):
                _require(key not in spec or spec[key] == data[key], 'conflicting_header')
                spec[key] = data[key]
            _require(type(data.get('cards', [])) is list, 'invalid_cards')
            spec['cards'].extend(data.get('cards', []))
    return spec


def _reviewed_card(pick, program):
    """Resolve a local ranking against a signed, independently checked proposal."""
    from tools import hypothesis_verdict as verdict
    _require(pick.keys() == {'origin', 'id', 'rank', 'reason', 'independent',
                             'baseline', 'targets', 'references'}, 'invalid_nomination')
    origin = pick['origin']
    _require(type(origin) is dict and origin.keys() == {'window', 'lane', 'decision_sha256'}
             and re.fullmatch('[0-9a-f]{64}', origin['decision_sha256']), 'invalid_origin')
    name, lane = origin['window'], origin['lane']
    _require(thinker_inbox.card_program(name) == program, 'wrong_origin_program')
    inbox = thinker_inbox.read(window=name)
    proposal, = (i for i in inbox['items'] if i['id'] == lane)
    _require(proposal['state'] == 'candidate' and pick['independent'] is True, 'unreviewed')
    path = verdict.cycle.DECISIONS / (name + '-' + origin['decision_sha256'] + '.json')
    raw = hypothesis_status._bytes(path)
    record = parse(raw)
    _require(digest(raw) == origin['decision_sha256'] and record['window'] == name
             and record['id'] == lane and record['action'] == 'continue'
             and record['receipt_hash'] == proposal['receipt_hash'], 'wrong_decision')
    info, pins, questions, _ = verdict._lane(name, lane)
    note, body, text = verdict._evidence(record['review'])
    _require(not info['replace_only'] and digest(body) == record['audit_hash'], 'invalid_review')
    verdict._verify(info, text, record, questions)
    verdict._unchanged({**pins, note: body, path: raw})
    card = {k: v for k, v in pick.items() if k != 'origin'}
    card.update(proposal['card'], thinker=proposal['draft_id'], basis=record['review'])
    card['reason'] += ' ' + name + ' ' + lane + ' ' + origin['decision_sha256']
    return card


def build(spec):
    """Return a thinker_queue source. Only the queue selects by the supplied rank."""
    _require(type(spec) is dict and spec.keys() == HEADER | {'cards'}
             and type(spec['cards']) is list and spec['cards'], 'invalid_spec')
    for key in HEADER:
        study_preflight._text(spec[key], 'invalid_' + key)
    program = thinker_inbox.card_program(spec['name'])
    _require(program is not None, 'wrong_scope')

    library = theorem_library.read(current=True)
    _require(library.get('state') == 'ready' and type(library.get('version')) is str
             and library['version'].strip(), 'unverified_library')
    # Match the target resolution used by hypothesis_plan.prepare, including
    # qualified declarations shared by more than one release entry.
    revisions = {t: entry['sha256'] for entry in library['entries'] for t in entry['targets']}
    docs = hypothesis_plan.DOCS
    references = {row['url'] for row in parse(hypothesis_status._bytes(docs / 'knowledge-sources.json'))
                  if row['reviewed'] is True and row.get('scope')}
    historical = {study_preflight._key(q) for questions, _ in study_preflight.BATCHES.values()
                  for q in questions}
    historical.update(study_preflight._key(q) for study in study_preflight.agenda.STUDIES
                      for q in study.questions)
    seen = set()
    source = dict(name=spec['name'], x=10, y=4, version=library['version'], items=[], ranking=[],
                  context=spec['context'], rationale=spec['rationale'])
    for card in spec['cards']:
        if type(card) is dict and 'origin' in card:
            card = _reviewed_card(card, program)
        _require(type(card) is dict and card.keys() == FIELDS, 'invalid_card')
        for key in (*TEXT, 'id', 'thinker', 'reason'):
            study_preflight._text(card[key], 'invalid_' + key)
        _require(len(card['id']) <= 64, 'invalid_lane')
        for key in ('checks', 'references', 'targets'):
            _require(type(card[key]) is list, 'invalid_' + key)
            for value in card[key]:
                study_preflight._text(value, 'invalid_' + key)
        _require(len(card['checks']) in (2, 6), 'invalid_depth')
        targets = card['targets']
        _require(targets and all(t in revisions and re.fullmatch('[0-9a-f]{64}', revisions[t])
                                 for t in targets), 'unverified_target')
        _require(set(card['references']) <= references, 'unverified_reference')
        basis = Path(card['basis'])
        _require(basis.name == card['basis'] and basis.suffix == '.md'
                 and (docs / basis).is_file() and not (docs / basis).is_symlink(), 'invalid_basis')

        title = card['title']
        # The final-review protocol supplies the exact original goal to each
        # follow-up, independently of whether a prior answer can be carried.
        steps = [card['goal'], *card['checks'],
                 f'围绕原命题「{title}」给出完整证明或反例，列清次数、量词和未覆盖范围。']
        for question in steps:
            key = study_preflight._key(question)
            _require(key and key not in seen, 'duplicate_or_empty_question')
            _require(key not in historical, 'historical_question')
            seen.add(key)
        impact = dict(program=program, baseline=card['baseline'], delta=card['delta'], kill=card['stop'])
        source['items'].append(dict(id=card['id'], parent='proof-front', title=title,
                                    evidence=card['baseline'] + card['delta'], next=card['delta'],
                                    stop=card['stop'], targets=list(targets), basis=card['basis'],
                                    source_hashes=[revisions[t] for t in targets],
                                    references=list(card['references']), impact=impact,
                                    steps=steps, y=len(steps)))
        source['ranking'].append({key: card[key] for key in RANK})
    hypothesis_status._metadata(encode(source))
    thinker_queue.shortlist(source)
    return source


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('sources', nargs='+')
    parser.add_argument('--prepare', metavar='SHA256')
    args = parser.parse_args(argv)
    try:
        source = build(_merge(args.sources))
        window = thinker_queue.shortlist(source)
        sha = digest(encode(window))
        if args.prepare is not None:
            _require(args.prepare == sha, 'changed_selection')
            thinker_queue.prepare(source, sha)
            return
        selected = [item['id'] for item in window['items']]
        count = sum(len(item['steps']) for item in window['items'])
        print(encode(dict(name=window['name'], version=window['version'], window_sha256=sha,
                          selected=selected, questions=count, max_calls=count + len(selected))).decode())
    except hypothesis_status.ERRORS:
        parser.error('invalid cards, evidence, duplicate question, changed selection or failed preflight')


if __name__ == '__main__':
    main()
