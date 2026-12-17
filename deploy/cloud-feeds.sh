#!/bin/bash
set -eu
exec >/dev/ttyS0 2>&1
test -s /srv/verification/reports/done.json
cd /srv/verification
install -d -o verifier -g verifier -m 700 feeds
cat >literature_watch.py <<'FEED_PY'
__SOURCE__
FEED_PY
cat >cloud_feeds.py <<'WORKER_PY'
__WORKER__
WORKER_PY
cat > /etc/systemd/system/institute-feeds.service <<'UNIT'
[Unit]
Description=Read-only scholarly feeds and retry of failed sources
After=network-online.target
[Service]
User=verifier
Group=verifier
WorkingDirectory=/srv/verification
ExecStart=/usr/bin/python3 -I -B -u /srv/verification/cloud_feeds.py
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/srv/verification/feeds
NoNewPrivileges=yes
Restart=on-failure
RestartSec=60
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now institute-feeds.service
systemctl is-active institute-feeds.service institute-verification.service
echo INSTITUTE_FEEDS_READY
