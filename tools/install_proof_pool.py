"""Install once on the existing bootstrapped research VM. No creation or lease changes."""
import json
import subprocess
import time
from pathlib import Path
from hashlib import sha256

import cloud_trial as vm
from lab import shift
from tools import verification_sync as sync, proof_pool_worker as worker


def require(state, reason):
    if not state:
        raise ValueError(reason)


def install(*, extension=False):
    key=vm.read(sync.POINTER)
    folder,plan=vm._load(vm.ROOT,key)
    job=vm.read(folder/'job.json')
    shift.check(folder,int(plan['budget_usd']*10**9))
    dest=folder/'proof-pool.json'
    require(job['decision']=='approved' and plan.get('verification') and job['key']==key and
            job['state']=='running' and job['expires']>time.time()+900 and dest.exists()==extension,'unavailable lease')
    base=Path(__file__).resolve().parents[1]
    ref=vm.read(folder/'feed-cutover.json')
    feeds=(folder/'feeds.sh').read_text()
    require(ref['release_done']==len(sync.FILES) and ref['instance']==job['instance_id']
            and ref['digest']==sha256(feeds.encode()).hexdigest(),'original startup mismatch')
    def call(cmd,*args):
        return vm._instance(plan,cmd,*args,timeout=75)
    def startup():
        data=json.loads(call('describe','--format=json(id,status,metadata.items)'))
        require(str(data['id'])==job['instance_id'] and data['status']=='RUNNING','unexpected instance')
        return next(x['value'] for x in data['metadata']['items'] if x['key']=='startup-script')
    source=(base/'tools/proof_pool_worker.py').read_text()
    compile(source,'worker.py','exec')
    template=(base/'deploy/cloud-proof-pool.sh').read_text()
    jobs=worker.discover((base/'milestones').resolve())
    prev=None
    if extension:
        from tools import proof_pool_sync
        old=folder/'whole-statements'
        prev=vm.read(old/'proof-pool.json')
        prior=vm.read(old/'proof-receipts.json')
        require(prev==vm.read(dest) and prior==vm.read(folder/'proof-receipts.json')
            and prior['drained'] and prev['instance']==job['instance_id']
            and prev['source']==worker.ident((old/'worker.py').read_bytes()),'unfinished parent')
        proof_pool_sync.verify(prior,prev,jobs,time.time())
        jobs=worker.next_jobs(jobs,prior['ended'])
        feeds=(old/'proof-startup.sh').read_text()
    template=template.replace('__OLD_DIGEST__',worker.ident((old/'worker.py').read_bytes()+b'\n') if prev else 'n/a')
    template=template.replace('__HANDOFF__','touch /opt/institute-proof-pool/subgoals-installed' if prev else ':')
    token=sha256((key+source+template+worker.MANIFEST).encode()).hexdigest()
    config=dict(run=token,instance=job['instance_id'],expires=job['expires'],count=len(jobs),maintenance=True,
                source=sha256(source.encode()).hexdigest(),seats=worker.SEATS)
    if prev:
        config['parent_run']=prev['run']
    else:
        config['expand']=True
    script=template.replace('__PROOF_PY__',source).replace('__PROOF_CONFIG__',json.dumps(config))
    subprocess.run(['/bin/bash','-n'],input=script,text=True,check=True)
    require(len({r['group']for r in jobs})==len(sync.FILES) and len(jobs)>worker.SEATS,'incomplete queues')
    with vm._lock(folder):
        require(dest.exists()==extension and startup()==feeds,'concurrent deployment')
        text=call('get-serial-port-output','--port=1')
        at=time.time()
        latest=sync.last(text,'INSTITUTE_V1')
        result=sync.check(latest,job['started'],at)
        health=sync.last(text,'INSTITUTE_CHECK')
        require(latest['stage']=='patrol' and latest['active']==latest['unexplained']==0 and
                result['passed']==8 and 0<=at-latest['at']<180 and 0<=at-health['at']<180,
                'other work in flight or missing heartbeat')
        require(vm.read(folder/'rollup.json')['results']==latest['results'],'uncollected results')
        require(shift.active() and not any((shift.LAB/i).exists() for i in ('STOP','stop','night-watch/STOP','night-watch/stop')),'stopped')
        require(vm.read(folder/'job.json')==job and vm.read(sync.POINTER)==key,'lease changed')
        staging=folder/'proof-startup.sh'
        staging.write_text(script)
        call('add-metadata','--metadata-from-file=startup-script='+str(staging))
        require(startup()==script,'unconfirmed installation')
        # This isolated, SSH-disabled VM has only the two idle read-only
        # timers. Persistent results and both enabled units survive the reboot.
        vm.save(dest,dict(config,start=at))
        call('reset')
        print('boot requested',len(jobs),worker.SEATS,flush=True)


if __name__=='__main__':
    install()
