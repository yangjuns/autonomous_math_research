"""One isolated verification pool. No user messages, local proof tree or secrets on the VM."""
import json
import secrets
import time
from pathlib import Path

import budget_policy
import cloud_office
import cloud_trial as trial
import funding
from lab import shift
from lab.store import digest, encode

ROOT = trial.ROOT
POINTER = ROOT/'verification30.json'


def launch():
    _, current, _=cloud_office.lease()
    src=(trial.BASE/'tools/cloud_verification_worker.py').read_text()
    compile(src,'worker.py','exec')
    script=(trial.BASE/'deploy/cloud-verification.sh').read_text().replace('__CLOUD_WORKER__',src)
    plan=dict(verification=True, agents=True, cli=current['cli'],project=current['project'],
              name='math-verify-'+secrets.token_hex(8),zone='us-central1-a',machine='n2-custom-30-245760',
              minutes=1080,budget_usd=40,estimate_usd=37.25,sessions=8,script=script,script_sha256=digest(script.encode()),
              summary='公开 v1.4.0 在新机器隔离复编八份并按摘要验收。云端每两分钟巡查，任务判停后不复投，18小时自动删除。')
    key=digest(encode(plan))
    folder=ROOT/key
    with trial._lock(ROOT):
        if POINTER.exists():
            raise ValueError('already provisioned')
        start=time.time()
        if start+plan['minutes']*60>=shift.active()['end']:
            raise ValueError('outside current shift')
        receipt=budget_policy.receipt(dict(plan,state='pending'),cloud=True)
        folder.mkdir(mode=0o700)
        funding.save(folder/'plan.json',plan)
        shift.claim(folder,40_000_000_000,cloud_verification=True)
        job=dict(receipt,key=key,time=start,started=start,decision='approved',state='starting',
                 cleanup='automatic',expires=start+plan['minutes']*60)
        funding.save(folder/'job.json',job)
        funding.save(POINTER,key)
    instance=trial._create(folder,plan)
    funding.save(folder/'job.json',dict(job,state='running',instance_id=instance))
    print('running',key[:12],plan['machine'])


if __name__=='__main__':
    launch()
