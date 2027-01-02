#!/usr/bin/env bash
# Opt-in Babel integration. Four submissions, one GPU per job, five minutes each.
# Two may be queued concurrently and one depends on the other. Requested total: 20 GPU-minutes.
# No standby, autoscheduling, requeue, reservations, or preempt tests.
# Usage: IT_POLICY_FILE=/private/verified.json bash tests/test-babel-integration.sh --live
set -uo pipefail
if ! { [ "$#" = 1 ] && [ "$1" = --live ]; } &&
   ! { [ "$#" = 2 ] && [ "$1" = --live-child ] && [[ "$2" =~ ^[3-9][0-9]*$|^[1-9][0-9]+$ ]]; }; then
    echo "Babel integration requires --live and separate owner approval (procedures/harness.md)" >&2
    exit 2
fi
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
[ "${IT_HOST:-babel}" = babel ] && [ "${IT_PARTITION:-general}" = general ] &&
    [ "${IT_QOS:-normal}" = normal ] || { echo "fixture requires babel general/normal" >&2; exit 2; }
[ -n "${IT_POLICY_FILE:-}" ] && [ -f "$IT_POLICY_FILE" ] && [ ! -L "$IT_POLICY_FILE" ] ||
    { echo "fixture requires a private, independently verified IT_POLICY_FILE" >&2; exit 2; }
WAIT="${IT_WAIT_SECONDS:-600}"
[[ "$WAIT" =~ ^[0-9]{1,3}$ ]] && [ "$((10#$WAIT))" -gt 0 ] && [ "$((10#$WAIT))" -le 900 ] ||
    { echo "fixture requires IT_WAIT_SECONDS between 1 and 900" >&2; exit 2; }
if [ "$1" = --live ]; then
    exec python3 "$H/tests/integration/babel_guard.py" bound-run "${BASH_SOURCE[0]}" "$WAIT" --live
fi
IFS= read -r DEADLINE <&"$2" || { echo "missing bounded fixture handoff" >&2; exit 2; }
[[ "$DEADLINE" =~ ^[0-9]{10}$ ]] && [ "$DEADLINE" -gt "$(date +%s)" ] || exit 2
for key in $(compgen -e); do case "$key" in GIT_*|AE_*) unset "$key";; esac; done
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ALLOW_PROTOCOL=file:ssh
har_status=$(git -C "$H" status --porcelain --untracked-files=no) || exit 2
[ -z "$har_status" ] ||
    { echo "fixture requires clean tracked harness inputs" >&2; exit 2; }
HARNESS_SHA=$(git -C "$H" rev-parse HEAD) || exit 2
umask 077
T=$(mktemp -d "${IT_LOCAL_TMPDIR:-${TMPDIR:-/tmp}}/ae-it.XXXXXXXX") || exit 2
T=$(cd "$T" && pwd -P) || exit 2
printf "private fixture manifest directory: %s\n" "$T"
policy_user=$(python3 "$H/tests/integration/babel_guard.py" snapshot-policy "$IT_POLICY_FILE" "$T/policy.json") || exit 2
. "$H/tests/lib.sh"
export GIT_TERMINAL_PROMPT=0
AE_IT_REAL_SSH=$(command -v ssh) || exit 2
AE_IT_REAL_SCP=$(command -v scp) || exit 2
PYTHON=$(command -v python3) || exit 2
export AE_IT_REAL_SSH AE_IT_REAL_SCP
export AE_IT_SOCKET_DIR="$T"
# Anchor the short relative socket name in the private fixture directory for
# every SSH process. OpenSSH adds its own suffix while creating the socket.
OPTS=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ForwardAgent=no
      -o ClearAllForwardings=yes -o PermitLocalCommand=no -o ConnectTimeout=8
      -o ServerAliveInterval=8 -o ServerAliveCountMax=2 -o ControlMaster=no -o ControlPath=./m)
