"""Offline scans of temporary evidence trees only."""
from contextlib import redirect_stdout
from io import StringIO
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tests import test_note_preflight as notes
from tools import publication_queue as queue


paper = queue.paper


class PublicationQueue(TestCase):
    def setUp(self):
        self.note = notes.NotePreflight()
        self.note.setUp()
        self.addCleanup(self.note.doCleanups)
        self.root = self.note.root
        self.docs = self.root / 'docs'
        self.reviews = self.docs / 'paper-reviews'
        self.reviews.mkdir(parents=True)
        self.study = SimpleNamespace(name='test-study', questions=())
        (self.docs / 'paper-baseline.json').write_bytes(encode(dict(before=self.study.name, existing_lean=[])))
        (self.docs / 'paper-profiles.json').write_bytes(encode({}))
        self.enterContext(patch.multiple(paper, ROOT=self.root, DOCS=self.docs))
        self.enterContext(patch.object(paper.hs, 'PLAN', self.docs / 'hypotheses.json'))
        self.enterContext(patch.object(paper.note_preflight, 'ROOT', self.root))
        self.enterContext(patch.object(queue.theorem_library, 'read', return_value=dict(state='ready', entries=[])))
        self.public = self.root / 'public'
        self.public.mkdir()
        self.pin('other', b'0' * 64 + b'  other/Main.lean\n')
        self.sources = []
        self.enterContext(patch.object(paper, 'study_items', return_value=self.sources))
        self.enterContext(patch.object(paper, 'knowledge_candidates', return_value=([], [])))
        self.lean = self.enterContext(patch.object(paper, 'lean_items', return_value=[]))
        for name in ('socket.socket', 'subprocess.Popen', 'funding.save'):
            self.enterContext(patch(name, side_effect=AssertionError('unexpected side effect')))

    def pin(self, slug, manifest):
        (self.public / 'SHA256SUMS').write_bytes(manifest)
        self.enterContext(patch.multiple(queue.theorem_library, CURRENT_ROOT=self.public,
                                         CURRENT_PAPERS={slug: ()}, CURRENT_MANIFEST=digest(manifest)))

    def candidate(self, *, stage='formalize', accepted=False, lane='lane'):
        index = len(self.sources) + 1
        source = digest(encode(index))
        self.sources.append(dict(source=source, study=self.study.name, lane=lane, index=index,
                                 title='private draft', next='private step', targets=[]))
        key = digest(encode([source, None]))
        if not stage:
            return key
        review = dict(id=key, stage=stage, owner='owner', group='unit', slug='new-note',
                      targets=['Demo.first'], scores=dict.fromkeys(paper.AXES, 1),
                      rationale='private rationale', next='private plan', comparison='work', stop='test')
        if accepted:
            fingerprint = self.note.check()['fingerprint_sha256']
            acceptance = dict(owner='owner', reviewer='reviewer', targets=review['targets'],
                              fingerprint=fingerprint, full_statement=True, independent_check=True,
                              clean_build=True, imports_checked=True, axioms_checked=True)
            for kind in ('audit', 'build'):
                path = self.root / (kind + '.txt')
                path.write_text(f'{kind} {fingerprint} Demo.first')
                acceptance[kind] = dict(path=path.name, sha256=digest(path.read_bytes()))
            review['acceptance'] = acceptance
        (self.reviews / (key + '.json')).write_bytes(encode(review))
        return key

    def state(self):
        return paper.scan([self.study])

    def test_real_scan_deduplicates_audited_entries_without_promoting_verify(self):
        one = self.candidate(accepted=True)
        two = self.candidate(stage='merge', accepted=True)
        pending = self.candidate()
        self.candidate(stage=None)
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        data = queue.queue(self.state())
        note, = data['release']
        self.assertEqual(note['slug'], 'new-note')
        self.assertFalse(note['revision'])
        self.assertEqual(note['fingerprint'], self.note.check()['fingerprint_sha256'])
        self.assertEqual(set(note['ids']), {one, two})
        self.assertEqual(note['evidence'], [dict(audit='audit.txt', build='build.txt')])
        self.assertEqual(data['summary']['release'], 1)
        self.assertEqual(data['verify'][0]['ids'], [pending])
        self.assertNotIn('private', str(data))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_changed_or_missing_evidence_cannot_enter_release(self):
        self.candidate(accepted=True)
        state = self.state()
        (self.root / 'audit.txt').write_text('changed')
        for stale in (state, self.state()):
            data = queue.queue(stale)
            self.assertFalse(data['release'])
            self.assertTrue(data['blockers'])
        key = self.candidate(stage=None)
        state = self.state()
        row = next(item for item in state['items'] if item['id'] == key)
        row.update(stage='release', editorial=dict(stage='release', slug='new-note'))
        self.assertFalse(queue.queue(state)['release'])

    def test_previous_versions_and_identical_public_bundle(self):
        self.candidate(accepted=True)
        state = self.state()
        self.pin('new-note', b'1' * 64 + b'  new-note/Main.lean\n')
        revised, = queue.queue(state)['release']
        self.assertTrue(revised['revision'])
        self.assertNotEqual(revised['previous'][0]['fingerprint'], revised['fingerprint'])
        self.pin('new-note', self.note.manifest.read_bytes())
        repeat = queue.queue(state)
        self.assertFalse(repeat['release'])
        self.assertEqual(repeat['already_published'][0]['fingerprint'], revised['fingerprint'])

    def test_assessment_groups_and_manuscript_issues_are_not_release_decisions(self):
        self.candidate(stage=None)
        self.candidate(stage=None)
        self.candidate(stage=None, lane='next')
        self.candidate(stage='deepen')
        self.lean.return_value = [dict(source='lean', file='proofs/Example.lean', title='Demo.main',
                                       targets=['Demo.main'])]
        state = self.state()
        self.assertEqual(state['manuscripts'][0]['state'], 'missing')
        state['manuscripts'].append(dict(group='another', fingerprint='c' * 64, state='current',
                                         comparison='pending', plan=dict(notes='private notes')))
        state['missing'] = ['unreadable-study']
        data = queue.queue(state)
        self.assertEqual(data['state'], 'partial')
        self.assertEqual(data['summary']['pending_groups'], 3)
        self.assertEqual(data['summary']['assess'], 4)
        self.assertEqual(data['pending_groups'][0]['indices'], [1, 2])
        self.assertEqual(data['pending_groups'][-1]['file'], 'proofs/Example.lean')
        self.assertEqual((data['summary']['recheck'], data['summary']['comparison_pending']), (1, 1))
        self.assertFalse(data['release'])
        self.assertNotIn('private', str(data))
        with patch.object(queue, 'scan', return_value=data), redirect_stdout(StringIO()) as output:
            self.assertEqual(queue.main([]), 1)
        self.assertIn('unreadable-study', output.getvalue())
        self.assertIn('主 Agent', output.getvalue())
        self.assertNotIn('private', output.getvalue())

    def test_known_closed_fingerprint_is_not_reissued_after_a_later_revision(self):
        self.candidate(accepted=True)
        state = self.state()
        release = state['items'][0]['editorial']
        public = dict(tag='v1.1.0', fingerprint=release['fingerprint'])
        state['items'].append(dict(id='historical', stage='closed',
                                   editorial=dict(slug='new-note', publication=public)))
        data = queue.queue(state)
        self.assertEqual(data['release'], [])
        self.assertEqual(data['already_published'][0]['previous'], [public])

    def test_cli_fresh_scan_and_failure_never_falls_back_to_cached_release(self):
        self.candidate(accepted=True)
        state = self.state()
        with patch.object(paper, 'scan', return_value=state) as reader, \
                patch.object(paper, 'attach', side_effect=AssertionError), redirect_stdout(StringIO()) as output:
            self.assertEqual(queue.main(['--json']), 0)
            reader.assert_called_once()
            data = json.loads(output.getvalue())
            self.assertIn('主 Agent', data['notice'])
            self.assertEqual(data['summary']['release'], 1)
        with patch.object(paper, 'scan', side_effect=ValueError('private error')), \
                redirect_stdout(StringIO()) as output:
            self.assertEqual(queue.main(['--json']), 1)
            data = json.loads(output.getvalue())
            self.assertEqual(data['state'], 'unknown')
            self.assertIsNone(data['summary'])
            self.assertNotIn('private', str(data))
