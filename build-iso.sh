#!/bin/bash
#
# Builds a SlateOS ISO, with a status app (progress bar and full report).
#
#   slate-tools/build-iso.sh            test image: no Windows programs/gaming
#   slate-tools/build-iso.sh full       everything Raye ships
#   slate-tools/build-iso.sh watch      reopen the status window
#
# The app asks for your password once (the system's password dialog); the build then runs on its own
# and keeps going if the window is closed. The ISO lands in iso/out/.

tools=$(cd "$(dirname "$0")" && pwd)
mode=${1:-test}
case "$mode" in
    test|full) args=(--start "$mode") ;;
    watch) args=() ;;
    *) echo "usage: $0 [test|full|watch]" >&2; exit 2 ;;
esac
# the status app (GTK); a terminal view where GTK is missing
if python3 -c 'import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    setsid python3 "$tools/iso-monitor-gui.py" "${args[@]}" >/dev/null 2>&1 < /dev/null &
    echo "Status app opened."
    exit 0
fi
term=$(command -v konsole || command -v x-terminal-emulator || command -v xterm) ||
    { echo "no terminal program found; run: $tools/iso-monitor.sh ${args[*]}" >&2; exit 1; }
extra=()
case "$term" in *konsole) extra=(--hold -p tabtitle="SlateOS ISO build") ;; esac
setsid "$term" "${extra[@]}" -e "$tools/iso-monitor.sh" "${args[@]}" \
    >/dev/null 2>&1 < /dev/null &
echo "Status window opened ($term)."