fixture_ssh() ( cd "$T" && exec "$AE_IT_REAL_SSH" "$@"; )
fixture_scp() ( cd "$T" && exec "$AE_IT_REAL_SCP" "${OPTS[@]}" "$@"; )
rsh() {
    local command
    command=$("$PYTHON" "$H/tests/integration/babel_ssh.py" clean-remote "$*") || return 2
    fixture_ssh -n -T "${OPTS[@]}" babel "$command"
}
log() { echo "[$(date -u +%H:%M:%S)] $*"; }
left() {
    local remain=$(( DEADLINE - $(date +%s) ))
    [ "$remain" -gt 0 ] || { echo "fixture deadline reached" >&2; return 1; }
    echo "$remain"
}

HOSTA=babel; PART=general; QOS=normal
P="$T/project"; export AE_REPO="$P"
HC="$P/slurm-agentic-engineering"; AE="$HC/bin/ae"
WA="$P/research/ws-a"; WB="$P/research/ws-b"
AE_IT_ROOT=""; ROOT_ACQUIRED=0; GUARD_READY=0; topup_pid=""; export AE_IT_ROOT
cleanup() {
    local result=$?
    trap - EXIT INT TERM HUP
    if [ -n "$topup_pid" ]; then
        "$HC/bin/ae-topup" -w research/ws-a --durable-stop >/dev/null 2>&1 || true
        kill -TERM "$topup_pid" 2>/dev/null || true
        wait "$topup_pid" 2>/dev/null || true
    fi
    if [ -n "$AE_IT_ROOT" ]; then
        if [ "$GUARD_READY" = 1 ]; then
            if ! rsh "python3 '$AE_IT_ROOT/guard.py' cleanup" > "$T/cleanup.log" 2>&1; then
                log "cleanup unresolved; see $T/cleanup.log and remote fixture $AE_IT_ROOT"
                result=2
            fi
        elif [ "$ROOT_ACQUIRED" = 1 ]; then
            local owner="${AE_IT_ROOT##*/}"
            rsh "test \"\$(cat '$AE_IT_ROOT/run-owner')\" = '$owner' &&
                 rm -f '$AE_IT_ROOT/guard.py' '$AE_IT_ROOT/babel_placement.py' '$AE_IT_ROOT/policy.json' '$AE_IT_ROOT/deadline' '$AE_IT_ROOT/run-owner' &&
                 rmdir '$AE_IT_ROOT'" > "$T/cleanup.log" 2>&1 ||
                { log "fixture setup residue: $AE_IT_ROOT"; result=2; }
        else
            log "fixture creation was unconfirmed. Preserve $AE_IT_ROOT for ownership reconciliation."
            result=2
        fi
    fi
    fixture_ssh "${OPTS[@]}" -O exit babel >/dev/null 2>&1 || true
    log "local fixture and manifest: $T"
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
alias_user=$(fixture_ssh -G "${OPTS[@]}" babel 2>/dev/null | awk '$1 == "user" {print $2}') || exit 2
[ "$alias_user" = "$policy_user" ] || { echo "Babel SSH alias selects an unapproved user" >&2; exit 2; }
fixture_ssh -o ControlMaster=yes -o ControlPersist=30 "${OPTS[@]}" -T -N -f babel ||
    { echo "cannot open private SSH connection" >&2; exit 2; }
actual_user=$(rsh 'id -un') || exit 2
[ "$actual_user" = "$policy_user" ] || { echo "Babel effective user differs from fixture policy" >&2; exit 2; }
remote_home=$(rsh 'printf "%s" "$HOME"') || exit 2
[[ "$remote_home" =~ ^/[A-Za-z0-9_./-]+$ ]] && [[ "$remote_home" != *..* ]] ||
    { echo "unusable remote home for this fixture" >&2; exit 2; }
AE_IT_ROOT="$remote_home/${T##*/}"
printf 'harness=%s\nremote=%s\ndeadline=%s\n' "$HARNESS_SHA" "$AE_IT_ROOT" "$DEADLINE" >"$T/manifest"
rsh "umask 077; mkdir '$AE_IT_ROOT' &&
     printf '%s\n' '${T##*/}' > '$AE_IT_ROOT/run-owner' &&
     printf '%s\n' '$DEADLINE' > '$AE_IT_ROOT/deadline'" || exit 2
ROOT_ACQUIRED=1
# Stage only the committed public harness inputs that the fixture exercises.
mkdir -p "$HC" "$T/bin" || exit 2
git -C "$H" archive "$HARNESS_SHA" -- bin lib scripts templates selftest config.example.sh tests/integration |
    tar xf - -C "$HC" || exit 2
fixture_scp "$HC/tests/integration/babel_guard.py" "babel:$AE_IT_ROOT/guard.py" &&
    fixture_scp "$HC/tests/integration/babel_placement.py" "babel:$AE_IT_ROOT/babel_placement.py" &&
    fixture_scp "$T/policy.json" "babel:$AE_IT_ROOT/policy.json" || exit 2
GUARD_READY=1
rsh "python3 '$AE_IT_ROOT/guard.py' preflight" || exit 2

printf '#!/bin/bash\nexec %q %q "$@"\n' "$PYTHON" "$HC/tests/integration/babel_ssh.py" >"$T/bin/ssh"
printf '#!/bin/bash\ncd %q || exit 2\nexec %q ' "$T" "$AE_IT_REAL_SCP" >"$T/bin/scp"
printf '%q ' "${OPTS[@]}" >>"$T/bin/scp"
printf '"$@"\n' >>"$T/bin/scp"
chmod u+x "$T/bin/ssh" "$T/bin/scp" || exit 2
printf -v GIT_SSH_COMMAND '%q' "$T/bin/ssh"
export GIT_SSH_COMMAND GIT_SSH_VARIANT=ssh
export PATH="$T/bin:$PATH"

RRA="$AE_IT_ROOT/workspace-a"; RRB="$AE_IT_ROOT/workspace-b"
rsh "git init --template= -q --bare '$AE_IT_ROOT/origin.git'" || exit 2
git -C "$P" init --template= -q -b it-study || exit 2
cp "$HC/tests/integration/gpu_saxpy.py" "$P/gpu_saxpy.py" || exit 2
echo "# Babel integration fixture" > "$P/README.md"
git -C "$P" add -- gpu_saxpy.py README.md && $G -C "$P" commit -q -m "integration test code" || exit 2
origin="babel:$AE_IT_ROOT/origin.git"
git -C "$P" remote add origin "$origin" || exit 2
[ "$(git -C "$P" remote get-url origin)" = "$origin" ] &&
    [ "$(git -C "$P" remote get-url --push origin)" = "$origin" ] || exit 2
git -C "$P" push -q origin it-study || exit 2
rsh "git clone --template= -q -b it-study '$AE_IT_ROOT/origin.git' '$AE_IT_ROOT/clone'" || exit 2
mkdir -p "$P/.git/info" && printf '%s\n' '/slurm-agentic-engineering/' >> "$P/.git/info/exclude" || exit 2
hc_before=$(tree_sum "$HC")
echo "== create two workspaces (from different working directories) and commit them"
(cd "$HC" && "$AE" -w research/ws-a init --no-claude-md --no-defaults) >/dev/null || exit 1
(cd / && "$AE" -w research/ws-b init --no-claude-md --no-defaults) >/dev/null || exit 1
for w in "$WA" "$WB"; do
    remote_workspace="$RRA"
    [ "$w" != "$WB" ] || remote_workspace="$RRB"
    cat >>"$w/project/config.sh" <<EOF
AE_HOST=babel
AE_REMOTE_REPO='$AE_IT_ROOT/clone'
AE_REMOTE_ROOT='$remote_workspace'
AE_BRANCH=it-study
AE_PARTITION=general
AE_QOS_GPU=normal
AE_PARTITION_GEN=
AE_QOS_GEN=
AE_DBG_POOL=0
AE_DBG_CPU_POOL=0
AE_DBG_GEN_POOL=0
AE_SIGNAL=B:USR1@120
EOF
    cat > "$w/artifacts/exp/it-gpu.sh" <<EOF
#!/usr/bin/env bash
#EXP gpus=1 cpus=1 time=00:05:00 part=$PART
# HYPOTHESIS: none -- integration test. A small CUDA job runs at the pinned commit on the
# $PART pool and leaves a marker for its dependent on a project path.
export IT_DIR="\$AE_ROOT/it"
phase gpu "test -s \$AE_RESULTS/gpu.json" '
    head=\$(git rev-parse HEAD)
    [ "\$head" = "\$AE_SHA" ] || { echo "PIN MISMATCH: worktree \$head != pinned \$AE_SHA"; exit 1; }
    python3 gpu_saxpy.py > "\$AE_RESULTS/saxpy.json"
    printf "{\"sha\": \"%s\", \"partition\": \"%s\", \"qos\": \"%s\", \"job\": \"%s\", \"node\": \"%s\", \"saxpy\": %s}\n" \\
        "\$head" "\${SLURM_JOB_PARTITION:-?}" "\${SLURM_JOB_QOS:-?}" "\$SLURM_JOB_ID" "\$(hostname)" "\$(cat "\$AE_RESULTS/saxpy.json")" > "\$AE_RESULTS/gpu.tmp"
    mv "\$AE_RESULTS/gpu.tmp" "\$AE_RESULTS/gpu.json"
'
phase marker "test -s \$IT_DIR/\$AE_SHA.gpu" '
    mkdir -p "\$IT_DIR"
    test -d "/data/user_data/\$(id -un)"
    printf "%s\n" "\$SLURM_JOB_ID" > "\$IT_DIR/\$AE_SHA.gpu"
'
EOF
done
cat > "$WA/artifacts/exp/it-dep.sh" <<EOF
#!/usr/bin/env bash
#EXP gpus=1 cpus=1 time=00:05:00 part=$PART after=it-gpu
# HYPOTHESIS: none -- integration test. Runs after it-gpu (afterany) and checks its own
# precondition: the parent's marker on the project path.
export IT_DIR="\$AE_ROOT/it"
phase chain "test -s \$AE_RESULTS/chain.json" '
    [ "\$(cat "\$IT_DIR/\$AE_SHA.gpu")" = "\$AE_AFTER_JOBS" ] || { echo "PRECONDITION FAILED: no exact parent marker"; exit 1; }
    printf "{\"ran_after_parent\": true, \"partition\": \"%s\", \"qos\": \"%s\", \"job\": \"%s\"}\n" \\
        "\${SLURM_JOB_PARTITION:-?}" "\${SLURM_JOB_QOS:-?}" "\$SLURM_JOB_ID" > "\$AE_RESULTS/chain.json"
'
EOF
$G -C "$P" add research && $G -C "$P" commit -q -m "research workspaces" && git -C "$P" push -q origin it-study
expect "the host repository tracks both workspaces" '[ -n "$(git -C "$P" ls-files research/ws-a/.ae-workspace research/ws-b/.ae-workspace | sed -n 2p)" ]'
expect "fixture workspaces use separate owned remote roots" '[ "$(cfg "$WA" AE_REMOTE_ROOT)" = "$RRA" ] && [ "$(cfg "$WB" AE_REMOTE_ROOT)" = "$RRB" ]'

echo "== setup + doctor"
for work in research/ws-a research/ws-b; do
    "$AE" -w "$work" setup > "$T/${work##*/}-setup.log" 2>&1 || exit 1
done
rsh "test -d '$RRA/jobs' && test -d '$RRB/jobs'" || exit 1

echo "== submit the general parent and dependent"
left >/dev/null || exit 1
if [ "${IT_TOPUP_FLEET:-0}" = 1 ]; then
    current=$(rsh "squeue --local --me -h -p general -o '%i'") || exit 1
    used=$(awk 'NF && $0 !~ /^[0-9]/ {exit 1} NF {n++} END {print n+0}' <<<"$current") || exit 1
    cp "$WA/project/config.sh" "$T/workspace-a-config.before-fleet"
    printf 'AE_MAX_SUBMIT=%s\n' "$((used + 1))" >>"$WA/project/config.sh"
    printf '%s\n' 'it-gpu|main|-' 'it-dep|main|it-gpu' > "$WA/artifacts/it-fleet.txt"
    "$HC/bin/ae-topup" -w research/ws-a --durable artifacts/it-fleet.txt 2 > "$T/topup.log" 2>&1 &
    topup_pid=$!
    fleet_result=1
    while left >/dev/null && kill -0 "$topup_pid" 2>/dev/null; do
        if grep -q '^TOPUP it-gpu job=.* -> general$' "$T/topup.log" &&
           grep -q '^TOPUP it-dep job=.* -> general$' "$T/topup.log"; then
            fleet_result=0
            break
        fi
        sleep 1
    done
    "$HC/bin/ae-topup" -w research/ws-a --durable-stop || true
    kill -TERM "$topup_pid" 2>/dev/null || true
    wait "$topup_pid" 2>/dev/null || true
    topup_pid=""
    mv "$T/workspace-a-config.before-fleet" "$WA/project/config.sh"
    [ "$fleet_result" = 0 ] || { cat "$T/topup.log" >&2; exit 1; }
else
    oa=$(cd "$HC" && "$AE" -w research/ws-a submit it-gpu) || exit 1
    expect "general parent submitted" 'grep -q "part=general  qos=normal  gpus=1" <<<"$oa"'
    left >/dev/null || exit 1
    od=$(cd / && "$AE" -w "$WA" submit it-dep --after it-gpu) || exit 1
    expect "general dependent submitted" 'grep -q "part=general  qos=normal  gpus=1" <<<"$od"'
fi
JA=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-gpu); JD=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-dep)
if [ "${IT_TOPUP_FLEET:-0}" != 1 ]; then
    expect "the dependent carries afterany on its parent job" 'grep -q -- "--dependency=afterany:$JA$" <<<"$od"'
