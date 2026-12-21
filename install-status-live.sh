#!/bin/bash
# Installs or updates the 30-second live status checker (run as root).
set -euo pipefail
src=$(dirname "$(readlink -f "$0")")/../status
install -d -m 755 /opt/slate-status
install -m 644 "$src/check.py" "$src/live.py" /opt/slate-status/
install -m 644 "$(dirname "$(readlink -f "$0")")/slateos-status-live.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now slateos-status-live.service
systemctl restart slateos-status-live.service
