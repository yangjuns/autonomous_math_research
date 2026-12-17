"""Pinned release verification on the disposable cloud worker. No API credentials."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = Path('/srv/verification')
PUBLIC = ROOT/'release'
RELEASE = 'v1.4.0'
PREFIX = 'INSTITUTE_V1 '
FILES = ('affine', 'depth-four', 'matching', 'projection', 'reveal', 'sat', 'subset', 'width')
MANIFEST = '0ec15956952417961c219d4173fd5476c111cd043d64e1d8d36ec13ca832afff'


def emit(**data):
    print(PREFIX+json.dumps(dict(at=time.time(), **data), separators=(',',':')), flush=True)


def inspect_public():
    # Untrusted future releases can raise a notice only. No downloaded code is executed here.
    url='https://api.github.com/repos/yangjuns/lean-complexity-notes/releases/latest'
    try:
        with urllib.request.urlopen(url,timeout=8) as res:
            return json.loads(res.read(2**18))['tag_name']!=RELEASE
    except (OSError,ValueError,KeyError,TypeError):
        return None


def job(name):
    start=time.time()
    try:
        done=subprocess.run([sys.executable,'-I',__file__,'check',name], cwd=PUBLIC,
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=1200)
        verdict='verified' if done.returncode==0 else 'failed'
        (ROOT/'reports'/name).write_bytes(done.stdout)
        return dict(state=verdict, start=start,end=time.time(),digest=sha256(done.stdout).hexdigest(),
                    targets=done.stdout.count(b'depends on axioms:')+done.stdout.count(b'does not depend on any axioms'))
    except (OSError, subprocess.TimeoutExpired):
        return dict(state='interrupted',start=start,end=time.time())


def main():
    path=PUBLIC/'SHA256SUMS'
    if sha256(path.read_bytes()).hexdigest()!=MANIFEST:
        raise ValueError('unexpected release')
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=PUBLIC,check=True)
    if sys.argv[1:2]==['check']:
        name=sys.argv[2]
        if name not in FILES:
            raise ValueError
        sys.path.insert(0,str(PUBLIC))
        from verify import verify
        print(verify(PUBLIC/name, str(ROOT/'lean/bin/lean')))
        return
    # Persist claims across restarts. No retries or synthetic work after the release is checked.
    claimed=ROOT/'reports/claimed'
    report=ROOT/'reports/done.json'
    tasks={}
    workers=ThreadPoolExecutor(max_workers=len(FILES))
    if not claimed.exists():
        claimed.touch(exist_ok=False)
        tasks={k:workers.submit(job,k) for k in FILES}
    rows=json.loads(report.read_text()) if report.exists() else {}
    sample=0
    while True:
        for k in list(tasks):
            if tasks[k].done():
                rows[k]=tasks.pop(k).result()
                report.with_suffix('.tmp').write_text(json.dumps(rows))
                report.with_suffix('.tmp').replace(report)
        changed=inspect_public() if time.time()>=sample else changed
        if time.time()>=sample:
            sample=time.time()+120
        emit(stage='patrol',cpus=os.cpu_count(),release=RELEASE,manifest=MANIFEST,
             active=sum(f.running() for f in tasks.values()), results=rows,new_release=changed,
             unexplained=len(FILES)-len(rows)-len(tasks))
        time.sleep(2 if tasks else max(1,120-time.time()%120))


if __name__=='__main__':
    main()
