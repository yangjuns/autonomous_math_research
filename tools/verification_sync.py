"""Mirror only validated remote counters and public references. Never execute serial data."""
import base64
from datetime import datetime
import json
import re
import time
import zlib
from zoneinfo import ZoneInfo

import cloud_trial
import funding
from lab.providers import parse, unique
from lab.store import digest, encode
from tools import literature_watch as watch, reference_desk
from tools.cloud_verification import POINTER, ROOT
from tools.cloud_verification_worker import FILES, MANIFEST, RELEASE


def unpack(line):
    expected, payload = line.split()
    decoder = zlib.decompressobj()
    compressed = base64.b64decode(payload, validate=True)
    if base64.b64encode(compressed).decode() != payload:
        raise ValueError('invalid base64')
    raw = decoder.decompress(compressed, 2**20)
    if not decoder.eof or decoder.unused_data or digest(raw) != expected:
        raise ValueError('invalid feed')
    return parse(raw)


def timestamp(value, started, now):
    return type(value) in (int, float) and started <= value <= now+5


def valid_check(row, started, now):
    total = len(watch.SOURCES)
    return (isinstance(row, dict) and timestamp(row.get('at'), started, now)
            and type(row.get('total')) is int and row['total'] == total
            and type(row.get('ok')) is int and 0 <= row['ok'] <= total
            and type(row.get('checked', 0)) is int and 0 <= row.get('checked', 0) <= total)


def cache_time(cache, started, now):
    if not isinstance(cache, dict) or cache.keys() != watch.SOURCES.keys():
        raise ValueError('invalid source list')
    for record in cache.values():
        if not (isinstance(record, dict) and timestamp(record.get('at'), started, now)
                and type(record.get('failures')) is int and 0 <= record['failures'] <= 4
                and isinstance(record.get('rows'), list) and len(record['rows']) <= watch.MAX_ITEMS
                and (record['last_ok'] is None and record['failures']
                     or timestamp(record['last_ok'], started, now) and record['last_ok'] <= record['at'])):
            raise ValueError('invalid source')
        for item in record['rows']:
            if not (isinstance(item, dict)
                    and all(isinstance(item.get(k), str) for k in ('id','source','url','title','date'))
                    and isinstance(item.get('authors', ''), str)):
                raise ValueError('invalid source item')
    return max(record['at'] for record in cache.values())


def records(text, started, now):
    """Keep the newest valid sample per stream, independent of console order."""
    latest = {}
    stamps = {}

    def keep(name, at, row):
        if name not in stamps or at > stamps[name]:
            latest[name], stamps[name] = row, at

    # The verifier writes a single tagged JSON object. It can land between
    # the feed writer's label, digest and payload, even before its newline.
    decoder = json.JSONDecoder(object_pairs_hook=unique)
    pieces = []
    interrupted = False
    cursor = 0
    for marker in re.finditer(r'INSTITUTE_V1[ \t]+', text):
        try:
            row, end = decoder.raw_decode(text, marker.end())
            encode(row)  # Reject non-finite values and invalid Unicode.
            check(row, started, now)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
            continue
        keep('INSTITUTE_V1', row['at'], row)
        pieces.append(text[cursor:marker.start()])
        if pieces[-1] and not pieces[-1].endswith(('\r', '\n')):
            interrupted = True
        cursor = end
        if text.startswith('\r\n', cursor):
            cursor += 2
        elif text.startswith('\n', cursor):
            cursor += 1
    pieces.append(text[cursor:])
    # A label alone cannot identify a split frame. Require an intact SHA-256,
    # bounded zlib stream and the specific schema for either compressed type.
    # Also try the original frame boundaries when the verifier shared a
    # line. Removing its newline may otherwise join a valid packet to noise.
    packed = ''.join(pieces)
    if interrupted:
        packed += '\n' + text
    packed = re.sub(r'(?=INSTITUTE_(?:CHECK|FEED|V1))', '\n', packed)
    pattern = (r'(?:(INSTITUTE_CHECK|INSTITUTE_FEED)[ \t]+)?'
               r'((?<![0-9a-f])[0-9a-f]{64}[ \t]+[A-Za-z0-9+/]+={0,2})(?=\s|$)')
    for frame in re.finditer(pattern, packed):
        try:
            row = unpack(frame[2])
            if valid_check(row, started, now):
                if frame[1] != 'INSTITUTE_FEED':
                    keep('INSTITUTE_CHECK', row['at'], row)
            elif frame[1] != 'INSTITUTE_CHECK':
                keep('INSTITUTE_FEED', cache_time(row, started, now), row)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError, zlib.error):
            continue
    return latest


