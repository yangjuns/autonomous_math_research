#!/bin/bash
# Separate finite search. Never consume the retired maintenance queue.
set -euo pipefail
umask 022
trap 'echo "SPARSE_GAME_DEPLOY_ERROR_$LINENO" >/dev/ttyS0' ERR
for u in institute-proof-job@producer.service institute-proof-job@search-{0..11}.service institute-proof-job@review-{0..2}.service; do
  if systemctl is-active --quiet "$u" || systemctl is-enabled --quiet "$u"; then exit 1; fi
done
test -s /srv/verification/reports/done.json
test ! -f /var/lib/institute-proof-pool/STOP
systemctl start institute-verification.service institute-feeds.service
dest=/opt/sparse-game
if test -e "$dest/installed"; then
  if test -s /var/lib/sparse-game/finished; then
    systemctl start --no-block sparse-game.service
  fi
  exit 0
fi
install -d -m755 "$dest"
cat >"$dest/worker.py" <<'PY_END'
__WORKER__
PY_END
cat >"$dest/plan.json" <<'JSON_END'
__CONFIG__
JSON_END
echo "__SOURCE__  $dest/worker.py" | sha256sum -c --quiet
cat >/etc/systemd/system/sparse-game.service <<'UNIT'
[Unit]
Description=Finite sparse hitting games
After=local-fs.target
[Service]
Type=oneshot
User=sparsegame
DynamicUser=yes
StateDirectory=sparse-game
WorkingDirectory=/var/lib/sparse-game
ExecStart=/usr/bin/python3 -I -B -u /opt/sparse-game/worker.py /opt/sparse-game/plan.json
TimeoutStartSec=1200
PrivateTmp=yes
PrivateNetwork=yes
ProtectSystem=strict
ProtectHome=yes
InaccessiblePaths=/var/lib/institute-proof-pool /srv/verification
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX
CPUQuota=1200%
MemoryMax=48G
TasksMax=90
LimitCORE=0
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0
Restart=no
UNIT
systemctl daemon-reload
touch "$dest/installed"
systemctl start --no-block sparse-game.service
echo SPARSE_GAME_DISPATCHED___RUN__ >/dev/ttyS0
