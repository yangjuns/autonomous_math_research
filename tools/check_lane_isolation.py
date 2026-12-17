"""Inspect actual signed sends across the shared pool. Never issues or resumes work."""
import argparse
from datetime import datetime
import json
import time

from lab.store import digest, encode
from tools import separation_status as status, study_receipts


def _order(pointer, now):
    key = status._read(pointer)
    root, plan, decision = status._approval(pointer, key, now)
    status._require(plan.get('rejection_policy') == status.grant.ISOLATION)
    ledger = status._ledger(root, decision)
    report = status._report(pointer, key, now, cadence=True)
    receipts = study_receipts._receipts(root, plan['questions'], ledger[0], report)
    calls = {c['id']: c for c in report['calls']}
    status._require(len(calls) == len(ledger[0]) == len(report['calls']))
    source = str(root.relative_to(status.shift.LAB))
    first, last = {}, {}
    for n, lane in enumerate(plan['lanes'], 1):
        first.setdefault(lane, n)
        last[lane] = n
    launches, exits, spans = [], [], []
    skipped, isolated, unmeasured = [], set(), []
    for n, (lane, question) in enumerate(zip(plan['lanes'], plan['questions'], strict=True), 1):
        if lane in isolated:
            skipped.append(n)
        if n == last[lane] and receipts[n-1]['audit_state'] == 'inadmissible':
            # The audit never went to the provider. There is no terminal time.
            unmeasured.append(n)
        for stage in status.STAGES:
            op = digest(encode([status.grant.GRANT, question, stage]))
            row = ledger[0].get(op)
            if row is None:
                continue
            status._require(lane not in isolated)
            call = calls.pop(digest(encode([source, op]))[:10])
            sent, _, _ = status._timing(root.parent, op, row['start'], row['finished'] or now)
            # Don't match a later launch across a call with uncertain timing.
            status._require(call['state'] != 'held')
            status._require(sent is not None and sent == call['start']
                            and (call['confirmed_span'] or call['state'] == 'inflight'))
            spans.append((sent, call['end'] or now))
            tag = f'{key[:12]}/{n}/{stage}'
            if stage == 'draft' and first[lane] == n:
                launches.append((sent, tag))
            if call['state'] == 'rejected':
                status._require(status._rejected(root, op, row))
                isolated.add(lane)
                exits.append((call['end'], tag, 'rejected'))
            elif n == last[lane] and call['end'] and (stage == 'audit' or call['state'] == 'failed'):
                exits.append((call['end'], tag, call['state']))
    status._require(not calls and skipped == report['skipped_indices']
                    and len(isolated) == report['rejected'])
    details = {k: report[k] for k in ('active', 'drafts', 'reviews', 'rejected', 'skipped_indices',
                                      'failed', 'held', 'spent', 'reserved', 'state')}
    details.update(order=key[:12], started=len(launches), retained_nusd=len(isolated) * plan['bound'],
                   unmeasured_final_audits=unmeasured)

    def unchanged():
        return (status._ledger(root, decision) == ledger and status._read(pointer) == key
                and status._approval(pointer, key, now) == (root, plan, decision))
    return details, launches, exits, spans, unchanged


def inspect(pointers):
    now = time.time()
    orders = [_order(p, now) for p in pointers]
    status._require(orders and len(set(pointers)) == len(orders) and all(o[-1]() for o in orders))
    starts = sorted(s for order in orders for s in order[1])
    exits = sorted(e for order in orders for e in order[2])
    spans = [s for order in orders for s in order[3]]
    events = []
    for end, tag, state in exits:
        # A temporal successor is observable. Concurrent workers need not have
        # reused the same kernel seat, and a send is never counted as acceptance.
        event = dict(terminal=tag, outcome=state, at=datetime.fromtimestamp(end).astimezone().isoformat())
        after = [(at, other) for at, other in starts if at >= end]
        if after:
            sent, next_tag = after[0]
            event.update(next_first_send=next_tag, gap_ms=round((sent - end) * 1000, 1))
        events.append(event)
    result = dict(orders=[o[0] for o in orders], events=events)
    if spans:
        elapsed = max(t for _, t in spans) - min(t for t, _ in spans)
        if elapsed > 0:
            result['mean_inflight'] = round(sum(b-a for a, b in spans) / elapsed, 4)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pointers', nargs='*', help='signed separation pointer filenames')
    args = parser.parse_args()
    try:
        selected = [study_receipts._select(p) for p in (args.pointers or [None])]
        status._require(all(selected))
        print(json.dumps(inspect(selected), ensure_ascii=False, indent=2))
    except status.analysis_status.ERRORS:
        parser.exit(1, 'No stable verified pool snapshot.\n')
