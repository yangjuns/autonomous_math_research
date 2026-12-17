"""Classify receipt evidence without adjudicating or resending a manuscript."""
from collections import Counter, defaultdict
import re
from lab.store import digest
from tools.strong_office import TRUNCATION_TERMS

GAP = re.compile('缺少|未给出|缺失|未提供|证据不足|未证明|未给|未说明|未交代|未展示|未定义|缺乏|缺证|无依据|省略|没有给')


def classify(state):
    pairs = defaultdict(dict)
    for job in state['jobs'].values():
        if job['kind'] in ('expert','review') and job['state']=='done':
            pairs[job['subject']][job['kind']]=job
    rows={}
    counts=Counter()
    for ref in set(state['selected']):
        key=digest(ref.encode())[:16]
        pair=pairs[ref]
        text=state['items'][ref]['draft']
        if len(pair)!=2:
            tag='缺审'
        elif any(j['prompt'].get('draft')!=text for j in pair.values()):
            tag='原稿不匹配'
        elif len({j.get('verdict') for j in pair.values()})>1:
            tag='审查分歧'
        elif pair['expert'].get('verdict')!='退回':
            tag='其他意见'
        else:
            tag=('双方提及截断' if all(TRUNCATION_TERMS.search(j['advice']) for j in pair.values())
                 else '单方提及截断' if any(TRUNCATION_TERMS.search(j['advice']) for j in pair.values())
                 else '提及证据缺口' if any(GAP.search(j['advice']) for j in pair.values())
                 else '退回原因待核')
        counts[tag]+=1
        rows[key]=dict(tag=tag, draft_sha256=digest(text.encode()),source=ref)
    return dict(counts=dict(counts),records=rows)
