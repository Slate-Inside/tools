#!/bin/bash
#
# The SlateOS ISO build status window: a progress bar and a full status
# report, refreshed every few seconds.
#
#   iso-monitor.sh --start test|full   ask for the password, start the build
#                                      (it keeps running if this window
#                                      closes), then watch it
#   iso-monitor.sh                     watch a build already running
#
# build-iso.sh opens this in its own Konsole window.

tools=$(cd "$(dirname "$0")" && pwd)
STATE=${STATE:-/var/tmp/slate-build/monitor}
B=$'\033[1m'; D=$'\033[2m'; R=$'\033[0m'
GREY=$'\033[38;5;250m'; SLATE=$'\033[38;5;103m'; GREEN=$'\033[32m'; RED=$'\033[31m'; YEL=$'\033[33m'

if [ "${1:-}" = --start ]; then
    mode=${2:-test}
    printf '%sSlateOS ISO build (%s)%s\n\n' "$B" "$mode" "$R"
    echo "The build needs administrator rights. Type your password:"
    sudo -v || { echo "No password, nothing started."; read -r -p "Press Enter to close."; exit 1; }
    sudo setsid nohup "$tools/build-iso-root.sh" "$mode" >/dev/null 2>&1 < /dev/null &
    echo "Started. Opening the status view..."
    sleep 4
fi


