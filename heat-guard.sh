#!/bin/bash
# Pauses a running ISO build when the CPU gets too hot, and resumes it once
# it has cooled down. It only resumes a pause it made itself.
#   heat-guard.sh [pause_at=95] [resume_at=75]
# Log: /var/tmp/slate-build/monitor/heat-guard.log
pause_at=${1:-95}; resume_at=${2:-75}
ctl=/var/tmp/slate-build/control
log=/var/tmp/slate-build/monitor/heat-guard.log
sensor=""
for h in /sys/class/hwmon/hwmon*; do
    case $(cat "$h/name") in coretemp|k10temp|zenpower)
        for t in "$h"/temp*_input; do sensor=$t; break; done; break;; esac
done
[ -n "$sensor" ] || { echo "no CPU sensor" >&2; exit 1; }
say() { echo "$(date '+%F %T') $*" >> "$log"; }
say "watching $sensor: pause at ${pause_at}C, resume at ${resume_at}C"
hot=0; cool=0; paused_by_me=0; peak=0
while pgrep -f build-iso-root.sh >/dev/null; do
    t=$(( $(cat "$sensor") / 1000 ))
    [ "$t" -gt "$peak" ] && { peak=$t; say "new peak ${peak}C"; }
    if [ "$paused_by_me" = 0 ]; then
        if [ "$t" -ge "$pause_at" ]; then hot=$((hot + 1)); else hot=0; fi
        if [ "$hot" -ge 3 ] || [ "$t" -ge 100 ]; then
            echo pause > "$ctl/request"; paused_by_me=1; cool=0
            say "PAUSED the build at ${t}C"
        fi
    else
        if [ "$t" -le "$resume_at" ]; then cool=$((cool + 1)); else cool=0; fi
        if [ "$cool" -ge 12 ]; then
            echo resume > "$ctl/request"; paused_by_me=0; hot=0
            say "RESUMED the build at ${t}C"
        fi
    fi
    sleep 5
done
say "build finished or stopped; peak was ${peak}C"
