"""One-time handoff from both cloud shards to metered proposals. No replay."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import time

import funding
from lab import shift
from tools import analysis_fleet as fleet, analysis_grant as grant, astra_access


def main():
    config=funding.read(fleet.POINTER)
    if config["expires"]-time.time()<2700 or not astra_access.read_key():
        raise RuntimeError("expired or unavailable")
    with ThreadPoolExecutor(2) as peers:
        frames=list(peers.map(fleet.exchange,range(2)))
    if not all(x and not x["stopped"] and x["revision"]==-1 for x in frames):
        raise RuntimeError("shard unavailable or not fresh")
    ids=[i for x in frames for i in x["producers"]]
    if sorted(ids)!=list(range(30)):
        raise RuntimeError("incomplete producer set")
    key=grant.activate(int(time.time()),int(config["expires"]))
    folder=shift.LAB/"funding"/key
    funding.save(folder/"fleet.json",config)
    print("both shards confirmed",len(ids),"proposals authorized",flush=True)
    with ThreadPoolExecutor(30) as pool:
        jobs={pool.submit(grant.call,i,"propose"):i for i in ids}
        for item in as_completed(jobs):
            reply=item.result()
            print("proposal",jobs[item],reply["state"],reply.get("http_status"),flush=True)
    funding.save(folder/"producer-finished.json",dict(finished=time.time(),count=len(jobs)))


if __name__=="__main__":
    main()
