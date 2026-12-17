"""Offline checks for the read-only hypothesis review queue."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tools import hypothesis_review_queue as queue


NAME = 'pursuit-x10-y4-offline'
KEY = 'a' * 64


def answer(claim='private'):
    return dict(claim=claim, proof='未披露论证', limit='未披露范围')


class ReviewQueue(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = root / 'docs'
        for folder in ('study-batches', 'study-registry', 'hypothesis-reviews'):
            (self.docs / folder).mkdir(parents=True)
        self.pointer = root / f'separation-{NAME}.json'
        self.pointer.write_bytes(encode(KEY))
        self.enterContext(patch.object(queue.hs, 'PLAN', self.docs / 'hypotheses.json'))
        self.enterContext(patch.object(queue.hs.shift, 'LAB', root))
        self.enterContext(patch.object(queue.agenda, 'REGISTRY', self.docs / 'study-registry'))
        self.enterContext(patch.multiple(queue.cycle, ROOT=self.docs,
                                         DECISIONS=self.docs / 'hypothesis-reviews'))
        self.select = self.enterContext(patch.object(queue.status, '_pointer', return_value=self.pointer))
        self.loader = self.enterContext(patch.object(queue.study_receipts, 'load_study'))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('network')))

    def signed(self, lengths=(4,), *, final=True, end=None, name=NAME, grant=KEY):
        items, rows, calls, lanes = [], [], [], []
        context = '整链复审。private' if final else 'private'
        for lane, length in enumerate(lengths):
            key = f'lane-{lane}'
            steps = []
            stop = end or length
            for i in range(1, length + 1):
                question = f'private question {name} {lane}-{i}'
                reviewed = i == stop or not final
                claim = '原命题已否：反例' if i == stop < length else '未披露稿件'
                row = dict(index=len(rows) + 1, question=question,
                           draft=answer(claim) if i <= stop else None,
                           audit=answer() if reviewed else None,
                           draft_state='success' if i <= stop else 'skipped',
                           audit_state='success' if reviewed else 'deferred' if i < stop else 'unsent')
                steps.append(question)
                lanes.append(key)
                rows.append(row)
                for stage, label in queue.status.STAGES.items():
                    if row[stage] is not None:
                        op = digest(encode([queue.status.grant.GRANT, question, stage]))
                        tag = digest(encode([f'funding/{grant}/trial', op]))[:10]
                        calls.append(dict(id=tag, stage=label, state='success',
                                          end=100 - lane * 20 + 2 * i + (stage == 'audit')))
            items.append(dict(id=key, title='private', evidence='private', next='private',
                              targets=[], y=length, steps=steps))
        window = dict(name=name, x=10, y=4, context=context, items=items)
        if final:
            window['review_mode'] = 'final'
        raw = encode(window)
        self.window = self.docs / 'study-batches' / f'{name}.window'
        self.window.write_bytes(raw)
        record = encode(dict(candidate=dict(gates=[dict(evidence=digest(raw)) for _ in rows])))
        manifest = digest(record)
        (self.docs / 'study-registry' / f'000001-{manifest}.json').write_bytes(record)
        study = SimpleNamespace(name=name, pointer=f'separation-{name}.json', context=context, manifest=manifest,
                                questions=tuple(r['question'] for r in rows), lanes=tuple(lanes))
        self.enterContext(patch.object(queue.agenda, 'REGISTERED', (study,)))
        self.report = dict(state='active', independent=True, total=len(rows), calls=calls)
        self.loader.return_value = self.report, rows
        return rows

    def record(self, rows, action='continue', terminal=-1):
        evidence = self.docs / 'check.md'
        evidence.write_text(f'73c2631d 无有效复审，改派 {digest(encode(rows[terminal]))} {digest(encode(rows))}')
        raw = encode(dict(window=NAME, id='lane-0', action=action, next='private',
                          reviewer='73c2631d', owner='owner', finding='private', review=evidence.name,
                          receipt_hash=digest(encode(rows)), audit_hash=digest(evidence.read_bytes())))
        (self.docs / 'hypothesis-reviews' / f'{NAME}-{digest(raw)}.json').write_bytes(raw)

    def test_legacy_pairs_sorted_by_receipt_and_no_private_material(self):
        rows = self.signed((4, 4, 4, 4), final=False)
        rows[8].update(audit=None, audit_state='inflight')
        rows[12].update(draft=None, draft_state='failed')
        data = queue.summary(125)
        self.loader.assert_called_once_with(self.pointer, now=125)
        self.assertEqual((data['window'], data['decisions'], data['pending']), (NAME, 0, 2))
        self.assertEqual([item['id'] for item in data['items']], ['lane-1', 'lane-0'])
        self.assertEqual(data['items'][0]['indices'], [5, 6, 7, 8])
        self.assertEqual(data['items'][0]['received_at'], 89)
        self.assertEqual(data['items'][0]['wait_s'], 36)
        for private in ('private', '未披露', KEY):
            self.assertNotIn(private, str(data))
        self.assertEqual(list((self.docs / 'hypothesis-reviews').iterdir()), [])

    def test_early_review_requires_full_record_including_skipped_suffix(self):
        rows = self.signed((8,), end=2)
        self.record(rows[:2])
        item, = queue.summary(125)['items']
        self.assertEqual(item, dict(id='lane-0', indices=list(range(1, 9)), terminal_index=2,
                                    state='pending', receipt_hash=digest(encode(rows)),
                                    row_hashes=[digest(encode(row)) for row in rows],
                                    draft_at=104, received_at=105, wait_s=20))
        self.record(rows)
        data = queue.summary(126)
        self.assertEqual((data['decisions'], data['pending']), (1, 0))
        (self.docs / 'check.md').write_text('modified')
        self.assertEqual(queue.summary(127)['pending'], 1)

    def test_legacy_failed_audit_reassignment_counts_only_as_registration(self):
        rows = self.signed(final=False)
        rows[-1].update(audit_state='failed', audit=None)
        self.report['calls'][-1].update(state='failed')
        self.assertEqual(queue.summary(125)['pending'], 0)
        self.record(rows, 'replace')
        data = queue.summary(126)
        self.assertEqual((data['decisions'], data['pending']), (1, 0))

    def test_first_step_failed_audit_can_only_be_replaced_with_whole_chain_evidence(self):
        rows = self.signed((8,), end=1)
        rows[0].update(audit_state='failed', audit=None)
        self.report['calls'][-1].update(state='failed')
        item, = queue.summary(125)['items']
        self.assertEqual(item, dict(id='lane-0', state='replace_only', indices=list(range(1, 9)),
                                    terminal_index=1, receipt_hash=digest(encode(rows)),
                                    row_hashes=[digest(encode(r)) for r in rows],
                                    draft_at=102, received_at=103, wait_s=22))
        self.record(rows, 'refuted', terminal=0)
        self.assertEqual(queue.summary(126)['items'][0]['state'], 'replace_only')
        self.record(rows, 'replace')  # A skipped row cannot identify the failed audit.
        self.assertEqual(queue.summary(126)['pending'], 1)
        self.record(rows, 'replace', terminal=0)
        result = queue.summary(126)
        self.assertEqual((result['pending'], result['decisions']), (0, 1))

    def test_last_step_failure_is_distinct_from_a_successful_lane_in_pool(self):
        rows = self.signed((4, 8))
        rows[-1].update(audit_state='failed', audit=None)
        self.report['calls'][-1].update(state='failed')
        pending = queue.pool_summary(125)
        self.assertEqual(pending['pending'], 2)
        failed, reviewed = pending['items']
        self.assertEqual((failed['state'], failed['terminal_index'], failed['received_at']),
                         ('replace_only', 12, 97))
        self.assertEqual(failed['receipt_hash'], digest(encode(rows[4:])))
        self.assertEqual((reviewed['state'], reviewed['terminal_index']), ('pending', 4))
        self.assertNotIn('private', str(pending))
        self.assertNotIn('未披露', str(pending))

    def test_failure_requires_matching_settled_calls_and_an_authentic_early_stop(self):
        rows = self.signed(end=2)
        rows[1].update(audit_state='failed', audit=None)
        calls = self.report['calls']
        calls[-1]['state'] = 'failed'
        self.assertEqual(queue.summary(125)['items'][0]['state'], 'replace_only')
        for change in (dict(state='success'), dict(state='inflight'), dict(state='held'),
                       dict(id='wrong'), dict(stage='invalid'), dict(end=None), dict(end=150), dict(end=103)):
            with self.subTest(change=change), patch.dict(calls[-1], change):
                self.assertIsNone(queue.summary(125)['pending'])
        with patch.dict(calls[-2], state='failed'):
            self.assertEqual(queue.summary(125)['state'], 'unknown')
        with patch.dict(self.report, calls=calls[:-1]):
            self.assertEqual(queue.summary(125)['state'], 'unknown')
        for pos, change in ((0, dict(draft=None)), (1, dict(draft=answer('未完结'))),
                            (1, dict(audit=answer())), (2, dict(draft_state='unsent'))):
            with self.subTest(pos=pos, change=change), patch.dict(rows[pos], **change):
                self.assertEqual(queue.summary(125)['pending'], 0)

    def test_missing_prefix_or_terminal_receipt_never_queues(self):
        rows = self.signed()
        self.assertEqual(queue.summary(125)['pending'], 1)
        for pos, state in ((0, 'failed'), (1, 'success'), (3, 'inflight'), (3, 'held'),
                           (3, 'inadmissible'), (3, 'deferred'), (3, 'rejected'), (3, 'unsent')):
            with self.subTest(state=state), patch.dict(rows[pos], audit_state=state, audit=None):
                self.assertEqual(queue.summary(125)['pending'], 0)

    def test_uncertain_evidence_never_reports_an_empty_queue(self):
        self.signed()
        for change in (dict(end=200), dict(end=105), dict(stage='invalid'), dict(state='failed')):
            with self.subTest(change=change), patch.dict(self.report['calls'][-1], change):
                self.assertIsNone(queue.summary(125)['pending'])
        with patch.dict(self.report, independent=False):
            self.assertEqual(queue.summary(125)['state'], 'unknown')
        self.select.side_effect = [self.pointer, None]
        self.assertIsNone(queue.summary(125)['pending'])
        self.select.side_effect = None
        self.window.write_bytes(self.window.read_bytes() + b' ')
        self.assertIsNone(queue.summary(125)['pending'])

    def test_once_and_watch_only_emit_changes(self):
        rows = self.signed()
        with patch.dict(rows[-1], audit=None, audit_state='inflight'):
            empty = queue.summary(118)
        first = queue.summary(120)
        later = queue.summary(122)
        self.record(rows)
        decided = queue.summary(124)
        for argv in ([], ['--once']):
            with patch.object(queue, 'summary', return_value=first), patch('builtins.print') as output:
                self.assertEqual(queue.main(argv), 0)
                self.assertEqual(output.call_count, 1)
                self.assertEqual(json.loads(output.call_args.args[0]), first)
        changes = [empty, first, later, decided, KeyboardInterrupt]
        with patch.object(queue, 'summary', side_effect=changes), \
                patch.object(queue.time, 'sleep') as sleep, patch('builtins.print') as output:
            with self.assertRaises(KeyboardInterrupt):
                queue.main(['--watch', '2'])
            self.assertEqual([json.loads(c.args[0]) for c in output.call_args_list], [empty, first, decided])
            self.assertTrue(all(c.kwargs['flush'] for c in output.call_args_list))
            self.assertEqual([c.args for c in sleep.call_args_list], [(2,)] * 4)
        for value in ('0', '-1', 'nan', 'inf'):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                queue.main(['--watch', value])

    def pool_fixtures(self):
        self.signed()
        first, = queue.agenda.REGISTERED
        old = self.loader.return_value
        old[0]['state'] = 'done'
        self.signed(end=2, name=NAME + '-second', grant='b' * 64)
        second, = queue.agenda.REGISTERED
        new = self.loader.return_value
        second_pointer = self.pointer.with_name(second.pointer)
        self.loader.side_effect = lambda pointer, now: {self.pointer: old, second_pointer: new}[pointer]
        self.enterContext(patch.object(queue.agenda, 'REGISTERED', (first, second)))
        return first, second, second_pointer

    def test_pool_keeps_completed_earlier_window_and_separates_same_lane_id(self):
        first, second, pointer = self.pool_fixtures()
        self.assertEqual(queue.pool_summary(125)['pending'], 1)
        pointer.write_bytes(encode('b' * 64))
        data = queue.pool_summary(125)
        self.assertEqual([w['window'] for w in data['windows']], [first.name, second.name])
        self.assertEqual([(item['window'], item['id']) for item in data['items']],
                         [(second.name, 'lane-0'), (first.name, 'lane-0')])
        self.assertEqual(data['pending'], 2)
        self.assertNotIn('private', str(data))
        self.select.assert_not_called()
        pointer.write_bytes(encode('bad'))
        uncertain = queue.pool_summary(125)
        self.assertIsNone(uncertain['pending'])
        self.assertEqual([item['window'] for item in uncertain['items']], [first.name])
        self.assertEqual(uncertain['windows'][-1]['state'], 'unknown')

    def test_pool_omits_legacy_windows(self):
        self.signed(final=False)
        self.assertEqual(queue.pool_summary(125)['windows'], [])
        self.loader.assert_not_called()

    def test_watch_updates_its_registry_then_follows_new_signature(self):
        first, second, pointer = self.pool_fixtures()
        queue.agenda.REGISTERED = (first,)
        waiting, = queue.agenda.REGISTRY.glob(f'*-{second.manifest}.json')
        held = waiting.rename(self.docs / 'waiting')

        def admit():
            held.rename(queue.agenda.REGISTRY / f'000002-{second.manifest}.json')

        def refresh():
            queue.agenda.REGISTERED = (first, second)

        events = iter((admit, lambda: pointer.write_bytes(encode('b' * 64)), lambda: None))

        def advance(_):
            next(events)()

        with patch.object(queue, '_refresh', side_effect=refresh) as reload_views, \
                patch.object(queue.time, 'sleep', side_effect=advance), patch('builtins.print') as output:
            with self.assertRaises(StopIteration):
                queue.main(['--watch', '2', '--pool'])
        reload_views.assert_called_once_with()
        self.assertEqual([json.loads(c.args[0])['pending'] for c in output.call_args_list], [1, 2])
