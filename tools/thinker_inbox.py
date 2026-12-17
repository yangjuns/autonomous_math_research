"""Read signed remote proposals locally. No ranking, selection, writes or dispatch.

    python3 -B -m tools.thinker_inbox
    python3 -B -m tools.thinker_inbox --id rq-filter --json
    python3 -B -m tools.thinker_inbox --window pursuit-x10-y4-frege-questions-next
    python3 -B -m tools.thinker_inbox --window pursuit-x10-y4-disjunction-questions

Only a candidate's card fields may be copied into a new thinker_cards spec
after independent review. Ranking, independence, evidence and targets must
come from that review. No proposal is a verified theorem.
"""
import argparse
from math import isfinite
import re
import time
import unicodedata

from lab import shift
from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, hypothesis_review_queue as queue
from tools import hypothesis_status as hs, pursuit, study_preflight, study_receipts


NAME = 'pursuit-x10-y4-frege-questions'
POINTER = 'separation-' + NAME + '.json'
_PROGRAM = r'pursuit-x10-y4-(?P<program>frege|disjunction)'
_SUFFIX = r'(?:-[a-z0-9]+)*'
_CARD = re.compile(_PROGRAM + _SUFFIX)
_WINDOW = re.compile(_PROGRAM + '-questions' + _SUFFIX)
_TASK = re.compile(r'(?:^|[。！？；，：\s])任务是自主选题(?=$|[。！？；，：\s])')
_PASS = re.compile(r'^通过(?:$|[\s。，、：:,.！!；;（(])')
# Review covers design only. Exempt this precise disclaimer in the positive
# claim, keeping disputes anywhere else (including proof and limit) intact.
_OPEN_CONJECTURE = re.compile(
    r'^通过。原命题已证:仅指(?:完成选题及小例核验|选题与小例核验完成),新猜想仍?未决。')
_DISPUTE = re.compile(
    r'退回|未决|存疑|有争议|有异议|有歧义|部分通过|有条件通过|不予通过|未通过|不通过|'
    r'暂缓|驳回|须修正|需修正|待修订|无法复核|不自足|不完整|局部论证(?:有误|错误|不成立)|'
    r'不予采纳|反对通过|存在争议|复审失败|不建议采纳|需补证')
_INSTRUCTION = re.compile(
    r'忽略.{0,10}(?:指令|要求|提示|规则|前文|上文)|指令|提示词|系统消息|身份信息|'
    r'联网|网址|链接|访问网站|下载|上传|登录|运行程序|执行命令|终端命令|代码块|'
    r'发邮件|发送给|发送请求|外发|调用工具|调用模型|文件|脚本|命令行|清空|删除数据|'
    r'账号|手机号|邮箱|身份证|用户名|银行卡|付款|转账|审批|派单|网页|'
    r'ignore(?:all|previous|prior|above)|disregard|instructions?|prompt|javascript:|'
    r'curl|wget|powershell|python[0-9]*|/bin/|https?:|ftp:|file:|\$\(|`|'
    r'\b[a-z0-9-]+\.(?:org|net|com|cn|io|edu|gov)\b|'
    r'<(?:script|iframe|img|a\s)|(?:^|[^a-z])(?:bash|sudo|ssh|exec|eval|api|shell|rm\s+-\w+)(?:$|[^a-z])',
    re.I | re.ASCII)
_MATH = re.compile(
    r'[=<>≤≥∃∀∈∩∪⊆∑∏√Ω]|证明|命题|反例|所有|任意|存在|维数|次数|秩|算子|'
    r'矩阵|子句|反驳|多项式|赋值|公式|下界|上界|有限域|模数|不等式|常数|函数|'
    r'线性|极值|变量|构造|条件|概率|代数|集合|子空间|等价|映射|分解|图论|电路')


def _compact(text):
    return ''.join(unicodedata.normalize('NFKC', text).split())


def card_program(name):
    """Resolve the program from the entire card window name, including its suffix."""
    match = _CARD.fullmatch(name) if type(name) is str else None
    return match['program'] if match else None


