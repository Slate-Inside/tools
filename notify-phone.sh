#!/bin/bash
# Sends one short line to the phone.
#   notify-phone.sh "ISO built" [title] [priority 1-5] [tags]
# Bark (iPhone) when ~/.config/slate-notify/bark holds a key, else ntfy.sh
# with the channel in ~/.config/slate-notify/topic. Keys stay out of the
# repo, and nothing private is ever sent.
dir=${SLATE_NOTIFY_DIR:-/home/will/.config/slate-notify}
msg=${1:?message}
title=${2:-SlateOS}
prio=${3:-3}
tags=${4:-}
# the Slate Console's Activity page lists every push
state=${XDG_STATE_HOME:-/home/will/.local/state}/slate
mkdir -p "$state" 2>/dev/null && printf '%s\t%s\t%s\t%s\n' "$(date +%s)" "$title" "${msg//$'\n'/ }" "$prio" >> "$state/activity.log" 2>/dev/null
[ "$(id -u)" = 0 ] && chown -R will:will "$state" 2>/dev/null
if [ -r "$dir/bark" ]; then
    key=$(tr -d ' \n' < "$dir/bark")
    case $prio in
        1|2) level=passive ;;
        5) level=timeSensitive ;;
        *) level=active ;;
    esac
    body=$(python3 -c 'import json,sys; print(json.dumps({"device_key":sys.argv[1],"title":sys.argv[2],"body":sys.argv[3],"level":sys.argv[4],"group":"SlateOS"}))' \
        "$key" "$title" "$msg" "$level")
    curl -fsS -m 20 -o /dev/null -H 'Content-Type: application/json; charset=utf-8' \
        --data-binary @- https://api.day.app/push <<<"$body"
    exit $?
fi
[ -r "$dir/topic" ] || { echo "no Bark key or ntfy topic in $dir" >&2; exit 1; }
topic=$(tr -d ' \n' < "$dir/topic")
curl -fsS -m 20 -o /dev/null \
    -H "Title: $title" -H "Priority: $prio" ${tags:+-H "Tags: $tags"} \
    --data-binary "$msg" "https://ntfy.sh/$topic"