fi
SHA=$(git -C "$P" rev-parse HEAD)
KEY=$(sed -n 's/.*"expid":"it-gpu".*"code":"\([0-9a-f]*\)".*/\1/p' "$WA/logs/LEDGER.jsonl" | head -1)
[ -n "$KEY" ] || exit 1

echo "== attended watcher with a shared deadline"
TIME_LEFT=$(left) || exit 1
ev=$(AE_WATCH_MAX_SECONDS="$TIME_LEFT" AE_WATCH_SSH_TIMEOUT=15 "$HC/bin/ae-watch" -w research/ws-a --interval 5 --suppress-done 'it-' --when-complete 'it-(gpu|dep):2:ws-a') || exit 1
log "ae-watch: $ev"
grep -q "ALL-COMPLETE ws-a (2/2)" <<<"$ev" && ! grep -q FAIL <<<"$ev" || exit 1
left >/dev/null || exit 1
ob=$(cd "$WA/logs" && "$AE" -w research/ws-b submit it-gpu) || exit 1
JB=$(ledger_jobid "$WB/logs/LEDGER.jsonl" it-gpu)
expect "second workspace submits on general/normal" 'grep -q "part=general  qos=normal  gpus=1" <<<"$ob"'
expect "the ledgers are separate" '! grep -q "\"$JB\"" "$WA/logs/LEDGER.jsonl" && ! grep -q "\"$JA\"" "$WB/logs/LEDGER.jsonl"'
expect "pinned worktrees exist at the sha in each remote root" '[ "$(rsh "git -C $RRA/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA" ] && [ "$(rsh "git -C $RRB/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA" ]'
expect "the pinned worktree holds the code and no research workspace" 'rsh "test -f $RRA/code/it-gpu-$KEY/gpu_saxpy.py && test ! -e $RRA/code/it-gpu-$KEY/research"'
TIME_LEFT=$(left) || exit 1
wb=$(cd "$T" && "$AE" -w research/ws-b wait it-gpu "$TIME_LEFT") || exit 1
expect "ws-b job completes before the same deadline" 'grep -q "COMPLETED" <<<"$wb"'

