"""Owner-authorized handoff of never-issued work on the current open invoice."""
import fcntl
import os
import sys
import time

from lab import shift
from tools import hypothesis_pool as pool, study_close

status = pool.status
grant = pool.grant


def require(ok):
    if not ok:
        raise PermissionError('not a verified current order')


def wait_for_opening(key, plan):
    """Debounce lease transfers before starting all admission workers."""
    x = plan['parallel']
    previous = set()
    while True:
        require(not grant.study._stopped() and time.time() + grant.RATE.timeout < plan['expires']
                and status._funded(key, plan) and not (study_close.RETIRED / key).exists())
        free = {i for i in range(x) if not (path := pool.POOL / f'seat-{i}').exists()
                or not pool._owner(path)}
        # The incumbent may hand the seat straight to its own next hypothesis.
        # A snapshot here never reserves a seat or authorizes a provider call.
        if free & previous or len(free) == x:
            return
        previous = free
        time.sleep(0.2 if free else 0.1)


def _settled(root, rows, report, settled, truncated):
    """A named, paid output-limit cut stays failed. Never forward its contents."""
    calls = report['calls']
    require(len(rows) == len(settled) == len(calls)
            and tuple(c['id'] for c in calls) == settled
            and all(c['confirmed_span'] for c in calls)
            and {p.name for p in (root.parent / 'timing').glob('*')} == set(rows))
    if truncated is None:
        require(not report['failed'] and all(c['state'] == 'success' for c in calls)
                and all(status._answer(root, row) for row in rows.values()))
        return
    require(truncated in rows and report['failed'] == 1
            and sum(c['state'] == 'failed' for c in calls) == 1
            and all(c['state'] in ('success', 'failed') for c in calls)
            and all(status._answer(root, row) for op, row in rows.items() if op != truncated))
    row = rows[truncated]
    status._invalid_answer(root, row)
    trace = status._read(root.parent / 'timing' / truncated)
    response = status.analysis_status._object(root, row['result'])
    require(row['assigned'] and row['expiry'] is None and row['cohort'] is None
            and row['plan'] is None and row['bound'] == grant.RATE.bound
            and 0 < row['cost'] <= row['bound'] and row['finished'] <= time.time()
            and trace['status'] == 200 and trace['state'] == trace['terminal'] == 'response.incomplete'
            and trace['incomplete_reason'] == 'max_output_tokens'
            and response['usage']['output_tokens'] == grant.RATE.max_tokens
            and round(report['spent'] * 1e9) == sum(v['cost'] for v in rows.values()))


def first(key, settled=(), *, truncated=None):
    pointer = shift.LAB / grant.POINTER
    require(status.astra_budget.ID.fullmatch(key) and status._pointer() == pointer
            and status._read(pointer) == key and pool.POOL.resolve() == pool.POOL)
    marker = pool.POOL / key
    require(marker.resolve() == marker and marker.is_file())
    require(len(set(settled)) == len(settled))
    with marker.open('rb') as old:
        fcntl.flock(old, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(old.read() == grant.POINTER.encode('ascii'))
        root, plan, decision = status._approval(pointer, key, time.time())
        x, _ = grant.pursuit.config(grant.agenda.CURRENT)
        require(plan == grant.plan(plan['start'], plan['expires']))
        wait_for_opening(key, plan)
        with (root.parent / grant.LOCK).open('rb') as ledger:
            fcntl.flock(ledger, fcntl.LOCK_EX | fcntl.LOCK_NB)
            require(status._pointer() == pointer and status._read(pointer) == key
                    and marker.stat().st_ino == os.fstat(old.fileno()).st_ino
                    and not (study_close.RETIRED / key).exists())
            r = status._report(pointer, key, time.time(), cadence=True)
            rows, paused, _, _ = status._ledger(root, decision)
            require(not paused and r['state'] == 'ready' and not r['reserved']
                    and not r['active'] and not r['held'] and not r['inadmissible']
                    and not grant.study._stopped() and status._funded(key, plan)
                    and time.time() + grant.RATE.timeout < plan['expires'])
            _settled(root, rows, r, settled, truncated)
            if not settled:
                require(not r['spent'] and r['first_sent'] is None)
            with status.review_integrity._ledger(root) as db:
                require(not db.execute('SELECT 1 FROM cohort_leases LIMIT 1').fetchone()
                        and not db.execute('SELECT 1 FROM cohort_throttle LIMIT 1').fetchone())
            study_close.POOL_ADMISSION = x
            grant._check_prior(shift.LAB / 'funding')
            prefix = 'settled' if settled else 'unsent'
            marker.rename(pool.POOL / f'{prefix}-{key}-{time.time_ns()}')
        print('verified prior receipts, reuse only', key[:12], len(settled), flush=True)
        return pool.run(key)


if __name__ == '__main__':
    os.umask(0o077)
    raise SystemExit(first(sys.argv[1], tuple(sys.argv[2:])))
