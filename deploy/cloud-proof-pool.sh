#!/bin/bash
set -euo pipefail
umask 022
exec >/dev/ttyS0 2>&1
trap 'echo PROOF_POOL_STOP_LINE_$LINENO' ERR
test -s /srv/verification/reports/done.json
test -x /srv/verification/lean/bin/lean
systemctl start institute-verification.service institute-feeds.service
if test -e /etc/systemd/system/institute-proof-pool.service; then
  test ! -f /opt/institute-proof-pool/subgoals-installed || exit 0
  test "$(sha256sum /opt/institute-proof-pool/worker.py | cut -f1 -d' ')" = "__OLD_DIGEST__"
  systemctl stop institute-proof-pool.service
fi
id proofworker >/dev/null 2>&1 || useradd --system --no-create-home proofworker
install -d -m 755 /opt/institute-proof-pool
install -d -m 700 -o proofworker -g proofworker /var/lib/institute-proof-pool
cat >/opt/institute-proof-pool/worker.py <<'PROOF_PY'
__PROOF_PY__
PROOF_PY
cat >/opt/institute-proof-pool/run.json <<'PROOF_CONFIG'
__PROOF_CONFIG__
PROOF_CONFIG
cat >/etc/systemd/system/institute-proof-pool.service <<'UNIT'
[Unit]
Description=Independent Lean searches across the institute's public statement queues
After=local-fs.target

[Service]
User=proofworker
WorkingDirectory=/var/lib/institute-proof-pool
ExecStart=/usr/bin/python3 -I -B -u /opt/institute-proof-pool/worker.py
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
PrivateTmp=true
PrivateNetwork=yes
ProtectSystem=strict
ProtectHome=yes
ReadOnlyPaths=/srv/verification/release /srv/verification/lean
ReadWritePaths=/var/lib/institute-proof-pool
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX
CPUQuota=1600%
MemoryMax=64G
TasksMax=512
Nice=5
LimitCORE=0
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
UNIT
__HANDOFF__
systemctl daemon-reload
systemctl enable --now institute-proof-pool.service
systemctl is-active institute-proof-pool.service institute-feeds.service institute-verification.service
echo PROOF_POOL_READY
