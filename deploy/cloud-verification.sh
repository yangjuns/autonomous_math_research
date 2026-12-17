#!/bin/bash
set -euo pipefail
umask 022
exec >/dev/ttyS0 2>&1
trap 'echo INSTITUTE_ERROR_LINE_$LINENO' ERR
if test -f /etc/systemd/system/institute-verification.service; then
  systemctl start institute-verification.service
  exit
fi
systemctl stop ssh.socket ssh.service || true
echo INSTITUTE_PREPARE
export DEBIAN_FRONTEND=noninteractive
if ! command -v zstd >/dev/null; then
  apt-get -qq update
  apt-get -qq install -y zstd
fi
id verifier >/dev/null 2>&1 || useradd --system --no-create-home verifier
install -d /srv/verification/{release,lean}
install -d -o verifier -g verifier -m 700 /srv/verification/reports
cd /srv/verification
curl -fsSL --retry 3 --max-time 480 https://github.com/leanprover/lean4/releases/download/v4.19.0/lean-4.19.0-linux.tar.zst -o lean.zst
echo '6fe3ce97a58f44e2b3567d455b994eacec5bfe9ae7774f2a573444480ba813fe  lean.zst' | sha256sum --check
tar --zstd -xf lean.zst --strip-components=1 --no-same-owner -C lean
curl -fsSL --retry 3 --max-time 90 https://codeload.github.com/yangjuns/lean-complexity-notes/tar.gz/d6a2b3f9de6dcc9fb42f38028c10c7a2eff03c71 -o public.tgz
tar -xzf public.tgz --strip-components=1 --no-same-owner -C release
cat >worker.py <<'PY_WORKER'
__CLOUD_WORKER__
PY_WORKER
cat >/etc/systemd/system/institute-verification.service <<'UNIT'
[Unit]
Description=Independent release checks and two-minute cloud patrol
After=network-online.target
[Service]
User=verifier
Group=verifier
WorkingDirectory=/srv/verification
Environment=PATH=/srv/verification/lean/bin:/usr/bin:/bin LEAN_NUM_THREADS=6
ExecStart=/usr/bin/python3 -I -B -u /srv/verification/worker.py
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/srv/verification/reports
NoNewPrivileges=yes
Restart=on-failure
RestartSec=30
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now institute-verification.service
echo INSTITUTE_STARTED
