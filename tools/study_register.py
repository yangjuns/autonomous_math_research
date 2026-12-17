"""Register a reviewed set of directions locally. Never issue a grant from this module."""
import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from lab import shift
from lab.store import digest, encode
from tools import separation_agenda as agenda, study_intake


def register(files, name, title, basis, expected):
    from tools import separation

    queue = agenda.REGISTRY
    queue.mkdir(exist_ok=True)
    if queue.resolve() != queue:
        raise ValueError('indirect agenda path')
    ledger = shift.LAB / "funding"
    with (ledger / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.lexists(shift.LAB / "research-pools" / "primary.json"):
            raise PermissionError("自主三池已接管，停止登记旧池新窗口")
        if tuple(agenda.registered()) != agenda.REGISTERED:
            raise ValueError("reopen the current registry before admission")
        if agenda.REGISTERED and not (shift.LAB / agenda.CURRENT.pointer).exists():
            raise ValueError("the preceding queue has not yet been authorized")
        separation._check_prior(ledger)
        # _check_prior excludes CURRENT. Include it before advancing the registry.
        from tools.study_close import checked_prior
        import time
        pointer = shift.LAB / agenda.CURRENT.pointer
        if pointer.exists():
            checked_prior(pointer, time.time())
        result = study_intake.prepare(files, name, title, basis)
        if (not re.fullmatch('[a-f0-9]{64}',expected) or digest(encode(result)) != expected
                or any(Path(path).name != path for path in files.values())):
            raise ValueError('mismatched direction, source, cost or reviewed text')
        record = dict(result, files=list(files.values()))
        raw = encode(record)
        target = queue / f"{len(agenda.REGISTERED)+1:06d}-{digest(raw)}.json"
        with tempfile.NamedTemporaryFile(dir=queue, prefix='.pending-', delete=False) as pending:
            pending.write(raw)
            pending.flush()
            os.fsync(pending.fileno())
        try:
            os.link(pending.name, target)
        finally:
            Path(pending.name).unlink(missing_ok=True)
        return target.name


if __name__ == "__main__":
    # Descriptor order fixes the order of the lanes. Confirmation binds the
    # full intake including the lane assignment and each decision gate.
    args = json.loads(Path(sys.argv[1]).read_text())
    if len(sys.argv) == 2:
        item = study_intake.prepare(**args)
        print(json.dumps(dict(review=digest(encode(item)), **item["preflight"])))
    elif len(sys.argv) == 3:
        print(register(**args, expected=sys.argv[2]))
    else:
        raise SystemExit('usage: python3 -m tools.study_register DESCRIPTOR [REVIEWED_DIGEST]')
