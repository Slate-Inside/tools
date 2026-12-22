#!/bin/bash
# Puts a prepared release (iso/tools/release-files) online, in order:
#   1. the ISO, checksums, signature, key and notes on dl.slateinside.com (publish-r2 all)
#   2. the GitHub release v<release> in Slate-Inside/releases, with the ISO in parts
#   3. the website: pushes the download page commit (GitHub Pages deploys it)
# A phone push after each step; the Slate Console's Release page follows it.
#   publish-release.sh [release]      (default: the newest in /srv/publish/release)
set -euo pipefail
root=$HOME/Desktop/SlateOS
tools=$root/iso/tools
here=$root/slate-tools
gh=$(command -v gh || echo "$HOME/.local/bin/gh")
notify() { "$here/notify-phone.sh" "$1" "SlateOS release" "${2:-3}" >/dev/null 2>&1 || true; }
die() { echo "publish-release: $*" >&2; notify "❌ Release stopped: $*" 5; exit 1; }
[ "$(id -u)" != 0 ] || { echo "run as your normal user" >&2; exit 1; }
if [ -z "${SUDO_ASKPASS:-}" ] && ! [ -t 0 ] && command -v kdialog >/dev/null; then
    export SUDO_ASKPASS=$here/askpass-kdialog.sh
fi
[ -n "${SUDO_ASKPASS:-}" ] && sudo() { command sudo -A "$@"; }

rel=${1:-$(ls -t /srv/publish/release/*/release.json 2>/dev/null | head -1 | xargs -r dirname | xargs -r basename)}
dir=/srv/publish/release/$rel
[ -f "$dir/release.json" ] || die "no prepared release $rel (run iso/tools/release-files)"
iso=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["iso"])' "$dir/release.json")
title=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["title"])' "$dir/release.json")
# an update being shipped also uploads to R2: wait for it, unless told the timing is safe
[ -n "${SLATE_RELEASE_WITH_SHIP:-}" ] || ! pgrep -f 'ship-update.sh' >/dev/null \
    || die "an update is still being shipped: wait for it (or SLATE_RELEASE_WITH_SHIP=1)"

# the Slate Console's upload bar counts from these marks
mark() { python3 -c 'import json,sys,time
tx = sum(int(l.split(":",1)[1].split()[8]) for l in open("/proc/net/dev").readlines()[2:] if l.split(":")[0].strip() != "lo")
json.dump({"target": sys.argv[1], "t0": time.time(), "tx0": tx, "size": int(sys.argv[2])}, open(sys.argv[3], "w"))' \
    "$1" "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["size"])' "$dir/release.json")" \
    "$HOME/.local/state/slate/upload.json" 2>/dev/null || true; }

# 1. dl.slateinside.com
mark dl.slateinside.com
notify "🚀 $title: uploading the ISO to dl.slateinside.com (~10 min)"
(cd "$tools" && sudo ./publish-r2 all) | tail -3 || die "upload to dl.slateinside.com failed"
code=$(curl -s -o /dev/null -w '%{http_code}' -I -m 30 "https://dl.slateinside.com/iso/$rel/$iso")
[ "$code" = 200 ] || die "the ISO is not answering on dl.slateinside.com ($code)"
notify "✅ $title ISO is on dl.slateinside.com"

# 2. GitHub release (the parts stay under GitHub's 2 GiB per file)
tag=v$rel
files=("$dir"/parts/* "$dir/SHA256SUMS" "$dir/SHA256SUMS.asc" "$dir/slate-archive.asc")
notes=$dir/release-notes-$rel.md
[ -f "$dir/release-notes-$rel.fr.md" ] && files+=("$dir/release-notes-$rel.fr.md")
[ -f "$notes" ] && files+=("$notes")
notify "🚀 $title: uploading the GitHub release (~15 min)"
mark "GitHub release"
have=$("$gh" release view "$tag" -R Slate-Inside/releases --json assets -q '.assets[] | "\(.name) \(.size)"' 2>/dev/null || true)
missing=0
for f in "${files[@]}"; do
    grep -qx "$(basename "$f") $(stat -c %s "$f")" <<<"$have" || missing=1
done
if [ -n "$have" ] && [ $missing = 0 ]; then
    echo "GitHub release $tag already has every file"
elif "$gh" release view "$tag" -R Slate-Inside/releases >/dev/null 2>&1; then
    # one file at a time, with retries: big parts can time out on a slow upload
    for f in "${files[@]}"; do
        grep -qx "$(basename "$f") $(stat -c %s "$f")" <<<"$have" && continue
        ok=0
        for try in 1 2 3 4; do
            "$gh" release upload "$tag" -R Slate-Inside/releases --clobber "$f" && { ok=1; break; }
            echo "upload of $(basename "$f") failed (try $try), retrying in 60 s"; sleep 60
        done
        [ $ok = 1 ] || die "GitHub release upload of $(basename "$f") failed"
    done
    "$gh" release edit "$tag" -R Slate-Inside/releases --draft=false --latest >/dev/null \
        || die "publishing the GitHub release failed"
else
    "$gh" release create "$tag" -R Slate-Inside/releases --title "$title" \
        ${notes:+--notes-file "$notes"} --latest "${files[@]}" || die "GitHub release failed"
fi
notify "✅ $title GitHub release is up"

# 3. the website
site=$root/website
if [ -n "$(git -C "$site" rev-list '@{u}..HEAD' 2>/dev/null)" ]; then
    git -C "$site" push -q origin HEAD || die "pushing the website failed"
    notify "🌐 Website deploying the $title download page"
    for _ in $(seq 1 40); do
        sleep 20
        curl -s -m 20 https://www.slateinside.com/en/download/ | grep -q "$iso" && break
    done
fi
curl -s -m 20 https://www.slateinside.com/en/download/ | grep -q "$iso" \
    || die "the download page does not show $iso yet (the deploy may still be running)"
notify "🎉 $title is LIVE: slateinside.com/en/download" 5
echo "$title is live"
