#!/bin/bash
# Saves the Slate AI bot token for Claude Code's Discord plugin, in a box,
# never through a chat: ~/.claude/channels/discord/.env (only you can read it).
set -euo pipefail
dir=$HOME/.claude/channels/discord
tok=$(kdialog --title "Slate AI" --password "Paste the Slate AI bot token (Developer Portal → Bot → Reset Token):") || exit 1
tok=$(printf '%s' "$tok" | tr -d ' \n\r')
[ ${#tok} -gt 50 ] || { kdialog --error "That doesn't look like a bot token (too short). Nothing was saved."; exit 1; }
# check it with Discord before saving
name=$(curl -fsS -m 20 -H "Authorization: Bot $tok" https://discord.com/api/v10/users/@me \
       | python3 -c 'import json,sys; print(json.load(sys.stdin)["username"])') \
    || { kdialog --error "Discord refused that token. Nothing was saved."; exit 1; }
mkdir -p "$dir"; chmod 700 "$dir"
umask 077
printf 'DISCORD_BOT_TOKEN=%s\n' "$tok" > "$dir/.env"
kdialog --msgbox "Saved. Discord says this bot is: $name"
echo "saved token for bot $name"
