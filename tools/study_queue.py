"""Dispatch one signed study. Only the controller can reserve or send a call."""
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
from time import monotonic_ns


def _enqueue(stage, lane, index, ready, claimed):
    # The first entry in each lane has been eligible since claim number
    # 'claimed'. Appending to a busy lane must not reset that counter.
    if lane not in stage:
        stage[lane] = (deque(), claimed)
    stage[lane][0].append((index, ready))


def _take(stage, claimed):
    lane, (pending, since) = stage.popitem(last=False)
    index, ready = pending.popleft()
    if pending:
        stage[lane] = (pending, claimed + 1)
    return lane, index, ready, claimed - since


def run(queues, workers, submit):
    """Return 0 on exhaustion, 1 on a halt. The input uses zero-based topic indices.

    Each stage rotates nonempty directions and preserves FIFO within each.
    When both stages are ready, give drafts at least every third claim.
    Queue logs measure this invocation only, including any ledger replays.
    wait_ms runs from initial eligibility or draft completion to claim.
    head_skips counts other claims since reaching the front of this lane.
    With D directions, fewer than 3*D skips suffice while dispatch continues.
    Neither metric establishes a provider send, worker activity or acceptance.
    """
    if type(workers) is not int or workers < 1 or not callable(submit):
        raise ValueError("invalid study dispatcher")
    drafts, audits = OrderedDict(), OrderedDict()
    seen = set()
    start = monotonic_ns()
    for lane, (direction, items) in enumerate(queues.items(), 1):
        if not isinstance(direction, str) or not direction.strip():
            raise ValueError("invalid study direction")
        for index in items:
            if type(index) is not int or index < 0 or index in seen:
                raise ValueError("invalid or duplicate study index")
            seen.add(index)
            _enqueue(drafts, lane, index, start, 0)
    if not seen:
        return 0

    stopped, lock = Event(), Lock()
    claimed = consecutive_audits = 0

    def worker(_):
        nonlocal claimed, consecutive_audits
        try:
            while not stopped.is_set():
                with lock:
                    if stopped.is_set() or not (drafts or audits):
                        return
                    if audits and (not drafts or consecutive_audits < 2):
                        stage, pending = "audit", audits
                        consecutive_audits += 1
                    else:
                        stage, pending = "draft", drafts
                        consecutive_audits = 0
                    lane, index, ready, skips = _take(pending, claimed)
                    claimed += 1
                    number = claimed
                    wait_ms = (monotonic_ns() - ready) // 1_000_000
                print(f"study_queue claim={number} lane={lane} item={index+1} stage={stage} "
                      f"wait_ms={wait_ms} head_skips={skips}", flush=True)
                if stopped.is_set():
                    return
                state = submit(index, stage)
                if type(state) is not str or not (
                    state in ("done", "failed") or (stage == "audit" and state == "inadmissible")
                ):
                    stopped.set()
                    return
                if stage == "draft" and state == "done":
                    ready = monotonic_ns()
                    with lock:
                        _enqueue(audits, lane, index, ready, claimed)
        except Exception:
            stopped.set()
            print("study_queue halted=exception", flush=True)
        except BaseException:
            stopped.set()
            raise

    # Submit only worker loops. No provider call is waiting in an executor
    # backlog when a peer halts. A draft's worker can always take its audit.
    slots = min(workers, len(seen))
    with ThreadPoolExecutor(max_workers=slots) as pool:
        try:
            list(pool.map(worker, range(slots)))
        except BaseException:
            stopped.set()
            raise
    return int(stopped.is_set())
