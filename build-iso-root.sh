#!/bin/bash
#
# The whole SlateOS ISO build, start to finish, as root. Do not run this by
# hand: slate-tools/build-iso.sh opens the status window, which starts it.
#
#   build-iso-root.sh test    no Wine/Proton (empty stand-ins), a few hours
#   build-iso-root.sh full    everything (needs WINE_DEBS and PROTON_DEBS)
#
# Never edit this file in place while a build runs: bash reads it as it goes.
# Write a new copy and mv it over (the running build keeps the old one).
#
# Progress goes to $STATE/status (read by the status app), every line of
# output to $STATE/build.log, and the milestones with their times to
# $STATE/events (build-logger.py). The status app asks for pause, resume,
# lower priority or stop through $WORK/control/request, which only the build's
# own processes are acted on for; the PC is kept from sleeping meanwhile.

set -uo pipefail

mode=${1:-test}
tools=$(cd "$(dirname "$0")" && pwd)
src=$(dirname "$tools")
STATE=${STATE:-/var/tmp/slate-build/monitor}
WORK=${WORK:-/var/tmp/slate-build}
DESKROOT=$WORK/desktop-root
# btrfs only swaps from a subvolume nothing snapshots: this PC keeps one at
# /swap (@swap). Elsewhere, any directory that is not btrfs.
if [ -d /swap ]; then SWAP=/swap/slate-build-swap; else SWAP=/var/tmp/slate-build-swap; fi
JOBS=${JOBS:-3}
# who started it: sudo says SUDO_USER, the password dialog (pkexec) PKEXEC_UID
real_user=${SUDO_USER:-}
[ -z "$real_user" ] && [ -n "${PKEXEC_UID:-}" ] && real_user=$(id -nu "$PKEXEC_UID")
real_user=${real_user:-root}

[ "$(id -u)" = 0 ] || { echo "run me as root" >&2; exit 1; }
mkdir -p "$STATE"
chmod 755 "$WORK" "$STATE"
log=$STATE/build.log
events=$STATE/events
: > "$log"
: > "$events"
chmod 644 "$log" "$events"
# every line to build.log, milestones with their time to events
exec > >(python3 -u "$tools/build-logger.py" "$log" "$events") 2>&1

# stage list: id|title|expected minutes (for the progress bar)
STAGES=(
  "tools|Installing the build tools|3"
  "swap|Adding temporary swap for the compile|1"
  "scx|Fetching sources (game-mode scheduler, Account crates)|6"
  "deskroot|Creating the desktop build system|8"
  "desktop|Compiling the SlateOS desktop (KDE)|200"
  "iso|Building SlateOS packages and the ISO|120"
)
started=$(date +%s)

status() {  # status <stage index> <state> [detail]
    local tmp=$STATE/status.tmp
    {
        echo "MODE=$mode"
        echo "STARTED=$started"
        echo "STAGE_INDEX=$1"
        echo "STAGE_STATE=$2"
        echo "STAGE_START=${stage_start:-$started}"
        echo "DETAIL=${3:-}"
        echo "NSTAGES=${#STAGES[@]}"
        local i=0 s
        for s in "${STAGES[@]}"; do echo "STAGE_$i=$s"; i=$((i + 1)); done
        echo "UPDATED=$(date +%s)"
    } > "$tmp"
    chmod 644 "$tmp"
    mv "$tmp" "$STATE/status"
}

stage() {  # stage <index>
    stage_start=$(date +%s)
    cur=$1
    printf '\n\033[1;37m######## STAGE %d/%d: %s\033[0m\n' "$(($1 + 1))" "${#STAGES[@]}" "$(cut -d'|' -f2 <<<"${STAGES[$1]}")"
    status "$1" running
}

fail() {
    echo "!! FAILED: $*"
    status "$cur" failed "$*"
    cleanup
    exit 1
}

# ---------------------------------------------------------------- control
CTRL=$WORK/control
mkdir -p "$CTRL"
: > "$CTRL/request"
echo running > "$CTRL/state"
echo normal > "$CTRL/priority"
chown "$real_user" "$CTRL" "$CTRL/request" 2>/dev/null
chmod 755 "$CTRL"; chmod 644 "$CTRL/state" "$CTRL/priority"; chmod 664 "$CTRL/request"

