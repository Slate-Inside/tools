#!/bin/bash
# ship-update: build ONE SlateOS app and send it to every installed PC.
#
#   ship-update.sh <app> "what changed"              # all update channels
#   ship-update.sh <app> "what changed" --channel dev   # test channel only
#   ship-update.sh <app> "what changed" --dry-run    # build + show, publish nothing
#   ship-update.sh --promote dev beta "why"          # copy a channel one step up
#
# Apps: installer settings store theme archive files apps account scx base update
# (Wine, Proton and the Plasma desktop have their own long builds: not here.)
#
# What it does, in order (a phone push after each step):
#   1. raises the app's version in debian/changelog with your message
#   2. builds it with its full test suite (in the build tree /srv/resolute-dev)
#   3. swaps the new packages into /srv/publish/debs (the set every channel is made from)
#   4. signs the apt tree (iso/tools/publish-repo), uploads it to dl.slateinside.com
#      (publish-r2) and copies it to GitHub Pages (publish-github-local.sh)
#   5. commits and pushes the version bump to the app's GitHub repo
# Any failure stops it before anything is published.
#
# Run as your normal user; it asks for your password once (sudo).
set -euo pipefail

root=$HOME/Desktop/SlateOS
tools=$root/iso/tools
here=$root/slate-tools
master=/srv/publish/debs
devroot=/srv/resolute-dev
notify() { "$here/notify-phone.sh" "$1" "SlateOS update" "${2:-3}" >/dev/null 2>&1 || true; }
say() { printf '\n\033[1;37m==>\033[0m %s\n' "$*"; }
# the Slate Console's Updates page reads these
cstate=$HOME/.local/state/slate; mkdir -p "$cstate"
ship_status() {  # step label [state]
    python3 - "$cstate" "$1" "$2" "${3:-running}" "${app:-}" "${new:-}" "${msg:-}" "${channels:-}" "${log:-}" "${started:-0}" "${4:-}" <<'PY' 2>/dev/null || true
import json, os, sys, time
d, step, label, state, app, ver, msg, ch, log, started, err = sys.argv[1:]
st = {"step": step, "label": label, "state": state, "app": app, "version": ver, "message": msg,
      "channels": ch, "log": log, "started": int(started or 0) or int(time.time())}
if state != "running":
    st["ended"] = int(time.time())
    if err:
        st["error"] = err
    with open(os.path.join(d, "ships.jsonl"), "a") as f:
        f.write(json.dumps(st) + "\n")
tmp = os.path.join(d, "ship-status.json.new")
with open(tmp, "w") as f:
    json.dump(st, f)
os.replace(tmp, os.path.join(d, "ship-status.json"))
PY
}
die() { echo "ship-update: $*" >&2; notify "❌ Update failed: $*" 5
        # the work folder is removed on exit: keep the build log of a failure
        [ -n "${log:-}" ] && [ -f "$log" ] && cp "$log" "$cstate/failed-${app:-x}.log" 2>/dev/null \
            && echo "build log kept: $cstate/failed-${app:-x}.log" >&2
        [ -n "${app:-}" ] && ship_status failed "Failed" failed "$*"; exit 1; }
started=$(date +%s)

[ "$(id -u)" != 0 ] || { echo "run as your normal user, not with sudo" >&2; exit 1; }
# no terminal (started from a menu or by Claude): ask for the password in a box
if [ -z "${SUDO_ASKPASS:-}" ] && ! [ -t 0 ] && command -v kdialog >/dev/null; then
    export SUDO_ASKPASS=$here/askpass-kdialog.sh
fi
[ -n "${SUDO_ASKPASS:-}" ] && sudo() { command sudo -A "$@"; }

suite_of() { case $1 in stable) echo resolute;; public-beta|beta|dev) echo "resolute-$1";;
             *) echo "unknown channel '$1' (stable, public-beta, beta, dev, all)" >&2; exit 1;; esac; }

# ------------------------------------------------------------ promote mode
if [ "${1:-}" = --promote ]; then
    from=${2:?from channel}; to=${3:?to channel}; why=${4:-promoted}
    sudo -v
    say "Promoting $from -> $to"
    (cd "$tools" && sudo ./publish-repo --suite "$(suite_of "$to")" --from-suite "$(suite_of "$from")") \
        || die "promote $from -> $to failed"
    (cd "$tools" && sudo ./publish-r2 apt) || die "upload to dl.slateinside.com failed"
    "$here/publish-github-local.sh" || die "GitHub mirror copy failed (dl.slateinside.com has it)"
    notify "✅ Channel $to now has what $from had ($why)"
    echo "done"; exit 0
