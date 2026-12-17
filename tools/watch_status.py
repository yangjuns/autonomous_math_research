"""Read-only operational measurements. Never expose inbox, prompts or secrets."""
import time
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
import sqlite3

import funding
import cloud_office
import director_model
from lab import shift
from tools import reference_desk
from tools.strong_office import clock, grant


def concurrency(intervals, start, now):
    events=defaultdict(lambda:[0,0,0])
    for a,b,kind in intervals:
        a,b=max(start,a),min(now,b)
        if b<=a:
            continue
        i=1 if kind=='direct' else 2 if kind in ('expert','review') else 0
        events[a][i]+=1
        events[b][i]-=1
    last=start
    live=[0,0,0]
    area=overlap=peak=0
    for t in sorted(events):
        area+=sum(live)*(t-last)
        if live[1] and live[2]:
            overlap+=t-last
        live=[n+d for n,d in zip(live,events[t])]
        peak=max(peak,sum(live))
        last=t
    average=area/max(1,now-start)
    return dict(average=round(average,2),utilization=round(average*100/12,1),
                overlap=round(overlap,1),peak=peak,seconds=round(now-start))


def load(name):
    try:
        data=funding.read(shift.LAB/'night-watch'/name)
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}


@lru_cache(maxsize=2)
def intake_note(path, revision, started):
    # Only cache the aggregate, never private material. The archive is replaced atomically.
    from tools.night_report import receipts
    counts=Counter()
    receipts(funding.read(path),started,counts)
    progressed=counts.pop('advanced',0)
    total=sum(counts.values())
    if not total:
        return ''
    details='、'.join(f'{title} {counts[key]} 份' for key,title in (
        ('stop','判停关键词未匹配'),('claim','命题关键词未匹配'),('lines','行数不符'),
        ('fields','字段不符'),('filtered','内容或长度过滤'),('abstained','主动判停')) if counts[key])
    return (f"本次云机已收提题 {total} 份，初筛通过 {counts['screened']} 份，"
            f"其中 {progressed} 份有后续交稿。"+(details+'。' if details else '')+'初筛仅检查输入条件。')


def office_counts(now):
    # Only the VM mirror can establish occupancy. Local messages are never cloud orders.
    root=shift.LAB/'cloud-trial'
    if not (root/'office.json').is_file():
        return None
    folder,_,job=cloud_office.lease(root)
    if (folder/'retired-qwen.json').exists():
        return None
    mirror=funding.read(folder/'mirror.json')
    if not (job['state']=='running' and job['started']<=mirror['at']<=now+5
            and now<job['expires'] and now-mirror['at']<=35):
        return None
    sessions=Counter()
    has_qc=False
    for row in mirror['sessions']:
        qc=row['id'].startswith(director_model.QC_PREFIX)
        has_qc |= qc
        if not (row['state']=='running' and row.get('end') is None and 0<=now-row['start']<=1235):
            continue
        if qc:
            if director_model.quality_post(row):
                sessions['qc']+=1
        elif row['id'].startswith(('inbox/', 'resident/')):
            sessions[row['id'].split('/')[0]]+=1
    result=dict(inbox=sessions['inbox'],research=sessions['resident'],waiting=0,oldest=0)
    if has_qc:
        result['qc']=sessions['qc']
    return result


def review_flow(state):
    """A draft needs both reviewers. Individual API completions never count as a pair."""
    selected=set(state.get('selected',()))
    candidates=set(state['items'])-selected-set(state.get('duplicates',{}))
    jobs=list(state['jobs'].values())
    delivered=defaultdict(dict)
    held, failed = set(), set()
    for job in jobs:
        ref, kind = job.get('subject'), job['kind']
        if ref not in selected or kind not in ('expert', 'review', 'resolve'):
            continue
        if job['state']=='done' and job.get('verdict') in ('退回','待证','可复验'):
            delivered[ref][kind]=job
        elif job['state']=='held':
            held.add((ref,kind))
        elif job['state'] in ('failed','blocked','done'):
            failed.add((ref,kind))

    required=set()
    dated=[]
    paired=returned=agreed=unresolved=0
    for ref in selected:
        roles=delivered[ref]
        absent={'expert','review'}-roles.keys()
        if absent:
            required.update((ref,kind) for kind in absent)
            continue
        paired+=1
        a,b=roles['expert'],roles['review']
        rejected=a['verdict']==b['verdict']=='退回'
        returned+=rejected
        agreed+=a['verdict']==b['verdict']=='可复验'
        if a['verdict']!=b['verdict'] and 'resolve' not in roles:
            unresolved+=1
            required.add((ref,'resolve'))
        # Legacy receipts without two end times support totals, not recency.
        ends=(a.get('end'),b.get('end'))
        if all(type(t) in (int,float) and 0<=t<float('inf') for t in ends):
            dated.append((max(ends),str(ref),rejected))
    recent=sorted(dated)[-10:]
    recent_returned=sum(rejected for _,_,rejected in recent)
    missing=len(selected)-paired
    # Count affected drafts only. A recovered receipt clears the original fault.
    held_count=len({ref for ref,_ in held & required})
    failed_count=len({ref for ref,_ in failed & required})
    active=any(j['state'] in ('running','queued') for j in jobs)
    cause='已停派，等待核对。' if state.get('stop') else ''
    if held_count:
        cause+=f'{held_count} 份审查待结算，先核对预留和原回执，避免重复调用。'
    if failed_count:
        cause+=f'{failed_count} 份审查失败或受阻，核对原回执。'
    if unresolved:
        cause+=f'{unresolved} 份双审有分歧，待督导裁决。'
    if missing:
        cause+=f'{missing} 份缺审，优先核对缺少的岗位和回执。'
    if cause:
        if candidates and not state.get('stop'):
            cause+='另有未派稿。'
    elif not candidates and not active:
        cause='本批没有未派的新稿，保留空席。'
    elif not active:
        cause='仍有未派稿，核查候选排名、授权及失败回执。'
    elif candidates:
        cause='优先消化未派稿与未完成的双审。'
    else:
        cause='全部已派，等余下回执。'
    if recent:
        cause+=f'最近 {len(recent)} 份有完整时间记录的双审中，双方退回 {recent_returned} 份。'
    if (paired>=5 and returned==paired) or (len(recent)==10 and recent_returned==10):
        cause+='请核查初稿完整性与两岗的共同偏差。'
    return dict(available=len(candidates),paired=paired,missing=missing,
                held=held_count,failed=failed_count,awaiting_resolution=unresolved,
                recent_paired=len(recent),recent_returned=recent_returned,
                returned=returned,agreed=agreed,note=cause,
                restored=sum(bool(j.get('citation_recovered_at')) for j in jobs))


