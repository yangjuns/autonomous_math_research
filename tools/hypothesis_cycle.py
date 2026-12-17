"""Keep evidence, technical decisions, and candidate successors separate from API permissions."""
from pathlib import Path
import re
import unicodedata
from lab.store import digest, encode
from lab.providers import parse
from tools import hypothesis_status as hs, knowledge_view, pursuit

ROOT = hs.PLAN.parent
DECISIONS = ROOT / 'hypothesis-reviews'
ACTIONS = {
    'refuted':'限定反例已核对', 'continue':'调整前提后续查', 'replace':'停止当前路线',
    'formalize':'送形式化核验', 'proved':'已核验证明',
}


def _received(row, stage):
    answer = row.get(stage)
    return (row.get(stage + '_state') == 'success'
            and type(answer) is dict and set(answer) == {'claim', 'proof', 'limit'}
            and all(type(v) is str and v.strip() for v in answer.values()))


def paired(row):
    """Earlier per-step receipt formats may lack explicit delivery states."""
    return all(row[stage] and row.get(stage + '_state', 'success') == 'success'
               for stage in ('draft', 'audit'))


def _failed_audit(row):
    return (row.get('audit_state') == 'failed' and 'audit' in row and row['audit'] is None)


def _chain_terminal(rows, *, failed):
    """Apply the same prefix, early-stop and suffix rules to both audit outcomes."""
    if len(rows) not in (4, 8):
        return None
    terminal = None
    for i, row in enumerate(rows):
        if terminal is not None:
            if not (row['draft_state'] == 'skipped' and row['audit_state'] == 'unsent'
                    and row['draft'] is None and row['audit'] is None):
                return None
        elif not _received(row, 'draft'):
            return None
        elif row['audit_state'] == 'deferred':
            if row['audit'] is not None or pursuit.decisive(row['draft']):
                return None
        elif (_failed_audit(row) if failed else _received(row, 'audit')):
            if i + 1 < len(rows) and not pursuit.decisive(row['draft']):
                return None
            terminal = row
        else:
            return None
    return terminal


def final_receipt(rows):
    """Return the sole reviewed step of a complete chain of verified receipt rows."""
    return _chain_terminal(rows, failed=False)


def failed_receipt(rows, *, final=False):
    """Return a terminal audit failure for replacement only, never an academic result."""
    if final:
        return _chain_terminal(rows, failed=True)
    if not rows:
        return None
    terminal = rows[-1]
    if (_received(terminal, 'draft') and _failed_audit(terminal)
            and all(_received(r, 'draft') and _received(r, 'audit') for r in rows[:-1])):
        return terminal
    return None


def _replacement(record, evidence, rows, *, final=False):
    """Require an independent disposition explicitly tied to the missing audit."""
    failed = failed_receipt(rows, final=final)
    if record['action'] != 'replace' or record.get('targets') or failed is None:
        return False
    owner, reviewer = record['owner'], record['reviewer']
    if (not all(type(v) is str and re.fullmatch(r'[\w][\w.-]{0,63}', v) for v in (owner, reviewer))
            or unicodedata.normalize('NFKC', owner).casefold() == unicodedata.normalize('NFKC', reviewer).casefold()):
        return False
    text = evidence.decode('utf-8')
    hashes = set(re.findall(r'(?<![A-Za-z0-9_])[0-9a-f]{64}(?![A-Za-z0-9_])', text))
    return (re.search(r'(?<![A-Za-z0-9_-])' + re.escape(reviewer) + r'(?![A-Za-z0-9_-])', text) is not None
            and '无有效复审' in text and '改派' in text
            and digest(encode(failed)) in hashes
            and (record['receipt_hash'] in hashes or all(digest(encode(r)) in hashes for r in rows)))