tree_pids() {  # tree_pids <root> <skip>: every descendant of root, skip's own subtree left out
    ps -e -o pid=,ppid= | awk -v root="$1" -v skip="$2" '
        { parent[$1] = $2 }
        END {
            for (p in parent) {
                if (p == skip) continue
                y = p; ok = 0
                while ((y in parent) && y > 1) {
                    if (y == skip) { ok = 0; break }
                    if (parent[y] == root) { ok = 1; break }
                    y = parent[y]
                }
                if (ok) print p
            }
        }'
}

control_loop() {
    local me=$BASHPID req pids
    while sleep 2; do
        date +%s > "$CTRL/heartbeat"
        chmod 644 "$CTRL/heartbeat"
        req=$(head -c 32 "$CTRL/request" 2>/dev/null | tr -cd 'a-z-')
        [ -n "$req" ] || continue
        : > "$CTRL/request"
        pids=$(tree_pids $$ "$me" | tr '\n' ' ')
        [ -n "$pids" ] || continue
        case $req in
            pause)  kill -STOP $pids 2>/dev/null; echo paused > "$CTRL/state"
                    echo "[control] paused from the status app" ;;
            resume) kill -CONT $pids 2>/dev/null; echo running > "$CTRL/state"
                    echo "[control] resumed from the status app" ;;
            nice-low)
                    renice -n 15 -p $pids >/dev/null 2>&1; ionice -c 3 -p $pids 2>/dev/null
                    echo low > "$CTRL/priority"
                    echo "[control] priority lowered: the PC stays responsive, the build is slower" ;;
            nice-normal)
                    renice -n 0 -p $pids >/dev/null 2>&1; ionice -c 2 -n 4 -p $pids 2>/dev/null
                    echo normal > "$CTRL/priority"
                    echo "[control] priority back to normal" ;;
            stop)   echo "[control] stop asked from the status app"
                    echo stopping > "$CTRL/state"
                    kill -CONT $pids 2>/dev/null; kill -TERM $pids 2>/dev/null
                    kill -TERM $$ ;;
        esac
    done
}
control_loop &
ctl_pid=$!

# no sleep, no suspend on idle or a closed lid while the build runs
systemd-inhibit --what=sleep:idle:handle-lid-switch --who="SlateOS ISO build" \
    --why="Building the SlateOS ISO" --mode=block sleep infinity &
inhibit_pid=$!

cleanup() {
    kill "$ctl_pid" "$inhibit_pid" 2>/dev/null
    echo finished > "$CTRL/state"
    for m in "$DESKROOT/dev/pts" "$DESKROOT/proc"; do
        mountpoint -q "$m" && umount "$m"
    done
    if swapon --show=NAME --noheadings | grep -qx "$SWAP"; then
        swapoff "$SWAP" && rm -f "$SWAP"
    fi
}
trap 'fail "stopped (signal)"' INT TERM

cur=0

# 1. tools ---------------------------------------------------------------
stage 0
apt-get update -q || fail "apt-get update"
DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
    mmdebstrap xorriso squashfs-tools mtools dosfstools ubuntu-keyring \
    dpkg-dev debhelper fakeroot curl ca-certificates cargo rustc xz-utils \
    zstd git python3 ||
    echo "apt-get reported an error (it can come from another package on this PC that"\
         "is already broken, such as a DKMS module); checking the tools themselves"
missing=""
for t in mmdebstrap xorriso mksquashfs mcopy mkfs.vfat dpkg-buildpackage dpkg-scanpackages \
         fakeroot curl cargo xz zstd git python3; do
    command -v "$t" >/dev/null || missing+=" $t"
done
[ -z "$missing" ] || fail "build tools missing:$missing"
echo "all build tools present"
# iso/build.sh builds these two on this machine (the compiled ones get a
# build system of their own): their Build-Depends go on here
for d in "$src/iso/packages/slate-base" "$src/update"; do
    (cd "$d" && dpkg-checkbuilddeps >/dev/null 2>&1) && continue
    DEBIAN_FRONTEND=noninteractive apt-get build-dep -y -q "$d" ||
        echo "apt-get reported an error; checking what $(basename "$d") needs"
    (cd "$d" && dpkg-checkbuilddeps) || fail "build dependencies of $(basename "$d") missing"
done
echo "build dependencies of slate-base and slate-update present"

# 2. swap ----------------------------------------------------------------
stage 1
# a file left by an earlier try, never turned on
[ "$SWAP" = /var/tmp/slate-build-swap ] || rm -f /var/tmp/slate-build-swap
if ! swapon --show=NAME --noheadings | grep -qx "$SWAP"; then
    rm -f "$SWAP"
    if [ "$(findmnt -no FSTYPE -T "$(dirname "$SWAP")")" = btrfs ]; then
        btrfs filesystem mkswapfile --size 16g "$SWAP" || fail "making the swap file"
    else
        fallocate -l 16G "$SWAP" && chmod 600 "$SWAP" && mkswap "$SWAP" || fail "making the swap file"
    fi
    swapon "$SWAP" || fail "turning the swap on"