def report(snapshot=None):
    guard=load('guard.json')
    sources=reference_desk.read()
    if not (guard or sources):
        return None
    now=time.time()
    at=guard.get('at')
    if type(at) not in (float,int) or not 0 < at <= now:
        at=0
    scanned=sources.get('at')
    if type(scanned) not in (float,int) or not 0<scanned<=now+5:
        scanned=0
    live=bool(at and 0<=now-at<=150)
    warnings=list(guard.get('alerts',[]))
    if not scanned or not 0<=now-scanned<2400:
        warnings.append('文献检索未取得近期回执')
    actions=list(guard.get('actions',[]))
    def fresh_source(r):
        last=r.get('last_ok',scanned)
        return (r.get('state')=='ok' and 0<=now-scanned<2400 and
                type(last) in (float,int) and 0<=now-last<2400)

    items=[]
    for row in sources.get('items',[]):
        if not reference_desk.valid_url(row['url']):
            continue
        version=row.get('version')
        if type(version) is int and version>1 and row['url'].startswith('https://arxiv.org/abs/'):
            row=dict(row,revised=True)
        items.append(row)
    result=dict(checked=clock(at) if at else '', online=live, checks=guard.get('checks',0),
        discovery_at=clock(scanned) if scanned else '',alerts=warnings,actions=actions,
        sources=[dict(name=r['name'],ok=fresh_source(r),count=r['count'])
                 for r in sources.get('sources',[])],
        total=sources.get('total',0),fresh=sources.get('fresh',0),matches=sources.get('matches',0),
        added=sources.get('added') if scanned and 0<=now-scanned<2400 and
              any(fresh_source(r) for r in sources.get('sources',[])) else None,
        items=items[:60])
    try:
        result['vm']=office_counts(now)
        if result['vm'] is not None:
            folder,_,lease=cloud_office.lease(shift.LAB/'cloud-trial')
            path=folder/'archive.json'
            stat=path.stat()
            result['intake']=intake_note(path,(stat.st_ino,stat.st_mtime_ns),lease['started'])
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        warnings.append('云机交办与研究分项暂时无法核对')
    try:
        key,folder,plan=grant()
        state=snapshot if snapshot is not None else load('strong.json')
        if state.get('key')!=key:
            raise ValueError
        path=folder/'trial/lab.db'
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.5)) as db:
            intervals=[]
            for op, a, b in db.execute("""SELECT m.id,h.at,m.settled FROM model_calls m
                 JOIN history h ON m.id=h.attempt WHERE h.outcome='started'"""):
                job=state['jobs'].get(op,{})
                if not b:
                    b=job.get('end')
                    if not b and job.get('state')=='running' and 0<=now-state['at']<60:
                        b=min(now,a+plan['provider']['timeout'])
                if b and job:
                    intervals.append((a,b,job['kind']))
        result.update(concurrency(intervals,max(now-3600,plan['start']),now))
        if 0<=now-state.get('at',0)<60:
            result['flow']=review_flow(state)
        if plan['start']<=state.get('desk_rollout',0)<now:
            result['since_change']=concurrency(intervals,state['desk_rollout'],now)
        prep=sum(bool(v.get('bibliography')) for v in state['items'].values())
        if prep:
            actions.append(f'已给 {prep} 份初稿匹配参考材料，题名命中仍需核对假设。')
        extra=sum(j.get('lane')=='desk' and j['kind']=='expert' for j in state['jobs'].values())
        if extra:
            actions.append(f'文献岗已提前派出 {extra} 组双审。')
        if state.get('duplicates'):
            actions.append(f"已拦截 {len(state['duplicates'])} 份重复稿。")
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        warnings.append('无法核对强模型并发账本')
    astra=load('astra-status.json')
    if astra.get('state'):
        actions.append('Astra 独立 API · '+astra['state'])
    return result
