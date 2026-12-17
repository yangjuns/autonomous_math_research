"""Read the current local publication queue. No approval, upload or ledger writes."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import funding
from lab.store import digest, encode
from tools import paper_impact as paper, theorem_library


NOTICE = ('主 Agent 人工核验同版审计与干净编译原件、检查重复和覆盖范围，'
          '决定并执行发布及公开回读。本命令只读，待发布清单不授予发布权限。')


def _published(items):
    """Bind revisions to the same note slug, including papers predating the queue."""
    history = defaultdict(dict)
    for row in items:
        if row['stage'] == 'closed':
            decision = row['editorial']
            public = decision['publication']
            history[decision['slug']][public['fingerprint']] = public['tag']
    # scan() already checked the offline public library. Recheck its pinned
    # manifest before computing note fingerprints the same way as preflight.
    manifest = paper.hs._bytes(theorem_library.CURRENT_ROOT / 'SHA256SUMS')
    paper.require(digest(manifest) == theorem_library.CURRENT_MANIFEST)
    files = theorem_library._manifest(manifest)
    for slug in theorem_library.CURRENT_PAPERS:
        hashes = {path.split('/', 1)[1]: sha for path, sha in files.items()
                  if path.startswith(slug + '/')}
        paper.require(hashes)
        key = paper.note_preflight._fingerprint(manifest, slug, hashes)
        history[slug].setdefault(key, theorem_library.CURRENT_VERSION)
    return history


def _review(row):
    """Never promote a bare stage, stale acceptance, or unreviewed finding."""
    paper.require(re.fullmatch('[0-9a-f]{64}', row['id']))
    path = paper.DOCS / 'paper-reviews' / (row['id'] + '.json')
    paper.require(path.resolve() == path and path.is_file())
    decision = paper.checked_review(row, funding.read(path))
    paper.require(decision == row['editorial'] and decision['stage'] == row['stage'])
    return decision


def _notes(items, blockers):
    notes = {'release': {}, 'verify': {}, 'already_published': {}}
    candidates = [r for r in items if r['stage'] in ('release', 'verify')]
    history = _published(items) if candidates else {}
    for row in candidates:
        try:
            decision = _review(row)
            slug, key = decision['slug'], decision['fingerprint']
        except paper.ERRORS:
            blockers.append(dict(id=row['id'], reason='同版评审证据缺失或已变化'))
            continue
        versions = history.get(slug, {})
        stage = 'already_published' if key in versions else row['stage']
        entry = notes[stage].setdefault((slug, key), dict(
            slug=slug, fingerprint=key, revision=bool(versions) and key not in versions,
            previous=[dict(tag=tag, fingerprint=fp) for fp, tag in sorted(versions.items())],
            targets=[], ids=[], evidence=[]))
        entry['ids'].append(row['id'])
        if row.get("lean_knowledge"):
            entry.setdefault("knowledge", []).append(row["lean_knowledge"])
        entry['targets'] = sorted(set(entry['targets']).union(decision['targets']))
        if decision.get('acceptance'):
            accepted = decision['acceptance']
            refs = {k: accepted[k]['path'] for k in ('audit', 'build')}
            if refs not in entry['evidence']:
                entry['evidence'].append(refs)
    return {stage: [rows[k] for k in sorted(rows)] for stage, rows in notes.items()}


def _pending(state):
    """Keep unscored deepen/merge suggestions distinct from the assess count."""
    by_id = {item['id']: item for item in state['items']}
    groups = []
    for group in state['groups']:
        rows = [by_id[key] for key in group['pending']]
        groups.append(dict(study=group['study'], lane=group['lane'],
                           ids=group['pending'], indices=[r['index'] for r in rows],
                           counts=dict(Counter(r['stage'] for r in rows)),
                           needs_formalize_review=group['needs_formalize_review']))
        if rows[0].get("lean_knowledge"):
            groups[-1]["knowledge"] = rows[0]["lean_knowledge"]
    # The study grouping in paper_impact excludes newly discovered Lean files.
    files = defaultdict(list)
    for row in state['items']:
        if 'file' in row and not row.get('editorial') and row['stage'] in ('assess', 'deepen', 'merge'):
            files[row['file']].append(row)
    for path, rows in sorted(files.items()):
        groups.append(dict(file=path, ids=[r['id'] for r in rows],
                           counts=dict(Counter(r['stage'] for r in rows))))
    return groups


def _current(state):
    """Do not promote a cached model receipt or a stale Lean source."""
    if not any('pool_review' in r or 'lean_knowledge' in r for r in state['items']):
        return state
    candidates, missing = paper.knowledge_candidates()
    current = {digest(encode([r['source'], None])): r for r in candidates}
    items = []
    for row in state['items']:
        if 'pool_review' in row:
            missing.append('legacy-model-review')
            continue
        if 'lean_knowledge' in row:
            source = current.pop(row["id"], None)
            if not source or any(row.get(k) != source[k] for k in
                                 ('source', 'study', 'lane', 'lean_knowledge', 'title', 'claim', 'scope')):
                missing.append('stale-knowledge')
                continue
        items.append(row)
    if len(items) == len(state['items']) and not missing:
        return state
    return dict(state, items=items, missing=sorted(set(state['missing'] + missing)),
                counts=dict(Counter(i['stage'] for i in items)), manuscripts=paper.manuscripts(items),
                groups=paper.comparison_groups(items, {(g['study'], g['lane']) for g in state['groups']
                                                      if g['needs_formalize_review']}))


def queue(state):
    return _queue(_current(state))


def _queue(state):
    """Summarize a fresh paper_impact.scan without copying research text."""
    blockers = [dict(id=r['id'], reason=r['blocker']) for r in state['items'] if r.get('blocker')]
    notes = _notes(state['items'], blockers)
    manuscripts = [{k: m[k] for k in ('group', 'state', 'comparison', 'fingerprint', 'counts') if k in m}
                   for m in state['manuscripts']]
    groups = _pending(state)
    return dict(state='partial' if state['missing'] else 'ok', notice=NOTICE, **notes,
                counts=state['counts'], pending_groups=groups, manuscripts=manuscripts,
                missing=state['missing'], blockers=blockers,
                summary=dict(release=len(notes['release']), verify=len(notes['verify']),
                             formalize=state['counts'].get('formalize', 0),
                             assess=state['counts'].get('assess', 0), pending_groups=len(groups),
                             pending_items=sum(len(g['ids']) for g in groups),
                             recheck=sum(m['state'] != 'current' for m in manuscripts),
                             comparison_pending=sum(m.get('comparison') == 'pending' for m in manuscripts)))


def scan():
    from tools.separation_agenda import STUDIES
    # The fresh scan rebuilt every knowledge link. Avoid a second ledger pass.
    return _queue(paper.scan(STUDIES))


def _print(data):
    print(NOTICE)
    if data['state'] == 'unknown':
        print('本地证据不可核对，发布队列未知。')
        return
    if data['missing']:
        print('下列批次未能核对，仅显示其余记录。', *data['missing'])
    for stage, label in (('release', '待发布前复查'), ('verify', '待独立验收'),
                         ('already_published', '同版已发布，排除重发')):
        print(label, len(data[stage]), '稿')
        for entry in data[stage]:
            print(' ', entry['slug'], 'revision=' + str(entry['revision']).lower(),
                  'fingerprint=' + entry['fingerprint'], len(entry['ids']), '项')
            for e in entry['evidence']:
                print('   审计', e['audit'], '编译', e['build'])
    totals = data['summary']
    print('待形式化', totals['formalize'], '项，待评', totals['assess'], '项。含待核的深挖和合并建议共',
          totals['pending_items'], '项，按题或 Lean 文件共', totals['pending_groups'], '组。')
    batches = defaultdict(list)
    for group in data['pending_groups']:
        if 'file' in group:
            print(' ', group['file'], len(group['ids']), '项')
        else:
            batches[group['study']].append(f"{group['lane']}({len(group['ids'])})")
    for name, lanes in batches.items():
        print(' ', name, *lanes)
    print('整稿对照方案缺件或过期', totals['recheck'], '组，跨批次独立对照待核',
          totals['comparison_pending'], '组。')
    for m in data['manuscripts']:
        if m['state'] != 'current' or m.get('comparison') == 'pending':
            print(' ', m['group'], m['state'], m.get('comparison', ''), '方案摘要', m['fingerprint'])
    for row in data['blockers']:
        print('  需补核', row['id'], row['reason'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='include local review IDs and per-group counts')
    args = parser.parse_args(argv)
    try:
        data = scan()
    except paper.ERRORS:
        data = dict(state='unknown', notice=NOTICE, summary=None)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, allow_nan=False))
    else:
        _print(data)
    return int(data['state'] != 'ok')


if __name__ == '__main__':
    raise SystemExit(main())
