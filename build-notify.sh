#!/bin/bash
# Watches the ISO build and sends one short line to the phone when it moves
# on: each app compiled in the ISO step, a heat pause, a failure, the end.
# Exits when the build ends.
f=/var/tmp/slate-build/monitor/status
log=/var/tmp/slate-build/monitor/build.log
n=$(dirname "$0")/notify-phone.sh
last_app=""; last_state=""; last_step=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -a '^==>' | tail -1)
last_idx=$(grep '^STAGE_INDEX=' "$f" | cut -d= -f2)
while sleep 30; do
    state=$(grep '^STAGE_STATE=' "$f" | cut -d= -f2)
    app=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -aoE 'dpkg-buildpackage: info: source package [a-z0-9-]+' | tail -1 | awk '{print $NF}')
    if [ -n "$app" ] && [ "$app" != "$last_app" ]; then
        [ -n "$last_app" ] && "$n" "✅ $last_app passed · now building $app" "SlateOS build" 2
        last_app=$app
    fi
    step=$(sed 's/\x1b\[[0-9;]*m//g' "$log" | grep -a '^==>' | tail -1)
    if [ -n "$step" ] && [ "$step" != "$last_step" ]; then
        "$n" "➡️ ${step#==> }" "SlateOS build" 2
        last_step=$step
    fi
    idx=$(grep '^STAGE_INDEX=' "$f" | cut -d= -f2)
    if [ -n "$idx" ] && [ "$idx" != "$last_idx" ]; then
        total=$(grep '^NSTAGES=' "$f" | cut -d= -f2)
        name=$(grep "^STAGE_$idx=" "$f" | cut -d= -f2- | cut -d'|' -f2)
        "$n" "📦 Step $((idx+1)) of $total: ${name:-next step}" "SlateOS build" 3
        last_idx=$idx
    fi
    if [ "$state" != "$last_state" ]; then
        case $state in
            running) [ "$last_state" = paused ] && "$n" "▶️ Cooled down, build resumed" "SlateOS build" 3 ;;
            paused) "$n" "🌡️ Paused: CPU too hot, resumes when it cools" "SlateOS build" 3 ;;
            failed) "$n" "❌ Build failed in $last_app. Claude is on it." "SlateOS build" 5 rotating_light ;;
        esac
        last_state=$state
    fi
    if ! pgrep -f build-iso-root.sh >/dev/null; then
        sleep 5; state=$(grep '^STAGE_STATE=' "$f" | cut -d= -f2)
        if [ "$state" = done ]; then
            iso=$(grep '^DETAIL=' "$f" | cut -d= -f2-)
            "$n" "🎉 ISO built: $(basename "$iso")" "SlateOS build" 5 tada
        elif [ "$state" != failed ]; then
            "$n" "Build stopped ($state)" "SlateOS build" 4
        fi
        exit 0
    fi
done