def last(text, name):
    return records(text, 0, time.time()).get(name)


def check(row, started, now):
    if not (isinstance(row, dict) and row.get('release') == RELEASE and row.get('manifest') == MANIFEST
            and type(row.get('cpus')) is int and row['cpus']==30 and timestamp(row.get('at'), started, now)
            and isinstance(row.get('results'), dict) and set(row['results']) == set(FILES)):
        raise ValueError('missing cloud record')
    results=list(row['results'].values())
    for r in results:
        if not (isinstance(r, dict) and timestamp(r.get('start'), started, now)
                and timestamp(r.get('end'), started, now) and r['start'] < r['end'] <= row['at'] and
                r['state'] in ('verified','failed','interrupted')):
            raise ValueError('invalid cloud times')
        if r['state']=='verified' and not re.fullmatch('[a-f0-9]{64}', r['digest']):
            raise ValueError('missing compiler receipt')
    peak=max(sum(r['start'] <= t['start'] < r['end'] for r in results) for t in results)
    return dict(at=row['at'],passed=sum(r['state']=='verified' for r in results),peak=peak,
                seconds=round(max(r['end'] for r in results)-min(r['start'] for r in results),2),
                changed=row['new_release'] if type(row.get('new_release')) is bool else None)


def collect(cache, started, now):
    if not cache or set(cache)!=set(watch.SOURCES):
        return
    path=watch.OUTPUT
    prior=funding.read(path) if path.exists() else {'at':0,'items':[]}
    if prior.get('origin') == 'local':
        return  # Never let a delayed legacy frame replace the local catalogue.
    at=cache_time(cache, started, now)
    if not prior['at'] < at <= now+5:
        return
    rows={r['id']:r for r in prior['items']}
    sources=[]
    for name in watch.SOURCES:
        record=cache[name]
        ok=record['failures']==0
        sources.append(dict(name=name,state='ok' if ok else 'failed',last_ok=record['last_ok'],
                            count=len(record['rows']) if ok else 0))
        for row in record['rows']:
            if (row['source']!=name or not reference_desk.valid_url(row['url']) or
                    watch.BLOCKED.search(row['title']) or watch.UNSAFE.search(row['title'])
                    or len(row['title'])>480 or not isinstance(row['id'],str)):
                continue
            item={k:row[k] for k in ('id','source','url','title','date','authors') if k in row}
            rows[item['id']]=watch.merge_item(rows.get(item['id']), item, at)
    unique={}
    for item in sorted(rows.values(),key=lambda r:r['first_seen']):
        key=item['id'] if item['source'] in watch.REPOS else re.sub(r'\s+','',item['title'].casefold())
        unique.setdefault(key,item)
    kept=[]
    for name in watch.SOURCES:
        group=[v for v in unique.values() if v['source']==name]
        kept.extend(sorted(group,key=lambda r:(r['first_seen'],r['date']),reverse=True)[:watch.MAX_ITEMS])
    data=dict(at=at,sources=sources,items=sorted(kept,key=lambda r:(r['date'],r['first_seen']),reverse=True))
    for key in ('version_scan', 'collector'):
        if key in prior:
            data[key]=prior[key]
    index=reference_desk.snapshot(data)
    funding.save(path,data)
    funding.save(path.parent/'references.json',index)


def _after_boot(work, job, sampled_at, locked_at):
    """Check this receiver's own deployment before handing it an earlier serial cut."""
    path = work / "boot.json"
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    if work.name == "lookahead":
        identity, anchor, stamp = "run", work / "plan.json", "start"
    else:
        identity, anchor, stamp = "deployment", work / "installation.json", "at"
    for evidence in (path, anchor):
        if evidence.resolve() != evidence or not evidence.is_file() or evidence.stat().st_nlink != 1:
            raise ValueError("untrusted deployment evidence")
    boot = funding.read(path)
    plan = funding.read(anchor)
    if not (isinstance(boot, dict) and set(boot) == {identity, "requested"}
            and isinstance(plan, dict) and isinstance(boot[identity], str)
            and re.fullmatch("[0-9a-f]{64}", boot[identity]) and boot[identity] == plan.get(identity)
            and type(plan.get(stamp)) in (int, float) and type(boot["requested"]) in (int, float)
            and job["started"] <= plan[stamp] <= boot["requested"] < job["expires"]
            and boot["requested"] <= locked_at):
        raise ValueError("invalid deployment boot record")
    # Heartbeats must be strictly newer than the boot request and no newer
    # than the sample. The later lock time is never a receipt timestamp.
    return boot["requested"] < sampled_at