fi
free -h

# 3. scx sources -----------------------------------------------------------
stage 2
scx=$src/iso/packages/slate-scx
if ! "$scx/fetch-scx.sh" --check; then
    # cargo runs as the real user: its crate cache belongs in their home
    sudo -u "$real_user" -H "$scx/fetch-scx.sh" || fail "fetching the scx sources"
fi
# Account builds offline from vendor/ (not in git): tools/vendor.sh fills it
# from the lockfile. Without it the build stops at Account.
if [ ! -d "$src/account/vendor" ]; then
    status 2 running "downloading Account's Rust crates"
    sudo -u "$real_user" -H sh "$src/account/tools/vendor.sh" || fail "downloading Account's Rust crates"
fi

# 4. desktop build system ------------------------------------------------
stage 3
if [ ! -x "$DESKROOT/usr/bin/dpkg-buildpackage" ]; then
    rm -rf "${DESKROOT:?}"
    M=http://archive.ubuntu.com/ubuntu
    K=/usr/share/keyrings/ubuntu-archive-keyring.gpg
    mmdebstrap --mode=root --variant=buildd --keyring=$K \
        --components="main restricted universe multiverse" \
        --include=ca-certificates,debhelper,fakeroot,dpkg-dev,devscripts,quilt,python3 \
        resolute "$DESKROOT" \
        "deb [signed-by=$K] $M resolute main restricted universe multiverse" \
        "deb [signed-by=$K] $M resolute-updates main restricted universe multiverse" \
        "deb-src [signed-by=$K] $M resolute main restricted universe multiverse" \
        "deb-src [signed-by=$K] $M resolute-updates main restricted universe multiverse" \
        || fail "creating the desktop build system"
fi

# 5. desktop ---------------------------------------------------------------
stage 4
deskout=$WORK/desktop-out
mkdir -p "$deskout"
have=$(ls "$deskout"/*+slate*.deb 2>/dev/null | wc -l)
if [ "$have" -gt 0 ] && [ "${REBUILD_DESKTOP:-0}" != 1 ]; then
    echo "desktop packages already built ($have .deb in $deskout), reused (REBUILD_DESKTOP=1 to redo)"
else
    rm -rf "$DESKROOT/build"
    mkdir -p "$DESKROOT/build"
    cp -a "$src/desktop" "$DESKROOT/build/"
    cp -L /etc/resolv.conf "$DESKROOT/etc/resolv.conf"
    mount -t proc proc "$DESKROOT/proc"
    mount -t devpts -o newinstance,ptmxmode=0666,mode=0620 devpts "$DESKROOT/dev/pts"
    total=$(grep -v '^\s*#' "$src/desktop/components" | grep -c .)
    n=0
    while read -r comp _; do
        n=$((n + 1))
        status 4 running "component $n/$total: $comp"
        echo ">>> desktop component $n/$total: $comp"
        chroot "$DESKROOT" /usr/bin/env -i HOME=/root LANG=C.UTF-8 DEBIAN_FRONTEND=noninteractive \
            PATH=/usr/sbin:/usr/bin:/sbin:/bin JOBS="$JOBS" OUT=/build/out WORK=/build/work \
            sh -ec "apt-get update -q; cd /build/desktop; ./build.sh $comp" \
            || fail "compiling $comp (see the log)"
        # later components build against the earlier ones
        cp "$DESKROOT"/build/out/*.deb "$deskout/" 2>/dev/null
    done < <(grep -v '^\s*#' "$src/desktop/components" | grep .)
    umount "$DESKROOT/dev/pts" "$DESKROOT/proc"
fi

# 6. iso ---------------------------------------------------------------------
stage 5
status 5 running "starting iso/build.sh"
extra=()
[ "$mode" = test ] && extra=(TEST_IMAGE=1)
env "${extra[@]}" LOCAL_REPO=1 DESKTOP_DEBS="$deskout" WORK="$WORK/iso" \
    OUT="$src/iso/out" "$src/iso/build.sh" all || fail "iso/build.sh (see the log)"
chown -R "$real_user": "$src/iso/out" 2>/dev/null

iso=$(ls -t "$src"/iso/out/*.iso 2>/dev/null | head -1)
cleanup
status 5 done "$iso"
echo "######## DONE: $iso"
