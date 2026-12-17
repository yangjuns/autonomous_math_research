"""Read only CPU utilization of the pinned VM, never proxy or log tokens."""
from datetime import datetime, timezone
import http.client
import json
import subprocess
import time
from urllib.parse import urlencode

from cloud_office import lease


def aggregate(points, now):
    valid = sorted((t, v) for t,v in points if now-600<=t<=now and 0<=v<=110)[-5:]
    if valid:
        return dict(at=valid[-1][0], cpu=round(sum(v for _,v in valid)/len(valid),1),
                    samples=len(valid))


def sample():
    _, plan, job = lease()
    now = time.time()
    if job['decision'] != 'approved' or job['expires'] <= now:
        return None
    query = 'metric.type="compute.googleapis.com/instance/cpu/utilization" AND resource.type="gce_instance" AND resource.labels.instance_id="'+str(job['instance_id'])+'"'
    def stamp(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()
    path = '/v3/projects/'+plan['project']+'/timeSeries?'+urlencode({
        'filter':query,'interval.endTime': stamp(now),'interval.startTime':stamp(now-900)})
    token = subprocess.run([plan['cli'], 'auth', 'print-access-token'], capture_output=True,
                           check=True, timeout=15).stdout.decode().strip()
    conn = http.client.HTTPSConnection('monitoring.googleapis.com', timeout=10)
    try:
        conn.request('GET', path, headers={'Authorization':'Bearer '+token})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(response.status)
        series, = json.load(response)['timeSeries']
        if series['resource']['labels']['instance_id'] != str(job['instance_id']):
            raise ValueError('instance mismatch')
        points = [(datetime.fromisoformat(p['interval']['endTime'].replace('Z','+00:00')).timestamp(),
                   p['value']['doubleValue']*100) for p in series['points']]
        return aggregate(points, now)
    finally:
        conn.close()
