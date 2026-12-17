"""Check private editorial grouping without touching the live publication queue."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tools import paper_impact as paper


class PaperManuscripts(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paper, 'ROOT', root))
        self.enterContext(patch.object(paper, 'DOCS', root / 'docs'))
        self.plans = paper.DOCS / 'paper-manuscripts'
        self.plans.mkdir(parents=True)
        self.notes = []
        for name in ('private-baseline', 'private-audit'):
            path = paper.DOCS / (name + '.md')
            path.write_text(name + ' evidence')
            self.notes.append(dict(path=str(path.relative_to(root)), sha256=digest(path.read_bytes())))

    def item(self, key, stage, group='private-group', study='private-study'):
        row = dict(id=digest(key.encode()), study=study, lane='private-lane', stage=stage, group=group)
        review = dict(id=row['id'], stage=stage, group=group, owner='private-owner',
                      scores=dict.fromkeys(paper.AXES, 3), comparison='private-comparison',
                      rationale='private-rationale', next='private-action', stop='private-limit')
        row['editorial'] = paper.checked_review(row, review)
        return row

    def plan(self, group):
        return dict(group=group['group'], fingerprint=group['fingerprint'],
                    baseline='private-known', delta='private-delta', alternative='private-alternative',
                    next='private-next', stop='private-stop', notes=deepcopy(self.notes))

    def write(self, plan):
        path = self.plans / (plan['group'] + '.json')
        path.write_bytes(encode(plan))
        return path

    def test_only_reviewed_open_claims_start_groups(self):
        first = self.item('a', 'deepen', study='z')
        first['group'] = 'old-profile'  # The reviewed group takes precedence.
        second = self.item('b', 'merge', study='a')
        held = self.item('c', 'hold', study='a')
        preliminary = self.item('d', 'formalize', study='unreviewed')
        del preliminary['editorial']
        closed = self.item('e', 'merge', study='published')
        closed['stage'] = closed['editorial']['stage'] = 'closed'
        background = [preliminary, closed, self.item('f', 'hold', 'held-only')]
        self.assertEqual(paper.manuscripts(background), [])
        rows = [first, second, held]
        group, = paper.manuscripts(rows + background)
        self.assertEqual(group['group'], 'private-group')
        self.assertEqual(group['counts'], dict(deepen=1, merge=1, hold=1))
        self.assertEqual(group['studies'], ['a', 'z'])
        self.assertEqual(group['state'], 'missing')
        self.assertNotIn('plan', group)
        self.assertEqual(paper.manuscripts(rows), [group])

    def test_publication_stages_alone_do_not_start_a_manuscript(self):
        rows = []
        for stage in ('verify', 'release'):
            row = self.item(stage, 'formalize')
            row['editorial']['stage'] = row['stage'] = stage
            rows.append(row)
        before = deepcopy(rows)
        self.assertEqual(paper.manuscripts(rows), [])
        old = paper.summary(dict(counts=dict(verify=1, release=1), items=rows, missing=[]))
        self.assertEqual((old['manuscripts'], old['recheck']), (0, 0))
        self.assertNotIn('Grouped by claim', paper.advice(old))
        self.assertEqual(before, rows)

    def test_fingerprint_tracks_each_review_including_held_context(self):
        rows = [self.item('a', 'formalize'), self.item('b', 'merge'), self.item('c', 'hold')]
        group, = paper.manuscripts(rows)
        self.assertRegex(group['fingerprint'], r'^[0-9a-f]{64}$')
        self.write(self.plan(group))
        original, = paper.manuscripts(rows)
        reordered = deepcopy(rows[::-1])
        reordered[0]['editorial'] = dict(reversed(list(reordered[0]['editorial'].items())))
        self.assertEqual(paper.manuscripts(reordered), [original])
        for change in ('id', 'stage', 'rationale', 'scores', 'new-row', 'removed-hold'):
            with self.subTest(change=change):
                changed = deepcopy(rows)
                if change == 'id':
                    changed[0]['id'] = digest(b'new-id')
                elif change == 'stage':
                    changed[1]['stage'] = 'hold'
                elif change == 'rationale':
                    changed[2]['editorial']['rationale'] = 'revised context'
                elif change == 'scores':
                    changed[0]['editorial']['scores']['depth'] += 1
                elif change == 'new-row':
                    changed.append(self.item('d', 'deepen'))
                else:
                    changed.pop()
                result, = paper.manuscripts(changed)
                self.assertNotEqual(result['fingerprint'], group['fingerprint'])
                self.assertEqual(result['state'], 'stale')
                self.assertNotIn('plan', result)
        renamed = deepcopy(rows)
        for row in renamed:
            row['group'] = row['editorial']['group'] = 'other-group'
        other, = paper.manuscripts(renamed)
        self.assertNotEqual(other['fingerprint'], group['fingerprint'])

    def test_plan_requires_matching_group_fingerprint_and_all_evidence(self):
        items = [self.item('a', 'merge')]
        group, = paper.manuscripts(items)
        plan = self.plan(group)
        path = self.write(plan)
        current, = paper.manuscripts(items)
        self.assertEqual(current['state'], 'current')
        self.assertEqual(current['plan'], plan)
        note = paper.ROOT / self.notes[-1]['path']
        for update in (dict(group='unrelated'), dict(fingerprint='0' * 64),
                       dict(alternative='  '), dict(notes=[]),
                       dict(notes=[dict(self.notes[-1], path=str(note))])):
            with self.subTest(update=update):
                path.write_bytes(encode(dict(plan, **update)))
                stale, = paper.manuscripts(items)
                self.assertEqual(stale['state'], 'stale')
                self.assertNotIn('plan', stale)
        self.write(plan)
        note.write_text('changed after review')
        stale, = paper.manuscripts(items)
        self.assertEqual(stale['state'], 'stale')
        self.assertNotIn('plan', stale)

    def test_damaged_or_linked_plan_only_invalidates_its_own_group(self):
        rows = [self.item('a', 'formalize', 'alpha'), self.item('b', 'merge', 'beta')]
        groups = {g['group']: g for g in paper.manuscripts(rows)}
        original = self.plan(groups['alpha'])
        path = self.write(original)
        self.write(self.plan(groups['beta']))
        target = paper.DOCS / 'elsewhere.json'
        target.write_bytes(encode(original))
        for kind in ('malformed', 'linked'):
            with self.subTest(kind=kind):
                if kind == 'malformed':
                    path.write_text('{"baseline":')
                else:
                    path.unlink()
                    path.symlink_to(target)
                result = {g['group']: g for g in paper.manuscripts(rows)}
                self.assertEqual(result['alpha']['state'], 'stale')
                self.assertNotIn('plan', result['alpha'])
                self.assertEqual(result['beta']['state'], 'current')

    def test_summary_is_counts_only_and_planning_cannot_promote_or_rescore(self):
        rows = [self.item('a', 'formalize'), self.item('b', 'hold'),
                self.item('c', 'deepen', 'private-stale'), self.item('d', 'merge', 'private-missing')]
        before = deepcopy(rows)
        groups = {g['group']: g for g in paper.manuscripts(rows)}
        self.write(self.plan(groups['private-group']))
        self.write(dict(self.plan(groups['private-stale']), fingerprint='0' * 64))
        counts = dict(Counter(row['stage'] for row in rows))
        state = dict(items=rows, counts=counts, missing=['private-outage'],
                     manuscripts=paper.manuscripts(rows))
        summary = paper.summary(state)
        advice = paper.advice(summary)
        self.assertEqual(summary['manuscripts'], 3)
        self.assertEqual(summary['recheck'], 2)
        self.assertEqual(summary['counts'], dict(formalize=1, hold=1, deepen=1, merge=1))
        self.assertEqual(summary['total'], len(rows))
        self.assertIn('Grouped by claim into 3 manuscripts, of which 2 need updated comparison evidence.', advice)
        public = encode([summary, advice]).decode()
        for text in ['private-', 'scores', 'fingerprint', self.notes[0]['sha256'],
                     *(row['id'] for row in rows), *(g['fingerprint'] for g in groups.values())]:
            self.assertNotIn(text, public)
        self.assertEqual(rows, before)
