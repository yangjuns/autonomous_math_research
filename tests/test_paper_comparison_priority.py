"""Private manuscript comparison checks with temporary plans and audit notes only."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tools import paper_impact as paper


class ComparisonPriority(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(paper, 'ROOT', root))
        self.enterContext(patch.object(paper, 'DOCS', root / 'docs'))
        self.plans = paper.DOCS / 'paper-manuscripts'
        self.plans.mkdir(parents=True)

    def row(self, group, key, study, owner, stage='deepen'):
        row = dict(id=digest(encode([group, key])), group=group, stage=stage, lane='private-lane')
        if study is not None:
            row['study'] = study
        review = dict(id=row['id'], stage=stage, group=group, owner=owner,
                      scores=dict.fromkeys(paper.AXES, 4), comparison='private-comparison',
                      rationale='private-reason', next='private-action', stop='private-limit')
        row['editorial'] = paper.checked_review(row, review)
        return row

    def rows(self, group='private-claim'):
        return [self.row(group, 'a', 'private-first', '0000001a'),
                self.row(group, 'b', 'private-first', '0000002b', 'merge'),
                self.row(group, 'c', 'private-second', '0000003c', 'formalize'),
                self.row(group, 'd', 'private-second', '0000004d', 'hold')]

    def note(self, filename, text):
        path = paper.DOCS / filename
        path.write_text(text)
        return dict(path=str(path.relative_to(paper.ROOT)), sha256=digest(path.read_bytes()))

    def write(self, plan):
        (self.plans / (plan['group'] + '.json')).write_bytes(encode(plan))

    def plan(self, rows, outcome=None, reviewer='abc12345', line=None):
        entry, = paper.manuscripts(rows)
        group, key = entry['group'], entry['fingerprint']
        baseline = self.note(group + '-baseline.md', 'private-baseline evidence')
        plan = dict(group=group, fingerprint=key, baseline='private-source', delta='private-delta',
                    alternative='private-alternative', next='private-next', stop='private-stop',
                    notes=[baseline])
        if outcome is not None:
            if line is None:
                line = f'{group} {key} {reviewer} {outcome} {paper.comparison_digest(plan)}'
            audit = self.note(group + '-audit.md', f'private-audit\n\n{line}\n\nprivate-analysis\n')
            plan['notes'].append(audit)
            plan['comparison_review'] = dict(reviewer=reviewer, outcome=outcome, audit=audit)
        self.write(plan)
        return plan

    def test_repeated_study_and_lean_rows_do_not_create_a_second_study(self):
        group = 'private-single'
        rows = self.rows(group)[:2]
        lean = self.row(group, 'lean', None, '0000005e', 'merge')
        lean.update(file='proofs/Private.lean', title='Private.lemma')
        rows.extend([lean, self.row(group, 'empty', '', '0000006f')])
        preliminary, closed = self.rows(group)[2:]
        del preliminary['editorial']
        closed['stage'] = closed['editorial']['stage'] = 'closed'
        rows.extend([preliminary, closed])
        self.plan(rows, 'distinct')
        entry, = paper.manuscripts(rows)
        self.assertEqual(entry['studies'], ['private-first'])
        self.assertNotIn('comparison', entry)

    def test_current_plan_alone_does_not_settle_a_cross_study_comparison(self):
        rows = self.rows()
        missing, = paper.manuscripts(rows)
        self.assertEqual((missing['state'], missing['comparison']), ('missing', 'pending'))
        plan = self.plan(rows)
        current, = paper.manuscripts(rows)
        self.assertEqual((current['state'], current['comparison']), ('current', 'pending'))
        self.assertEqual(current['studies'], ['private-first', 'private-second'])
        self.assertEqual(current['plan'], plan)

    def test_independent_outcomes_bind_this_edition_without_changing_scores(self):
        rows = self.rows()
        before = deepcopy(rows)
        for outcome in ('covered', 'distinct'):
            with self.subTest(outcome=outcome):
                plan = self.plan(rows, outcome)
                entry, = paper.manuscripts(rows[::-1])
                self.assertEqual((entry['state'], entry['comparison']), ('current', outcome))
                self.assertEqual(entry['fingerprint'], plan['fingerprint'])
                self.assertEqual(entry['counts'], dict(deepen=1, merge=1, formalize=1, hold=1))
                self.assertEqual(rows, before)

    def test_any_owner_including_held_context_or_invalid_reviewer_is_rejected(self):
        rows = self.rows()
        owners = [row['editorial']['owner'] for row in rows]
        for reviewer in owners + ['ABC12345', 'abc1234', 'abc123456', 'zbc12345', '']:
            with self.subTest(reviewer=reviewer):
                self.plan(rows, 'covered', reviewer)
                entry, = paper.manuscripts(rows)
                self.assertEqual(entry['comparison'], 'pending')
        self.plan(rows, 'approved')
        entry, = paper.manuscripts(rows)
        self.assertEqual(entry['comparison'], 'pending')

    def test_matching_words_must_form_one_exact_line_with_the_declared_outcome(self):
        rows = self.rows()
        plan = self.plan(rows)
        fields = [plan['group'], plan['fingerprint'], 'abc12345', 'distinct', paper.comparison_digest(plan)]
        correct = ' '.join(fields)
        covered = ' '.join(fields[:3] + ['covered', fields[4]])
        lines = ['\n'.join(fields), 'prefix ' + correct, correct + ' suffix',
                 correct + '\n' + covered, covered + '\n' + correct, correct + '\n' + correct]
        for i, wrong in enumerate(('other-group', '0' * 64, 'abc12346', 'covered', '0' * 64)):
            lines.append(' '.join(fields[:i] + [wrong] + fields[i + 1:]))
        for line in lines:
            with self.subTest(line=line):
                # Recalculate both hashes. Only the text contradicts the review.
                plan = self.plan(rows, 'distinct', line=line)
                self.assertEqual(plan['notes'][-1], plan['comparison_review']['audit'])
                paper.evidence_path(plan['notes'][-1])
                entry, = paper.manuscripts(rows)
                self.assertEqual(entry['comparison'], 'pending')

    def test_four_fields_do_not_bind_the_comparison_text(self):
        rows = self.rows()
        entry, = paper.manuscripts(rows)
        line = f"{entry['group']} {entry['fingerprint']} abc12345 distinct"
        self.plan(rows, 'distinct', line=line)
        result, = paper.manuscripts(rows)
        self.assertEqual((result['state'], result['comparison']), ('current', 'pending'))

    def test_digest_omits_only_the_review_and_its_own_note(self):
        rows = self.rows()
        unsigned = self.plan(rows)
        expected = digest(encode(unsigned))
        self.assertEqual(paper.comparison_digest(unsigned), expected)
        plan = self.plan(rows, 'covered')
        self.assertEqual(paper.comparison_digest(plan), expected)
        # A second independent note after the audit must still be hashed.
        extra = self.note('private-other.md', 'private-other evidence')
        for data in (unsigned, plan):
            data['notes'].append(extra)
            data['appendix'] = 'private-appendix'
        before = deepcopy(plan)
        self.assertEqual(paper.comparison_digest(plan), digest(encode(unsigned)))
        self.assertEqual(plan, before)

    def test_comparison_text_changes_invalidate_review_with_unchanged_group(self):
        rows = self.rows()
        plan = self.plan(rows, 'distinct')
        original = paper.comparison_digest(plan)
        for key in ('baseline', 'delta', 'alternative', 'next', 'stop'):
            with self.subTest(key=key):
                changed = dict(plan, **{key: 'private-revision'})
                self.write(changed)
                self.assertNotEqual(paper.comparison_digest(changed), original)
                entry, = paper.manuscripts(rows)
                self.assertEqual(entry['fingerprint'], plan['fingerprint'])
                self.assertEqual((entry['state'], entry['comparison']), ('current', 'pending'))

    def test_rehashed_evidence_requires_a_new_audit_line(self):
        rows = self.rows()
        plan = self.plan(rows, 'covered')
        original = paper.comparison_digest(plan)
        baseline = plan['notes'][0]
        plan['notes'][0] = self.note(Path(baseline['path']).name, 'private-revised evidence')
        self.assertNotEqual(baseline['sha256'], plan['notes'][0]['sha256'])
        self.write(plan)
        entry, = paper.manuscripts(rows)
        self.assertEqual(entry['fingerprint'], plan['fingerprint'])
        self.assertEqual((entry['state'], entry['comparison']), ('current', 'pending'))
        revised = paper.comparison_digest(plan)
        self.assertNotEqual(revised, original)
        line = f"{plan['group']} {plan['fingerprint']} abc12345 covered {revised}"
        audit = self.note('private-renewed.md', line + '\n')
        plan['notes'][-1] = plan['comparison_review']['audit'] = audit
        self.write(plan)
        renewed, = paper.manuscripts(rows)
        self.assertEqual((renewed['state'], renewed['comparison']), ('current', 'covered'))

    def test_audit_must_be_a_listed_note_with_the_exact_digest(self):
        rows = self.rows()
        plan = self.plan(rows, 'covered')
        unlisted = dict(plan, notes=plan['notes'][:-1])
        duplicate = dict(plan, notes=plan['notes'] + [plan['comparison_review']['audit']])
        audit_only = dict(plan, notes=[plan['comparison_review']['audit']])
        mismatched = deepcopy(plan)
        mismatched['comparison_review']['audit'] = dict(plan['notes'][-1], sha256='0' * 64)
        for changed in (unlisted, duplicate, audit_only, mismatched):
            with self.subTest(notes=changed['notes']):
                self.write(changed)
                entry, = paper.manuscripts(rows)
                self.assertEqual(entry['comparison'], 'pending')
        self.write(plan)
        (paper.ROOT / plan['notes'][-1]['path']).write_text('altered after review')
        entry, = paper.manuscripts(rows)
        self.assertEqual((entry['state'], entry['comparison']), ('stale', 'pending'))

    def test_prior_comparison_does_not_roll_forward_to_revised_editorial(self):
        rows = self.rows()
        plan = self.plan(rows, 'distinct')
        rows[0]['editorial']['rationale'] = 'private-revised'
        stale, = paper.manuscripts(rows)
        self.assertNotEqual(stale['fingerprint'], plan['fingerprint'])
        self.assertEqual((stale['state'], stale['comparison']), ('stale', 'pending'))
        self.write(dict(plan, fingerprint=stale['fingerprint']))
        updated, = paper.manuscripts(rows)
        self.assertEqual(updated['comparison'], 'pending')

    def test_pending_groups_precede_resolved_and_single_study_groups(self):
        earlier = self.rows('private-a')
        self.plan(earlier, 'distinct')
        later = self.rows('private-z')
        self.plan(later)
        rows = earlier + self.rows('private-b')[:2] + later
        groups = paper.manuscripts(rows)
        self.assertEqual((groups[0]['group'], groups[0]['comparison']), ('private-z', 'pending'))
        self.assertCountEqual([g.get('comparison') for g in groups[1:]], ['distinct', None])
        self.plan(later, 'covered')
        state = dict(items=rows, manuscripts=paper.manuscripts(rows), counts={}, missing=[])
        self.assertEqual(paper.summary(state)['comparison_pending'], 0)

    def test_public_counts_are_per_group_and_disclose_no_review_or_plan(self):
        current = self.rows('private-current')
        self.plan(current)
        stale = self.rows('private-stale')
        self.plan(stale, 'distinct')
        stale[-1]['editorial']['rationale'] = 'private-changed'
        done = self.rows('private-done')
        plan = self.plan(done, 'covered')
        single = self.rows('private-single')[:2]
        self.plan(single)
        rows = current + stale + done + self.rows('private-missing') + single
        before = deepcopy(rows)
        groups = paper.manuscripts(rows)
        counts = dict(Counter(row['stage'] for row in rows))
        state = dict(items=rows, manuscripts=groups, counts=counts, missing=[])
        summary = paper.summary(state)
        self.assertEqual((summary['manuscripts'], summary['comparison_pending']), (5, 3))
        self.assertEqual(summary['recheck'], 2)
        self.assertEqual(summary['counts'], counts)
        self.assertEqual(rows, before)
        public = encode([summary, paper.advice(summary)]).decode()
        for text in ('private-', 'abc12345', 'covered', 'distinct', 'fingerprint', 'scores',
                     paper.comparison_digest(plan),
                     *(note['sha256'] for note in plan['notes']),
                     *(entry['fingerprint'] for entry in groups), *(row['id'] for row in rows),
                     *(row['editorial']['owner'] for row in rows)):
            self.assertNotIn(text, public)