echo "== Slurm states"
acct=$("$AE" -w research/ws-a slurm sacct -j "$JA,$JD,$JB" -X -n -P -o JobID,State,Partition,QOS,Elapsed,NodeList 2>&1)
echo "$acct" | sed 's/^/        /'
for j in "$JA" "$JD" "$JB"; do
    expect "job $j COMPLETED on $PART/$QOS" 'grep -q "^$j|COMPLETED|$PART|$QOS|" <<<"$acct"'
done

echo "== harvest (from other working directories) and check file placement"
(cd / && "$AE" -w research/ws-a harvest) | sed 's/^/        /' || exit 1
(cd "$HC" && "$AE" -w "$WB" harvest) | sed 's/^/        /' || exit 1
RA="$WA/artifacts/results"; RB="$WB/artifacts/results"
jget() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1]));
for k in sys.argv[2].split("."): d=d[k]
print(d)' "$1" "$2" 2>/dev/null; }
expect "ws-a it-gpu: GPU saxpy correct" '[ "$(jget "$RA/it-gpu/gpu.json" saxpy.ok)" = True ] && [ "$(jget "$RA/it-gpu/gpu.json" saxpy.max_abs_err)" = 0.0 ]'
expect "ws-a it-gpu: ran at the pinned sha on $PART/$QOS" '[ "$(jget "$RA/it-gpu/gpu.json" sha)" = "$SHA" ] && [ "$(jget "$RA/it-gpu/gpu.json" partition)" = "$PART" ] && [ "$(jget "$RA/it-gpu/gpu.json" qos)" = "$QOS" ] && [ "$(jget "$RA/it-gpu/gpu.json" job)" = "$JA" ]'
expect "ws-a it-dep: ran after its parent" '[ "$(jget "$RA/it-dep/chain.json" ran_after_parent)" = True ] && [ "$(jget "$RA/it-dep/chain.json" job)" = "$JD" ]'
expect "ws-b it-gpu: its own job and a correct result" '[ "$(jget "$RB/it-gpu/gpu.json" job)" = "$JB" ] && [ "$(jget "$RB/it-gpu/gpu.json" saxpy.ok)" = True ]'
expect "ws-b ran its own phases (nothing reused from ws-a)" 'rsh "grep -q \"PHASE gpu -- running\" $RRB/out/${JB}_ae-it-gpu.out && ! grep -q \"already complete\" $RRB/out/${JB}_ae-it-gpu.out"'
for f in "$RA/it-gpu/job.sh" "$RA/it-gpu/tail.log" "$RA/it-gpu/.harvested" "$RA/it-dep/chain.json" "$RB/it-gpu/job.sh"; do
    expect "placed: ${f#"$P"/}" '[ -s "$f" ]'
