"""One OS lease per hypothesis across all separately approved work orders."""
import fcntl
import os
from pathlib import Path
from threading import Event, Lock, local
import time

from lab import shift
from tools import separation as grant, separation_status as status, pursuit

POOL = shift.LAB / 'hypothesis-pool'
_lease = local()


def _owner(path):
    """A leftover path is never a lock. Match a kernel flock by device and inode."""
    if path.resolve() != path:
        raise PermissionError('indirect pool entry')
    st = path.stat()
    identity = f'{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}'
    for line in Path('/proc/locks').read_text().splitlines():
        parts = line.split()
        if parts[1:4] == ['FLOCK', 'ADVISORY', 'WRITE'] and parts[5] == identity:
            return int(parts[4])
    return None


class _Handoff(PermissionError):
    """Only an unseated waiter may resample these explicit transitions."""


def _check_pending(root, decision):
    # A healthy report classifies a connecting or just-finished leased call
    # as held until it has both a stable timing record and a settlement.
    rows, paused, _, _ = status._ledger(root, decision)
    if paused:
        raise PermissionError('prior paused')
    for op, row in rows.items():
        if row['cost'] is not None:
            continue
        if not status.astra_budget.ID.fullmatch(op):
            raise PermissionError('unsettled prior result')
        if not row['breach'] and row['result'] is not None and status._rejected(root, op, row):
            continue  # retained reservation, no live lease
        if (row['breach'] or row['result'] is not None or row['settled'] is not None
                or row['terminal'] is not None or row['expiry'] is None
                or time.time() >= min(row['expiry'], row['start'] + grant.RATE.timeout)):
            raise PermissionError('unsettled prior result')
        trace = root.parent / 'timing' / op
        if not os.path.lexists(trace) and 0 <= time.time() - row['start'] < 2:
            continue  # the reservation may precede the first connecting snapshot
        data = status._read(trace)
        if data.get('state') == 'error':
            plan = status._read(root.parent / 'plan.json')
            if plan.get('rejection_policy') == grant.ISOLATION:
                # A terminal frame precedes settlement under the grant lock.
                # The caller can only wait here, never admit on the trace alone.
                status._refusal_digest(root.parent, op)
                continue
        if (data.get('status', 200) != 200 or 'reason' in data or 'error_code' in data
                or data.get('state') not in ('connecting', 'sent', 'headers', 'response.created',
                                             'response.in_progress', 'data', 'response.completed',
                                             'response.incomplete', 'json')):
            raise PermissionError('unconfirmed prior transport')


def _terminal(r):
    """Count questions exactly once, including unsent steps of a rejected lane."""
    return (r['reviews'] + r.get('intermediate', 0) + r['failed'] + r['inadmissible']
            + r.get('rejected', 0) + r.get('skipped', 0))


def live(pointer, key, now, x, *, changed=None):
    """Return the number of seats to withhold from the pool for a legacy tail."""
    if type(x) is not int or not 1 <= x <= 100 or status._read(pointer) != key:
        raise PermissionError('invalid pool reference')
    root, plan, decision = status._approval(pointer, key, now)
    if not plan.get('parallel'):
        raise PermissionError('unverified grant')
    try:
        r = status._report(pointer, key, now)
    except ValueError:
        # The report rejects rows newer than its cutoff. Require evidence
        # of a concurrent commit before treating a rejected cut as transient.
        if changed is not None and changed():
            raise _Handoff('ledger_changed') from None
        raise
    if r['held']:
        if (changed is None or r['state'] not in ('active', 'ready') or plan['parallel'] != x
                or not status._funded(key, plan) or status._read(pointer) != key):
            raise PermissionError('unverified or held grant')
        _check_pending(root, decision)
        raise _Handoff('leased_transition')
    terminal = _terminal(r)
    if terminal == r['total'] and not r['active']:
        return 0
    if (r['state'] not in ('active', 'ready') or plan['parallel'] != x
            or not status._funded(key, plan)):
        raise PermissionError('inactive pool')
    marker = POOL / key
    if os.path.lexists(marker):
        owner = _owner(marker)
        if marker.read_bytes() != pointer.name.encode('ascii'):
            raise PermissionError('invalid pool marker')
        if not owner:
            if changed is not None and changed():
                raise _Handoff('owner_transition')
            raise PermissionError('missing pool owner')
        seats = sum(_owner(p) == owner for i in range(x) if (p := POOL / f'seat-{i}').exists())
        if seats < r['active'] or _owner(marker) != owner:
            if changed is not None and changed():
                raise _Handoff('seat_transition')
            raise PermissionError('unleased live hypothesis')
        return 0
    if (r['active'] and terminal + r['active'] == r['total']
            and r['stages']['audit'] == r['active']):
        return r['active']
    raise PermissionError('older worker lacks an enforceable slot')


