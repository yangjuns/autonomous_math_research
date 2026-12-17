"""Local review records for the signed per-step and final-review protocols."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, paper_impact as paper


NAME = 'pursuit-x10-y4-offline'


def answer(claim):
    return dict(claim=claim, proof='未披露推导', limit='未披露边界')


def chain(length=4, end=None):
    end = length if end is None else end
    rows = []
    for n in range(1, length + 1):
        claim = '原命题已否：反例' if n == end < length else f'未披露稿件 {n}'
        rows.append(dict(index=n, question=f'q{n}',
                         draft=answer(claim) if n <= end else None,
                         audit=answer('reviewed') if n == end else None,
                         draft_state='success' if n <= end else 'skipped',
                         audit_state='deferred' if n < end else 'success' if n == end else 'unsent'))
    return rows


def failed_audit():
    rows = chain()
    for row in rows[:-1]:
        row.update(audit=answer('reviewed'), audit_state='success')
    rows[-1].update(audit=None, audit_state='failed')
    return rows


def failed_chain(length, end):
    rows = chain(length, end)
    rows[end-1].update(audit=None, audit_state='failed')
    return rows


def disposition(rows, at=-1):
    return f'abc12345 无有效复审，改派。 {digest(encode(rows[at]))} {digest(encode(rows))}'


class ChainDecisions(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = root / 'docs'
        self.directory = self.docs / 'hypothesis-reviews'
        self.directory.mkdir(parents=True)
        (self.docs / 'study-batches').mkdir()
        (self.docs / 'study-registry').mkdir()
        self.enterContext(patch.multiple(cycle, ROOT=self.docs, DECISIONS=self.directory))
        self.enterContext(patch.object(paper, 'DOCS', self.docs))
        self.enterContext(patch.object(paper.shift, 'LAB', root))
        self.loader = self.enterContext(patch.object(paper.study_receipts, 'load_study'))

    def review(self, rows, action='continue', audit_text='Independent local check', **fields):
        evidence = self.docs / 'check.md'
        evidence.write_text(audit_text)
        record = dict(window=NAME, id='lane', review=evidence.name, action=action, at=12,
                      reviewer='abc12345', owner='abc67890', finding='limited', next='reassess',
                      receipt_hash=digest(encode(rows)), audit_hash=digest(evidence.read_bytes()))
        record.update(fields)
        raw = encode(record)
        (self.directory / f'{NAME}-{digest(raw)}.json').write_bytes(raw)
        return record

    def decisions(self, rows, final=True, include_failed=False):
        mapping = {r['question']: r for r in rows}
        return cycle.records(NAME, {'lane': list(mapping)}, mapping, final=final, include_failed=include_failed)

    def manuscript(self, rows, final=True, context=None, signed_context=None):
        questions = tuple(r['question'] for r in rows)
        if signed_context is None:
            signed_context = '整链复审。离线核对' if final else '逐项复审'
        lane = dict(id='lane', steps=list(questions), title='Test', evidence='check', next='inspect',
                    targets=[], stop='limit', y=len(rows))
        plan = dict(name=NAME, x=10, y=4, context=signed_context, items=[lane])
        if final:
            plan['review_mode'] = 'final'
        raw = encode(plan)
        (self.docs / 'study-batches' / f'{NAME}.window').write_bytes(raw)
        gates = [dict(evidence='check ' + digest(raw)) for _ in rows]
        data = encode(dict(candidate=dict(gates=gates)))
        manifest = digest(data)
        (self.docs / 'study-registry' / f'000001-{manifest}.json').write_bytes(data)
        pointer = f'separation-{NAME}.json'
        (paper.shift.LAB / pointer).write_bytes(encode('f' * 64))
        study = SimpleNamespace(name=NAME, title='Study', pointer=pointer, questions=questions,
                                lanes=('lane',) * len(rows), manifest=manifest,
                                context=signed_context if context is None else context)
        self.study = study
        skipped = [r['index'] for r in rows if r['draft_state'] == 'skipped']
        self.loader.return_value = dict(state='done', skipped_indices=skipped), rows
        return list(paper.study_items(study))

    def test_proposal_review_is_not_a_paper_claim(self):
        context = '整链复审。任务是自主选题。题名｜猜想｜检验一｜检验二｜增量｜判停。'
        with patch(__name__ + '.NAME', 'pursuit-x10-y4-frege-questions-scope'):
            self.assertEqual(self.manuscript(chain(end=1), signed_context=context), [])
        self.assertEqual(len(self.manuscript(chain(end=1))), 1)

    def test_four_or_eight_steps_and_decisive_early_review(self):
        for length, end in ((4, 4), (8, 8), (4, 1), (8, 5)):
            with self.subTest(length=length, end=end):
                rows = chain(length, end)
                if end == 1:
                    rows[0]['draft'] = answer('原命题已证：提前复审')
                review = self.review(rows)
                self.assertEqual(self.decisions(rows), {'lane': review})
                self.assertEqual(self.decisions(rows, final=False), {})
                counts = dict(review=1, items=[dict(id='lane', state='待复核')])
                cycle.apply(NAME, {'lane': [r['question'] for r in rows]}, rows, counts, final=True)
                self.assertEqual((counts['decisions'], counts['review']), (1, 0))
                self.assertEqual(counts['items'][0]['state'], cycle.ACTIONS['continue'])

    def test_receipt_digest_covers_prefix_terminal_and_skipped_suffix(self):
        rows = chain(end=2)
        self.review(rows[:2])
        self.assertEqual(self.decisions(rows), {})
        self.review(rows)
        for i in range(len(rows)):
            changed = deepcopy(rows)
            if i < 2:
                changed[i]['draft']['proof'] = 'changed'
            else:
                changed[i]['question'] += ' changed'
            self.assertEqual(self.decisions(changed), {})

    def test_matching_hash_never_licenses_invalid_transitions(self):
        for n, change in (
            (0, dict(draft=None)),
            (0, dict(draft_state='failed')),
            (0, dict(draft=answer('原命题已证：完成'))),
            (0, dict(audit_state='unsent')),
            (0, dict(audit=answer('extra'))),
            (0, dict(audit_state='success', audit=answer('extra'))),
            (1, dict(draft=answer('not decisive'))),
            (1, dict(draft=answer('待查。原命题已否：不在开头'))),
            (1, dict(draft_state='rejected')),
            (1, dict(audit_state='failed')),
            (1, dict(audit_state='inadmissible', audit=None)),
            (1, dict(audit=None)),
            (1, dict(audit=answer(' '))),
            (2, dict(draft_state='unsent')),
            (2, dict(draft=answer('extra'))),
            (3, dict(audit_state='success', audit=answer('extra'))),
        ):
            with self.subTest(index=n, change=change):
                rows = chain(end=2)
                rows[n].update(change)
                self.review(rows)
                self.assertEqual(self.decisions(rows), {})

    def test_one_finding_bound_to_entire_chain(self):
        rows = chain(end=2)
        self.review(rows)
        finding, = self.manuscript(rows)
        self.assertEqual(finding['index'], 2)
        self.assertEqual(finding['lane_action'], 'continue')
        self.assertEqual(finding['source'], digest(encode([NAME, 'lane', rows])))
        self.assertNotIn('未披露', str(finding))
        rows[0]['draft']['proof'] = 'revised'
        changed, = self.manuscript(rows)
        self.assertNotEqual(finding['source'], changed['source'])
        self.assertIsNone(changed['lane_action'])
        rows[0]['draft_state'] = 'failed'
        self.assertEqual(self.manuscript(rows), [])

    def test_prefix_without_a_review_never_counts(self):
        rows = chain()
        rows[-1].update(audit=None, audit_state='deferred')
        self.review(rows)
        self.assertEqual(self.decisions(rows), {})
        self.assertEqual(self.manuscript(rows), [])
        for length in (1, 2, 5):
            self.review(chain(length))
            self.assertEqual(self.decisions(chain(length)), {})

    def test_outcome_index_links_one_terminal_to_full_review(self):
        from tools import research_outcomes as outcomes, separation_agenda

        rows = chain(length=8, end=3)
        self.review(rows, action='refuted')
        self.manuscript(rows)
        self.enterContext(patch.object(outcomes, 'ROOT', self.docs.parent))
        self.enterContext(patch.object(separation_agenda, 'REGISTERED', (self.study,)))
        result = outcomes.search(trust='independent_review')
        self.assertFalse(result['incomplete'])
        item, = result['items']
        self.assertEqual(item['source']['indices'], [3])
        self.assertEqual(item['source']['receipt_sha256'], digest(encode(rows)))
        self.assertNotIn('未披露', str(result))

    def test_legacy_pairs_keep_individual_ids(self):
        rows = chain()
        for row in rows:
            row.update(audit=answer('reviewed'), audit_state='success')
        review = self.review(rows)
        self.assertEqual(self.decisions(rows, final=False), {'lane': review})
        self.assertEqual(self.decisions(rows), {})
        self.assertEqual(self.manuscript(rows), [])
        items = self.manuscript(rows, final=False)
        self.assertEqual([item['source'] for item in items],
                         [digest(encode([NAME, 'lane', row])) for row in rows])
        self.assertTrue(all(item['lane_action'] == 'continue' for item in items))
        rows[1]['audit_state'] = 'rejected'
        self.review(rows)
        self.assertEqual(self.decisions(rows, final=False), {})
        remaining = self.manuscript(rows, final=False)
        self.assertEqual([item['index'] for item in remaining], [1, 3, 4])
        self.assertTrue(all(item['lane_action'] is None for item in remaining))

    def test_signed_context_must_match_window_mode(self):
        with self.assertRaises(ValueError):
            self.manuscript(chain(), final=False)
        for final, context in ((True, 'legacy'), (False, '整链复审。x'), (True, '整链复审。other')):
            with self.subTest(final=final, context=context), self.assertRaises(ValueError):
                self.manuscript(chain(), final=final, context=context)

    def test_failed_last_audit_allows_only_an_operational_replacement(self):
        rows = failed_audit()
        self.assertIs(cycle.failed_receipt(rows), rows[-1])
        self.assertIsNone(cycle.failed_receipt(rows, final=True))
        rec = self.review(rows, 'replace', disposition(rows))
        self.assertEqual(self.decisions(rows, final=False, include_failed=True), {'lane': rec})
        self.assertEqual(self.decisions(rows, final=False), {})
        self.assertEqual(self.decisions(rows, final=True, include_failed=True), {})
        counts = dict(review=1, items=[dict(id='lane', state='失败待复核')])
        cycle.apply(NAME, {'lane': [r['question'] for r in rows]}, rows, counts)
        self.assertEqual((counts['decisions'], counts['review']), (1, 0))
        self.assertEqual(counts['items'][0]['state'], cycle.ACTIONS['replace'])
        items = self.manuscript(rows, final=False)
        self.assertEqual([item['index'] for item in items], [1, 2, 3])
        self.assertTrue(all(item['lane_action'] is None for item in items))

    def test_chain_failure_can_only_clear_an_operational_review(self):
        for length, end in ((8, 1), (4, 2), (8, 5), (4, 4), (8, 8)):
            with self.subTest(length=length, end=end):
                rows = failed_chain(length, end)
                self.assertIs(cycle.failed_receipt(rows, final=True), rows[end-1])
                self.assertIsNone(cycle.final_receipt(rows))
                self.assertIsNone(cycle.failed_receipt(rows))
                rec = self.review(rows, 'replace', disposition(rows, end-1))
                self.assertEqual(self.decisions(rows, include_failed=True), {'lane': rec})
                self.assertEqual(self.decisions(rows), {})
                self.assertEqual(self.decisions(rows, final=False, include_failed=True), {})
                counts = dict(review=1, items=[dict(id='lane', state='失败待复核')])
                cycle.apply(NAME, {'lane': [r['question'] for r in rows]}, rows, counts, final=True)
                self.assertEqual((counts['decisions'], counts['review']), (1, 0))
                self.assertEqual(counts['items'][0]['state'], cycle.ACTIONS['replace'])
                self.assertEqual(self.manuscript(rows), [])

    def test_failure_evidence_binds_the_review_attempt_and_all_skipped_rows(self):
        rows = failed_chain(8, 1)
        evidence = disposition(rows, 0)
        for action in ('continue', 'refuted', 'formalize', 'proved'):
            self.review(rows, action, evidence, targets=['A.b'] if action == 'proved' else [])
            self.assertEqual(self.decisions(rows, include_failed=True), {})
        for change in (dict(owner='ABC12345'), dict(reviewer='00000000'), dict(targets=['A.b']),
                       dict(receipt_hash=digest(encode(rows[:1])))):
            self.review(rows, 'replace', evidence, **change)
            self.assertEqual(self.decisions(rows, include_failed=True), {})
        for note in (disposition(rows), disposition(rows[:1]), evidence.replace('改派', ''),
                     evidence.replace('无有效复审', ''), evidence.replace('abc12345', '')):
            self.review(rows, 'replace', note)
            self.assertEqual(self.decisions(rows, include_failed=True), {})
        all_hashes = 'abc12345 无有效复审，改派。 ' + ' '.join(digest(encode(row)) for row in rows)
        rec = self.review(rows, 'replace', all_hashes)
        self.assertEqual(self.decisions(rows, include_failed=True), {'lane': rec})

    def test_failed_replacement_is_not_an_indexed_research_outcome(self):
        from tools import research_outcomes as outcomes, separation_agenda

        rows = failed_chain(8, 1)
        self.review(rows, 'replace', disposition(rows, 0))
        self.assertEqual(self.manuscript(rows), [])
        self.enterContext(patch.object(outcomes, 'ROOT', self.docs.parent))
        self.enterContext(patch.object(separation_agenda, 'REGISTERED', (self.study,)))
        result = outcomes.search(trust='independent_review')
        self.assertFalse(result['items'])
        self.assertFalse(result['proof_credit'])

    def test_missing_review_requires_one_authentic_failed_terminal(self):
        for n, change in (
            (0, dict(draft=None)),
            (0, dict(draft=answer('原命题已证：已提前结束'))),
            (0, dict(audit_state='failed')),
            (0, dict(audit_state='success', audit=answer('extra'))),
            (1, dict(draft=answer('没有提前复审标记'))),
            (1, dict(draft_state='failed')),
            (1, dict(audit_state='inflight')),
            (1, dict(audit_state='held')),
            (1, dict(audit_state='inadmissible')),
            (1, dict(audit_state='rejected')),
            (1, dict(audit_state='unsent')),
            (1, dict(audit=answer('unexpected'))),
            (2, dict(draft_state='unsent')),
            (2, dict(draft=answer('extra'))),
            (3, dict(audit_state='failed')),
        ):
            with self.subTest(index=n, change=change):
                rows = failed_chain(4, 2)
                rows[n].update(change)
                self.review(rows, 'replace', disposition(rows, 1))
                self.assertIsNone(cycle.failed_receipt(rows, final=True))
                self.assertEqual(self.decisions(rows, include_failed=True), {})
        for length in (1, 2, 5):
            self.assertIsNone(cycle.failed_receipt(failed_chain(length, 1), final=True))

    def test_incomplete_lane_has_no_academic_disposition(self):
        rows = failed_audit()
        for action in ('continue', 'refuted', 'formalize', 'proved'):
            with self.subTest(action=action):
                self.review(rows, action, disposition(rows), targets=['A.b'] if action == 'proved' else [])
                self.assertEqual(self.decisions(rows, final=False, include_failed=True), {})
        for change in (dict(owner='abc12345'), dict(owner='ＡBC12345'), dict(reviewer='00000000'),
                       dict(targets=['A.b']), dict(receipt_hash=digest(encode(rows[:-1])))):
            self.review(rows, 'replace', disposition(rows), **change)
            self.assertEqual(self.decisions(rows, final=False, include_failed=True), {})
        for part in ('abc12345', '改派', '无有效复审', digest(encode(rows[-1])), digest(encode(rows))):
            self.review(rows, 'replace', disposition(rows).replace(part, ''))
            self.assertEqual(self.decisions(rows, final=False, include_failed=True), {})

    def test_failed_audit_is_only_one_last_verified_legacy_failure(self):
        for n, change in (
            (0, dict(audit=None, audit_state='failed')),
            (1, dict(draft=None)),
            (2, dict(audit=None, audit_state='deferred')),
            (3, dict(draft=None, draft_state='failed')),
            (3, dict(audit_state='inflight')),
            (3, dict(audit_state='unsent')),
            (3, dict(audit_state='inadmissible')),
            (3, dict(audit_state='held')),
            (3, dict(audit_state='rejected')),
            (3, dict(audit=answer('unexpected'))),
        ):
            with self.subTest(index=n, change=change):
                rows = failed_audit()
                rows[n].update(change)
                self.assertIsNone(cycle.failed_receipt(rows))
                self.review(rows, 'replace', disposition(rows))
                self.assertEqual(self.decisions(rows, final=False, include_failed=True), {})
