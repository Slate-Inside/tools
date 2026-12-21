#!/bin/bash
# Sends one short line to the phone through ntfy.sh.
#   notify-phone.sh "ISO built" [title] [priority 1-5] [tags]
# The channel name lives in ~/.config/slate-notify/topic (not in the repo):
# anyone who knows it can read what is sent, so it is long and random, and
# nothing private is ever sent.
topic_file=${SLATE_NOTIFY_TOPIC_FILE:-/home/will/.config/slate-notify/topic}
[ -r "$topic_file" ] || { echo "no topic file at $topic_file" >&2; exit 1; }
topic=$(tr -d ' \n' < "$topic_file")
msg=${1:?message}
title=${2:-SlateOS}
prio=${3:-3}
tags=${4:-}
curl -fsS -m 20 -o /dev/null \
    -H "Title: $title" -H "Priority: $prio" ${tags:+-H "Tags: $tags"} \
    --data-binary "$msg" "https://ntfy.sh/$topic"
