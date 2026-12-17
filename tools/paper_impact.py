"""Track individual findings in the two-minute review. Never execute study text."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import time

import funding
from lab import shift
from lab.store import digest, encode
from tools import hypothesis_cycle, hypothesis_status as hs, note_preflight, study_receipts

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
QUEUE = 'paper-impact.json'
AXES = ('importance', 'novelty', 'depth', 'reuse')
ORDER = ('release', 'verify', 'formalize', 'deepen', 'assess', 'merge', 'hold', 'closed')
EDITORIAL_DEPTH = {
    'closed': '单项已结案，独立验收、发布登记和公开回读凭据已核对',
    'release': '同版独立审计和编译记录已核对，待发布前复查',
    'verify': '单项已正式评估，文件预检通过，待独立验收',
    'formalize': '单项已正式评估，待形式化并核验关键步骤',
    'deepen': '单项已正式评估，待用后继命题检验原结论的限制',
    'merge': '单项已正式评估，待核对并入原稿的增量和证明范围',
    'hold': '单项已正式评估，暂缓并保留恢复条件',
}
ERRORS = hs.ERRORS + (AssertionError,)


def require(condition):
    if not condition:
        raise ValueError('incomplete paper evidence')


def _design(entry):
    """A frozen comparison plan is a reading assignment, never evidence of novelty."""
    design = entry.get('impact')
    if (type(design) is not dict or set(design) != {'program', 'baseline', 'delta', 'kill'}
            or not all(type(v) is str and v.strip() and not hs.PRIVATE.search(v)
                       and all(c.isprintable() or c.isspace() for c in v) for v in design.values())
            or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', design['program'])):
        return None
    return design


def study_items(study):
    pointer = shift.LAB / study.pointer
    if not pointer.exists():
        require(not any((shift.LAB / 'funding').glob('*/' + pointer.with_suffix('.lock').name)))
        return
    report, rows = study_receipts.load_study(pointer)
    require(report.get('state') != 'unknown' and len(rows) == len(study.questions))
    require(all(r['index'] == i and r['question'] == q
                for i, (r, q) in enumerate(zip(rows, study.questions), 1)))
    lanes = study.lanes or tuple(str(r['index']) for r in rows)
    groups = {}
    for lane, row in zip(lanes, rows, strict=True):
        groups.setdefault(lane, []).append(row['question'])
    # An archived window is useful only if the signed study binds its digest.
    meta = {}
    final = False
    if study.name.startswith('pursuit-'):
        window = DOCS / 'study-batches' / (study.name + '.window')
        raw = hs._bytes(window)
        name, steps, _ = hs._metadata(raw)
        hs._check_order(study, steps)
        registry, = (DOCS / 'study-registry').glob('*-' + study.manifest + '.json')
        data = hs._bytes(registry)
        require(name == study.name and steps == groups and digest(data) == study.manifest)
        gates = json.loads(data)['candidate']['gates']
        checkpoint = digest(raw)
        require(len(gates) == len(rows) and all(checkpoint in g['evidence'].split() for g in gates))
        plan = json.loads(raw)
        final = plan.get('review_mode') == 'final'
        require(final == getattr(study, 'context', '').startswith('整链复审。'))
        if final:
            require(plan['context'] == study.context)
            # The review covers a question design and an example, never the
            # proposed conjecture. Its eventual research has its own ledger.
            from tools.thinker_inbox import is_proposal
            if is_proposal(study.name, study.context):
                return
        meta = {x['id']: x for x in plan['items']}
    require(final or not any(r.get('audit_state') == 'deferred' for r in rows))
    by_question = {r['question']: r for r in rows}
    reviews = hypothesis_cycle.records(study.name, groups, by_question, final=final)
    chains = {}
    if final:
        for lane, questions in groups.items():
            chain = [by_question[q] for q in questions]
            if hypothesis_cycle.final_receipt(chain) is not None:
                chains[lane] = chain
    for lane, row in zip(lanes, rows, strict=True):
        if not hypothesis_cycle.paired(row) or (final and lane not in chains):
            continue
        rec, details = reviews.get(lane, {}), meta.get(lane, {})
        # Only the audited terminal is a finding. Its identity covers every
        # preceding draft and the unissued suffix. Keep legacy row IDs stable.
        source = digest(encode([study.name, lane, chains[lane] if final else row]))
        item = dict(source=source, study=study.name, lane=lane, index=row['index'],
                    title=details.get('title', study.title), lane_action=rec.get('action'),
                    decision_hash=digest(encode(rec)), review=rec.get('review'),
                    next=rec.get('next') or details.get('next'), stop=details.get('stop'),
                    targets=details.get('targets', []), references=details.get('references', []))
        design = _design(details)
        if design:
            item['comparison_design'] = design
        yield item


def lean_items(baseline, library):
    """Discovery only. This permissive scan can never authorize a release."""
    known = {t: e['work_id'] for e in library['entries'] for t in e['targets']}
    seen = set(baseline)
    for folder in (note_preflight.ROOT, ROOT / 'proofs', ROOT / 'milestones'):
        for path in sorted(folder.rglob('*.lean')):
            require(path.resolve() == path)
            raw = path.read_bytes()
            sha = digest(raw)
            if sha in seen:
                continue
            seen.add(sha)
            try:
                code = '\n'.join(note_preflight._code(raw.decode()))
            except ValueError:
                # A work in progress may use syntax the release checker rejects.
                code = raw.decode()
            scopes = []
            for number, line in enumerate(code.splitlines(), 1):
                line = line.strip()
                if re.match(r'^(namespace|section)\b', line):
                    scopes.append(line[10:].strip() if line.startswith('namespace ') else '')
                elif re.match(r'^end\b', line) and scopes:
                    scopes.pop()
                for m in re.finditer(r'\b(?:theorem|lemma|corollary)\s+([^\s:({\[]+)', line):
                    name = '.'.join([s for s in scopes if s] + [m[1]])
                    yield dict(source=digest(encode([sha, name, number])), title=name,
                               file=str(path.relative_to(ROOT)), line=number, file_hash=sha,
                               targets=[name], related_work=known.get(name))


def assess(item, profiles):
    """Evidence-based routing. Editorial judgments bind exact receipt content."""
    profile = profiles.get(item['source'], {})
    action = item.get('lane_action') or item.get('decision')
    changes = action in ('refuted', 'replace')
    stage = profile.get('stage', 'assess')
    require(stage in ('assess', 'deepen', 'merge'))
    if changes:
        stage = 'assess'  # Evaluate the obstruction, never revive the rejected claim.
    elif action == 'formalize':
        # A lane review cannot select any particular receipt for formalization.
        stage = 'assess' if item.get('lane') else 'formalize'
    elif action == 'continue':
        stage = 'deepen'
    elif item.get('related_work'):
        stage = 'merge'
    impact = dict(importance='已关联受核查目标' if item.get('study') and item.get('targets') else '待核对分离路线',
                  novelty='已有同名结果，比较增量' if item.get('related_work') else
                          '核对引用的适用范围' if item.get('references') else '待查最接近原文',
                  depth='已有限定反例或障碍' if changes else '有组级处置记录，单项待核对' if action else '未独立定性',
                  reuse='可检查已有工作的推广' if item.get('related_work') else '待检查跨题复用')
    return dict(stage=stage, impact=impact, rationale=profile.get('rationale'),
                preliminary=profile.get('scores'), group=profile.get('group') or item.get('related_work'))


def evidence_path(evidence):
    path = ROOT / evidence['path']
    require(not Path(evidence['path']).is_absolute() and path == path.resolve()
            and path.is_relative_to(ROOT) and path.is_file() and path.stat().st_size > 0
            and digest(path.read_bytes()) == evidence['sha256'])
    return path


def validate_acceptance(review, fingerprint):
    acceptance = review['acceptance']
    require(acceptance['owner'] == review['owner'] and acceptance['reviewer'].strip()
            and acceptance['reviewer'].strip() != review['owner'].strip())
    require(acceptance['fingerprint'] == fingerprint
            and acceptance['targets'] == review['targets']
            and all(acceptance[k] is True for k in ('full_statement', 'independent_check', 'clean_build',
                                                   'imports_checked', 'axioms_checked')))
    require(acceptance['audit']['sha256'] != acceptance['build']['sha256'])
    for key in ('audit', 'build'):
        log = evidence_path(acceptance[key]).read_text()
        require(fingerprint in log and all(t in log for t in review['targets']))


def checked_review(item, review):
    """A main-thread editorial decision is distinct from the proof audit."""
    require(review['id'] == item['id'] and review['stage'] in ('deepen', 'merge', 'formalize', 'hold'))
    scores = review['scores']
    require(set(scores) == set(AXES) and all(type(n) is int and 0 <= n <= 25 for n in scores.values()))
    require(all(isinstance(review[k], str) and review[k].strip()
                for k in ('comparison', 'rationale', 'next', 'stop', 'group', 'owner')))
    decision = dict(review, total=sum(scores.values()))
    if 'publication' in review:
        # Reconcile to the actual readback and results ledger, including revisions.
        published = review['publication']
        require(review['stage'] in ('formalize', 'merge') and review['targets'] and review['slug'])
        validate_acceptance(review, published['fingerprint'])
        require(re.fullmatch(r'[0-9a-f]{64}', published['fingerprint'])
                and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', published['tag']))
        readback = evidence_path(published['readback']).read_text()
        require(all(s and s in readback for s in (published['tag'], published['fingerprint'],
                                                 published['result_id'], *review['targets'])))
        require(any(r.get('result_id') == published['result_id'] and r.get('kind') == '论文发布'
                    and r.get('lean_verified') is True and r.get('public_verified') is True
                    for r in funding.read(ROOT / 'dashboard/updates.json')))
        return dict(decision, stage='closed')
    if review['stage'] not in ('formalize', 'merge') or not review.get('slug'):
        return decision
    # Reading a preflight fingerprint is not a Lean or semantic pass.
    try:
        slug = review['slug']
        stamp = note_preflight.check(slug)
        targets = note_preflight._declarations((note_preflight.ROOT / slug / 'Main.lean').read_text())
        require(type(review['targets']) is list and review['targets']
                and set(review['targets']) <= set(targets))
        if 'file' in item:
            require(item['title'] in targets)
    except ERRORS:
        return dict(decision, blocker='需补齐对应主定理、正文、审计与发布清单')
    decision.update(stage='verify', fingerprint=stamp['fingerprint_sha256'])
    if not review.get('acceptance'):
        return decision
    validate_acceptance(review, decision['fingerprint'])
    # This is an instruction for the principal to inspect the evidence and release.
    # A filesystem record does not grant network access or prove a theorem.
    return dict(decision, stage='release')


def successors():
    """A draft window is a possible handoff, never evidence of a launch."""
    result = {}
    archive = sorted((DOCS / 'study-batches').glob('*.window'))
    for path in (*archive, DOCS / 'hypothesis-next.json', hs.PLAN):
        if not path.is_file() or path.resolve() != path:
            continue
        try:
            raw = path.read_bytes()
            name, _, _ = hs._metadata(raw)
            for row in json.loads(raw)['items']:
                key = digest(encode([name, row]))
                result[key] = dict(window=name, lane=row['id'], title=row['title'], stop=row['stop'],
                                   archived=path.suffix == '.window',
                                   basis=row.get('basis'), targets=row['targets'])
        except ERRORS:
            continue
    return result


def route(item, profiles, options, registered):
    review = item.get('editorial', {})
    next_step = review.get('next') or item.get('next')
    if next_step in registered:
        item['already_registered'] = True
        next_step = None
    profile = profiles.get(item['source'], {})
    link = options.get(review.get('successor') or profile.get('successor'))
    if link is None and item.get('review'):
        matches = [row for row in options.values() if not row['archived'] and row['basis'] == item['review']
                   and set(row['targets']).intersection(item['targets']) and row['window'] != item['study']]
        if len(matches) == 1:
            link = matches[0]
    if link:
        item['successor'] = link
    item['next'] = next_step or item.get('rationale') or '核查增量与反例，另拟尚未登记的可证伪命题。'
    if item['next'] in registered:
        item['next'] = '另拟尚未登记的可证伪命题。'


def compare(item, library, options):
    """Supply evidence per claim even before the main agent scores its significance."""
    targets = set(item['targets'])
    roles = {r['name']: r['role'] for e in library['entries'] for r in e['records']
             if r['name'] in targets}
    related = sorted({e['work_id'] for e in library['entries'] if targets.intersection(e['targets'])})
    later = sorted({r['lane'] for r in options.values() if not r['archived']
                    and r['window'] != item.get('study') and targets.intersection(r['targets'])})
    item.update(related_works=related, target_roles=roles, related_lanes=later)
    if related:
        item['impact']['novelty'] = '先比较同一目标的公开结果和最接近原文，核对独立增量'
    if item.get('successor'):
        item['impact']['reuse'] = '已有相关后继候选，需核实其对本结论的依赖'
    elif later:
        item['impact']['reuse'] = '有共享目标的其他候选，待核实实际引理依赖'
    if item.get('editorial'):
        item['impact']['depth'] = EDITORIAL_DEPTH[item['editorial']['stage']]


def prioritize(items, registered_windows, proposed=()):
    """Link a successor back to its actual parents. No claim text or model verdict is a score."""
    handoffs = {}
    for item in items:
        linked_proposal = (item['stage'] == 'assess'
                           and (item.get('study'), item.get('lane')) in proposed)
        if (item['stage'] in ('deepen', 'formalize') or linked_proposal) and item.get('successor'):
            link = item['successor']
            key = (link['window'], link['lane'])
            handoffs.setdefault(key, dict(**link, parents=[], received=[],
                                          registered=key[0] in registered_windows))['parents'].append(item['id'])
    for item in items:
        job = handoffs.get((item.get('study'), item.get('lane')))
        if job and item['stage'] != 'hold':
            job['received'].append(item['id'])
            item['parents'] = job['parents']
            item['priority'] = '优先核对后继结果能否解除原命题的限制'
        elif len(item.get('related_works', [])) > 1:
            item['priority'] = '优先核对跨论文组合能否给出严格更强的结论'
        elif 'main' in item.get('target_roles', {}).values():
            item['priority'] = '比较公开主定理的假设、量词与界'
        else:
            item['priority'] = '核对独立用途和归属'
    return list(handoffs.values())


def comparison_groups(items, proposed):
    """One prompt per open hypothesis. Keep its full receipt history in step order."""
    lanes = {}
    for item in items:
        if item.get('study') and item.get('lane'):
            lanes.setdefault((item['study'], item['lane']), []).append(item)
    groups = []
    for key, rows in lanes.items():
        rows.sort(key=lambda row: row['index'])
        pending = [r for r in rows if not r.get('editorial') and r['stage'] in ('assess', 'deepen', 'merge')]
        if not pending:
            continue
        first = pending[0]
        group = dict(study=key[0], lane=key[1], title=first['title'],
                     ids=[r['id'] for r in rows], indices=[r['index'] for r in rows],
                     pending=[r['id'] for r in pending], needs_formalize_review=key in proposed)
        if first.get('comparison_design'):
            group['comparison_design'] = first['comparison_design']
        groups.append(group)
    groups.sort(key=lambda g: (not g.get('comparison_design'), not g['needs_formalize_review']))
    return groups


def comparison_digest(plan):
    """Bind the comparison text and underlying sources without hashing the audit into itself."""
    basis = plan.copy()
    review = basis.pop('comparison_review', None)
    if review is not None:
        notes = list(basis['notes'])
        notes.remove(review['audit'])
        require(notes and review['audit'] not in notes)
        basis['notes'] = notes
    return digest(encode(basis))


def _comparison_review(plan, owners):
    """Read an independent comparison, never infer novelty from a score or a build."""
    try:
        review = plan['comparison_review']
        reviewer, outcome = review['reviewer'], review['outcome']
        require(re.fullmatch('[0-9a-f]{8}', reviewer) and reviewer not in owners)
        require(outcome in ('covered', 'distinct') and review['audit'] in plan['notes'])
        audit = evidence_path(review['audit'])
        require(audit.suffix == '.md' and audit.stat().st_size <= 1024 * 1024)
        prefix = f"{plan['group']} {plan['fingerprint']} {reviewer} "
        records = [line for line in audit.read_text().splitlines() if line.startswith(prefix)]
        require(records == [f"{prefix}{outcome} {comparison_digest(plan)}"])
        return outcome
    except ERRORS:
        return 'pending'


def manuscripts(items):
    """Keep the main comparison visible even after every step has been reviewed.

    Only an explicit editorial grouping joins different hypotheses. This is a
    reading and falsification plan. No item changes stage or gains proof credit.
    """
    by_group = {}
    for row in items:
        review = row.get('editorial')
        if review and row['stage'] != 'closed':
            by_group.setdefault(review['group'], []).append(row)
    result = []
    for group, rows in sorted(by_group.items()):
        counts = Counter(r['stage'] for r in rows)
        if not counts.keys() & {'deepen', 'merge', 'formalize'}:
            continue
        source = [[r['id'], r['stage'], r['editorial']] for r in sorted(rows, key=lambda r: r['id'])]
        key = digest(encode([group, source]))
        entry = dict(group=group, counts=dict(counts), fingerprint=key, state='missing',
                     studies=sorted({r['study'] for r in rows if r.get('study')}))
        # A second batch merits a comparison before further expansion. Local
        # Lean declarations and multiple receipts from one batch don't count.
        if len(entry['studies']) >= 2:
            entry['comparison'] = 'pending'
        result.append(entry)
        try:
            require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,110}', group))
            path = DOCS / 'paper-manuscripts' / (group + '.json')
            require(path.resolve() == path)
            if not path.exists():
                continue
            require(path.is_file() and path.stat().st_size <= 65536)
            plan = funding.read(path)
            require(plan['group'] == group and plan['fingerprint'] == key)
            require(all(isinstance(plan[k], str) and plan[k].strip()
                        for k in ('baseline', 'delta', 'alternative', 'next', 'stop')))
            require(isinstance(plan['notes'], list) and plan['notes'])
            for note in plan['notes']:
                evidence_path(note)
            entry.update(state='current', plan=plan)
            if 'comparison' in entry:
                owners = {r['editorial']['owner'] for r in rows}
                entry['comparison'] = _comparison_review(plan, owners)
        except ERRORS:
            entry.update(state='stale')
    return sorted(result, key=lambda row: row.get('comparison') != 'pending')


def knowledge_candidates():
    """Stage 10 is the only automatic research-pool entry to editorial review."""
    from tools import lean_knowledge
    try:
        data = lean_knowledge.search()
        require(data["trust"] == lean_knowledge.TRUST and type(data["items"]) is list)
        missing = ["lean-knowledge"] if data["incomplete"] else []
    except ERRORS:
        return [], ["lean-knowledge"]
    versions, conflicts = {}, set()
    for row in data["items"]:
        try:
            if row.get("origin") != "lab" or any(
                    row.get(k, "lab") != "lab" for k in ("authorship", "channel")):
                continue
            link = {k: row[k] for k in ("origin", "uid", "kind", "evidence", "source_sha256", "verified_at")}
            uid = link["uid"]
            require(all(re.fullmatch("[a-f0-9]{64}", link[k]) for k in ("uid", "evidence", "source_sha256"))
                    and link["kind"] in lean_knowledge.KINDS and row["scope"]["goal"] == "P vs NP"
                    and all(isinstance(v, str) and v.strip() for v in (row["goal"], row["claim"], row["scope"]["stop"])))
            # A previous vote, earlier compilation or older statement cannot sign this version.
            version = digest(encode(["lean-knowledge-v1", link, row["goal"], row["claim"], row["scope"]]))
            if uid in versions and versions[uid]["source"] != version:
                conflicts.add(uid)
            versions[uid] = dict(
                source=version, study="lean-pool-" + uid, lane=uid, index=1,
                title=row["goal"], claim=row["claim"], scope=row["scope"], targets=[],
                lean_knowledge=link, stop=row["scope"]["stop"],
                next="Compare the exact Lean statement with prior work and assess its independent value.",
            )
        except ERRORS:
            missing.append("lean-knowledge")
    for uid in sorted(conflicts):
        missing.append(versions.pop(uid)["study"])
    return list(versions.values()), sorted(set(missing))


def scan(studies, previous=None):
    baseline = funding.read(DOCS / 'paper-baseline.json')
    profiles = funding.read(DOCS / 'paper-profiles.json')
    from tools import theorem_library
    library = theorem_library.read(current=True)
    require(library['state'] == 'ready')
    start = [s.name for s in studies].index(baseline['before'])
    pool, unavailable = knowledge_candidates()
    missing = list(unavailable)
    indexed = {r["lean_knowledge"]["source_sha256"] for r in pool}
    candidates = [*pool, *lean_items(indexed.union(baseline['existing_lean']), library)]
    seen = {row['id']: row['first_seen'] for bucket in ('pool_history', 'items')
            for row in (previous or {}).get(bucket, []) if row.get('lean_knowledge') and row.get('first_seen')}
    observed = time.time()
    for study in studies[start:]:
        try:
            candidates.extend(list(study_items(study)))
        except ERRORS:
            missing.append(study.name)
    options = successors()
    registered = {q for s in studies for q in s.questions}
    items, proposed = [], set()
    for source in candidates:
        key = digest(encode([source['source'], source.get('decision_hash')]))
        item = dict(source, id=key, **assess(source, {} if source.get('lean_knowledge') else profiles))
        if item.get('lean_knowledge'):
            item['first_seen'] = seen.get(key, observed)
        if 'lane_action' in item:
            action = item.pop('lane_action')
            if action == 'formalize':
                proposed.add((item['study'], item['lane']))
                action = None
            item['decision'] = action
        path = DOCS / 'paper-reviews' / (key + '.json')
        if path.exists():
            try:
                require(path.resolve() == path)
                decision = checked_review(item, funding.read(path))
                item.update(stage=decision['stage'], editorial=decision, group=decision['group'])
                if decision.get('blocker'):
                    item['blocker'] = decision['blocker']
            except ERRORS:
                item.update(stage='assess', blocker='评估或验收证据已变，重新核对')
        route(item, profiles, options, registered)
        compare(item, library, options)
        items.append(item)
    # Preserve historical model-only rows and superseded versions outside all
    # active counts, publication stages, comparison groups and handoffs.
    active = {item['id'] for item in items}
    archive = {item['id']: item for item in (previous or {}).get('pool_history', [])
               if item['id'] not in active}
    for item in (previous or {}).get('items', []):
        if item.get('pool_review') or item.get('lean_knowledge'):
            if item['id'] not in active:
                archive[item['id']] = item
        elif item.get('study') in missing:
            items.append(dict(item, stage='hold', blocker='原始回执不可核对，保留上次记录'))
    handoffs = prioritize(items, {s.name for s in studies}, proposed)
    groups = comparison_groups(items, proposed)
    items.sort(key=lambda r: (ORDER.index(r['stage']), not r.get('parents'),
                               len(r.get('related_works', [])) < 2, r['id']))
    return dict(items=items, pool_history=list(archive.values()), missing=missing,
                counts=dict(Counter(i['stage'] for i in items)),
                groups=groups, handoffs=handoffs, manuscripts=manuscripts(items))


def _transfers(previous, pool):
    """Report newly observed adjacent handoffs, never infer motion from stock."""
    if previous is None:
        return {}
    old = {row['id']: row['stage'] for row in previous.get('items', []) if row.get('lean_knowledge')}
    archived = {row['id'] for row in previous.get('pool_history', [])}
    # 'verify' in the editorial queue means manuscript verification (Audit).
    step = dict(assess='verify', deepen='compare', merge='compare',
                formalize='audit', verify='audit', release='publish', closed='index')
    successor = dict(collect='verify', verify='compare', compare='audit', audit='publish', publish='index')
    observed = time.time()
    transfers = {}
    for row in pool:
        key = row['id']
        if key in archived or row.get('blocker'):
            continue
        before = step.get(old[key]) if key in old else 'collect'
        after = step.get(row['stage'])
        if after and successor.get(before) == after:
            transfers[before] = observed
    return transfers


def summary(state, previous=None):
    """Publish counts only. The comparison text stays in the private queue."""
    handoffs, groups = state.get('handoffs', []), state.get('groups', [])
    work = state.get('manuscripts', [])
    pool = [r for r in state['items'] if r.get('lean_knowledge', {}).get('origin') == 'lab']
    stages = Counter(r['stage'] for r in pool)
    return dict(counts=state['counts'], unavailable=len(state['missing']), total=len(state['items']),
                pool_total=len(pool), pool_assess=stages['assess'],
                pool_counts={stage: stages[stage] for stage in ORDER},
                transfers=_transfers(previous, pool),
                last_intake=max((r.get('first_seen', 0) for r in pool), default=0),
                manuscripts=len(work), recheck=sum(m['state'] != 'current' for m in work),
                comparison_pending=sum(m.get('comparison') == 'pending' for m in work),
                linked=len(handoffs), followup_receipts=sum(len(job['received']) for job in handoffs),
                open_groups=len(groups), comparison_groups=sum('comparison_design' in g for g in groups),
                formalize_groups=sum(g['needs_formalize_review'] for g in groups))


def advice(counts):
    stages = counts['counts']
    action = "The lead agent reviews each item with python3 -B -m tools.paper_impact and docs/PAPER_IMPACT.md."
    if counts.get('pool_assess'):
        action += f" There are {counts['pool_assess']} verified lab results awaiting independent assessment."
    if stages.get('release') or stages.get('verify'):
        action += (f" Check the {stages.get('release', 0)} release candidates and "
                   f"{stages.get('verify', 0)} awaiting verification first. "
                   "Publish only after independent audit and a clean build of the same version. Check the public copy.")
    if counts.get('manuscripts'):
        action += (f" Grouped by claim into {counts['manuscripts']} manuscripts, "
                   f"of which {counts['recheck']} need updated comparison evidence. "
                   "Try to derive each claim from prior work before extending, merging or stopping.")
    if counts.get('comparison_pending'):
        action += (f" {counts['comparison_pending']} groups need an independent comparison of the same version. "
                   "Check the hypotheses and parameters. Supporting lemmas alone cannot close this review.")
    if counts['comparison_groups']:
        action += (f" Prioritize the {counts['comparison_groups']} groups with a comparison plan. "
                   "Check the source, assumptions, differences and stopping criteria. Plans earn no proof credit.")
    elif counts['open_groups']:
        action += f" Check the closest original sources for the {counts['open_groups']} open groups."
    if counts['formalize_groups']:
        action += f" Review the formalization proposals for {counts['formalize_groups']} groups against their receipts."
    if counts['unavailable']:
        action += " Preserve historical records and suspend publication for items with missing evidence."
    return action


def attach(record, watch):
    """Only counts and fixed instructions leave the private queue."""
    path = watch / QUEUE
    try:
        from tools.separation_agenda import STUDIES
        previous = funding.read(path) if path.exists() else {}
        state = scan(STUDIES, previous)
        if state != previous:
            funding.save(path, state)
        counts = summary(state, previous)
        action = advice(counts)
    except ERRORS:
        counts = dict(unavailable=True, total=None)
        action = 'Publication check unavailable. Inspect the previous queue and evidence. Suspend releases based on stale data.'
    record['latest']['paper_impact'] = counts
    record['proposal']['paper_impact'] = dict(counts, action=action)
    if counts['unavailable'] or any(k not in ('closed', 'hold') for k in counts['counts']):
        record['proposal']['action'] = record['proposal'].get('action', '') + ' ' + action


def _print_item(row):
    print(row['id'][:12], row['stage'], row.get('index', '-'), row['title'], row['priority'],
          row.get('blocker') or row['next'])


def _print_groups(groups):
    print('待比较选题组', len(groups), '有比较设计', sum('comparison_design' in g for g in groups),
          '设计待核对原文，初筛分数不用于预测或排序')
    for group in groups:
        design = group.get('comparison_design')
        pending = set(group['pending'])
        steps = [f'{i}/{key[:12]}' for i, key in zip(group['indices'], group['ids'], strict=True)
                 if key in pending]
        print(group['study'], group['lane'], group['title'],
              '核对组内形式化建议' if group['needs_formalize_review'] else '待逐项比较',
              ' '.join(steps))
        if design:
            print('  比较设计', design['program'], '原文待核', design['baseline'],
                  '目标差异', design['delta'], '判停条件', design['kill'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('prefix', nargs='?', help='show one private assessment by ID prefix')
    mode.add_argument('--groups', action='store_true', help='show only open comparison groups')
    mode.add_argument('--manuscripts', action='store_true', help='review one comparison per active manuscript')
    mode.add_argument('--items', action='store_true', help='list individual assessments')
    args = parser.parse_args()
    from tools.separation_agenda import STUDIES
    state = scan(STUDIES)
    if args.prefix:
        matches = [r for r in state['items'] if r['id'].startswith(args.prefix)]
        if len(matches) != 1:
            parser.error('unknown or ambiguous assessment')
        print(json.dumps(matches[0], ensure_ascii=False, indent=2))
        return
    print(state['counts'], 'unavailable', state['missing'])
    if args.manuscripts:
        for entry in state['manuscripts']:
            print(entry['group'], entry['state'], entry['counts'], entry['fingerprint'])
            if 'comparison' in entry:
                print('  跨批次独立对照', entry['comparison'], '研究批次', len(entry['studies']))
                if 'plan' in entry and 'comparison_review' not in entry['plan']:
                    print('  对照材料摘要', comparison_digest(entry['plan']))
            if 'plan' in entry:
                for field in ('baseline', 'delta', 'alternative', 'next', 'stop'):
                    print(' ', field, entry['plan'][field])
        return
    if args.groups:
        _print_groups(state['groups'])
        return
    for row in state['items']:
        if row['stage'] in ('release', 'verify'):
            _print_item(row)
    grouped = set()
    if not args.items:
        _print_groups(state['groups'])
        grouped = {key for group in state['groups'] for key in group['pending']}
    for job in state['handoffs']:
        print('已登记，不重派' if job['registered'] else '关联候选，先核对派发状态',
              job['window'], job['lane'], job['title'], '已收复审', len(job['received']),
              ' '.join(k[:12] for k in job['parents']))
    for row in state['items']:
        if row['stage'] not in ('release', 'verify') and row['id'] not in grouped:
            _print_item(row)


if __name__ == '__main__':
    main()