def records(name, items, rows, *, final=False, include_failed=False):
    """Bind a decision to the full signed lane, including every skipped suffix row."""
    valid = {}
    for path in sorted(DECISIONS.glob(name+'-*.json')):
        try:
            raw = path.read_bytes()
            record = parse(raw)
            lane = record['id']
            evidence = ROOT / record['review']
            if (path.resolve()!=path or path.name!=name+'-'+digest(raw)+'.json'
                    or record['window'] != name or lane not in items or lane in valid
                    or record['action'] not in ACTIONS or evidence.resolve().parent != ROOT
                    or evidence.suffix != '.md' or digest(body := evidence.read_bytes())!=record['audit_hash']
                    or not record['finding'].strip() or not record['next'].strip()
                    or record['reviewer']==record['owner'] or not record['reviewer']
                    or record['action']=='proved' and not set(record['targets'])):
                continue
            parent = [rows[q] for q in items[lane]]
            if not parent or [r['question'] for r in parent] != list(items[lane]):
                continue
            if digest(encode(parent))!=record['receipt_hash']:
                continue
            complete = final_receipt(parent) is not None if final else all(paired(r) for r in parent)
            if not complete and not (include_failed and _replacement(record, body, parent, final=final)):
                continue
            if record['action']=='proved':
                from tools import theorem_library
                targets={t for e in theorem_library.read(current=True)['entries'] for t in e['targets']}
                if not set(record['targets']) <= targets:
                    continue
            valid[lane] = record
        except hs.ERRORS:
            continue
    return valid


def apply(name, steps, rows, counts, *, final=False):
    valid = records(name, steps, {r['question']:r for r in rows}, final=final, include_failed=True)
    for row in counts['items']:
        rec = valid.get(row['id'])
        if rec and (row['state'] == '待复核' or
                    row['state'] == '失败待复核' and rec['action'] == 'replace'):
            row.update(state=ACTIONS[rec['action']], evidence=rec['finding'], next=rec['next'])
            counts['review'] -= 1
    counts['decisions'] = len(valid)


def patrol():
    """Only aggregate counts and fixed action labels enter the operational review."""
    state=hs.read()
    feed=knowledge_view.read()
    window=dict((k,state.get(k)) for k in ('x','y','live','vacant','ready','review','rounds','decisions'))
    if window['live'] is not None:
        window['signed_ready'] = sum(row['state'] == '候补' for row in state['items'])
        window['replace_only'] = state.get('replace_only')
        window['last_steps'] = sum(row['state'] == '在途，独立复审中' or
                                   (row['state'].startswith('在途') and row['step'] + 1 >= row['limit'])
                                   for row in state['items'])
    window.update(sources=len(feed['sources']), fresh=sum(s['state']=='ok' for s in feed['sources']),
                  awaiting_scope=sum(not r['reviewed'] for r in feed['items']),
                  scoped=sum(r['reviewed'] for r in feed['items']), fetched=feed['at'])
    return window


def actions(data):
    if not data:
        return []
    out=[]
    if data['fresh']<data['sources']:
        out.append('有题录源过期或不可用。先核对上次成功时间和限流，不得把空结果视作无进展。')
    if data.get('review'):
        out.append(f"有 {data['review']} 条待主审登记。核验人与主审按题并行核对，不等整批。")
        if data.get('replace_only'):
            out.append(f"其中 {data['replace_only']} 条复审失败，只能登记改派。")
    if data.get('x') and data.get('ready') is not None and data.get('vacant') is not None:
        demand = data['vacant'] + data.get('last_steps', 0)
        signed = data.get('signed_ready', data['ready'])
        if data['vacant'] and signed:
            out.append('有空位且有候补。核对已签额度、活锁及上一笔回执，排除阻塞后立即补位。')
        if signed < data['ready']:
            out.append(f"有 {data['ready']-signed} 条候补尚未签批。先核对原题和整单授权，不能当成可立即派发的工作。")
        if signed <= demand:
            out.append(f"现有 {data['vacant']} 个空位、{data.get('last_steps', 0)} 条在做最后一步、"
                       f"{signed} 条已签候补。核对在办提题，按缺口并行安排远端思考岗。"
                       "只收可证伪的新题、例子与判停条件，先查旧反例。逐条筛选，获批即补位。")
    return out