def owns(key, lane):
    return getattr(_lease, 'active', None) == (key, lane)


def run(key):
    POOL.mkdir(mode=0o700, exist_ok=True)
    if POOL.resolve() != POOL:
        raise ValueError('invalid pool')
    item = grant.agenda.CURRENT
    x, _ = pursuit.config(item)
    pointer = shift.LAB / item.pointer
    _, plan, _ = status._approval(pointer, key, time.time())
    if status._read(pointer) != key or plan != grant.plan(plan['start'], plan['expires']):
        raise PermissionError('changed grant')
    queues = {}
    for i, lane in enumerate(item.lanes):
        queues.setdefault(lane, []).append(i)
    # Admission has already checked every older order including closed invoices.
    # Only the still active orders can consume seats. A lost controller fails closed.
    prior = []
    for old in grant.agenda.STUDIES:
        p = shift.LAB / old.pointer
        if old == item or not pursuit.config(old) or not p.exists():
            continue
        previous = status._read(p)
        if (shift.LAB / 'funding' / 'retired-studies' / previous).exists():
            from tools.study_close import checked_prior
            checked_prior(p, time.time())
            continue
        root, _, _ = status._approval(p, previous, time.time())
        with status.review_integrity._ledger(root) as db:
            version = db.execute('PRAGMA data_version').fetchone()
            try:
                r = status._report(p, previous, time.time())
            except ValueError:
                if db.execute('PRAGMA data_version').fetchone() == version:
                    raise
                # A concurrent commit crossed this first cutoff. Keep that
                # order in both seat checks. Never admit on the failed read.
                prior.append((p, previous))
                continue
        if r['active'] or r['held'] or _terminal(r) != r['total']:
            prior.append((p, previous))
    stopped = Event()
    admission = Lock()
    leases = {}

    def check():
        if (stopped.is_set() or grant.study._stopped() or time.time() + grant.RATE.timeout >= plan['expires']
                or not status._funded(key, plan) or status._read(pointer) != key):
            raise PermissionError('dispatch stopped')

    def prior_seats():
        busy = 0
        for p, old_key in prior:
            # Observe commits from the same read-only connection across
            # the snapshot and kernel ownership checks. Never lock a writer.
            root, _, _ = status._approval(p, old_key, time.time())
            with status.review_integrity._ledger(root) as db:
                version = db.execute('PRAGMA data_version').fetchone()

                def changed():
                    return db.execute('PRAGMA data_version').fetchone() != version

                busy += live(p, old_key, time.time(), x, changed=changed)
        return busy

    def try_seat(lane):
        busy = prior_seats()
        for j in range(busy, x):
            fd = os.open(POOL / f'seat-{j}', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                continue
            except BaseException:
                os.close(fd)
                raise
            try:
                if j < prior_seats():
                    raise PermissionError('another controller still occupies this seat')
                check()
            except BaseException:
                os.close(fd)  # even a provisional seat is released before resampling
                raise
            leases[lane] = fd
            return True
        return False

    def acquire(lane):
        samples = 0
        scan_at = 0
        while not stopped.is_set():
            check()
            # Full kernel seats only defer an expensive read, never grant admission.
            # Revalidate the ledger at least once per second even while full.
            if time.monotonic() < scan_at and all(
                    (p := POOL / f'seat-{j}').exists() and _owner(p) for j in range(x)):
                stopped.wait(0.1)
                continue
            try:
                acquired = try_seat(lane)
            except _Handoff as transient:
                # A known transition blocks new seats until a stable double read.
                # Slow reads alone must not cancel already leased hypotheses.
                if not samples:
                    slow_at = time.monotonic() + 2
                    slow = False
                    print('pool phase=waiting reason=' + transient.args[0], flush=True)
                samples += 1
                if not slow and time.monotonic() >= slow_at:
                    slow = True
                    print(f'pool phase=deferred samples={samples}', flush=True)
                stopped.wait(0.5 if slow else 0.1)
                continue
            if samples:
                print(f'pool phase=stable samples={samples}', flush=True)
                samples = 0
            if acquired:
                return
            scan_at = time.monotonic() + 1
            stopped.wait(0.1)
        raise PermissionError('queue cancelled')

    def halt(i, stage, phase, exc):
        if not stopped.is_set():
            stopped.set()
            print(f'pool halt phase={phase} item={i+1} stage={stage} error={type(exc).__name__}', flush=True)

    final = pursuit.final_review(item)
    # Each lane is owned by one worker, including during authenticated replays.
    failure_limit = plan.get('draft_failure_limit') if final else None
    failures = {lane: 0 for lane in queues}

    def submit(i, stage):
        lane = item.lanes[i]
        phase = 'admission'
        if stage == 'draft' and i == queues[lane][0]:
            # One waiter per order. Never hold this lock through a provider call.
            with admission:
                try:
                    acquire(lane)
                except BaseException as exc:
                    halt(i, stage, phase, exc)  # signal before waking the next waiter
                    raise
        try:
            check()
            if lane not in leases:
                raise PermissionError('missing lease')
            # Never place an operation, reservation or provider call in a retry loop.
            phase = 'call'
            _lease.active = key, lane
            try:
                result = grant.call(i, stage)
            finally:
                _lease.active = None
            state = result['state']
            if failure_limit and stage == 'draft':
                failures[lane] = failures[lane] + 1 if state == 'failed' else 0
                if failures[lane] >= failure_limit:
                    os.close(leases.pop(lane))
                    print(i + 1, stage, state, result['usd'], 'draft_limit', flush=True)
                    return 'draft_limit'
            if (final and stage == 'draft' and state == 'done' and i != queues[lane][-1]
                    and not pursuit.decisive(grant.parse(result['text']))):
                state = 'intermediate'
            elif (final and stage == 'audit' and state in ('done', 'failed', 'inadmissible')):
                # Only the last question or an explicit early conclusion is audited.
                os.close(leases.pop(lane))
                print(i + 1, stage, state, result['usd'], flush=True)
                return 'concluded'
            elif state == 'rejected':
                if result['usd'] is not None:
                    raise PermissionError('inconsistent rejection receipt')
                os.close(leases.pop(lane))
            elif state not in ('done', 'failed') and not (stage == 'audit' and state == 'inadmissible'):
                stopped.set()
            elif i == queues[lane][-1] and (stage == 'audit' or state != 'done'):
                os.close(leases.pop(lane))
        except Exception as exc:
            halt(i, stage, phase, exc)
            raise
        print(i + 1, stage, state, result['usd'], flush=True)
        return state

    with (POOL / key).open('xb') as marker:
        fcntl.flock(marker, fcntl.LOCK_EX)
        marker.write(item.pointer.encode('ascii'))
        marker.flush()
        try:
            return pursuit.run(queues, x, submit, stopped)
        finally:
            stopped.set()
            for fd in leases.values():
                os.close(fd)
