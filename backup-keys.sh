#!/bin/bash
# Packs SlateOS's private keys (private-keys/: the archive signing key and the
# Secure Boot keys) into one file encrypted with a passphrase you choose, and
# saves it where you pick (a USB stick). Without these keys no update can be
# signed for existing installs, so keep two copies in two places, and write
# the passphrase on paper: without it the backup cannot be opened.
#
#   Restore:  gpg -d slateos-keys-<date>.tar.gpg | tar -x
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
[ -d "$root/private-keys" ] || { echo "no private-keys folder in $root" >&2; exit 1; }
dest=$(kdialog --title "SlateOS key backup" --getexistingdirectory "/run/media/$USER" 2>/dev/null) || { echo cancelled; exit 1; }
p1=$(kdialog --title "SlateOS key backup" --password "Choose a passphrase for the backup (write it on paper)" 2>/dev/null) || { echo cancelled; exit 1; }
p2=$(kdialog --title "SlateOS key backup" --password "Type the same passphrase again" 2>/dev/null) || { echo cancelled; exit 1; }
[ -n "$p1" ] && [ "$p1" = "$p2" ] || { kdialog --error "The two passphrases are not the same (or empty). Nothing was saved."; exit 1; }
out="$dest/slateos-keys-$(date +%Y%m%d).tar.gpg"
tar -C "$root" -c private-keys \
  | gpg --batch --yes --pinentry-mode loopback --passphrase-fd 3 --symmetric --cipher-algo AES256 -o "$out" 3<<<"$p1"
# prove it opens with the passphrase before saying it is done
gpg --batch --quiet --pinentry-mode loopback --passphrase-fd 3 -d "$out" 3<<<"$p1" | tar -t >/dev/null
sync
kdialog --msgbox "Saved and checked:\n$out\n\nKeep a second copy somewhere else, and the passphrase on paper." 2>/dev/null || true
echo "saved and checked: $out"
