"""A read-only projection of the active Astra review grant and its own receipts."""
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import funding
from lab import shift
from lab.store import digest, encode
from tools import pro_review, review_integrity


def read(now):
    try:
        key = funding.read(shift.LAB / pro_review.POINTER)
        folder, plan = funding.load(shift.LAB / 'funding', key)
        receipt = funding.read(folder / 'decision.json')
        if not (receipt['key'] == key and receipt['state'] == 'approved'
                and receipt['cap'] == plan['cap'] == pro_review.CAP
                and plan['provider']['model'] == pro_review.RATE.model
                and plan['reasoning_effort'] == 'max' and plan['expires'] == receipt['expires']):
            return None
        root = folder / 'trial'
        spent = active = held = failed = completed = 0
        last = receipt['time']
        with review_integrity._ledger(root) as db:
            db.execute('BEGIN')
            spec, = db.execute('SELECT spec FROM claims WHERE id=? AND current=1',
                               (pro_review.GRANT,)).fetchone()
            if not pro_review.api.ID.fullmatch(spec):
                return None
            grant = funding.read(root / 'objects' / spec)
            if digest(encode(grant)) != spec or grant['decision'] != receipt:
                return None
            for op, cost, result, breach, settled, start, expiry in db.execute("""
                SELECT m.id,m.cost,m.result,m.breach,m.settled,
                    (SELECT min(at) FROM history WHERE attempt=m.id AND actor=? AND outcome='started'),
                    (SELECT max(expiry) FROM cohort_leases WHERE operation=m.id AND cohort=?)
                FROM model_calls m""", (pro_review.RATE.model, grant['cohort'])):
                last = max(last, settled or start or 0)
                if cost is None:
                    if (not result and not breach and start and expiry and receipt['time'] <= start <= now
                            and now < min(expiry, plan['expires'], start+pro_review.RATE.timeout)):
                        active += 1
                    else:
                        held += 1
                    continue
                spent += cost
                if not result or not settled or breach or not pro_review.api.ID.fullmatch(result):
                    failed += 1
                    continue
                raw = (root / 'objects' / result).read_bytes()
                item = pro_review.parse(raw)
                if (digest(raw) == result and item.get('model') == pro_review.RATE.model
                        and item.get('usage', {}).get('cost_nusd') == cost and item.get('text')
                        and not item.get('error')):
                    completed += 1
                else:
                    failed += 1
        state = ('待核账' if held else '异常停派' if failed else '审查中' if active else
                 '已到期' if now >= plan['expires'] else '已停派' if pro_review._stopped() else
                 '已达次数上限' if completed >= pro_review.MAX_CALLS else '待新材料' if completed else '待首次回执')
        return dict(model='GPT-6.3 Astra', effort='max', active=active, completed=completed,
                    held=held, failed=failed, spent=spent/1e9, cap=plan['cap']/1e9, state=state,
                    at=datetime.fromtimestamp(last, ZoneInfo('America/Los_Angeles')).strftime('%m-%d %H:%M:%S'))
    except review_integrity.ERRORS + (sqlite3.Error,):
        return None
