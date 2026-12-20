#!/bin/bash
# Asks for the keys of the PRIVATE R2 bucket the account backups go to, in
# password boxes, checks them with a small upload, and writes them to
# /etc/slate-backup/r2.env (root only, 0600), where slate-account-backup
# reads them. Not the public slateos-dl bucket.
set -euo pipefail
ask() { kdialog --title "SlateOS: backup bucket" "$1" "$2" 2>/dev/null || { echo "cancelled" >&2; exit 1; }; }
account=$(ask --inputbox "Account ID" "70ae319b9d64c5929d29ebfc047a2b8a")
bucket=$(ask --inputbox "Private bucket name" "slateos-backups")
key_id=$(ask --password "Backup token: Access Key ID")
secret=$(ask --password "Backup token: Secret Access Key")
trim() { local v="$1"; v="${v//[$'\t\r\n ']/}"; printf '%s' "$v"; }
account=$(trim "$account"); bucket=$(trim "$bucket"); key_id=$(trim "$key_id"); secret=$(trim "$secret")
for v in "$account" "$bucket" "$key_id" "$secret"; do [ -n "$v" ] || { kdialog --error "A box was left empty. Nothing was saved."; exit 1; }; done
export RCLONE_CONFIG=/dev/null RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare RCLONE_CONFIG_R2_REGION=auto \
       RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true RCLONE_CONFIG_R2_ENDPOINT="https://$account.r2.cloudflarestorage.com" \
       RCLONE_CONFIG_R2_ACCESS_KEY_ID="$key_id" RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$secret"
# a real file, not "rclone rcat": rclone 1.60's streaming upload gets 501 from R2
check=$(mktemp); echo ok > "$check"
if ! rclone copyto --retries 3 "$check" "r2:$bucket/account/.keys-check" 2>/dev/null; then
    rm -f "$check"
    kdialog --error "Those keys can't write to bucket '$bucket'. Check the token has 'Object Read & Write' on that bucket. Nothing was saved."; exit 1
fi
rm -f "$check"
rclone deletefile "r2:$bucket/account/.keys-check" 2>/dev/null || true
tmp=$(mktemp); chmod 600 "$tmp"
printf 'R2_ACCOUNT_ID=%s\nR2_ACCESS_KEY_ID=%s\nR2_SECRET_ACCESS_KEY=%s\nR2_BUCKET=%s\n' "$account" "$key_id" "$secret" "$bucket" > "$tmp"
pkexec /bin/sh -c "install -d -m 700 /etc/slate-backup && install -m 600 -o root -g root '$tmp' /etc/slate-backup/r2.env"
rm -f "$tmp"
kdialog --msgbox "Saved. Backups now also go to the '$bucket' bucket." 2>/dev/null || true
echo "saved /etc/slate-backup/r2.env"
