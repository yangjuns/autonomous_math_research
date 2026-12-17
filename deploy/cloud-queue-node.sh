#!/bin/bash
set -eu
umask 022
systemctl stop ssh.socket ssh.service || true
id queueworker >/dev/null 2>&1 || useradd --system --no-create-home queueworker
install -d -m755 /opt/institute-queue
install -d -m700 -o queueworker -g queueworker /var/lib/institute-queue
cat > /opt/institute-queue/config.json <<'END_CONFIG'
__CONFIG__
END_CONFIG
cat > /opt/institute-queue/service.py <<'END_SOURCE'
__SOURCE__
END_SOURCE
cat > /etc/systemd/system/institute-node.service <<'END_UNIT'
[Unit]
Description=Durable assignment queue for remote real-analysis sessions
After=network-online.target
[Service]
User=queueworker
ExecStart=/usr/bin/python3 -I -B -u /opt/institute-queue/service.py
WorkingDirectory=/var/lib/institute-queue
ReadWritePaths=/var/lib/institute-queue
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
NoNewPrivileges=yes
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
MemoryMax=256M
TasksMax=16
Restart=on-failure
RestartSec=10
[Install]
WantedBy=multi-user.target
END_UNIT
systemctl daemon-reload
systemctl enable --now institute-node.service