fi

# --------------------------------------------------------------- arguments
app=${1:-}; msg=${2:-}; shift 2 2>/dev/null || true
channels=all; dry=0
while [ $# -gt 0 ]; do
    case $1 in
        --channel) channels=$2; shift 2;;
        --dry-run) dry=1; shift;;
        *) echo "unknown option $1" >&2; exit 1;;
    esac
done
[ -n "$app" ] && [ -n "$msg" ] || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

case $app in
    installer|settings|store|theme|archive|files|apps|account|update) dir=$root/$app;;
    scx)  dir=$root/iso/packages/slate-scx;;
    base) dir=$root/iso/packages/slate-base;;
    wine|proton|desktop) echo "$app has its own long build (./build.sh in $app): not handled here" >&2; exit 1;;
    *) echo "unknown app '$app'" >&2; exit 1;;
esac
case $app in update|base) where=host;; *) where=chroot;; esac
[ -f "$dir/debian/changelog" ] || die "$dir/debian/changelog not found"
if [ "$channels" = all ]; then suites="resolute resolute-public-beta resolute-beta resolute-dev"
else suites=$(suite_of "$channels"); fi

pgrep -f 'build-iso-root.sh' >/dev/null && die "an ISO build is running (it uses the same build tree): try after it ends"
sudo -v || exit 1
# keep sudo alive for the whole run
( while sleep 50; do sudo -n -v 2>/dev/null || exit; done ) & keep=$!
work=$(mktemp -d /var/tmp/slate-ship.XXXXXX)
cleanup() { kill $keep 2>/dev/null || true
            sudo umount "$devroot/dev/pts" 2>/dev/null || true; sudo umount "$devroot/proc" 2>/dev/null || true
            sudo rm -rf "$work"; }
trap cleanup EXIT

# the set of packages every channel is made from: starts as the last full build's
if [ ! -d "$master" ]; then
    say "First run: copying the last full build's packages to $master"
    sudo mkdir -p "$master"
    sudo cp /var/tmp/slate-build/iso/debs/*.deb "$master/"
fi

# ------------------------------------------------------------- 1. version
src=$(sed -n '1s/ .*//p' "$dir/debian/changelog")
old=$(sed -n '1s/^[^(]*(\([^)]*\)).*/\1/p' "$dir/debian/changelog")
dist=$(sed -n '1s/^[^)]*) \([^;]*\);.*/\1/p' "$dir/debian/changelog")
# raise the last number: 1.0.22 -> 1.0.23, 25.12.3+slate20 -> +slate21, 0.5~beta1 -> ~beta2
new=$(python3 -c "
import re,sys; v=sys.argv[1]; m=re.search(r'(\d+)(\D*)$', v)
print(v[:m.start(1)] + str(int(m.group(1))+1) + m.group(2))" "$old")
# a version written by hand and not published yet is shipped as it is
first=$(sed -n 's/^Package: *//p' "$dir/debian/control" | head -1)
if ! ls "$master/${first}_${old#*:}_"*.deb >/dev/null 2>&1 && [ -d "$master" ]; then
    new=$old; keep_entry=1
fi
say "$src: $old -> $new"
ship_status version "Raising the version"
notify "🔧 Building $app $new: $msg" 2
cp -a "$dir" "$work/$app"
entry="$src ($new) $dist; urgency=medium

  * $msg

 -- SlateOS Team <bonjour@slateinside.com>  $(date -R)
"
[ -n "${keep_entry:-}" ] || { printf '%s\n' "$entry"; cat "$dir/debian/changelog"; } > "$work/$app/debian/changelog"

# --------------------------------------------------------------- 2. build
log=$work/build.log
say "Building and testing $app (log: $log)"
ship_status build "Building and testing"
if [ $where = host ]; then
    # as root, like the full build: these two packages' tests read the PC's own dpkg state as root
    sudo sh -c "cd '$work/$app' && dpkg-buildpackage -b -us -uc -tc" > "$log" 2>&1 \
        || { tail -40 "$log"; die "$app build or tests failed"; }
    built=$work
else
    sudo rm -rf "$devroot/build"
    sudo mkdir -p "$devroot/build/local"
    sudo cp -a "$work/$app" "$devroot/build/"
    sudo cp "$master"/*.deb "$devroot/build/local/"
    sudo cp -a "$root/theme/qml" "$devroot/build/theme-qml"
    sudo cp -L /etc/resolv.conf "$devroot/etc/resolv.conf"
    sudo mount -t proc proc "$devroot/proc"
    sudo mount -t devpts -o newinstance,ptmxmode=0666,mode=0620 devpts "$devroot/dev/pts"
    # link-time optimisation needs ~2 GB per job: 7 at once ran this 7 GB laptop out of memory
    mem_gb=$(awk '/MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)
    jobs=$(( $(nproc) > 2 ? $(nproc) - 1 : 1 ))
    [ $(( mem_gb / 2 )) -lt $jobs ] && jobs=$(( mem_gb / 2 > 0 ? mem_gb / 2 : 1 ))
    sudo chroot "$devroot" /usr/bin/env -i HOME=/root LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
        DEB_BUILD_OPTIONS="parallel=$jobs" DEB_LDFLAGS_APPEND="-flto=$jobs" \
        SLATE_THEME_QML_DIR=/build/theme-qml PATH=/usr/sbin:/usr/bin:/sbin:/bin sh -ec "
            (cd /build/local && dpkg-scanpackages --multiversion . /dev/null > Packages 2>/dev/null)
            echo 'deb [trusted=yes] file:/build/local ./' > /etc/apt/sources.list.d/slate-build-local.list
            apt-get update -q
            cd /build/$app
            apt-get build-dep -y -q --no-install-recommends ./
            rm -f /etc/apt/sources.list.d/slate-build-local.list
            dpkg-buildpackage -b -us -uc
        " > "$log" 2>&1 || { sudo rm -f "$devroot/etc/apt/sources.list.d/slate-build-local.list"
                             tail -40 "$log"; die "$app build or tests failed"; }
    sudo umount "$devroot/dev/pts"; sudo umount "$devroot/proc"
    built=$devroot/build
fi
mkdir -p "$work/new"
sudo cp "$built"/*.deb "$work/new/"
ls "$work/new"/*.deb >/dev/null 2>&1 || die "the build made no packages"
notify "✅ $app $new built, all tests passed" 2

# ---------------------------------------------------- 3. swap the packages
say "New packages"
ship_status packages "Swapping in the new packages"
staged=$work/debs; mkdir -p "$staged"; cp "$master"/*.deb "$staged/"
for f in "$work/new"/*.deb; do
    p=$(dpkg-deb -f "$f" Package); a=$(dpkg-deb -f "$f" Architecture)
    rm -f "$staged/${p}_"*"_$a.deb"
    cp "$f" "$staged/"
    echo "  ${f##*/}"
