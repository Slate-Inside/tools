#!/bin/bash
# Watches the ISO build and sends one short line to the phone when it moves
# on: each app compiled in the ISO step, a heat pause, a failure, the end.
# Exits when the build ends.
# (the overrides are for testing it against a pretend build)
f=${SLATE_BUILD_STATUS:-/var/tmp/slate-build/monitor/status}
log=${SLATE_BUILD_LOG:-/var/tmp/slate-build/monitor/build.log}
proc=${SLATE_BUILD_PROC:-build-iso-root.sh}
poll=${SLATE_NOTIFY_POLL:-30}
title=${SLATE_NOTIFY_TITLE:-SlateOS build}
n=$(dirname "$0")/notify-phone.sh
last_app=""; last_state=""; last_step=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -a '^==>' | tail -1)
last_idx=$(grep '^STAGE_INDEX=' "$f" | cut -d= -f2)
while sleep "$poll"; do
    state=$(grep '^STAGE_STATE=' "$f" | cut -d= -f2)
    app=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -aoE 'dpkg-buildpackage: info: source package [a-z0-9-]+' | tail -1 | awk '{print $NF}')
    if [ -n "$app" ] && [ "$app" != "$last_app" ]; then
        [ -n "$last_app" ] && "$n" "✅ $last_app passed · now building $app" "$title" 2
        last_app=$app
    fi
    step=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -a '^==>' | tail -1)
    if [ -n "$step" ] && [ "$step" != "$last_step" ]; then
        "$n" "➡️ ${step#==> }" "$title" 2
        last_step=$step
    fi
    idx=$(grep '^STAGE_INDEX=' "$f" | cut -d= -f2)
    if [ -n "$idx" ] && [ "$idx" != "$last_idx" ]; then
        total=$(grep '^NSTAGES=' "$f" | cut -d= -f2)
        name=$(grep "^STAGE_$idx=" "$f" | cut -d= -f2- | cut -d'|' -f2)
        "$n" "📦 Step $((idx+1)) of $total: ${name:-next step}" "$title" 3
        last_idx=$idx
    fi
    if [ "$state" != "$last_state" ]; then
        case $state in
            running) [ "$last_state" = paused ] && "$n" "▶️ Cooled down, build resumed" "$title" 3 ;;
            paused) "$n" "🌡️ Paused: CPU too hot, resumes when it cools" "$title" 3 ;;
            done)
                iso=$(grep '^DETAIL=' "$f" | cut -d= -f2-)
                "$n" "🎉 ISO built: $(basename "$iso")" "$title" 5 tada
                exit 0 ;;
            failed) "$n" "❌ Build failed in $last_app. Claude is on it." "$title" 5 rotating_light ;;
        esac
        last_state=$state
    fi
    if ! pgrep -f "^(/bin/)?bash \\S*$proc" >/dev/null && ! pgrep -fx "$proc.*" >/dev/null; then
        sleep 5; state=$(grep '^STAGE_STATE=' "$f" | cut -d= -f2)
        if [ "$state" = done ]; then
            iso=$(grep '^DETAIL=' "$f" | cut -d= -f2-)
            "$n" "🎉 ISO built: $(basename "$iso")" "$title" 5 tada
        elif [ "$state" != failed ]; then
            "$n" "Build stopped ($state)" "$title" 4
        fi
        exit 0
    fi
done