def sync():
    from tools.lean_handoff import switched
    if switched() or not POINTER.is_file():
        return
    folder,plan=cloud_trial._load(ROOT,funding.read(POINTER))
    job=funding.read(folder/'job.json')
    if time.time()>=job['expires'] or job['state']!='running':
        return
    if (job['key']!=folder.name or job['decision']!='approved' or not plan.get('verification')
            or job['instance_id']!=cloud_trial._instance(plan,'describe','--format=value(id)',timeout=10)):
        raise ValueError('wrong instance')
    text=cloud_trial._instance(plan,'get-serial-port-output','--port=1',timeout=15)
    now=time.time()
    if now >= job['expires']:
        return
    samples = records(text, job['started'], now)
    with cloud_trial._lock(folder):
        if switched():
            return
        locked_at = time.time()
        summary = merge(folder, job, samples, now)
        # Only the local collector owns discovery and references.
        if _after_boot(folder / "lookahead", job, now, locked_at):
            from tools.lookahead_cloud import receive
            receive(folder, text, now)
        if _after_boot(folder / "clock-agent", job, now, locked_at):
            from tools import clock_agent_deploy
            clock_agent_deploy.receive(folder, text, now)
        if _after_boot(folder / "lean-queue", job, now, locked_at):
            from tools import lean_queue_deploy
            lean_queue_deploy.receive(folder, text, now)
    print(summary)


def merge(folder, job, samples, now):
    started = job['started']
    rollup = folder/'rollup.json'
    metrics = folder/'metrics.json'
    row = samples.get('INSTITUTE_V1')
    saved = funding.read(rollup) if rollup.exists() else None
    if saved is not None:
        try:
            check(saved, started, now)
        except (ValueError, KeyError, TypeError):
            pass
        else:
            if row is None or saved['at'] >= row['at']:
                row = saved
    summary = check(row, started, now)
    previous = funding.read(metrics) if metrics.exists() else {}
    feed = samples.get('INSTITUTE_CHECK')
    # Reuse only the original receipt time. Missing heartbeats must still expire.
    prior = dict(at=previous.get('feed_at'), ok=previous.get('feeds'), total=len(watch.SOURCES))
    if valid_check(prior, started, now) and (not feed or prior['at'] >= feed['at']):
        feed = prior
    if feed:
        summary.update(feeds=feed['ok'], feed_at=feed['at'])
    summary['expires'] = job['expires']
    if row != saved:
        funding.save(rollup, row)
    if summary != previous:
        funding.save(metrics, summary)
    return summary


def display(now):
    try:
        if (ROOT / "lean-on-demand.json").exists():
            from tools.lean_demand import display as demand_display
            return demand_display(now)
        key=funding.read(POINTER)
        if not re.fullmatch('[0-9a-f]{64}',key):
            return
        row=funding.read(ROOT/key/'metrics.json')
        live=now<row['expires'] and -5<=now-row['at']<=280
        sources=row.get('feeds') if now<row['expires'] and -5<=now-row.get('feed_at',0)<=280 else None
        return dict(live=live,feeds=sources,verified=row['passed'],peak=row['peak'],seconds=row['seconds'],
                    changed=row['changed'] if live else None,
                    expires=datetime.fromtimestamp(row['expires'],ZoneInfo('America/Los_Angeles')).strftime('%m-%d %H:%M'))
    except (ValueError, OSError, KeyError, TypeError, OverflowError):
        return None


def need_local(now):
    status=display(now)
    if status and status['feeds']==len(watch.SOURCES):
        try:
            stream=funding.read(watch.OUTPUT)
            index=funding.read(watch.OUTPUT.parent/'references.json')
            return not (stream['at']==index['at'] and 0 <= now-stream['at'] < 2400
                        and watch.fresh_sources(stream, now)==set(watch.SOURCES)
                        and stream.get('collector')==watch.collector_revision()
                        and type(stream.get('version_scan')) in (int,float)
                        and 0 <= now-stream['version_scan'] < 1650)
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return True


if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--discover']:
        from tools import knowledge_feed, local_discovery
        knowledge_feed.refresh()
        local_discovery.build()
        raise SystemExit(0)
    if sys.argv[1:]==['--fallback']:
        raise SystemExit(0 if need_local(time.time()) else 1)
    sync()
