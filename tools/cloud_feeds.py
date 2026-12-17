"""Six independent read-only feeds. Runs on the verification VM, no model access."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import base64
import hashlib
import json
from pathlib import Path
import sys
import time
import zlib

ROOT = Path('/srv/verification')
STATE = ROOT / 'feeds'


def emit(stream, data):
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
    encoded = base64.b64encode(zlib.compress(raw)).decode()
    print(stream, hashlib.sha256(raw).hexdigest(), encoded, flush=True)


def main():
    sys.path.insert(0, str(ROOT))
    import literature_watch as watch
    path = STATE / 'sources.json'
    cache = json.loads(path.read_bytes()) if path.exists() else {}
    with ThreadPoolExecutor(max_workers=len(watch.SOURCES)) as pool:
        while True:
            now = time.time()
            jobs = {pool.submit(watch._read, key):key for key in watch.SOURCES
                    if cache.get(key, {}).get('next', 0) <= now}
            for task in as_completed(jobs):
                name = jobs[task]
                rows = task.result()
                prev = cache.get(name, {})
                retry = 0 if rows is not None else min(4,prev.get('failures',0)+1)
                stamp = time.time()
                cache[name] = dict(rows=rows if rows is not None else prev.get('rows',[]), at=stamp,
                                   last_ok=prev.get('last_ok') if retry else stamp,failures=retry,
                                   next=now+(min(1800,120*(2**(retry-1))) if retry else 1800)-1)
                path.with_suffix('.tmp').write_text(json.dumps(cache))
                path.with_suffix('.tmp').replace(path)
            if jobs:
                emit('INSTITUTE_FEED', cache)
            emit('INSTITUTE_CHECK',dict(at=time.time(),ok=sum(r['failures']==0 for r in cache.values()),
                                        total=len(cache),checked=len(jobs)))
            time.sleep(max(1, 120-time.time()%120))


if __name__ == '__main__':
    main()
