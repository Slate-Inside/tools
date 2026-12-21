#!/bin/bash
# Installs or updates the Team page's Discord picture service (run as root).
# The account server must already have migration 0012.
set -euo pipefail
here=$(dirname "$(readlink -f "$0")")
install -d -m 755 /opt/slate-team-discord
install -m 755 "$here/slate-team-discord.py" /opt/slate-team-discord/
install -m 644 "$here/slateos-team-discord.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now slateos-team-discord.service
systemctl restart slateos-team-discord.service
