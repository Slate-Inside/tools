#!/bin/bash
# Turns on "Continue with Discord" for Slate accounts: asks for the client ID
# and secret of the Discord application in two boxes, checks them with Discord,
# saves them in /etc/slate-account/server.env and restarts the account server.
# Neither is printed or passed on a command line. Uses sudo (SUDO_ASKPASS works).
set -euo pipefail
title="Slate account: Discord sign-in"
fail() { kdialog --title "$title" --error "$1"; exit 1; }
id=$(kdialog --title "$title" --inputbox "Client ID (OAuth2 page of the SlateOS application):") || exit 1
secret=$(kdialog --title "$title" --password "Client Secret:") || exit 1
id=${id//[[:space:]]/}; secret=${secret//[[:space:]]/}
[[ $id =~ ^[0-9]{17,20}$ ]] || fail "That is not a client ID (17 to 20 digits)."
[[ $secret =~ ^[A-Za-z0-9_-]{16,100}$ ]] || fail "That is not a client secret."
code=$(printf 'user = "%s:%s"\n' "$id" "$secret" | curl -sS -K - -o /dev/null -w '%{http_code}' \
    -d grant_type=client_credentials -d scope=identify https://discord.com/api/v10/oauth2/token) || fail "Discord did not answer."
[ "$code" = 200 ] || fail "Discord refused this ID and secret (HTTP $code). Nothing was changed."
sudo=(sudo); [ -n "${SUDO_ASKPASS:-}" ] && sudo=(sudo -A)
printf 'SLATE_ACCOUNT_DISCORD_CLIENT_ID=%s\nSLATE_ACCOUNT_DISCORD_CLIENT_SECRET=%s\n' "$id" "$secret" | "${sudo[@]}" sh -c '
    set -e; umask 077; f=/etc/slate-account/server.env
    { grep -v "^SLATE_ACCOUNT_DISCORD_CLIENT_" "$f"; cat; } >"$f.new"
    chown --reference="$f" "$f.new"; chmod --reference="$f" "$f.new"; mv "$f.new" "$f"
    systemctl restart slate-account-server; sleep 3; systemctl is-active --quiet slate-account-server' \
    || fail "Saving or restarting the account server failed."
kdialog --title "$title" --msgbox "Discord sign-in is on."
