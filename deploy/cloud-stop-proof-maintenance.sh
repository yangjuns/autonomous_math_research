#!/bin/bash
# Retire this proof-maintenance workload only. Keep its SQLite journal and receipts.
set -euo pipefail
trap 'echo "PROOF_MAINTENANCE_ERROR_$LINENO" >/dev/ttyS0' ERR
test "$(/usr/bin/python3 -I -c 'import json;print(json.load(open("/opt/institute-proof-queue/run.json"))["run"])')" = "__RUN__"
units=(institute-proof-job@producer.service institute-proof-job@search-{0..11}.service institute-proof-job@review-{0..2}.service)
systemctl stop "${units[@]}"
systemctl disable "${units[@]}"
systemctl start institute-verification.service institute-feeds.service
for unit in "${units[@]}"; do
  if systemctl is-active --quiet "$unit" || systemctl is-enabled --quiet "$unit"; then exit 1; fi
done
systemctl is-active institute-verification.service institute-feeds.service
cd /var/lib/institute-proof-pool
runuser -u proofworker -- /usr/bin/python3 -I -B -c '
import sys,json,time
sys.path.insert(0,"/opt/institute-proof-queue")
from tools.proof_service import Queue,packet,cloud_catalog
from tools.proof_pool_worker import broadcast
cfg=json.load(open("/opt/institute-proof-queue/run.json"))
db=Queue("queue-"+cfg["run"]+".sqlite",cfg["run"])
report=packet(cfg,db,cloud_catalog(cfg))
report["stopped"]=True
broadcast(report)' >/dev/ttyS0
echo PROOF_MAINTENANCE_STOPPED___RUN__ >/dev/ttyS0
