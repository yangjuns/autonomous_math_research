"""Check both approval paths against the local ledger without starting jobs."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cloud_trial
import funding
import monitor


class InstituteLedger(unittest.TestCase):
    def test_both_origins_with_reservations_and_vm_estimates(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(funding, '_launch'), \
                patch.object(cloud_trial, '_launch'), patch.object(cloud_trial, '_command', return_value='test-project'):
            lab = Path(tmp)
            roots = lab / 'funding', lab / 'cloud-trial'
            costs = {}
            for automatic in [False, True]:
                for root, module in zip(roots, [funding, cloud_trial]):
                    vm = module is cloud_trial
                    args = {'agents': automatic, 'branch': not automatic} if vm else {'independent':automatic}
                    key = module.prepare(root, **args)
                    module.action(key, 'approved', root, automatic=automatic)
                    job = root / key / 'job.json'
                    if vm:
                        module.save(job, dict(module.read(job), instance_id='id', state='finished'))
                    else:
                        module.save(job, dict(key=key, state='finished'))
                        folder = job.parent / 'trial'
                        folder.mkdir()
                        (folder/'lab.db').touch()
                        costs[folder]=(200 if automatic else 300, 10, 1)
            with patch.object(monitor, 'ledger', side_effect=costs.__getitem__):
                f = monitor.finances(lab, 700, 5, 1)
            self.assertEqual((f['spent'], f['held'], f['approvals'], f['cloud_count']), (1200, 25, 2, 2))
            self.assertAlmostEqual(f['cloud_estimate_usd'], 1.14)
            self.assertEqual(len(f['batches']), 4)
            self.assertEqual([b['title'] for b in f['batches'] if b['kind']=='VM'],
                             ['四段覆盖计数实验', '双变量消解检查'])
            self.assertEqual([b['kind'] for b in f['batches']], ['VM','API','VM','API'])
            self.assertEqual([b.get('spent') for b in f['batches']], [None,200,None,300])
            self.assertEqual([b['origin'] for b in f['batches']], ['自动审批']*2+['用户网页审批']*2)
            self.assertEqual(f['latest_approved']['spent'], 200)
            self.assertNotIn('script', str(f))

    def test_previous_director_receipt_survives_handover_during_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cloud_trial, '_launch'), \
                patch.object(cloud_trial, '_command', return_value='test-project'), \
                patch.object(cloud_trial, '_create', return_value='123') as create, \
                patch.object(cloud_trial, '_collect', return_value={'status':'found'}) as collect, \
                patch('tools.cloud_agents.verify', return_value=True) as verify:
            root = Path(tmp) / 'cloud-trial'
            key = cloud_trial.prepare(root, agents=True)
            with patch('budget_policy.current', return_value={'name':'前任'}):
                cloud_trial.action(key, 'approved', root, automatic=True)
            path = root / key / 'job.json'
            checkpoint = {}
            with patch.object(cloud_trial, '_cleanup', side_effect=lambda *_: checkpoint.update(funding.read(path))):
                cloud_trial.execute(key, root)
            self.assertIn('received', checkpoint)
            funding.save(path, checkpoint)  # reproduce persisted state immediately before teardown
            with patch('budget_policy.current', return_value={'name':'继任'}), patch.object(cloud_trial, '_cleanup'):
                cloud_trial.execute(key, root)
                receipt = monitor.finances(root.parent, 0, 0, 0)['batches']
                self.assertEqual([b['by'] for b in receipt], ['前任'])
                self.assertEqual(funding.read(path)['state'], 'finished')
            create.assert_called_once()
            collect.assert_called_once()
            self.assertEqual(verify.call_count, 2)