done
expect "harvest markers name each workspace's own job" 'grep -qx "job=$JA" "$RA/it-gpu/.harvested" && grep -qx "job=$JB" "$RB/it-gpu/.harvested"'
expect "FINDINGS lines cite each workspace's results" 'grep -q "job=$JA *results=research/ws-a/artifacts/results/it-gpu/" "$WA/logs/FINDINGS.md" && grep -q "job=$JB *results=research/ws-b/artifacts/results/it-gpu/" "$WB/logs/FINDINGS.md" && ! grep -q "job=$JA" "$WB/logs/FINDINGS.md"'
out=$("$AE" -w research/ws-a status 2>&1); expect "status: both ws-a experiments harvested" '[ "$(grep -c "harvested$" <<<"$out")" -eq 2 ]'
out=$("$AE" -w research/ws-a status --brief 2>&1); echo "$out" | sed 's/^/        /'
expect "status --brief: the history is two harvested successes, nothing needs attention" 'grep -q "^history: 2 harvested COMPLETED, 0 acknowledged failures" <<<"$out" && ! grep -qE "^(live|failures needing attention|finished, not harvested|accounting anomalies) " <<<"$out"'
expect "tail.log is bounded (at most 40 lines and a marker)" '[ "$(grep -vc "^\[ae: truncated" "$RA/it-gpu/tail.log")" -le 40 ]'
out=$("$AE" -w research/ws-a logs it-gpu 5 2>&1); echo "$out" | sed 's/^/        /'
expect "ae logs: a bounded tail of the real log, marked, and the attempt history" 'grep -q "^== last 5 lines of it-gpu (job $JA)" <<<"$out" && grep -q "^\[ae: truncated: 5 line(s) shown; file has [0-9]* lines\]" <<<"$out" && grep -q "COMPLETED" <<<"$out"'
b0=$(tree_sum "$P"); out=$("$AE" -w research/ws-a bootstrap 2>&1); echo "$out" | sed -n '1,4p' | sed 's/^/        /'
expect "ae bootstrap is read-only and names a condition" '[ "$(tree_sum "$P")" = "$b0" ] && grep -q "^condition:  [A-Z]" <<<"$out"'

