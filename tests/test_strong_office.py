"""Local synthetic routing only. No network or live credentials."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import funding
from tools import strong_office as so
from tools.office_cpu import aggregate


class Routing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.root = Path(self.tmp.name)
        self.enterContext(patch.object(so.shift,'LAB',root))
        self.enterContext(patch.object(so.cloud_office,'lease',return_value=(root,{},{})))
        self.calls = self.enterContext(patch.object(so.strong_budget,'call',side_effect=AssertionError))
        self.s = dict(key='test', since=1,jobs={},items={},selected=[],disputed=[],seen=[])
        self.row = dict(id='resident/next-pipe-projection-0-solve/gowers', state='done',start=9,
                        end=15,report='untrusted text')
        self.archive([self.row])

    def archive(self,rows):
        for name in ('archive','mirror'):
            funding.save(self.root/(name+'.json'),dict(sessions=rows,at=100))

    def direct(self):
        return next(j for j in self.s['jobs'].values() if j['kind']=='direct')

    def reply(self,job,**data):
        so.finish(self.s,job,dict(state='done',text=so.encode(dict(advice='check', **data)).decode()))

    def test_release_before_review_and_blindness(self):
        so.intake(self.s,100)
        self.assertEqual(list(self.s['items']),['projection-0'])
        self.assertIsNone(self.s['review_wait_p50'])
        self.reply(self.direct(),priorities=['projection-0'])
        jobs=[j for j in self.s['jobs'].values() if j['kind']!='direct']
        self.assertEqual(len(jobs),2)
        self.assertNotIn('check',jobs[1]['prompt'])
        self.reply(jobs[0],verdict='退回')
        self.assertFalse(self.s['disputed'])
        self.reply(jobs[1],verdict='可复验')
        self.assertEqual(self.s['disputed'],['projection-0'])
        self.assertEqual(so.handoffs(self.s)['awaiting_resolution'],1)
        self.archive([self.row,dict(self.row,id='resident/next-pipe-projection-0-audit/deligne',
                              start=20,end=25,report='late')])
        so.intake(self.s,101)
        self.assertEqual(self.s['review_wait_p50'],5)
        self.assertEqual(self.s['items']['projection-0']['check'],'late')
        self.assertEqual(len(self.s['jobs']),4)

    def test_exclude_inbox_wrong_owner_private_text(self):
        self.archive([dict(self.row,id='inbox/1'),dict(self.row,report='api_key = PRIVATE'),
                      dict(self.row,id='resident/next-pipe-projection-0-solve/deligne')])
        so.intake(self.s,100)
        self.assertEqual(self.s['items'],{})
        self.assertFalse(self.s['jobs'])

    def test_inbox_never_read_or_relayed_even_with_a_new_draft(self):
        folder = self.root / 'director'
        folder.mkdir()
        (folder / 'inbox.sqlite').touch()
        self.s.update(latest='旧管理建议', seen=['private-id'])
        with patch.object(so.sqlite3, 'connect', side_effect=AssertionError("inbox access")):
            self.archive([dict(self.row, id='inbox/private-id', report='架构精简')])
            so.intake(self.s, 100)
            so.intake(self.s, 999)
            self.assertFalse(self.s['jobs'])
            self.archive([self.row])
            so.intake(self.s, 1000)
            j = self.direct()
            for private in ('private-id', '旧管理建议', '架构精简', 'untrusted text', 'orders'):
                self.assertNotIn(private, str(j))
            self.reply(j, priorities=['not-a-candidate'])
            self.assertEqual(self.s['seen'], ['private-id'])
            so.intake(self.s, 2000)
            self.assertEqual(len(self.s['jobs']), 1)
            self.assertFalse(self.s['selected'])
            self.assertEqual(j['state'], 'failed')

    def test_restart_retires_unsent_labels_and_reads_only_prior_receipts(self):
        from tools.review_integrity import CARBON
        root = self.root / 'trial'
        (root / 'objects').mkdir(parents=True)
        prompt = dict(instruction='旧指令', candidates={}, orders=['旧主题'])
        answer = so.encode(dict(advice='旧建议', priorities=[])).decode()
        raw = so.encode(dict(model=CARBON.model, text=answer))
        (root / 'objects' / so.digest(raw)).write_bytes(raw)
        payload = CARBON.request(*so.briefing(prompt))
        payload['reasoning_effort'] = 'high'
        proof = so.digest(so.encode(dict(request_sha256=so.digest(so.encode(payload)), grant='test')))
        with closing(sqlite3.connect(root / 'lab.db')) as db, db:
            db.execute('CREATE TABLE model_calls(id, cost, bound, breach, settled, inputs, result)')
            for name in ('unsent', 'uncertain', 'settled', 'mismatch', 'historic'):
                so.enqueue(self.s, '所长', name, 'direct', prompt, orders=['private-id'])
                op = so.digest(so.encode(['direct', name]))
                job = self.s['jobs'][op]
                if name == 'unsent':
                    continue
                if name == 'historic':
                    job.update(state='done', advice='保留')
                    continue
                job.update(state='running')
                db.execute('INSERT INTO model_calls VALUES(?,?,2,0,5,?,?)',
                           (op, None if name == 'uncertain' else 1,
                            'wrong' if name == 'mismatch' else proof, so.digest(raw)))
        so.resume_jobs(self.s, self.root)
        jobs = {j['subject']: j for j in self.s['jobs'].values()}
        self.assertEqual({n: j['state'] for n, j in jobs.items()},
                         dict(unsent='blocked', uncertain='held', settled='done',
                              mismatch='failed', historic='done'))
        self.assertEqual(jobs['historic']['advice'], '保留')
        self.assertEqual(jobs['settled']['advice'], '旧建议')
        self.assertNotIn('routing_advice', self.s)
        self.assertFalse(so.choose(self.s, time.time()))
        self.calls.assert_not_called()

    def test_legacy_unsettled_decision_does_not_repeat_on_upgrade(self):
        so.enqueue(self.s, '所长', '历史', 'direct', dict(orders=['旧主题']),
                   orders=['private-id'], offered=['projection-0'], feedback=[])
        self.direct().update(state='held')
        self.s['last'] = so.digest(so.encode([['projection-0'], ['private-id'], []]))
        so.resume_jobs(self.s, self.root)
        so.intake(self.s, 100)
        self.assertEqual(len(self.s['jobs']), 1)
        self.assertEqual(self.direct()['state'], 'held')
        self.assertFalse(so.choose(self.s, time.time()))

    def test_bounded_feedback_does_not_drop_unsent(self):
        for n in range(19):
            so.enqueue(self.s,'部门督导',str(n),'oversight',dict(instruction='role'))
        for j in self.s['jobs'].values():
            self.reply(j)
        so.intake(self.s,100)
        j=self.direct()
        self.assertEqual(len(j['feedback']),16)
        self.reply(j,priorities=[])
        self.assertEqual(sum(bool(j.get('reported')) for j in self.s['jobs'].values()),16)
        so.intake(self.s,130)
        j=next(j for j in self.s['jobs'].values() if j['state']=='queued')
        self.assertEqual(len(j['feedback']),3)
        self.reply(j,priorities=[])
        so.intake(self.s,140)
        so.intake(self.s,170)
        self.assertLessEqual(sum(j['kind']=='direct' for j in self.s['jobs'].values()),3)

    def test_next_decision_overlaps_unfinished_reviews(self):
        self.s['check']=100
        for n in range(5):
            ref=f'item{n}'
            self.s['items'][ref]=dict(question='test',author='tester')
            self.s['selected'].append(ref)
            for kind in ('expert','review'):
                so.enqueue(self.s,'课题专家' if kind=='expert' else '独立复核',ref,kind,{})
        for j in list(self.s['jobs'].values())[:4]:
            self.reply(j,verdict='可复验')
        so.intake(self.s,120)
        self.assertEqual(len(self.direct()['feedback']),4)
        self.assertEqual(so.handoffs(self.s)['awaiting_pair'],3)
        self.assertEqual(self.direct()['prompt']['candidates'].keys(),{'projection-0'})
        self.reply(self.direct(),priorities=[])
        so.intake(self.s,421)
        self.assertEqual(sum(j['kind']=='direct' for j in self.s['jobs'].values()),1)

    def test_slots_and_backpressure(self):
        for role in so.SLOTS:
            for i in range(10):
                so.enqueue(self.s,role,role+str(i),'expert',{})
        self.assertEqual(len(so.choose(self.s,time.time())),12)
        self.assertFalse(so.choose(self.s,time.time()))
        so.adapt(self.s,dict(state='held'))
        self.assertEqual(so.capacity(self.s),6)
        for i in range(4):
            so.adapt(self.s,dict(state='done'))
        self.assertEqual(so.capacity(self.s),7)
        so.adapt(self.s,dict(state='failed',invalid_format=True))
        self.assertEqual(so.capacity(self.s),7)

    def test_only_unreserved_requeued_on_throttle(self):
        (self.root/'trial').mkdir()
        with closing(sqlite3.connect(self.root/'trial/lab.db')) as db:
            db.executescript('''CREATE TABLE cohort_throttle(slots,resume_at,blocked_http);
                 INSERT INTO cohort_throttle VALUES(5,300,NULL);
                 CREATE TABLE model_calls(id);
                 INSERT INTO model_calls VALUES('reserved');''')
        job={}
        self.assertFalse(so.defer_if_throttled(self.root,self.s,job,'reserved',200))
        self.assertTrue(so.defer_if_throttled(self.root,self.s,job,'unreserved',200))
        self.assertEqual(so.capacity(self.s),0)
        self.assertEqual(job['after'],230)
        so.throttle(self.root,self.s,400)
        self.assertEqual(so.capacity(self.s),5)

    def test_checks_and_separate_instructions(self):
        for _,prompt,truth in so.blind():
            self.assertEqual(sum(truth),1)
            system,data=so.briefing(prompt)
            self.calls.assert_not_called()
            self.assertIn(prompt['instruction'],system)
            self.assertEqual(list(data),['samples'])

    def test_invalid_cpu_point_does_not_refresh(self):
        self.assertIsNone(aggregate([(300,5),(999,120)],1000))
        self.assertEqual(aggregate([(401,50),(999,130)],1000),dict(at=401,cpu=50,samples=1))


if __name__=='__main__':
    unittest.main()
