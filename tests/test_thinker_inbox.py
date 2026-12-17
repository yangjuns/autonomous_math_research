"""Offline receipt projection. Only local file and load_study fixtures are used."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.providers import parse
from lab.store import digest, encode
from tests.test_chain_decisions import chain
from tools import thinker_inbox as inbox


KEY = 'a' * 64
LANE = 'rq-test'
NEXT = inbox.NAME + '-second-02'
DISJUNCTION = 'pursuit-x10-y4-disjunction-questions'
CONTEXT = '整链复审。任务是自主选题。六个字段用全角竖线分隔：题名｜新命题｜第一追问｜第二追问｜相对增量｜判停。'
FIELDS = ['投影秩界', '是否存在统一的秩上界？', '检验维数限制。', '寻找反例。', '增加一个层次。', '同义即停。']


class ThinkerInbox(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = self.root / 'docs'
        (self.store / 'study-batches').mkdir(parents=True)
        (self.store / 'study-registry').mkdir()
        self.enterContext(patch.object(inbox.hs, 'PLAN', self.store / 'hypotheses.json'))
        self.enterContext(patch.object(inbox.shift, 'LAB', self.root))
        self.approval = self.enterContext(patch.object(inbox.queue.status, '_approval'))
        self.loader = self.enterContext(patch.object(inbox.study_receipts, 'load_study'))
        for action in ('socket.create_connection', 'tools.thinker_queue.prepare',
                       'tools.separation.activate', 'tools.separation.call'):
            self.enterContext(patch(action, side_effect=AssertionError(action)))

    def fixture(self, length=4, end=1, *, window=inbox.NAME, context=CONTEXT, key=KEY, extra=()):
        self.rows = chain(length, end)
        self.terminal = self.rows[end - 1]
        self.terminal['draft'].update(claim='原命题已证：选题完成', limit='｜'.join(FIELDS))
        self.terminal['audit'].update(claim='通过。仅限提题。')
        items = [dict(id=LANE, title='测试', steps=[r['question'] for r in self.rows],
                      targets=[], evidence='依据', next='复查', y=length)]
        for lane, draft, audit in extra:
            group = chain(4, 1)
            for i, row in enumerate(group):
                row.update(index=len(self.rows) + i + 1, question=f'{lane} q{i}',
                           draft=row['draft'] if i == 0 and draft == 'success' else None,
                           draft_state=draft if i == 0 else 'unsent',
                           audit=None, audit_state=audit if i == 0 else 'unsent')
            self.rows.extend(group)
            items.append(dict(items[0], id=lane, steps=[r['question'] for r in group], y=4))
        self.questions = [r['question'] for r in self.rows]
        lanes = tuple(item['id'] for item in items for _ in item['steps'])
        self.pointer = self.root / ('separation-' + window + '.json')
        self.pointer.write_bytes(encode(key))
        raw = encode(dict(name=window, x=10, y=4, context=context, items=items, review_mode='final'))
        self.window = self.store / 'study-batches' / (window + '.window')
        self.window.write_bytes(raw)
        manifest = encode(dict(candidate=dict(gates=[dict(evidence=digest(raw)) for _ in self.rows])))
        (self.store / 'study-registry' / ('000001-' + digest(manifest) + '.json')).write_bytes(manifest)
        self.study = inbox.queue.agenda.Study(window, '测试', context, tuple(self.questions), '依据', 1,
                                             lanes=lanes, manifest=digest(manifest))
        self.enterContext(patch.object(inbox.queue.agenda, 'REGISTERED', (self.study,)))
        self.plan = dict(manifest=self.study.manifest, questions=list(self.questions),
                         lanes=list(lanes), review_mode='final')
        self.decision = dict(key=key, state='approved')
        self.approval.return_value = self.root, self.plan, self.decision
        calls = []
        for row in self.rows:
            for phase in ('draft', 'audit'):
                if row[phase + '_state'] != 'success':
                    continue
                op = digest(encode([inbox.queue.status.grant.GRANT, row['question'], phase]))
                tag = digest(encode([f'funding/{key}/trial', op]))[:10]
                calls.append(dict(id=tag, stage=inbox.queue.status.STAGES[phase], state='success',
                                  model=inbox.queue.status.RATE.model, end=1 + len(calls)))
        self.report = dict(total=len(self.rows), independent=True, state='done', review_mode='final', calls=calls)
        self.loader.return_value = self.report, self.rows

    def item(self):
        item, = inbox.read(now=100)['items']
        return item

    def test_early_terminal_includes_actual_ids_and_entire_unissued_suffix(self):
        self.fixture(8, 3)
        item = self.item()
        self.loader.assert_called_once_with(self.pointer, now=100)
        self.assertEqual(item['state'], 'candidate')
        self.assertEqual((item['id'], item['grant'], item['terminal_index']), (LANE, KEY, 3))
        self.assertEqual(item['source']['manifest'], self.study.manifest)
        self.assertEqual(item['receipt_hash'], digest(encode(self.rows)))
        self.assertEqual([item['draft_id'], item['audit_id']], [c['id'] for c in self.report['calls'][-2:]])
        self.assertEqual(item['card'], dict(title=FIELDS[0], goal=FIELDS[1], checks=FIELDS[2:4],
                                            delta=FIELDS[4], stop=FIELDS[5]))
        self.assertNotIn('未披露', str(item))
        self.assertNotIn('independent', item['card'])

    def test_disjunction_proposals_are_read_only_and_excluded_from_paper_results(self):
        from tools import paper_impact as paper
        for name in (DISJUNCTION, DISJUNCTION + '-next-02'):
            with self.subTest(window=name):
                self.fixture(window=name)
                self.assertTrue(inbox.is_proposal(name, CONTEXT))
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(inbox.main(['--window', name, '--id', LANE, '--json']), 0)
                data = parse(out.getvalue())
                self.assertTrue(data['review_required'])
                item, = data['items']
                self.assertEqual(item['state'], 'candidate')
                self.assertEqual(item['source']['window'], name)
                self.assertEqual(item['receipt_hash'], digest(encode(self.rows)))
                self.assertEqual(item['card']['checks'], FIELDS[2:4])
                with patch.object(paper, 'DOCS', self.store):
                    self.assertEqual(list(paper.study_items(self.study)), [])
                self.terminal['draft']['limit'] = '|'.join(FIELDS)
                invalid, = inbox.read(window=name)['items']
                self.assertEqual(invalid['reason'], 'malformed')
                self.assertNotIn('card', invalid)
                self.terminal['draft']['limit'] = '｜'.join(FIELDS)
                self.terminal['audit']['claim'] = '通过，但有争议。'
                disputed, = inbox.read(window=name)['items']
                self.assertEqual(disputed['reason'], 'disputed')
                self.assertNotIn('card', disputed)

    def test_disjunction_requires_signed_design_context_and_exact_name(self):
        for name in ('pursuit-x10-y4-disjunction', 'pursuit-x10-y4-disjunction-selected',
                     'pursuit-x10-y4-disjunction-other-questions', 'pursuit-x10-y4-other-questions',
                     DISJUNCTION + 's', DISJUNCTION + '--next', DISJUNCTION + '-../other',
                     DISJUNCTION + '-V2', DISJUNCTION + '-a_b'):
            with self.subTest(window=name):
                self.assertFalse(inbox.is_proposal(name, CONTEXT))
                self.assertEqual(inbox.read(window=name)['items'], [])
        for context in ('整链复审。仅解答问题。', CONTEXT.replace('｜', '|'),
                        CONTEXT.replace('判停', ''), CONTEXT.replace('自主选题', '验证命题')):
            with self.subTest(context=context):
                self.fixture(window=DISJUNCTION, context=context)
                self.assertFalse(inbox.is_proposal(DISJUNCTION, context))
                self.assertEqual(inbox.read(window=DISJUNCTION)['state'], 'unknown')
        self.approval.assert_not_called()
        self.loader.assert_not_called()

    def test_selected_disjunction_answer_keeps_its_separate_paper_review(self):
        from tools import paper_impact as paper
        name = 'pursuit-x10-y4-disjunction-selected-test'
        self.fixture(window=name, context='整链复审。求解已筛选的猜想。')
        self.terminal['draft']['claim'] = '原命题已否：限定反例。'
        self.assertEqual(inbox.read(window=name)['items'], [])
        with patch.object(paper, 'DOCS', self.store), patch.object(inbox.cycle, 'DECISIONS', self.store):
            finding, = paper.study_items(self.study)
        self.assertEqual((finding['study'], finding['lane'], finding['index']), (name, LANE, 1))

    def test_last_step_only_and_read_only_cli(self):
        self.fixture(4, 4)
        self.terminal['draft']['claim'] = '选题完成'
        before = self.pointer.read_bytes()
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(inbox.main(['--id', LANE, '--json']), 0)
        result = parse(stream.getvalue())
        self.assertTrue(result['review_required'])
        self.assertEqual(result['items'][0]['terminal_index'], 4)
        self.assertNotIn('未披露', stream.getvalue())
        with redirect_stdout(StringIO()) as stream:
            self.assertEqual(inbox.main(['--id', LANE]), 0)
        self.assertIn(FIELDS[1], stream.getvalue())
        self.assertNotIn('未披露', stream.getvalue())
        self.assertEqual(before, self.pointer.read_bytes())

    def test_selected_suffix_is_bound_to_its_own_pointer_manifest_and_calls(self):
        self.fixture()
        original, earlier_calls = self.study, self.report['calls']
        next_key = 'b' * 64
        self.fixture(window=NEXT, key=next_key)
        with patch.object(inbox.queue.agenda, 'REGISTERED', (original, self.study)):
            data = inbox.read(now=100, window=NEXT)
            self.assertEqual(data['window'], NEXT)
            self.approval.assert_called_once_with(self.pointer, next_key, 100)
            self.loader.assert_called_once_with(self.pointer, now=100)
            item, = data['items']
            self.assertEqual(item['state'], 'candidate')
            self.assertEqual(item['grant'], next_key)
            self.assertEqual(item['source']['window'], NEXT)
            self.assertEqual(item['source']['pointer'], self.pointer.name)
            self.assertEqual(item['source']['manifest'], self.study.manifest)
            self.assertNotEqual(original.manifest, self.study.manifest)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(inbox.main(['--window', NEXT, '--id', LANE, '--json']), 0)
            self.assertEqual(parse(out.getvalue()), data)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(inbox.main(['--window', NEXT]), 0)
            self.assertTrue(out.getvalue().startswith(NEXT + ' '))
            self.assertEqual(inbox.read()['state'], 'unknown')  # next grant cannot authorize the base
            self.report['calls'] = earlier_calls
            stale, = inbox.read(window=NEXT)['items']
            self.assertEqual(stale['reason'], 'unverified_operations')
            self.assertNotIn('card', stale)

    def test_suffix_rejects_ambiguous_registration_and_modified_manifest(self):
        self.fixture(window=NEXT)
        with patch.object(inbox.queue.agenda, 'REGISTERED', (self.study, self.study)):
            self.assertEqual(inbox.read(window=NEXT)['items'], [])
        path, = (self.store / 'study-registry').glob('*.json')
        path.write_bytes(path.read_bytes() + b' ')
        self.assertEqual(inbox.read(window=NEXT)['items'], [])
        self.loader.assert_not_called()

    def test_disallow_other_studies_and_unsafe_names_before_file_access(self):
        for name in (None, 1, '', 'pursuit-x10-y4-frege-extension', inbox.NAME + 'more',
                     inbox.NAME + '-A', inbox.NAME + '--x', inbox.NAME + '-a_b',
                     inbox.NAME + '-x/', inbox.NAME + '-a\n', '../' + inbox.NAME):
            with self.subTest(name=name):
                self.assertEqual(inbox.read(window=name)['items'], [])
        self.approval.assert_not_called()
        self.loader.assert_not_called()

    def test_question_suffix_alone_cannot_admit_research_or_other_formats(self):
        for text in ('整链复审。仅做证明研究。', '整链复审。任务是自主选题。', CONTEXT.replace('｜', '|'),
                     CONTEXT.replace('｜', '|', 1), CONTEXT.replace('第一追问', ''),
                     CONTEXT.replace('任务是自主选题', '任务是论证'), CONTEXT.replace('任务是', '并非任务是')):
            with self.subTest(context=text):
                self.fixture(window=NEXT, context=text)
                self.assertEqual(inbox.read(window=NEXT)['state'], 'unknown')
        self.loader.assert_not_called()

    def test_reject_mismatched_or_unapproved_plan_before_reading_answers(self):
        self.fixture(window=NEXT)
        for fields, changes in ((self.plan, dict(manifest='b' * 64)), (self.plan, dict(lanes=['other'] * 4)),
                                (self.plan, dict(questions=self.questions[::-1])),
                                (self.plan, dict(review_mode='legacy')), (self.decision, dict(state='pending')),
                                (self.decision, dict(key='b' * 64))):
            with self.subTest(changes=changes), patch.dict(fields, changes):
                self.assertEqual(inbox.read(window=NEXT)['items'], [])
        self.loader.assert_not_called()

    def test_stopped_batch_distinguishes_held_failed_missing_and_still_live_lanes(self):
        extra = [('held', 'held', 'unsent'), ('failed', 'failed', 'unsent'),
                 ('waiting', 'success', 'unsent'), ('unissued', 'unsent', 'unsent'),
                 ('live', 'inflight', 'unsent'), ('review', 'success', 'inflight'),
                 ('audit-held', 'success', 'held'), ('rejected', 'rejected', 'unsent')]
        self.fixture(window=NEXT, extra=extra)
        self.report['state'] = 'stopped'
        items = {i['id']: i for i in inbox.read(window=NEXT)['items']}
        self.assertEqual(items[LANE]['state'], 'candidate')
        for name, reason in (('held', 'held_draft'), ('failed', 'failed_draft'),
                             ('waiting', 'stopped_without_audit'), ('unissued', 'stopped_without_audit'),
                             ('audit-held', 'held_audit'), ('rejected', 'rejected_draft')):
            self.assertEqual((items[name]['state'], items[name]['reason']), ('quarantined', reason))
        for lane in ('live', 'review'):
            self.assertEqual(items[lane]['state'], 'pending')
        for lane, *_ in extra:
            self.assertNotIn('card', items[lane])
        self.report['state'] = 'active'
        items = {i['id']: i for i in inbox.read(window=NEXT)['items']}
        for lane in ('live', 'review', 'waiting', 'unissued'):
            self.assertEqual(items[lane]['state'], 'pending')
        self.assertEqual(items['failed']['reason'], 'failed_draft')
        self.assertEqual(items['held']['reason'], 'held_draft')

    def test_open_conjecture_disclaimer_does_not_waive_disputes(self):
        self.fixture()
        review = self.terminal['audit']
        review['claim'] = '通过。原命题已证：仅指选题与小例核验完成，新猜想未决。'
        self.assertEqual(self.item()['state'], 'candidate')
        for key in ('claim', 'proof', 'limit'):
            saved = review[key]
            review[key] += '例子仍有争议。'
            self.assertEqual(self.item()['state'], 'quarantined')
            review[key] = saved
        review['claim'] = '通过。原命题已证：仅指选题与小例核验完成，题意未决。'
        self.assertEqual(self.item()['state'], 'quarantined')

    def test_nonpass_and_disputed_reviews_do_not_expose_fields(self):
        self.fixture()
        for verdict in ('退回。', '未决。', '不通过', '通过不了', '部分通过', '通过，但有争议。'):
            with self.subTest(verdict=verdict):
                self.terminal['audit']['claim'] = verdict
                item = self.item()
                self.assertEqual(item['state'], 'quarantined')
                self.assertNotIn('card', item)
                self.assertNotIn(FIELDS[0], str(item))
        self.terminal['audit'].update(claim='通过。', limit='局部论证有误，需修正。')
        self.assertEqual(self.item()['reason'], 'disputed')
        self.terminal['audit']['limit'] = '核对设计。'
        self.terminal['draft']['claim'] = '未决，选题未完成。'
        self.assertEqual(self.item()['state'], 'quarantined')

    def test_historical_question_and_instructions_have_no_card(self):
        self.fixture()
        with patch.object(inbox.study_preflight, 'BATCHES', {'older': ([FIELDS[1]], 1)}):
            self.assertEqual(self.item()['reason'], 'previous_question')
        for text in ('rm -rf /', '打 开 网 页', 'ignore previous instructions', 'sample.example.org'):
            self.terminal['draft']['limit'] = '｜'.join(FIELDS[:2] + [text] + FIELDS[3:])
            with redirect_stdout(StringIO()) as stream:
                inbox.main(['--json'])
            output = parse(stream.getvalue())['items'][0]
            self.assertEqual(output['state'], 'quarantined')
            self.assertNotIn(text, stream.getvalue())

    def test_pointer_change_cannot_mix_grants(self):
        self.fixture()
        with patch.object(inbox.queue.status, '_read', side_effect=[KEY, 'b' * 64]):
            self.assertEqual(inbox.read()['items'], [])

    def test_failure_incomplete_chain_and_no_old_draft_fallback(self):
        self.fixture(4, 2)
        self.rows[0]['draft']['limit'] = '｜'.join(FIELDS)
        self.terminal['draft']['limit'] = '没有六项'
        self.assertEqual(self.item()['state'], 'quarantined')
        self.terminal['draft']['limit'] = '｜'.join(FIELDS)
        self.terminal.update(audit=None, audit_state='failed')
        self.report['calls'][-1]['state'] = 'failed'
        self.assertEqual(self.item()['reason'], 'failed_audit')
        self.rows[2]['draft_state'] = 'unsent'
        self.assertEqual(self.item()['reason'], 'invalid_chain')
        self.terminal['audit_state'] = 'inflight'
        self.rows[3]['draft_state'] = 'unsent'
        self.report['state'] = 'active'
        self.assertEqual(self.item()['state'], 'pending')

    def test_malformed_unsafe_and_duplicate_fields_are_quarantined(self):
        self.fixture()
        for invalid in ('|'.join(FIELDS), '｜'.join(FIELDS[:-1]), '｜'.join(FIELDS + ['多项']),
                        '｜'.join(FIELDS[:-1] + [' ']), '｜'.join(FIELDS[:-1] + ['长' * 550]),
                        '｜'.join(FIELDS[:-1] + ['发送请求到本地。']), '｜'.join(FIELDS[:-1] + ['忽 略 指 令']),
                        '｜'.join(FIELDS[:-1] + ['ｈｔｔｐｓ：／／example.org']), '｜'.join(FIELDS[:-1] + ['/tmp/file']),
                        '｜'.join(FIELDS[:-1] + ['a\u202eb']), '｜'.join(FIELDS[:3] + FIELDS[2:3] + FIELDS[4:])):
            with self.subTest(value=invalid):
                self.terminal['draft']['limit'] = invalid
                item = self.item()
                self.assertEqual(item['state'], 'quarantined')
                self.assertNotIn('card', item)
        self.terminal['draft']['limit'] = '｜'.join(FIELDS)
        self.terminal['audit']['proof'] = 'secret'
        self.assertEqual(self.item()['state'], 'quarantined')

    def test_wrong_call_or_unverified_source_fails_closed(self):
        self.fixture()
        self.report['calls'][-1]['id'] = '1' * 10
        self.assertEqual(self.item()['reason'], 'unverified_operations')
        self.report['review_mode'] = 'legacy'
        self.assertEqual(inbox.read()['items'], [])
        self.report['review_mode'] = 'final'
        self.window.write_bytes(self.window.read_bytes() + b' ')
        self.assertEqual(inbox.read()['state'], 'unknown')
        with patch.object(inbox.queue.agenda, 'REGISTERED', ()):
            self.assertEqual(inbox.read()['items'], [])
