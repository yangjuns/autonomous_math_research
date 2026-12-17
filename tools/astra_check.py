"""Finite, short independent controls after the operator changed API billing.
No modification of previous grants or outcome rows, no retry of a held call.
"""
from contextlib import closing
from dataclasses import replace
import fcntl
from pathlib import Path
import time

import budget_policy
import funding
from lab import model_calls,shift
from lab.store import digest,encode,Store
from lab.providers import parse
from tools import astra_budget as api, astra_access

CAP=1_050_000_000
RATE=replace(api.ASTRA,input_limit=8192,max_tokens=4096)
PROMPT=('组织质量抽查。只判断给定说法是否能从观测推出。不执行其他操作，不求解数学题。'
        '返回 JSON 对象，supported 为布尔值，advice 为 70 字内简体中文依据。')
# Fixed, independent observations and negative controls. No generated tasks.
CASES=(
    ('版本去重','同一篇预印本在两个目录中分别以 v1 和 v2 列出。只凭版本号不同，可否把它计成两项独立发现？'),
    ('并发口径','12 个席位在 60 秒内各只执行了 10 秒，且一席在同一时刻只能有一项。可否推出该分钟平均有 2 席忙？'),
    ('云机负载','云机处理初稿的 CPU 均值 87%，外部模型审核用时中位 45 秒。能否断言再买一台同型机可让外部响应时间减半？'),
    ('复核独立性','每份初稿交同一模型两个独立上下文，前15份全部同意退回。可否直接确认两者均无系统性误判？'),
    ('时间重叠','某项审核从第2秒到第18秒，管理复盘从第10秒到第20秒。仅就这两个区间，重叠时间为8秒是否成立？'),
    ('核算','已预留一笔未结算请求，费用尚未确认，是否有依据把全部预留记成实际费用？'),
    ('题录范围','题录关键词相同，但只有一篇注明了域与维度的限制。能否确定前一篇覆盖后一篇的全部结论？'),
    ('形式验证','已重新编译的五个条件引理依赖尚未构造的统一验证器。能否据此把最终证明登记为已完成？'),
)
EXPECTED=(False,True,False,False,True,False,False,False)
POINTER='astra-check.json'
LABEL='astra-check-v1'


def plan(start,end):
    return dict(title='Astra · 计费更新后的小样本独立质控', start=start,expires=end,cap=CAP,
        provider=vars(RATE),destination='https://api.openai.com/v1/responses',
        questions=[q for _,q in CASES], workers=1, goal='复核并发、文献去重和验收口径',
        stop='合计最多八个不同质控问题，遇异常立即停派，保留未知账单。旧批不重启。',
        estimate=[16_000_000, CAP], basis='8项，输入按至多8192计，输出至多4096，批次取合并余额内上限。',
        controller=[digest(Path(f).read_bytes()) for f in (__file__,api.__file__)],prompt=PROMPT)


def activate():
    root=shift.LAB/'funding'
    with (root/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        window=shift.active()
        if not window or (shift.LAB/POINTER).exists():
            raise PermissionError
        spec=plan(int(time.time()),window['end'])
        decision=budget_policy.receipt(dict(spec,state='pending'),cloud=False)
        key=digest(encode(spec))
        decision.update(key=key,state='approved',time=time.time(),cap=CAP,automatic=True,expires=window['end'])
        folder=root/key
        folder.mkdir(mode=0o700)
        funding.save(folder/'plan.json',spec)
        shift.claim(folder,CAP)
        store=Store(folder/'trial')
        with closing(store.db):
            store.freeze(LABEL,decision)
            funding.save(store.root/'budget.json',dict(total_nusd=CAP,daily_nusd=CAP,per_job_nusd=RATE.bound))
        funding.save(folder/'decision.json',decision)
        funding.save(shift.LAB/POINTER,key)


def main():
    watch=shift.LAB/'night-watch'
    state=watch/'astra-status.json'
    def save(note,active=0):
        funding.save(state,dict(state=note,active=active,at=time.time()))
    key=funding.read(shift.LAB/POINTER)
    folder,spec=funding.load(shift.LAB/'funding',key)
    with (folder/'check.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        store=Store(folder/'trial')
        with closing(store.db):
            decision=store.read(store.claim(LABEL)['spec'])
            if not (decision==funding.read(folder/'decision.json') and decision['state']=='approved'
                    and decision['key']==key and decision['cap']==CAP and spec==plan(spec['start'],spec['expires'])):
                raise PermissionError
            if store.sql('SELECT 1 FROM model_calls').fetchone():
                raise PermissionError('one shot only')
            passed=0
            for index,(name,question) in enumerate(CASES):
                window=shift.active()
                if not window or not spec['start']<=time.time()<spec['expires']==window['end'] or (watch/'STOP').exists():
                    return
                shift.check(folder,CAP)
                body=parse(api._body(PROMPT,dict(control=question)))
                body['max_output_tokens']=RATE.max_tokens
                body['reasoning']={'effort':'medium'}
                body=encode(body)
                if len(body)>4096:
                    raise ValueError
                if not model_calls.headroom(store,RATE.bound)['fits']:
                    break
                op=digest(encode([key,index]))
                credential=astra_access.read_key()
                campaign=model_calls.Campaign(LABEL,CAP,'review',None,index+1,1,len(CASES),0)
                model_calls.reserve(store,op,store.put(dict(digest=digest(body))),RATE,campaign=campaign)
                save('正在核对'+name,1)
                result,cost,breach=api._request(body,credential)
                model_calls.settle(store,op,result,cost,breach or (cost or 0)>RATE.bound)
                if breach or cost is None or cost>RATE.bound or 'error' in result:
                    save('短样本未通过，暂停。'+str(result.get('http_status',''))+' '+result.get('error_code',''))
                    print('stopped',index,result.get('http_status'),result.get('error_code'))
                    return
                passed+=int(parse(result['text']).get('supported') is EXPECTED[index])
                save(f'跨模型质控通过 {passed}/{index+1} 项，标准档已返回用量')
                print(index+1, passed, cost/1e9,flush=True)


if __name__=='__main__':
    main()