echo "== a research-only commit reuses the worktree and the finished phases (one more tiny job)"
git -C "$P" add -- research/ws-a && $G -C "$P" commit -q -m "research(ws-a): harvest" -- research/ws-a
SHA2=$(git -C "$P" rev-parse HEAD)
left >/dev/null || exit 1
o2=$("$AE" -w research/ws-a submit it-gpu --replace 2>&1); r2=$?; echo "$o2" | sed 's/^/        /'
[ "$r2" = 0 ] || exit 1
J2=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-gpu)
expect "resubmitted with the same code id at the new commit" '[ $r2 -eq 0 ] && grep -q "code=$KEY " <<<"$o2" && grep -q "\"jobid\":\"$J2\",\"sha\":\"$SHA2\"" "$WA/logs/LEDGER.jsonl"'
TIME_LEFT=$(left) || exit 1
w2=$("$AE" -w research/ws-a wait it-gpu "$TIME_LEFT") || exit 1
log "ae wait: $w2"
expect "job $J2 COMPLETED" 'grep -q "COMPLETED" <<<"$w2"'
expect "it skipped the finished phase and ran at the new commit in the same worktree" 'rsh "grep -q \"PHASE gpu -- already complete\" $RRA/out/${J2}_ae-it-gpu.out" && [ "$(rsh "git -C $RRA/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA2" ]'

echo "== git cleanliness and the harness"
expect "every host-repository change is inside a workspace" '[ -z "$(git -C "$P" status --porcelain | grep -vE " research/ws-(a|b)/")" ] && [ -n "$(git -C "$P" status --porcelain)" ]'
out=$("$AE" -w research/ws-a doctor 2>&1); expect "doctor: harvested research state does not dirty the code tree" 'grep -q "dirty paths (code, blocks ae submit): 0" <<<"$out"'
expect "nothing was written into the harness" '[ "$(tree_sum "$HC")" = "$hc_before" ]'

echo "IT-RESULT run=${AE_IT_ROOT##*/} sha=$SHA code=$KEY ws-a:it-gpu=$JA ws-a:it-dep=$JD ws-b:it-gpu=$JB ws-a:it-gpu(research-only resubmit)=${J2:-}"
echo "IT-GPU $(cat "$RA/it-gpu/gpu.json" 2>/dev/null)"
finish
