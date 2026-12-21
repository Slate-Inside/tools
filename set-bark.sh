#!/bin/bash
# Saves the Bark key (iPhone push) to ~/.config/slate-notify/bark.
# Paste either the key or the whole example URL Bark shows
# (https://api.day.app/<key>/...).
raw=$(kdialog --title "SlateOS phone notifications" --password \
  "Paste your Bark key, or the whole https://api.day.app/... link from the Bark app:") || exit 1
key=$(printf '%s' "$raw" | tr -d ' \r\n' | sed -E 's#^https?://api\.day\.app/##; s#/.*$##')
if ! [[ $key =~ ^[A-Za-z0-9]{10,64}$ ]]; then
    kdialog --error "That doesn't look like a Bark key (got ${#key} characters). Nothing was saved."
    exit 1
fi
mkdir -p ~/.config/slate-notify
umask 077
printf '%s\n' "$key" > ~/.config/slate-notify/bark
chmod 600 ~/.config/slate-notify/bark
kdialog --msgbox "Saved. Claude can now send a test."
echo saved
