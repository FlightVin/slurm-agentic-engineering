#!/bin/bash
# The batch job owns tmux. Windows on a transient srun step's server die with the step.
set -uo pipefail
umask 077
AE_ROOT="${AE_ROOT:-$HOME/ae}"
job="${SLURM_JOB_ID:-}"
restart="${SLURM_RESTART_COUNT:-0}"
node="${SLURMD_NODENAME:-}"
[[ "$job" =~ ^[1-9][0-9]*$ && "$restart" =~ ^[0-9]+$ &&
   "$node" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo "[standby] missing allocation identity" >&2; exit 1; }
if [ -n "${AE_STANDBY_PARTITION:-}" ]; then
    record=$(scontrol -o show job "$job") || exit 1
    facts=("JobId=$job" "JobState=RUNNING" "Partition=$AE_STANDBY_PARTITION" "QOS=${AE_STANDBY_QOS:-}"
           "NodeList=$node" "BatchHost=$node" "Restarts=$restart" "NumNodes=1")
    [ -z "${AE_STANDBY_ACCOUNT:-}" ] || facts+=("Account=$AE_STANDBY_ACCOUNT")
    [ -z "${AE_STANDBY_NODE:-}" ] || facts+=("BatchHost=$AE_STANDBY_NODE")
    for fact in "${facts[@]}"; do
        [[ " $record " = *" $fact "* ]] || { echo "[standby] allocation does not match $fact" >&2; exit 1; }
    done
    if [[ " $record " = *" Reservation="* && " $record " != *" Reservation=(null) "* &&
          " $record " != *" Reservation=None "* ]]; then
        echo "[standby] allocation has an unexpected reservation" >&2
        exit 1
    fi
fi
socket="ae-$job"
session="ae-host"
unset TMUX TMUX_TMPDIR
mkdir -p "$AE_ROOT/standby" || exit 1
ready="$AE_ROOT/standby/$job.$restart.ready"
tmp="$ready.$$"
tmux -L "$socket" kill-server 2>/dev/null || true
tmux -f /dev/null -L "$socket" new-session -d -s "$session" -c "$AE_ROOT" "exec sleep infinity" || exit 1

drain() {
    rm -f -- "$ready"
    # Only the supervisors started by this batch generation receive signals.
    # They own their provider process groups. The batch shell never publishes Git.
    local pane pid window
    while IFS='|' read -r pid window; do
        [[ "$pid" =~ ^[1-9][0-9]*$ && "$window" =~ ^ae-worker-[a-f0-9]{32}$ ]] || continue
        kill -TERM "$pid" 2>/dev/null || true
    done < <(tmux -L "$socket" list-panes -s -t "$session" -F '#{pane_pid}|#{window_name}')
}
finish() {
    drain
    local i workers
    for ((i=0; i<5; i++)); do
        workers=$(tmux -L "$socket" list-windows -t "$session" -F '#{window_name}' 2>/dev/null || true)
        grep -q '^ae-worker-' <<<"$workers" || break
        sleep 1
    done
    tmux -L "$socket" kill-server 2>/dev/null || true
}
trap drain USR1
trap 'exit 0' TERM INT
trap finish EXIT
printf '%s %s %s\n' "$job" "$restart" "$node" > "$tmp" && mv -f -- "$tmp" "$ready" || exit 1
echo "[standby] ready job $job restart $restart on $node"
while true; do
    sleep 30 &
    sleeper=$!
    wait "$sleeper" || kill "$sleeper" 2>/dev/null || true
done
