"""One explicitly selected, bounded handoff. No retry, relaunch, or recursive enrollment."""
import argparse
from datetime import datetime
import os
import re
import subprocess
import sys
import time

from lab import shift, mission
from lab.store import digest, encode
from lab.providers import parse
from tools import hypothesis_plan, hypothesis_status, separation as grant, separation_status as status
from tools import study_close, study_intake, study_register, thinker_queue

NEXT = hypothesis_status.PLAN.with_name('hypothesis-next.json')
# Only the registry head at cutover could have been between registration and
# launch. A command-line --registered flag alone must not bypass ranking.
LAST_UNRANKED = '455d00d02fd91df868b600584f4da10ca737fd5b8448a7714ed63ede479ecc07'


def require(condition):
    if not condition:
        raise PermissionError('changed or incomplete handoff evidence')


def verify_order(plan, record):
    expected = [e['id'] for e in plan['items'] for _ in e['steps']]
    candidate = record['candidate']
    require(record['lanes'] == expected and candidate['study']['context'] == plan['context'])
    require(candidate['study']['questions'] == [q for e in plan['items'] for q in e['steps']])
    checkpoint = digest(encode(plan))
    require(len(candidate['gates']) == len(expected)
            and all(checkpoint in gate['evidence'].split() for gate in candidate['gates']))
    for prior in grant.agenda.STUDIES:
        if prior.name != plan['name'] and grant.pursuit.config(prior):
            require(set(expected).isdisjoint(prior.lanes))


def check_inputs(args, *, registered=None):
    require(NEXT.resolve() == NEXT)
    plan = parse(NEXT.read_bytes())
    name = plan['name']
    require(name == args.name)
    batch = hypothesis_plan.DOCS/'study-batches'
    require(encode(plan)==(batch/(name+'.window')).read_bytes())
    hypothesis_status._metadata(encode(plan))
    if registered is None or registered.name != name or registered.manifest != LAST_UNRANKED:
        hypothesis_plan.check_depth(plan)
        thinker_queue.verify_selection(plan, batch)
    policy = parse((hypothesis_plan.DOCS/'hypothesis-policy.json').read_bytes())
    require(all(plan[k]==policy[k] for k in ('x','y')))
    require(digest(mission.PROOF.read_bytes()) == args.review)
    require(not grant.study._stopped())
    return plan, batch


def launch(args):
    item = grant.agenda.CURRENT
    plan, _ = check_inputs(args, registered=item)
    require(item.name == args.name and item.cap == args.cap and
            grant.pursuit.config(item)==(plan['x'], plan['y']))
    manifest, = grant.agenda.REGISTRY.glob('*-'+item.manifest+'.json')
    raw = manifest.read_bytes()
    require(digest(raw)==item.manifest)
    record = parse(raw)
    require(digest(encode({k:v for k,v in record.items() if k!='files'}))==args.intake)
    verify_order(plan, record)
    hypothesis_status._check_order(item, hypothesis_status._metadata(encode(plan))[1])
    require(not (shift.LAB/grant.POINTER).exists())
    study_close.POOL_ADMISSION = plan['x']
    prior = shift.LAB/grant.agenda.STUDIES[-2].pointer
    require(status._pointer()==prior and status._read(prior)==args.prior)
    key=grant.activate()
    temp=hypothesis_status.PLAN.with_suffix(f'.{os.getpid()}.pending')
    with temp.open('x') as stream:
        stream.write(encode(plan).decode())
    temp.replace(hypothesis_status.PLAN)
    print('activated',key[:12],plan['x'],plan['y'],flush=True)
    # The already running monitor cached the old registry at import time.
    subprocess.run(['systemctl','--user','restart','math-research-monitor.service'],timeout=25,check=False)
    from tools import hypothesis_pool, hypothesis_first
    _, approved, _ = status._approval(shift.LAB / grant.POINTER, key, time.time())
    hypothesis_first.wait_for_opening(key, approved)
    return hypothesis_pool.run(key)


def handoff(args):
    # Previously registered windows keep their signed launch and receipt paths.
    if os.path.lexists(shift.LAB / "research-pools" / "primary.json"):
        raise PermissionError("自主三池已接管新选题，旧窗口仅收件")
    pointer=shift.LAB/grant.POINTER
    require(status._pointer()==pointer and status._read(pointer)==args.prior)
    plan,batch=check_inputs(args)
    descriptor=parse((batch/(args.name+'.json')).read_bytes())
    require(descriptor['name']==args.name)
    item=study_intake.prepare(**descriptor)
    require(digest(encode(item))==args.intake and item['preflight']['cap_nusd']==args.cap)
    verify_order(plan, item)
    study_close.POOL_ADMISSION = plan['x']
    study_close.checked_prior(pointer, time.time())
    record=study_register.register(**descriptor,expected=args.intake)
    print('registered',record,datetime.now().astimezone().isoformat(),flush=True)
    os.execv(sys.executable,[sys.executable,'-B','-u','-m','tools.hypothesis_handoff',
                            *sys.argv[1:],'--registered'])


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ('name','prior','review','intake'):
        parser.add_argument('--'+field, required=True)
    parser.add_argument('--cap',required=True,type=int)
    parser.add_argument('--registered',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    require(re.fullmatch(r'pursuit-x[1-9][0-9]*-y[1-9][0-9]*-[a-z0-9-]+',args.name)
            and all(re.fullmatch('[a-f0-9]{64}', x) for x in (args.prior,args.review,args.intake)))
    raise SystemExit(launch(args) if args.registered else handoff(args))
