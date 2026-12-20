#!/bin/bash
# Lets this machine send mail as no-reply@slateinside.com, for the account
# server (sign-up codes, password resets), through Brevo's SMTP relay.
# Asks for the Brevo SMTP login and SMTP key in dialog boxes and writes
# /etc/msmtprc (root:msmtp 0640). slateinside.com must be authenticated in
# Brevo (Senders, Domains & Dedicated IPs), (any address on it can send).
set -euo pipefail
title="SlateOS mail (Brevo)"
login=$(kdialog --title "$title" --inputbox "Brevo SMTP login (SMTP & API > SMTP, looks like 1234ab@smtp-brevo.com)" 2>/dev/null) || exit 1
key=$(kdialog --title "$title" --password "Brevo SMTP key (starts with xsmtpsib-)" 2>/dev/null) || exit 1
login=$(printf '%s' "$login" | tr -d '[:space:]')
key=$(printf '%s' "$key" | tr -d '[:space:]')
echo "login: ${#login} characters, key: ${#key} characters"
[ -n "$login" ] || { kdialog --error "The login box was empty."; exit 1; }
[ -n "$key" ] || { kdialog --error "The key box was empty. If pasting did nothing, try Ctrl+Shift+V or right-click > Paste."; exit 1; }
tmp=$(mktemp); chmod 600 "$tmp"
cat > "$tmp" <<CONF
defaults
auth on
tls on
tls_trust_file /etc/ssl/certs/ca-certificates.crt
syslog LOG_MAIL

account brevo
host smtp-relay.brevo.com
port 587
user $login
password $key
from no-reply@slateinside.com
allow_from_override off

account default : brevo
CONF
pkexec /bin/sh -c "install -m 640 -o root -g msmtp '$tmp' /etc/msmtprc"
rm -f "$tmp"
echo "saved /etc/msmtprc"
