#!/bin/bash
# Asks for the Cloudflare R2 keys in password boxes and writes them to
# /var/lib/slate-release/r2.env (root only, 0600), where iso/tools/publish-r2
# and cloudflare-dl-rules read them. The keys never go on a command line,
# into a log or into the repositories.
set -euo pipefail
ask() { kdialog --title "SlateOS: Cloudflare R2" "$1" "$2" 2>/dev/null || { echo "cancelled" >&2; exit 1; }; }
account=$(ask --inputbox "Account ID (R2 page, right side: 'Account ID')")
bucket=$(ask --inputbox "Bucket name" "slateos-dl")
key_id=$(ask --password "R2 token: Access Key ID")
secret=$(ask --password "R2 token: Secret Access Key")
cf=$(kdialog --title "SlateOS: Cloudflare R2" --password "Optional: Cloudflare API token for the dl.slateinside.com folder rules (Zone > Transform Rules + Dynamic Redirect: Edit). Leave empty to skip." 2>/dev/null || true)
for v in "$account" "$bucket" "$key_id" "$secret"; do [ -n "$v" ] || { echo "a box was left empty" >&2; exit 1; }; done
tmp=$(mktemp); chmod 600 "$tmp"
{ echo "R2_ACCOUNT_ID=$account"; echo "R2_ACCESS_KEY_ID=$key_id"; echo "R2_SECRET_ACCESS_KEY=$secret"; echo "R2_BUCKET=$bucket"
  [ -n "$cf" ] && echo "CF_API_TOKEN=$cf"; } > "$tmp"
pkexec /bin/sh -c "install -d -m 700 -o root -g root /var/lib/slate-release && install -m 600 -o root -g root '$tmp' /var/lib/slate-release/r2.env"
rm -f "$tmp"
echo "saved /var/lib/slate-release/r2.env"
