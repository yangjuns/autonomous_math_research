"""Exercise card assembly and local preparation in a temporary project."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import (hypothesis_plan, hypothesis_status, separation_agenda, study_preflight,
                   theorem_library, thinker_cards as cards, thinker_queue)


def card(rank, depth=4, independent=True):
    return dict(id=f'test-{rank}', rank=rank, thinker=f'reviewer-{rank}', independent=independent,
                reason=f'priority {rank}', title=f'条件 {rank}', basis='scope.md',
                baseline='已核正文第二节。', delta=f'核对条件 {rank}。', stop='条件相同即停。',
                goal=f'检验限定假设 {rank} 的量词。',
                checks=[f'复核条件 {rank} 的第 {i} 项。' for i in range(1, depth-1)],
                targets=['Demo.two', 'Demo.one'], references=['https://example.org/checked'])


class ThinkerCards(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = root / 'docs'
        (self.docs / 'study-batches').mkdir(parents=True)
        (self.docs / 'candidates').mkdir()
        (self.docs / 'scope.md').write_text('限定条件已经独立核对。')
        self.write('hypothesis-policy', dict(x=10, y=4, deep_y=8, review_mode='final'))
        self.write('knowledge-sources', [
            dict(url='https://example.org/checked', reviewed=True, scope='限定范围'),
            dict(url='https://example.org/open', reviewed=False, scope='未核对')])
        active = self.write('hypotheses', dict(name=separation_agenda.CURRENT.name))
        self.enterContext(patch.object(hypothesis_status, 'PLAN', active))
        self.enterContext(patch.object(hypothesis_plan, 'DOCS', self.docs))
        self.enterContext(patch.object(study_preflight, 'ROOT', root))
        self.enterContext(patch.object(shift, 'LAB', root / '.lab'))
        self.enterContext(patch('tools.billing_review.candidate_notice', return_value=None))
        lib = dict(version='v-test', state='ready', entries=[
            dict(targets=['Demo.one'], sha256='a'*64), dict(targets=['Demo.two'], sha256='b'*64)])
        self.library = self.enterContext(patch.object(theorem_library, 'read', return_value=lib))
        for function in ('tools.separation.activate', 'tools.separation.call', 'socket.create_connection'):
            self.enterContext(patch(function, side_effect=AssertionError(function)))
        self.header = dict(name='pursuit-x10-y4-frege-cards', context='离线核对 JSON。', rationale='条件检查。')

    def write(self, name, data):
        path = self.docs / f'{name}.json'
        path.write_bytes(encode(data))
        return path

    def test_signed_proposal_requires_original_review_and_separate_ranking(self):
        from tools import hypothesis_verdict as verdict, thinker_inbox as inbox
        candidate = card(1)
        decision = dict(window=inbox.NAME, id='rq-one', action='continue', owner='assessor',
                        reviewer='audit1', finding='限于选题', next='检验猜想', receipt_hash='f'*64,
                        review='scope.md')
        evidence = self.docs / 'scope.md'
        evidence.write_text('audit1 ' + decision['receipt_hash'])
        decision['audit_hash'] = digest(evidence.read_bytes())
        self.enterContext(patch.multiple(verdict.cycle, ROOT=self.docs, DECISIONS=self.docs))
        info = dict(receipt_hash=decision['receipt_hash'], replace_only=False)
        self.enterContext(patch.object(verdict, '_lane', return_value=(info, {}, ['原问题'], [])))
        fields = ('goal', 'title', 'checks', 'delta', 'stop')
        item = dict(id='rq-one', receipt_hash=decision['receipt_hash'], state='candidate',
                    draft_id='123456789a', card={k:candidate[k] for k in fields})
        self.enterContext(patch.object(inbox, 'read', return_value=dict(items=[item])))
        pick = {k:v for k,v in candidate.items() if k not in (*fields, 'thinker', 'basis')}

        def resolve(action='continue', *, window=inbox.NAME, destination=None, **extra):
            raw = encode(dict(decision, window=window, action=action))
            sha = digest(raw)
            (self.docs / (window + '-' + sha + '.json')).write_bytes(raw)
            origin = dict(window=window, lane='rq-one', decision_sha256=sha)
            return cards.build(dict(self.header, name=destination or self.header['name'],
                                    cards=[dict(pick, origin=origin, **extra)]))

        self.assertEqual(resolve()['ranking'][0]['thinker'], item['draft_id'])
        source = resolve(window='pursuit-x10-y4-disjunction-questions-2',
                         destination='pursuit-x10-y4-disjunction-selected-2')
        inbox.read.assert_called_with(window='pursuit-x10-y4-disjunction-questions-2')
        self.assertEqual(source['items'][0]['impact']['program'], 'disjunction')
        self.assertEqual(source['items'][0]['steps'][:-1], [candidate['goal'], *candidate['checks']])
        self.assertEqual(source['ranking'][0]['thinker'], item['draft_id'])
        for change in (dict(action='replace'), dict(goal='override'), dict(independent=False)):
            with self.assertRaises(ValueError):
                resolve(**change)
        evidence.write_text('changed')
        with self.assertRaises(ValueError):
            resolve()
        item['state'] = 'quarantined'
        with self.assertRaisesRegex(ValueError, 'unreviewed'):
            resolve()

    def test_cross_program_origin_fails_before_reading_the_proposal(self):
        with patch.object(cards.thinker_inbox, 'read') as read:
            for source, target in (('frege', 'disjunction'), ('disjunction', 'frege')):
                with self.subTest(source=source, target=target):
                    origin = dict(window=f'pursuit-x10-y4-{source}-questions-{target}',
                                  lane='rq-one', decision_sha256='a' * 64)
                    pick = {k: v for k, v in card(1).items() if k in (
                        'id', 'rank', 'reason', 'independent', 'baseline', 'targets', 'references')}
                    spec = dict(self.header, name=f'pursuit-x10-y4-{target}-selected',
                                cards=[dict(pick, origin=origin)])
                    with self.assertRaisesRegex(ValueError, 'wrong_origin_program'):
                        cards.build(spec)
            read.assert_not_called()

    # Exercise both base names independently of windows already in the live registry.
    @patch.object(separation_agenda, 'STUDIES', ())
    def test_program_follows_the_exact_window_and_cannot_be_overridden(self):
        for program in ('frege', 'disjunction'):
            for suffix in ('', '-selected-part-2', '-questions', '-questions-next-02'):
                name = 'pursuit-x10-y4-' + program + suffix
                context = ('任务是自主选题。题名｜命题｜检验一｜检验二｜增量｜判停。'
                           if suffix.startswith('-questions') else self.header['context'])
                with self.subTest(window=name):
                    source = cards.build(dict(self.header, name=name, context=context,
                                              cards=[card(2), card(1, 8)]))
                    window = thinker_queue.shortlist(source)
                    self.assertEqual([row['impact']['program'] for row in window['items']],
                                     [program, program])
                    self.assertEqual([row['y'] for row in window['items']], [8, 4])
                    self.assertEqual(cards.thinker_inbox.is_proposal(name, window['context']),
                                     suffix.startswith('-questions'))
        for name in ('pursuit-x10-y4-alt', 'pursuit-x10-y4-disjunctions',
                     'pursuit-x10-y4-disjunction-', 'pursuit-x10-y4-disjunction--test',
                     'pursuit-x10-y4-disjunction-A', 'pursuit-x10-y4-disjunction-x_y',
                     'pursuit-x9-y4-disjunction', 'pursuit-x10-y8-disjunction'):
            with self.subTest(window=name), self.assertRaisesRegex(ValueError, 'wrong_scope'):
                cards.build(dict(self.header, name=name, cards=[card(1)]))
        with self.assertRaisesRegex(ValueError, 'invalid_card'):
            cards.build(dict(self.header, name='pursuit-x10-y4-disjunction',
                             cards=[dict(card(1), program='frege')]))

    def test_source_preserves_supplied_priority_and_verified_target_order(self):
        spec = dict(self.header, cards=[card(4), card(11), card(2, independent=False), card(1, 8)])
        original = deepcopy(spec)
        source = cards.build(spec)
        self.assertEqual(spec, original)
        self.library.assert_called_once_with(current=True)
        self.assertEqual(source['version'], 'v-test')
        self.assertEqual([x['rank'] for x in source['ranking']], [4, 11, 2, 1])
        self.assertEqual([x['id'] for x in source['items']], [c['id'] for c in spec['cards']])
        item = source['items'][0]
        self.assertEqual(item['source_hashes'], ['b'*64, 'a'*64])
        self.assertEqual(item['impact'], dict(program='frege', baseline='已核正文第二节。',
                                              delta='核对条件 4。', kill='条件相同即停。'))
        self.assertEqual((item['parent'], item['evidence'], item['next']),
                         ('proof-front', '已核正文第二节。核对条件 4。', '核对条件 4。'))
        self.assertEqual(item['steps'][:-1], [card(4)['goal'], *card(4)['checks']])
        self.assertIn(item['title'], item['steps'][-1])
        window = thinker_queue.shortlist(source)
        self.assertEqual([(i['id'], i['y']) for i in window['items']], [('test-1', 8), ('test-4', 4)])
        self.assertEqual(window['review_mode'], 'final')
        self.assertEqual(window['context'], '整链复审。' + spec['context'])
        self.assertEqual(window['pool_sha256'], digest(encode(source)))

    def test_fragments_default_to_preview_then_explicit_digest_prepares_only(self):
        paths = [self.write('header', self.header), self.write('a', card(2)),
                 self.write('b', [card(1, 8)]), self.write('c', dict(self.header, cards=[card(3)]))]
        args = list(map(str, paths))
        pending = self.docs / 'hypothesis-next.json'
        active = hypothesis_status.PLAN.read_bytes()
        with redirect_stdout(StringIO()) as stream:
            cards.main(args)
        preview = parse(stream.getvalue())
        self.assertEqual(preview['selected'], ['test-1', 'test-2', 'test-3'])
        self.assertEqual((preview['questions'], preview['max_calls']), (16, 19))
        self.assertNotIn('核对条件', str(preview))
        self.assertFalse(pending.exists())
        self.assertFalse(list((self.docs / 'candidates').iterdir()))
        prepare = args + ['--prepare', preview['window_sha256']]
        self.write('a', dict(card(2), reason='changed'))
        with patch.object(thinker_queue, 'prepare') as submit, redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cards.main(prepare)
        submit.assert_not_called()
        self.assertFalse(pending.exists())
        self.write('a', card(2))
        with redirect_stdout(StringIO()) as stream:
            cards.main(prepare)
        report = parse(stream.getvalue())
        self.assertEqual((report['questions'], report['max_calls']), (16, 19))
        self.assertTrue(report['preflight_only'])
        self.assertEqual(hypothesis_status.PLAN.read_bytes(), active)
        self.assertEqual(digest(pending.read_bytes()), preview['window_sha256'])
        thinker_queue.verify_selection(parse(pending.read_bytes()), self.docs / 'study-batches')

    def test_normalized_duplicates_and_previous_questions_are_rejected(self):
        for text in ('检验限定假设 1 的量词！', card(1)['checks'][0],
                     separation_agenda.CURRENT.questions[0]):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'question'):
                cards.build(dict(self.header, cards=[card(1), dict(card(2), goal=text)]))

    def test_bad_evidence_ranking_and_depth_fail_closed(self):
        for edit in (dict(rank=2), dict(id='test-2'), dict(independent=1),
                     dict(checks=['only one']), dict(checks=['a', 'b', 'c']),
                     dict(targets=['Missing.name']), dict(targets=[]), dict(basis='../scope.md'),
                     dict(references=['https://example.org/open']), dict(source_hashes=['c'*64])):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                cards.build(dict(self.header, cards=[dict(card(1), **edit), card(2)]))
        self.library.return_value['state'] = 'unavailable'
        with self.assertRaisesRegex(ValueError, 'unverified_library'):
            cards.build(dict(self.header, cards=[card(1)]))

    def test_conflicting_headers_do_not_merge(self):
        first = self.write('first', dict(self.header, cards=[card(1)]))
        other = self.write('other', dict(self.header, context='other', cards=[card(2)]))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cards.main([str(first), str(other)])
        self.assertFalse((self.docs / 'hypothesis-next.json').exists())
