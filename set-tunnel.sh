#!/bin/bash
# Connects this machine to a Cloudflare Tunnel made in the dashboard
# (Zero Trust > Networks > Tunnels). Asks for the tunnel token in a password
# box and installs cloudflared as a system service with it; the token never
# goes on a command line or into a log.
set -euo pipefail
tok=$(kdialog --title "SlateOS: Cloudflare Tunnel" --password "Paste the tunnel token (the long text after --token in Cloudflare's install command)" 2>/dev/null) || { echo cancelled; exit 1; }
tok=${tok##*--token }; tok=${tok// /}
[ ${#tok} -gt 100 ] || { kdialog --error "That does not look like a tunnel token."; exit 1; }
tmp=$(mktemp); chmod 600 "$tmp"; printf 'TUNNEL_TOKEN=%s\n' "$tok" > "$tmp"
pkexec /bin/sh -c "install -d -m 700 /etc/cloudflared && install -m 600 '$tmp' /etc/cloudflared/tunnel.env && cat > /etc/systemd/system/cloudflared-slate.service <<'UNIT'
[Unit]
Description=Cloudflare Tunnel for slateinside.com
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=/etc/cloudflared/tunnel.env
ExecStart=/usr/bin/cloudflared --no-autoupdate tunnel run
Restart=always
RestartSec=5
DynamicUser=yes
NoNewPrivileges=yes

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload && systemctl enable --now cloudflared-slate.service"
rm -f "$tmp"
echo "tunnel service started"
