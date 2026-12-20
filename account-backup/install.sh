#!/bin/bash
# Installs the nightly account backup on the machine running the account server.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sudo install -D -m 755 "$here/slate-account-backup" /usr/local/sbin/slate-account-backup
sudo install -D -m 644 "$here/backup-key.asc" /etc/slate-backup/backup-key.asc
sudo install -m 644 "$here/slate-account-backup.service" "$here/slate-account-backup.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now slate-account-backup.timer
echo "installed; next run: $(systemctl show -p NextElapseUSecRealtime --value slate-account-backup.timer)"