# Draw one frame: each line cut to the window's width (colour codes do not
# count), never more lines than the window has, so nothing wraps or scrolls
# and no piece of the last frame stays on screen.
render() {
    local cols rows n=0 line
    cols=$(tput cols 2>/dev/null || echo 100); rows=$(tput lines 2>/dev/null || echo 40)
    printf '\033[H'
    while IFS= read -r line; do
        n=$((n + 1)); [ $n -ge "$rows" ] && break
        printf '%s\033[0m\033[K\n' "$(cut_to "$line" $((cols - 1)))"
    done < <(printf '%b' "$1")
    printf '\033[J'
}
cut_to() {  # cut_to <text with colour codes> <visible width>
    local s=$1 w=$2 out="" vis=0 c
    while [ -n "$s" ] && [ $vis -lt "$w" ]; do
        if [[ $s =~ ^($'\033'\[[0-9\;]*[A-Za-z]) ]]; then
            out+=${BASH_REMATCH[1]}; s=${s:${#BASH_REMATCH[1]}}
        else
            c=${s:0:1}; out+=$c; s=${s:1}; vis=$((vis + 1))
        fi
    done
    printf '%s' "$out"
}

hms() { local s=$1; printf '%dh %02dm %02ds' $((s / 3600)) $((s % 3600 / 60)) $((s % 60)); }

bar() {  # bar <percent> <width>
    local p=$1 w=$2 f
    f=$((p * w / 100))
    printf '%s' "$SLATE"
    printf '█%.0s' $(seq 1 $f) 2>/dev/null
    printf '%s' "$D"
    printf '░%.0s' $(seq 1 $((w - f))) 2>/dev/null
    printf '%s' "$R"
}

iso_steps=("Building Slate packages" "Creating the resolute build tree" "Bootstrapping"
           "Setting up apt in the image" "Installing Slate" "Checking the image"
           "Gathering the Hyprland" "Cleaning up" "Laying out the ISO"
           "Packing the squashfs" "Writing ")
# share of the ISO stage each step is expected to take (sums to 100)
iso_share=(45 0 6 2 25 2 6 1 1 9 3)

tput civis 2>/dev/null
declare -A app_seen=()
first_k=""
trap 'tput cnorm 2>/dev/null; exit' INT TERM EXIT

while :; do
    cols=$(tput cols 2>/dev/null || echo 100); lines=$(tput lines 2>/dev/null || echo 40)
    w=$((cols - 20)); [ $w -gt 70 ] && w=70; [ $w -lt 20 ] && w=20
    out=""
    if [ ! -r "$STATE/status" ]; then
        out+="${B}SlateOS ISO build${R}\n\nWaiting for the build to start...\n"
        render "$out"; sleep 3; continue
    fi
    unset STAGE_INDEX STAGE_STATE DETAIL apps_n apps_cp apps_total
    # KEY=value lines, read as data (never run as code)
    while IFS='=' read -r k v; do
        [[ $k =~ ^[A-Z][A-Z0-9_]*$ ]] && printf -v "$k" '%s' "$v"
    done < "$STATE/status"
    now=$(date +%s)
    log=$STATE/build.log

    # overall percent from the stages' expected minutes
    total=0; done_min=0
    for ((i = 0; i < NSTAGES; i++)); do
        v="STAGE_$i"; m=${!v##*|}; total=$((total + m))
        [ $i -lt "$STAGE_INDEX" ] && done_min=$((done_min + m))
    done
    v="STAGE_$STAGE_INDEX"; cur_min=${!v##*|}; cur_title=$(cut -d'|' -f2 <<<"${!v}")
    elapsed_stage=$((now - STAGE_START))
    frac=0  # 0..100 inside the current stage
    case "$STAGE_INDEX" in
        4)  # desktop: component n/total
            if [[ $DETAIL =~ component\ ([0-9]+)/([0-9]+) ]]; then
                n=${BASH_REMATCH[1]}; t=${BASH_REMATCH[2]}
                # plasma-workspace is most of it
                w4=(55 20 10 15); acc=0
                for ((k = 1; k < n; k++)); do acc=$((acc + ${w4[k-1]:-10})); done
                # the compiler's own [ NN%] since this component started
                cp_=$(awk -v c=">>> desktop component $n/" 'index($0, c) == 1 {p = 0} match($0, /^\[ *[0-9]+%\]/) {p = substr($0, 2, RLENGTH - 3) + 0} END {print p + 0}' "$log" 2>/dev/null)
                frac=$((acc + ${w4[n-1]:-10} * ${cp_:-0} / 100))
                DETAIL="$DETAIL (compiler at ${cp_:-0}%)"
            fi ;;
        5)  # iso: the ==> headers of iso/build.sh
            acc=0; last=""
            for ((k = 0; k < ${#iso_steps[@]}; k++)); do
                if grep -q "==>.*${iso_steps[k]}" "$log" 2>/dev/null; then last=$k; fi
            done
            if [ -n "$last" ]; then
                for ((k = 0; k < last; k++)); do acc=$((acc + iso_share[k])); done
            fi
            frac=$acc
            # still compiling SlateOS's own apps (the first, longest part):
            # count them, and follow the compiler inside the current one
            if [ -n "$last" ] && [ "$last" -le 1 ]; then
                ncomp=10
                mapfile -t built < <(grep -a 'dpkg-buildpackage: info: source package' "$log" | awk '{print $NF}')
                n=${#built[@]}
                if [ "$n" -gt 0 ]; then
                    cp_=$(awk 'index($0, "dpkg-buildpackage: info: source package") {p = 0} match($0, /^\[ *[0-9]+%\]/) {p = substr($0, 2, RLENGTH - 3) + 0} END {print p + 0}' "$log" 2>/dev/null)
                    frac=$(( (iso_share[0] * ((n - 1) * 100 + cp_)) / (ncomp * 100) ))
                    DETAIL="building ${built[n-1]} (SlateOS app $n of $ncomp, compiler at ${cp_}%)"
                    [ -z "${app_seen[$n]:-}" ] && app_seen[$n]=$now
                    apps_n=$n; apps_cp=$cp_; apps_total=$ncomp
                    [ -z "${first_k:-}" ] && first_k=$n
                fi
            fi ;;
        *)  # by time against what is expected, never past 95
            frac=$((elapsed_stage * 100 / (cur_min * 60 + 1))); [ $frac -gt 95 ] && frac=95 ;;
    esac
    [ "$STAGE_STATE" = done ] && frac=100
    pct=$(( (done_min * 100 + cur_min * frac) / total ))
    [ "$STAGE_STATE" = done ] && pct=100

    case "$STAGE_STATE" in
        done)    st="${GREEN}${B}FINISHED${R}" ;;
        failed)  st="${RED}${B}FAILED${R}" ;;
        *)       st="${YEL}${B}RUNNING${R}" ;;
    esac
    # is the builder still alive?
    if [ "$STAGE_STATE" = running ] && ! pgrep -f build-iso-root.sh >/dev/null; then
        st="${RED}${B}STOPPED (the build is no longer running)${R}"
    fi
    elapsed=$((now - STARTED))
    eta=""
    # time left: the current step at the pace it is going, then the expected
    # minutes of the steps after it (a rerun skips reused steps in seconds,
    # so the whole run's pace says nothing)
    if [ "$STAGE_STATE" = running ] && [ -n "${apps_n:-}" ]; then
        # SlateOS apps: the average time of the apps watched start to finish
        # (15 min each until one has been), then the rest of the ISO step
        per=900; cnt=0; sum=0
        for ((k = 1; k < apps_n; k++)); do
            # an app already building when this window opened has no known start
            if [ "$k" -gt "$first_k" ] && [ -n "${app_seen[$((k + 1))]:-}" ]; then
                sum=$((sum + app_seen[$((k + 1))] - app_seen[$k])); cnt=$((cnt + 1))
            fi
        done
        [ $cnt -gt 0 ] && per=$((sum / cnt))
        left=$(( per * (apps_total - apps_n) + per * (100 - apps_cp) / 100 + 66 * 60 ))
        note="rough"; [ $cnt -eq 0 ] && note="rough, sharper once an app finishes"
        eta="   about $(hms $left) left ($note)"
    elif [ "$STAGE_STATE" = running ] && [ "$frac" -ge 3 ] && [ "$elapsed_stage" -ge 120 ]; then
        later=0
        for ((i = STAGE_INDEX + 1; i < NSTAGES; i++)); do v="STAGE_$i"; later=$((later + ${!v##*|} * 60)); done
        eta="   about $(hms $((elapsed_stage * (100 - frac) / frac + later))) left (rough)"
    fi

    out+="${B}${GREY}SlateOS ISO build${R}  ${D}($MODE image)${R}   $st\n\n"
    out+="  $(bar "$pct" "$w") ${B}${pct}%${R}\n\n"
    out+="  Elapsed $(hms $elapsed)$eta\n\n"
    for ((i = 0; i < NSTAGES; i++)); do
        v="STAGE_$i"; t=$(cut -d'|' -f2 <<<"${!v}")
        if [ $i -lt "$STAGE_INDEX" ] || [ "$STAGE_STATE" = done ]; then mark="${GREEN}✔${R}"
        elif [ $i -eq "$STAGE_INDEX" ] && [ "$STAGE_STATE" = failed ]; then mark="${RED}✘${R}"
        elif [ $i -eq "$STAGE_INDEX" ]; then mark="${YEL}▶${R}"
        else mark="${D}·${R}"; fi
        line="  $mark $((i + 1)). $t"
        [ $i -eq "$STAGE_INDEX" ] && [ "$STAGE_STATE" = running ] && line+="  ${D}($(hms $elapsed_stage) in this step)${R}"
        out+="$line\n"
    done
    out+="\n"
    [ -n "$DETAIL" ] && out+="  ${B}Now:${R} $DETAIL\n"
    if [ "$STAGE_INDEX" = 5 ]; then
        step=$(grep -a '==>' "$log" 2>/dev/null | tail -1 | sed 's/\x1b\[[0-9;]*m//g; s/^==> //')
        [ -n "$step" ] && out+="  ${B}ISO step:${R} $step\n"
    fi
    mem=$(free -m | awk '/^Mem:/{printf "%d/%d MB", $3, $2}'); swp=$(free -m | awk '/^Swap:/{printf "%d/%d MB", $3, $2}')
    load=$(cut -d' ' -f1-3 /proc/loadavg); disk=$(df -h /var/tmp | awk 'NR==2{print $4" free"}')
    out+="  ${D}RAM $mem · swap $swp · load $load · disk $disk${R}\n"
    errs=$(grep -aciE '(^|[^a-z])(error|failed)([^a-z]|$)' "$log" 2>/dev/null)
    out+="  ${D}Log: $log ($(wc -l < "$log") lines, $errs mention an error; many are harmless)${R}\n\n"

    if [ "$STAGE_STATE" = done ]; then
        out+="  ${GREEN}${B}The ISO is ready:${R}\n  $DETAIL\n\n  ${D}Install it in a VM: UEFI firmware, 4+ GB RAM, 40+ GB disk.${R}\n"
    elif [ "$STAGE_STATE" = failed ]; then
        out+="  ${RED}${B}What failed:${R} $DETAIL\n  ${D}The last lines of the log are below.${R}\n"
    fi
    out+="  ${B}Latest output${R}\n"
    used=$(printf '%b' "$out" | wc -l)
    room=$((lines - used - 3)); [ $room -lt 1 ] && room=1
    while IFS= read -r l; do
        l=${l//\\/\\\\}
        out+="  ${D}${l:0:$((cols - 4))}${R}\n"
    done < <(tail -n "$room" "$log" 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g; s/\r.*//')
    render "$out"
    case "$STAGE_STATE" in
        done|failed)
            tput cnorm 2>/dev/null
            read -r -p "  Press Enter to close this window." _; exit 0 ;;
    esac
    sleep 3
done
