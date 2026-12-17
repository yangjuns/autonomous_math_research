from copy import deepcopy
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tools import institute_review as review, strong_office as office


class InstituteReview(TestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(office.shift,'LAB',base))
        self.enterContext(patch.object(office.strong_budget,'call',side_effect=AssertionError))
        self.enterContext(patch('socket.create_connection',side_effect=AssertionError))
        self.snapshot=dict(at=2000,vm_live=True,fresh=True,paused=False,empty=True,pending=0,
             research=0,inbox=3,timeouts=0,intake={'stop':5},integrity=dict(total=5,verified=5,original=5,astra_control=True),
             flow=dict(paired=5,returned=5,available=0,missing=0))
        self.batch = dict(state="active", independent=True, total=10, drafts=6, reviews=3,
                          failed=1, inadmissible=1, active=3, held=1, peak=9,
                          first_sent=1811.5, at=1998.25)

    def test_separation_history_has_only_batch_counts_and_its_own_clocks(self):
        raw = dict(self.batch, calls=[dict(id="private-operation")], draft="private-answer",
                   key="private-grant", last=1888, spent=1.25, reserved=2.5,
                   stages=dict(draft=2, audit=1, id="private-stage"))
        snapshot = dict(self.snapshot, separation=raw, api=99, last=1200)
        original = deepcopy(snapshot)
        record = review.update({}, snapshot, "one")
        self.assertEqual(record["proposal"]["at"], 2000)
        self.assertEqual(record["proposal"]["samples"], 1)
        self.assertIn("未结算", record["proposal"]["finding"])
        self.assertEqual(snapshot, original)
        self.assertEqual(record["history"][-1]["at"], 2000)
        self.assertEqual(record["patrol"]["last"], 1200)
        for sample in (record["history"][-1], record["patrol"]):
            self.assertEqual(sample["separation"], self.batch)
            self.assertEqual((sample["api"], sample["research"]), (3, 0))
        self.assertEqual(record["latest"]["separation"],
                         dict(self.batch, stages=dict(draft=2, audit=1), spent=1.25, reserved=2.5))
        self.assertNotIn("private-", str(record))

    def test_refresh_records_the_workflow_cut_instead_of_the_old_api_count(self):
        base = office.shift.LAB
        for name, data in (("relief-install", dict(instance="vm", at=1000)), ("strong", dict(key="one")),
                           ("archive", {}), ("mirror", {})):
            review.funding.save(base / (name + ".json"), data)
        current = dict(experiments=None, growth=None, cloud=None, separation=self.batch,
                       focus=dict(plans=0, blocker="待核", next="独立核对"),
                       capacity_review=dict(reason="api_held"))
        with (patch.object(office, "grant", return_value=("one", base, {})),
              patch.object(review.cloud_office, "lease", return_value=(base, None, dict(instance_id="vm"))),
              patch.object(office, "retired", return_value=True),
              patch.object(review.pro_status, "read", return_value=dict(active=25)),
              patch.object(review, "inspect", return_value=dict(self.snapshot, last=1200)),
              patch("tools.workflow.snapshot", return_value=current) as workflow):
            record = review.refresh(base, {}, 2000)
        workflow.assert_called_once_with(2000)
        self.assertEqual(record["patrol"]["last"], 1200)
        for sample in (record["history"][-1], record["patrol"]):
            self.assertEqual(sample["separation"], self.batch)
            self.assertEqual((sample["api"], sample["capacity_reason"]), (3, "api_held"))

    def test_separation_bucket_replacement_and_rollover_use_first_send_only(self):
        first = dict(self.snapshot, last=1200, separation=self.batch)
        record = review.update({}, first, "one")
        changed = dict(self.batch, drafts=7, reviews=4, active=2, at=2001.5)
        record = review.update(record, dict(first, at=2002, separation=changed), "one")
        self.assertEqual(len(record["history"]), 1)
        self.assertEqual(record["history"][-1]["separation"], changed)
        new = dict(self.batch, first_sent=2100.1, at=2101, drafts=0, reviews=0,
                   failed=0, inadmissible=0, active=10, held=0, peak=10)
        record = review.update(record, dict(first, at=2120, separation=new), "one")
        self.assertEqual([s["separation"] for s in record["history"]], [changed, new])
        self.assertEqual(record["patrol"]["separation"], new)
        self.assertEqual(record["patrol"]["last"], 1200)

    def test_no_batch_and_unsent_batch_are_distinct_from_unverified_data(self):
        record = review.update({}, dict(self.snapshot, last=1200), "one")
        self.assertIsNone(record["history"][-1]["separation"])
        self.assertIsNone(record["patrol"]["separation"])
        waiting = dict(state="ready", total=10, drafts=0, reviews=0, failed=0,
                       inadmissible=0, active=0, held=0, peak=0, at=2010)
        record = review.update(record, dict(self.snapshot, at=2120, last=1200, separation=waiting), "one")
        self.assertIsNone(record["history"][-1]["separation"]["first_sent"])
        self.assertEqual(record["patrol"]["api"], 0)
        record = review.update(record, dict(self.snapshot, at=2240, last=1200, api=8,
                                            separation=dict(state="unknown", calls=["private-id"])), "one")
        for sample in (record["latest"], record["patrol"], record["history"][-1]):
            self.assertEqual(sample["separation"], {"state": "unknown"})
            self.assertIsNone(sample["api"])
        self.assertNotIn("private-id", str(record))

    def test_invalid_batch_counters_or_times_do_not_create_api_activity(self):
        for change in (dict(active=True), dict(active=-1), dict(peak=2), dict(drafts=3),
                       dict(held=3), dict(at=2001), dict(first_sent=1999),
                       dict(first_sent=float("nan")), dict(state="private-state")):
            with self.subTest(change=change):
                record = review.update({}, dict(self.snapshot, separation=dict(self.batch, **change)), "one")
                self.assertEqual(record["patrol"]["separation"], {"state": "unknown"})
                self.assertIsNone(record["history"][-1]["api"])
                self.assertNotIn("private-state", str(record))

    def test_two_minute_dedup_window_and_no_raw_user_data(self):
        state=review.update({},self.snapshot,'one')
        state=review.update(state,self.snapshot,'one')
        self.assertEqual(len(state['history']),1)
        self.assertEqual(state['rounds'],1)
        for i in range(1,725):
            state=review.update(state,dict(self.snapshot,at=2000+i*120),'one')
        self.assertEqual(len(state['history']),720)
        self.assertEqual(state['rounds'],725)
        state['priorities']=['private task']
        self.assertNotIn('private task',str(review.display(state,state['at'])))
        self.assertFalse(review.display(state,state['at']+151)['online'])
        self.assertEqual(review.update(state,self.snapshot,'second')['rounds'],1)

    def test_consecutive_open_gap_is_visible_even_with_another_priority(self):
        done = dict(self.batch, state="done", drafts=10, reviews=10, failed=0,
                    inadmissible=0, active=0, held=0, at=1850)
        snapshot = dict(self.snapshot, separation=done, focus=dict(plans=0,blocker="未证",next="复验"))
        state = review.update({}, snapshot, "one")
        state = review.update(state, dict(snapshot, at=2120), "one")
        self.assertEqual(state["patrol"]["transition"]["state"],"escalated")
        self.assertEqual(state["history"][-1]["transition"],state["patrol"]["transition"])
        self.assertIn("270 秒", state["priorities"][0])
        state["proposal"]["action"]="private-action"
        self.assertEqual(review.display(state,2120)["priorities"],state["priorities"])
        self.assertEqual(review.display(state,2280)["priorities"],["未证","复验"])

    def test_independent_triage_of_missing_supply_and_slow_returns(self):
        notes=' '.join(review.priorities(self.snapshot))
        self.assertIn('初稿已用完',notes)
        self.assertIn('同模型',notes)
        s=deepcopy(self.snapshot)
        s['integrity']['verified']-=1
        notes=review.priorities(s)
        self.assertIn('缺少同稿证据',notes[0])

    def test_operational_qc_does_not_appear_in_research_or_delivery_totals(self):
        qc = dict(id='resident/next-qc-1234567890abcdef/newton', department='效率部',
                  state='running', start=1999, end=None, subject='private')
        archive = dict(at=2000, sessions=[qc], inbox=[])
        lease = dict(state='running', started=1, expires=5000)
        mirror = dict(archive, pool=dict(slots=10, queued=0))
        state = dict(at=2000, selected=[], items={}, jobs={})
        with patch('tools.review_integrity.audit', return_value=dict(
                total=0, verified=0, original=0, astra_control=False)):
            snap = review.inspect(state, None, archive, lease, mirror, 2000)
            stale = review.inspect(state, None, archive, lease, mirror, 2036)
        self.assertEqual((snap['research'], snap['qc'], snap['inbox']), (0, 1, 0))
        self.assertFalse(snap['empty'])
        self.assertEqual((stale['research'], stale['qc']), (None, None))
        record = review.update({}, snap, 'one')
        self.assertEqual(record['history'][0]['qc'], 1)
        self.assertEqual(review.display(record, 2000)['qc'], 1)
        self.assertNotIn('private', str(record))

    def test_review_overlap_uses_two_roles_and_does_not_include_supervisor(self):
        expert = dict(created=1, start=2, end=7, seconds=4, advice="疑似截断")
        second = dict(created=1.1, start=3, end=10, seconds=6, advice="未写完")
        pair = dict(expert=expert, review=second, resolve=dict(end=500))
        later = dict(expert=expert, review=dict(second, created=4, start=7, seconds=3, advice="复查"))
        missing = dict(expert=expert, review=dict(second, start=float('nan')))
        invalid = dict(expert=expert, review=dict(second, seconds=30))
        checks = office.pair_timing([pair, later, missing, invalid, dict(expert=expert)])
        self.assertEqual(checks, dict(timed_pairs=2, created_together=1, overlap_pairs=1,
                                      truncation_mentions=1, extra_p50=4))
        self.assertIsNone(office.pair_timing([])['extra_p50'])

    def test_neutral_roles_and_short_administration_without_replaying_history(self):
        state=dict(since=0,jobs={},items={},selected=[],seen=[],disputed=[])
        for i in range(6):
            key='draft'+str(i)
            state['items'][key]=dict(question=key,draft='test',author='a')
            office.assign(state,key,'desk')
            for row in state['jobs'].values():
                if row['state']=='queued':
                    row.update(state='done',end=i+100,verdict='退回',reported=True)
        last=[j for j in state['jobs'].values() if j['subject']=='draft5']
        self.assertIn('中性检查',last[0]['prompt']['instruction'])
        self.assertNotIn('偷换',last[0]['prompt']['instruction'])
        self.assertNotIn('bibliography',last[1]['prompt'])
        with patch.object(office.cloud_office,'lease',side_effect=ValueError):
            office.intake(state,1000)
        self.assertFalse(any(j['kind']=='direct' for j in state['jobs'].values()))