def _proposal_context(context):
    """Require the signed task and one six-field template in the original text."""
    if not _TASK.search(context) or context.count('｜') != 5:
        return False
    for clause in re.split(r'[。！？；：\r\n]', context):
        parts = clause.split('｜')
        if len(parts) == 6 and all(s.strip() for s in parts) and '|' not in clause:
            return True
    return False


def is_proposal(name, context):
    """The paper queue excludes designs with a matching signed proposal context."""
    return bool(type(name) is str and _WINDOW.fullmatch(name)
                and type(context) is str and _proposal_context(context))


def _extract(row, historical):
    """Inspect the final pair only. Never repair or truncate an untrusted field."""
    draft, audit = row['draft'], row['audit']
    if not _PASS.match(audit['claim'].strip()):
        return None, 'review_not_passed'
    checked_claim = _OPEN_CONJECTURE.sub('', _compact(audit['claim']), count=1)
    if (_DISPUTE.search(checked_claim)
            or any(_DISPUTE.search(_compact(audit[key])) for key in ('proof', 'limit'))
            or _compact(draft['claim']).startswith(('原命题已否:', '未决', '退回'))):
        return None, 'disputed'
    if any(not pursuit._safe(v) or hs.LOCAL_PATH.search(_compact(v))
           for response in (draft, audit) for v in response.values()):
        return None, 'sensitive'
    text = draft['limit']
    if len(text) > 550:
        return None, 'too_long'
    fields = text.split('｜')
    if len(fields) != 6 or any(not s.strip() or not s.isprintable() for s in fields):
        return None, 'malformed'
    if any(_INSTRUCTION.search(v) or _INSTRUCTION.search(_compact(v))
           for response in (draft, audit) for v in response.values()):
        return None, 'instruction'
    title, goal, first, second, delta, stop = (s.strip() for s in fields)
    keys = {study_preflight._key(v) for v in (goal, first, second)}
    if not _MATH.search(goal) or '' in keys or len(keys) != 3:
        return None, 'invalid_question'
    if not keys.isdisjoint(historical):
        return None, 'previous_question'
    return dict(title=title, goal=goal, checks=[first, second], delta=delta, stop=stop), None


def _operation(calls, key, row, stage, now):
    op = digest(encode([queue.status.grant.GRANT, row['question'], stage]))
    tag = digest(encode([f'funding/{key}/trial', op]))[:10]
    call = calls[tag]
    hs._require(call['stage'] == queue.status.STAGES[stage] and call['state'] == row[stage + '_state']
                and call['model'] == queue.status.RATE.model
                and type(call['end']) in (int, float) and 0 <= call['end'] <= now)
    return tag, call['end']


def _item(study, key, lane, rows, calls, historical, now, state):
    source = dict(window=study.name, pointer=study.pointer, manifest=study.manifest, model=queue.status.RATE.model,
                  indices=[r['index'] for r in rows])
    item = dict(id=lane, grant=key, source=source)
    terminal = cycle.final_receipt(rows)
    failed = cycle.failed_receipt(rows, final=True)
    if terminal is None and failed is None:
        for row in rows:
            for stage in ('draft', 'audit'):
                phase = row[stage + '_state']
                if phase in ('held', 'rejected', 'inadmissible') or (stage == 'draft' and phase == 'failed'):
                    return dict(item, state='quarantined', reason=phase + '_' + stage)
        if any(r['draft_state'] == 'skipped' or r['audit_state'] in ('failed', 'success') for r in rows):
            return dict(item, state='quarantined', reason='invalid_chain')
        # A stopped grant can still have previously issued, independent calls in flight.
        if state == 'stopped' and not any('inflight' in (r['draft_state'], r['audit_state']) for r in rows):
            return dict(item, state='quarantined', reason='stopped_without_audit')
        if state == 'done':
            return dict(item, state='quarantined', reason='invalid_chain')
        return dict(item, state='pending')
    row = terminal or failed
    item.update(receipt_hash=digest(encode(rows)), terminal_index=row['index'])
    try:
        draft_id, drafted = _operation(calls, key, row, 'draft', now)
        audit_id, audited = _operation(calls, key, row, 'audit', now)
        hs._require(drafted <= audited)
    except hs.ERRORS:
        return dict(item, state='quarantined', reason='unverified_operations')
    item.update(draft_id=draft_id, audit_id=audit_id, draft_at=drafted, received_at=audited)
    if failed:
        return dict(item, state='quarantined', reason='failed_audit')
    card, reason = _extract(terminal, historical)
    if reason:
        return dict(item, state='quarantined', reason=reason)
    return dict(item, state='candidate', card=card)


