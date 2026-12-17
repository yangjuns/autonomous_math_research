"""Exercise the editorial queue without changing a live decision or publishing."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest
import funding
from tools import paper_impact as paper
from tests import test_note_preflight as notes


class Impact(TestCase):
    def test_no_review_means_no_authority(self):
        row = dict(source='x', targets=['Example.claim'], decision='formalize')
        self.assertEqual(paper.assess(row, {})['stage'], 'formalize')
        row['decision'] = 'refuted'
        self.assertEqual(paper.assess(row, {'x': dict(stage='deepen')})['stage'], 'assess')
        with self.assertRaises(ValueError):
            paper.assess(row, {'x': dict(stage='release')})

    def test_new_declarations_duplicates_and_comments(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(paper, 'ROOT', root))
        self.enterContext(patch.object(paper.note_preflight, 'ROOT', root / 'release'))
        for d in ('proofs', 'milestones'):
            (root / d).mkdir()
            (root / d / 'same.lean').write_text(notes.SOURCE)
        rows = list(paper.lean_items([], dict(entries=[])))
        self.assertEqual([r['title'] for r in rows], ['Demo.first', 'Demo.Part.second'])
        self.assertEqual(list(paper.lean_items([rows[0]['file_hash']], dict(entries=[]))), [])

    def test_successor_is_not_a_repeat_or_a_grant(self):
        original = dict(source='original', next='old question', rationale='compare new hypothesis')
        candidate = dict(window='draft', lane='follow-up')
        profile = dict(original=dict(successor='exact'))
        item = dict(original)
        paper.route(item, profile, {'exact': candidate}, {'old question'})
        self.assertTrue(item['already_registered'])
        self.assertEqual(item['next'], 'compare new hypothesis')
        self.assertEqual(item['successor'], candidate)
        item = dict(original)
        paper.route(item, profile, {'changed': candidate}, {'old question'})
        self.assertNotIn('successor', item)

    def test_one_successor_for_two_candidates_and_new_evidence(self):
        link = dict(window='new', lane='alpha')
        first = dict(id='a', stage='deepen', successor=link)
        second = dict(id='b', stage='formalize', successor=link)
        reply = dict(id='c', stage='assess', study='new', lane='alpha')
        unrelated = dict(id='d', stage='assess', study='other', lane='alpha')
        job, = paper.prioritize([first, second, reply, unrelated], {'new'})
        self.assertTrue(job['registered'])
        self.assertEqual(job['received'], ['c'])
        self.assertEqual(reply['parents'], ['a', 'b'])
        self.assertNotIn('parents', unrelated)

    def test_same_version_independent_records(self):
        fixture = notes.NotePreflight()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.enterContext(patch.object(paper, 'ROOT', fixture.root))
        self.enterContext(patch.object(paper.note_preflight, 'ROOT', fixture.root))
        row = dict(id='original')
        review = dict(id='original', owner='owner', group='paper', stage='formalize',
                      scores=dict.fromkeys(paper.AXES, 25), rationale='contribution', next='test',
                      comparison='related work', stop='counterexample', slug='new-note',
                      targets=['Demo.first'])
        ready = paper.checked_review(row, review)
        self.assertEqual(ready['stage'], 'verify')
        acceptance = dict(owner='owner', reviewer='independent', targets=review['targets'],
                          fingerprint=ready['fingerprint'], full_statement=True,
                          independent_check=True, clean_build=True, imports_checked=True, axioms_checked=True)
        for kind in ('build', 'audit'):
            path = fixture.root / (kind + '.txt')
            path.write_text(kind + ' ' + ready['fingerprint'] + ' Demo.first')
            acceptance[kind] = dict(path=path.name, sha256=digest(path.read_bytes()))
        review['acceptance'] = acceptance
        self.assertEqual(paper.checked_review(row, review)['stage'], 'release')
        for change in (dict(fingerprint='stale'), dict(reviewer='owner'), dict(clean_build=False),
                       dict(targets=['Demo.Part.second']), dict(build=acceptance['audit'])):
            with self.assertRaises(ValueError):
                paper.checked_review(row, dict(review, acceptance=dict(acceptance, **change)))
        with self.assertRaises(ValueError):
            paper.checked_review(dict(id='new'), review)
        readback = fixture.root / 'readback.md'
        readback.write_text('v1.2.3 published-result Demo.first ' + ready['fingerprint'])
        published = dict(tag='v1.2.3', result_id='published-result', fingerprint=ready['fingerprint'],
                         readback=dict(path=readback.name, sha256=digest(readback.read_bytes())))
        ledger = fixture.root / 'dashboard/updates.json'
        ledger.parent.mkdir()
        funding.save(ledger, [])
        with self.assertRaises(ValueError):
            paper.checked_review(row, dict(review, publication=published))
        funding.save(ledger, [dict(kind='论文发布', result_id='published-result',
                                   lean_verified=True, public_verified=True)])
        self.assertEqual(paper.checked_review(row, dict(review, publication=published))['stage'], 'closed')
        (fixture.root / 'audit.txt').write_text('removed original')
        with self.assertRaises(ValueError):
            paper.checked_review(row, review)
        (fixture.folder / 'paper.md').write_text('changed')
        self.assertNotEqual(paper.checked_review(row, review)['stage'], 'release')

    def test_private_material_never_enters_advice_and_outage_preserves_queue(self):
        watch = Path(self.enterContext(TemporaryDirectory()))
        record = dict(latest={}, proposal=dict(action='已有安排'))
        state = dict(items=[dict(title='private answer')], counts={'deepen': 1}, missing=[])
        with patch.object(paper, 'scan', return_value=state):
            paper.attach(record, watch)
        self.assertNotIn('private answer', str(record))
        self.assertIn('已有安排', record['proposal']['action'])
        original = (watch / paper.QUEUE).read_bytes()
        with patch.object(paper, 'scan', side_effect=ValueError):
            paper.attach(record, watch)
        self.assertEqual((watch / paper.QUEUE).read_bytes(), original)
        self.assertTrue(record['latest']['paper_impact']['unavailable'])
