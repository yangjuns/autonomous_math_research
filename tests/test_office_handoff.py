"""Regression fixtures for cross-department handoff. No cloud or credentials."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools import strong_office as so, watch_status, night_guard


class Transfer(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(so.shift,'LAB',self.base))
        self.enterContext(patch.object(so.strong_budget,'call',side_effect=AssertionError))
        self.enterContext(patch('socket.create_connection',side_effect=AssertionError))
        self.case='b0123456789012345'[:16]
        self.subject='ref-1'
        self.prompt=dict(instruction='verify',bibliography=dict(checked=[dict(id=self.case)]))
        self.op=so.digest(so.encode(['expert',self.subject]))
        self.job=dict(role='课题专家',kind='expert',subject=self.subject,prompt=self.prompt,
                      state='failed',end=30,invalid_format=True)
        self.s=dict(key='grant',jobs={self.op:self.job})

    def test_only_an_isolated_exact_identifier_is_replaced(self):
        for unsafe in [self.case[:-1],self.case+'a','key-'+self.case,self.case+'@',self.case+' https://wrong']:
            self.assertFalse(so.clean(so.citation_labels(self.job,unsafe)))
        self.assertEqual(so.citation_labels(self.job,'查'+self.case),'查【馆藏1】')
        other=dict(self.job,kind='review')
        self.assertFalse(so.clean(so.citation_labels(other,self.case)))
        for seconds in (None,False,float('nan'),float('inf'),419):
            self.assertFalse(so.director_timeout(self.base,self.op,dict(kind='direct',state='held',seconds=seconds)))

    def test_restore_only_matching_receipt_preserves_original_end(self):
        root=self.base/'trial'
        (root/'objects').mkdir(parents=True)
        system,data=so.briefing(self.prompt)
        _,provider=so.strong_budget._provider()
        body=provider.request(system,data)
        body['reasoning_effort']='high'
        inputs=so.digest(so.encode(dict(request_sha256=so.digest(so.encode(body)),grant='grant')))
        receipt=so.encode(dict(model=provider.model,text=json.dumps(dict(verdict='退回',advice=self.case))))
        name=so.digest(receipt)
        (root/'objects'/name).write_bytes(receipt)
        with closing(sqlite3.connect(root/'lab.db',isolation_level=None)) as db:
            db.execute('CREATE TABLE model_calls(id,inputs,result,breach,cost,bound,settled)')
            db.execute("INSERT INTO model_calls VALUES (?,'mismatch',?,0,1,2,30)",(self.op,name))
            so.recover_citations(self.s,self.base)
            self.assertEqual(self.job['state'],'failed')
            db.execute('UPDATE model_calls SET inputs=?,breach=1',(inputs,))
            so.recover_citations(self.s,self.base)
            self.assertEqual(self.job['state'],'failed')
            db.execute('UPDATE model_calls SET breach=0')
        so.recover_citations(self.s,self.base)
        self.assertEqual(self.job['state'],'done')
        self.assertEqual(self.job['end'],30)
        self.assertEqual(self.job['advice'],'【馆藏1】')
        self.assertNotIn('invalid_format',self.job)
        so.recover_citations(self.s,self.base)
        self.assertEqual(len(self.s['jobs']),1)

    def test_recent_inbox_work_separate_from_research_and_idle(self):
        root=self.base/'cloud-trial'
        root.mkdir()
        (root/'office.json').touch()
        lease=dict(started=10,state='running',expires=10000,instance_id='123')
        self.enterContext(patch.object(so.cloud_office,'lease',return_value=(root,{},lease)))
        row=dict(id='inbox/example/plan',state='running',start=90)
        so.funding.save(root/'mirror.json',dict(at=100,sessions=[row],pool=dict(queued=0)))
        self.assertEqual(watch_status.office_counts(102),dict(inbox=1,research=0,waiting=0,oldest=0))
        self.assertFalse(night_guard.machine(102,[]))
        self.assertIsNone(watch_status.office_counts(136))

    def test_review_flow_decrements_once_and_separates_agreement(self):
        state=dict(items={'a':{},'b':{},'c':{},'d':{},'copy':{}},
                   selected=['a','b','c'],duplicates={'copy':'b'},jobs={})
        for i,(ref,kind,verdict) in enumerate([
                ('a','expert','退回'),('a','expert','退回'),('a','review','退回'),
                ('b','expert','可复验'),('b','review','可复验'),('c','expert','退回')]):
            state['jobs'][i]=dict(kind=kind,subject=ref,state='done',verdict=verdict)
        flow=watch_status.review_flow(state)
        self.assertEqual([flow[k] for k in ['available','missing','returned','agreed','paired']], [1,1,1,1,2])
        self.assertIn('未派稿',flow['note'])
        del state['items']['d']
        self.assertIn('缺审',watch_status.review_flow(state)['note'])

    def test_timeout_authored_shortlist_can_be_reviewed_without_reissuing_director_request(self):
        s=dict(jobs={},selected=[],items={},chief_timeouts=1)
        for i in range(3):
            r='case-'+str(i)
            s['items'][r]=dict(question='q',draft='d',bibliography=dict(leads=['index']))
        so.enqueue(s,'所长','previous','direct',dict(candidates={'case-0':'q'}))
        job=next(iter(s['jobs'].values()))
        job.update(state='held',end=20)
        so.parallel_desk(s,{'at':90},100)
        so.parallel_desk(s,{'at':90},100)
        self.assertEqual(s['selected'],['case-0'])
        self.assertEqual(len(s['jobs']),3)
        self.assertEqual(job['state'],'held')

    def test_unanimous_tail_is_summarized_once_after_confirmed_delivery(self):
        self.enterContext(patch.object(so.cloud_office,'lease',side_effect=ValueError))
        s=dict(jobs={},items={},selected=[],disputed=[],seen=[],since=10)
        for i in range(9):
            ref='sample-'+str(i)
            s['items'][ref]=dict(question=ref,draft='draft',author='writer')
            so.assign(s,ref,'director')
        for j in s['jobs'].values():
            so.finish(s,j,dict(state='done',text=json.dumps(dict(advice='check',verdict='退回'))))
        so.intake(s,100)
        chief=next(j for j in s['jobs'].values() if j['kind']=='direct')
        self.assertEqual(len(chief['summary_keys']),18)
        self.assertFalse(any(j.get('summarized') for j in s['jobs'].values()))
        so.finish(s,chief,dict(state='done',text=json.dumps(dict(advice='diagnosis',priorities=[]))))
        self.assertEqual(sum(bool(j.get('summarized')) for j in s['jobs'].values()),18)
        self.assertFalse(any(j.get('reported') for j in s['jobs'].values()))
        so.intake(s,200)
        self.assertEqual(len(s['jobs']),19)