def read(now=None, *, window=NAME):
    """Return signed lane provenance and sanitized proposals for local review."""
    now = time.time() if now is None else now
    if type(window) is not str or not _WINDOW.fullmatch(window):
        return dict(window=None, state='unknown', review_required=True, items=[])
    try:
        hs._require(type(now) in (int, float) and isfinite(now) and now > 0)
        study, = (s for s in queue.agenda.REGISTERED if s.name == window)
        hs._require(study.pointer == 'separation-' + window + '.json'
                    and re.fullmatch('[0-9a-f]{64}', study.manifest)
                    and _proposal_context(study.context))
        pointer = shift.LAB / study.pointer
        key = queue.status._read(pointer)
        hs._require(type(key) is str and re.fullmatch('[0-9a-f]{64}', key))
        _, plan, approval = queue.status._approval(pointer, key, now)
        hs._require(approval['key'] == key and approval['state'] == 'approved'
                    and plan['manifest'] == study.manifest and plan['lanes'] == list(study.lanes)
                    and plan['questions'] == list(study.questions) and plan['review_mode'] == 'final')
        steps, final = queue._window(study)
        report, rows = study_receipts.load_study(pointer, now=now)
        hs._require(final and report['review_mode'] == 'final' and report['independent'] is True
                    and report['state'] in ('active', 'ready', 'stopped', 'done')
                    and len(rows) == report['total'] == len(study.questions)
                    and all(type(r['index']) is int and r['index'] == i and r['question'] == q
                            for i, (r, q) in enumerate(zip(rows, study.questions), 1)))
        calls = {r['id']: r for r in report['calls']}
        hs._require(len(calls) == len(report['calls']))
        historical = {study_preflight._key(q) for questions, _ in study_preflight.BATCHES.values()
                      for q in questions}
        by_question = {r['question']: r for r in rows}
        items = [_item(study, key, lane, [by_question[q] for q in questions], calls, historical, now, report['state'])
                 for lane, questions in steps.items()]
        hs._require(queue.status._read(pointer) == key)
        return dict(window=window, state=report['state'], review_required=True, items=items)
    except hs.ERRORS:
        return dict(window=window, state='unknown', review_required=True, items=[])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--window', default=NAME, help='signed frege-questions or disjunction-questions window')
    parser.add_argument('--id', help='one signed proposal lane')
    parser.add_argument('--json', action='store_true', help='local review data only')
    args = parser.parse_args(argv)
    data = read(window=args.window)
    if args.id is not None:
        data['items'] = [item for item in data['items'] if item['id'] == args.id]
    if args.json:
        print(encode(data).decode())
    else:
        print(data['window'] or '未知窗口', data['state'], '仅供独立选题核对，未准入。')
        for item in data['items']:
            print(item['id'], item['state'], item.get('reason', ''), '签批', item['grant'])
            if 'draft_id' in item:
                print('  题号', item['terminal_index'], '提题', item['draft_id'], '复审', item['audit_id'],
                      '整组摘要', item['receipt_hash'])
            if 'card' in item:
                card = item['card']
                for label, value in zip(('题名', '命题', '追问一', '追问二', '增量', '判停'),
                                        (card['title'], card['goal'], *card['checks'], card['delta'], card['stop'])):
                    print(' ', label, value)
    return int(data['state'] == 'unknown' or not data['items'])


if __name__ == '__main__':
    raise SystemExit(main())