done

# --------------------------------------------------------- 4. publish
if [ $dry = 1 ]; then
    say "Dry run: what the stable channel would change"
    (cd "$tools" && sudo ./publish-repo --debs "$staged" --suite resolute --dry-run) | tail -20
    notify "🧪 Dry run of $app $new done, nothing published" 2
    ship_status done "Dry run, nothing published" done
    echo "dry run: nothing was published or committed"; exit 0
fi
for s in $suites; do
    say "Signing channel $s"
    ship_status sign "Signing channel $s"
    (cd "$tools" && sudo ./publish-repo --debs "$staged" --suite "$s") | tail -3 \
        || die "signing the $s channel failed"
done
sudo find "$master" -maxdepth 1 -name '*.deb' -delete
sudo cp "$staged"/*.deb "$master/"
say "Uploading to dl.slateinside.com"
ship_status upload "Uploading to dl.slateinside.com"
(cd "$tools" && sudo ./publish-r2 apt) | tail -2 || die "upload to dl.slateinside.com failed"
notify "📡 $app $new is on dl.slateinside.com" 2
say "Copying to the GitHub mirror"
ship_status mirror "Copying to the GitHub mirror"
"$here/publish-github-local.sh" || notify "⚠️ GitHub mirror copy failed; dl.slateinside.com has $app $new" 4

# ------------------------------------------------------ 5. commit the bump
ship_status commit "Committing the version"
cp "$work/$app/debian/changelog" "$dir/debian/changelog"
repo=$(git -C "$dir" rev-parse --show-toplevel)
git -C "$repo" add "$dir/debian/changelog"
git -C "$repo" -c user.name="SlateOS Team" -c user.email=bonjour@slateinside.com \
    commit -q -m "$src $new: $msg" && git -C "$repo" push -q origin HEAD \
    || notify "⚠️ $app $new is published but the version bump didn't push to GitHub" 4

notify "🎉 Update shipped: $app $new ($msg). PCs get it on their next update check." 4
ship_status done "Live" done
say "Done: $app $new is live on channel(s): $channels"
