#!/bin/bash
# One-time switchover on the existing, idle, SSH-disabled verification instance.
set -euo pipefail
umask 022
trap 'echo "PROOF_QUEUE_STOP_LINE_$LINENO" >/dev/ttyS0' ERR
test -s /srv/verification/reports/done.json
test -x /srv/verification/lean/bin/lean
test -s /var/lib/institute-proof-pool/review/Lower.olean
test -s /var/lib/institute-proof-pool/research/Lower.olean
test ! -f /var/lib/institute-proof-pool/STOP
systemctl start institute-verification.service institute-feeds.service
dest=/opt/institute-proof-queue
if test -f "$dest/installed"; then exit 0; fi
# Every old task was terminal before boot. Allow the old unit to finish
# reading back its receipts without racing cache initialization.
systemctl disable institute-proof-pool.service
for i in $(seq 1 120); do
  if ! systemctl is-active --quiet institute-proof-pool.service; then break; fi
  sleep 1
done
test "$(systemctl show -p ActiveState --value institute-proof-pool.service)" = inactive
install -d -m755 "$dest/tools"
touch "$dest/tools/__init__.py"
__BUNDLE__
cat > "$dest/run.json" <<'CFG'
__CONFIG__
CFG
cat >/etc/systemd/system/institute-proof-job@.service <<'UNIT'
[Unit]
Description=Cloud proof queue %i
After=local-fs.target

[Service]
User=proofworker
WorkingDirectory=/var/lib/institute-proof-pool
ExecStart=/usr/bin/python3 -I -B -u -c "import sys,runpy; sys.path.insert(0,'/opt/institute-proof-queue'); runpy.run_module('tools.proof_service',run_name='__main__')" %i
PrivateTmp=yes
PrivateNetwork=yes
ProtectSystem=strict
ProtectHome=yes
ReadOnlyPaths=/srv/verification/release /srv/verification/lean
ReadWritePaths=/var/lib/institute-proof-pool
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX
CPUQuota=110%
MemoryMax=4G
TasksMax=64
Nice=5
LimitCORE=0
Restart=on-failure
RestartSec=5
StandardError=journal

[Install]
WantedBy=multi-user.target
UNIT
install -d -m755 /etc/systemd/system/institute-proof-job@producer.service.d
cat >/etc/systemd/system/institute-proof-job@producer.service.d/serial.conf <<'UNIT'
[Service]
StandardOutput=tty
TTYPath=/dev/ttyS0
StandardError=tty
RestartSec=10
UNIT
systemctl daemon-reload
units=(institute-proof-job@producer.service institute-proof-job@search-{0..11}.service institute-proof-job@review-{0..2}.service)
systemctl enable --now "${units[@]}"
systemctl is-active "${units[@]}"
touch "$dest/installed"
echo PROOF_QUEUE_READY >/dev/ttyS0
