import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import budget_policy
import cloud_floor
import cloud_trial
import funding
import research_updates


class LiveInstitute(unittest.TestCase):
    def test_strict_authorization(self):
        for cloud in [True, False]:
            scale = 1 if cloud else 10**9
            key = 'budget_usd' if cloud else 'cap'
            for amount, yes in [(None, False), (True, False), ('2', False), (0, False),
                                (-1, False), (999*scale, True), (1000*scale, False),
                                (1001*scale, False), (float('nan'), False)]:
                plan = {'state':'pending',key:amount,'estimate_usd':0.5}
                self.assertEqual(budget_policy.eligible(plan,cloud=cloud),yes)
                self.assertFalse(budget_policy.eligible(dict(plan,state='finished'),cloud=cloud))

    def test_single_use_automatic_receipt(self):
        for module, cloud in [(cloud_trial, True), (funding, False)]:
            with tempfile.TemporaryDirectory() as tmp, patch.object(module, '_launch') as launch, \
                    patch.object(cloud_trial, '_command', return_value='test-project'):
                root = Path(tmp)
                key = module.prepare(root, **({'agents':True} if cloud else {}))
                module.action(key, 'approved', root, automatic=True)
                path = root / key / ('job.json' if cloud else 'decision.json')
                saved = funding.read(path)
                self.assertTrue(saved['automatic'])
                self.assertEqual(saved['approved_by'],'主 Agent')
                with self.assertRaises(ValueError):
                    module.action(key, 'approved', root, automatic=True)
                launch.assert_called_once()

    def test_cloud_floor_only_excludes_explicit_qc(self):
        ordinary = dict(state="running", department="效率部", work="review")
        agents = [ordinary, dict(ordinary, qc=False, work="research"), dict(ordinary, qc=True),
                  dict(ordinary, state="done"), dict(ordinary, department="质量督导部")]
        with patch("director_model.agents", return_value=agents), \
                patch.object(cloud_floor, "trial_count", return_value=3) as batch:
            self.assertEqual(cloud_floor.count(10), 5)
            batch.return_value = None
            self.assertIsNone(cloud_floor.count(10))

    def test_updates_are_live_without_a_paper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in ['dashboard','docs']:
                (root/folder).mkdir()
            for name, value in [('dashboard/updates.json',[]), ('dashboard/proof.json',dict(reviews=[])),
                                ('dashboard/directions.json',dict(d=dict(label='测试',next='问题',missing='限制')))]:
                (root/name).write_text(json.dumps(value))
            file=root/'docs/director.json'
            row=dict(at='2026-01-01T00:00:00+00:00',direction='d',tasks=[dict(id='secret')],result='实验一')
            file.write_text(json.dumps([row]))
            self.assertEqual(research_updates.feed(root)['items'][0]['text'],'实验一')
            later=dict(row,recorded_at='2026-01-02T00:00:00+00:00',result='实验二')
            file.write_text(json.dumps([row,later,later]))
            news=research_updates.feed(root)
            self.assertEqual([r['text'] for r in news['items']],['实验二','实验一'])
            self.assertNotIn('secret',json.dumps(news))
