"""Replay complete periods and partial evidence without live requests."""
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from tools import engineering_review as review, study_cadence
from tests import test_institute_review as patrol


def cycle(**changes):
    row = dict(elapsed_s=28, gap_s=102, preapproval_s=100, approval_to_start_s=2, to_review_s=40,
               title="private-task", timing=dict(draft_only_s=1, audit_only_s=6, overlap_s=17, uncovered_s=4,
                                                tail_s=20, solo_tail_s=5, solo_failed=True))
    row.update(changes)
    return row


class EngineeringReview(TestCase):
    def test_distinct_wall_intervals_only(self):
        details = dict(n=7,median_s=77,pending=1,oldest_s=301,meta="private")
        out=review.assess(300,dict(at=300,recent=[cycle(),cycle(to_review_s=None)]),details)
        self.assertEqual(out['seconds'],260)
        self.assertEqual([r['seconds'] for r in out['parts']],[40,60,100,4,2,34,12,8])
        self.assertEqual(out['cycles'],2)
        self.assertEqual(out['focus'],'stage_2_failure')
        self.assertIn('失败',out['finding'])
        self.assertIn('77.0 秒',out['blind_spot'])
        self.assertIn('301 秒',out['blind_spot'])
        self.assertNotIn('private', str(out))

    def test_corruption_never_supplies_zero_wait_or_a_finding(self):
        self.assertIsNone(review.assess(300,dict(at=301,recent=[])))
        for wrong in (True, -10, float('nan'), 55, None, '1'):
            out=review.assess(300,dict(at=300,recent=[cycle(gap_s=wrong)]))
            self.assertEqual(out['focus'],'evidence')
            self.assertEqual(out['parts'],[])
        out=review.assess(300,dict(at=300,recent=[cycle(elapsed_s=1),cycle(to_review_s=105)]))
        self.assertEqual(out['cycles'],1)
        self.assertEqual(out['parts'][0]['seconds'],100)

    def test_normal_traffic_still_drives_a_half_hour_review(self):
        samples=[]
        for at in (900,1799,1800):
            row=cycle()
            row['timing'].update(solo_failed=False)
            samples.append(review.assess(at,dict(at=at,recent=[row])))
        self.assertEqual(samples[0]['probe'],samples[1]['probe'])
        self.assertNotEqual(samples[1]['blind_spot'],samples[2]['blind_spot'])
        self.assertTrue(all(s['focus']=='stage_1' and s['action'] and s['check'] for s in samples))

    def test_preparation_uses_only_counts_at_the_same_cut(self):
        data = dict(at=300, recent=[cycle(),cycle()])
        prep = dict(at=300,files=2,ready=1,invalid=1,items=[dict(digest="private-id")])
        out = review.assess(300,data,preparation=prep)
        self.assertIn("离线预检通过 1 份",out["finding"])
        self.assertNotIn("private",str(out))
        self.assertNotIn("离线预检通过",review.assess(300,data,preparation=dict(prep,at=180))["finding"])
        self.assertNotIn("离线预检通过",review.assess(300,data,preparation=dict(prep,ready=2))["finding"])
        self.assertIn("上一完整周期末路独占",out["comparison"])

    def test_timing_split_requires_frozen_scope_and_registered_review(self):
        stamp = datetime.fromtimestamp(165,timezone.utc).isoformat()
        studies = (SimpleNamespace(pointer="a"), SimpleNamespace(pointer="b"))
        data = [(200,202,230,{},stamp), (80,90,100,{},None)]
        for review_at,registered,expected in ((stamp,stamp,65),(stamp,"other",None),
                                             ("bad","bad",None),("1970-01-01","1970-01-01",None)):
            data[0]=(200,202,230,{},review_at)
            with patch.object(study_cadence.status.funding,"read",return_value=dict(reviews=[dict(at=registered)])), \
                 patch.object(study_cadence.agenda,"STUDIES",studies), \
                 patch.object(study_cadence,"_study",side_effect=data):
                first=study_cadence.summary(310)['recent'][0]
                self.assertEqual(first.get('to_review_s'),expected)
                self.assertEqual(first['gap_s'],102)

    def test_patrol_keeps_small_audit_record_and_uses_dedup_buckets(self):
        fixture = patrol.InstituteReview()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        s=dict(fixture.snapshot,capacity_review=dict(reason='api_inflight',cadence=dict(at=2000,recent=[cycle()])))
        record=patrol.review.update({},s,'key')
        twice=patrol.review.update(record,s,'key')
        self.assertEqual(twice['rounds'],1)
        self.assertEqual(twice['optimization']['seconds'],130)
        self.assertEqual(twice['patrol']['optimization'],twice['history'][-1]['optimization'])
        self.assertNotIn('private',str(twice['history']))
