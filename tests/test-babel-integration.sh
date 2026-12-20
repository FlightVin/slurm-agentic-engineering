#!/usr/bin/env bash
# End-to-end integration test on the real cluster (default: Babel). Submits REAL jobs.
#
# It builds a throwaway host repository with this harness inside, a bare git remote and a clone on
# the cluster, and two research workspaces. Then it runs, with the real `ae`:
#   ws-a: it-gpu (1 GPU, general pool, a small CUDA saxpy) and it-dep (--after it-gpu);
#   ws-b: it-gpu with the same commit and the same recipe, to prove isolation.
# It waits with ae-watch / ae wait, harvests, and checks: completion in Slurm, pool and QOS,
# commit pinning, the GPU result, chaining, file placement in each workspace, separate remote
# roots, git cleanliness, and that nothing was written into the harness. Cost: three 1-GPU jobs
# of a few seconds each on the non-preemptible general pool (normal QOS).
# It removes everything it created on the cluster (set IT_KEEP_REMOTE=1 to keep it).
#
# Usage: bash tests/test-babel-integration.sh            (needs: ssh <host> with ControlMaster)
#   IT_HOST=babel  IT_PARTITION=general  IT_QOS=normal  IT_WAIT_HOURS=4  IT_KEEP=1 (keep local files)
set -uo pipefail
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
HOSTA="${IT_HOST:-babel}"; PART="${IT_PARTITION:-general}"; QOS="${IT_QOS:-normal}"
WAITH="${IT_WAIT_HOURS:-4}"
RUN="it-$(date -u +%Y%m%dT%H%M%SZ)-$$"
T=$(cd "$(mktemp -d)" && pwd -P)
. "$H/tests/lib.sh"
rsh() { ssh -n -o BatchMode=yes -o ConnectTimeout=20 "$HOSTA" "$@"; }
log() { echo "[$(date -u +%H:%M:%S)] $*"; }

P="$T/ae-$RUN"                      # host repository; its name makes the remote roots unique
HC="$P/slurm-agentic-engineering"; AE="$HC/bin/ae"
WA="$P/research/ws-a"; WB="$P/research/ws-b"
REMOTE_BASE="ae-it/$RUN"            # relative to the cluster home
RRA=""; RRB=""                      # each workspace's AE_REMOTE_ROOT, relative to the cluster home (read after init)

CLEAN_REMOTE=0                      # set once this run owns the remote paths it may remove
cleanup() {
    for w in research/ws-a research/ws-b; do
        [ -f "$P/$w/logs/LEDGER.jsonl" ] || continue
        for e in it-gpu it-dep; do "$AE" -w "$w" cancel "$e" >/dev/null 2>&1; done
    done
    if [ "${IT_KEEP_REMOTE:-0}" != 1 ] && [ "$CLEAN_REMOTE" = 1 ]; then
        local d dirs="\"\$HOME/$REMOTE_BASE\""
        for d in "$RRA" "$RRB"; do case "$d" in ae/ae-$RUN-*) dirs="$dirs \"\$HOME/$d\"";; esac; done
        # rmdir only the parents this run created, and only when they are empty
        local parents="\"\$HOME/ae-it\""; [ "${HAD_AE:-1}" = 0 ] && parents="$parents \"\$HOME/ae\""
        case "$RUN" in it-[0-9]*) rsh "rm -rf $dirs; rmdir $parents 2>/dev/null; true";; esac
        log "removed cluster files: $dirs"
    fi
    if [ "${IT_KEEP:-0}" = 1 ]; then log "kept local files: $T"; else rm -rf "$T"; fi
}
trap cleanup EXIT

log "run $RUN on $HOSTA ($PART/$QOS); local files in $T"
rsh true || { echo "cannot reach $HOSTA over ssh"; exit 2; }
HAD_AE=$(rsh 'test -e "$HOME/ae" && echo 1 || echo 0')
rsh 'test -e "$HOME/ae-it"' && { echo "~/ae-it exists on $HOSTA; this test only creates it"; exit 2; }
CLEAN_REMOTE=1

echo "== build the host repository, its remote and the cluster clone"
rsh "mkdir -p \"\$HOME/$REMOTE_BASE\" && git init -q --bare \"\$HOME/$REMOTE_BASE/origin.git\"" || exit 2
mkdir -p "$P"; git -C "$P" init -q -b it-study
cp "$H/tests/integration/gpu_saxpy.py" "$P/gpu_saxpy.py"
echo "# integration-test host repository" > "$P/README.md"
git -C "$P" add -A && $G -C "$P" commit -q -m "integration test code"
git -C "$P" remote add origin "$HOSTA:$REMOTE_BASE/origin.git"
git -C "$P" push -q origin it-study || exit 2
rsh "git clone -q -b it-study \"\$HOME/$REMOTE_BASE/origin.git\" \"\$HOME/$REMOTE_BASE/clone\"" || exit 2
mkdir -p "$HC"
(cd "$H" && git ls-files -co --exclude-standard -z | xargs -0 tar cf -) | tar xf - -C "$HC"
echo "slurm-agentic-engineering/" >> "$P/.git/info/exclude"
hc_before=$(tree_sum "$HC")

echo "== create two workspaces (from different working directories) and commit them"
(cd "$HC" && "$AE" -w research/ws-a init --no-claude-md) >/dev/null || exit 1
(cd / && "$AE" -w research/ws-b init --no-claude-md) >/dev/null || exit 1
for w in "$WA" "$WB"; do
    printf "AE_HOST=\"%s\"; AE_REMOTE_REPO='\$HOME/%s/clone'; AE_BRANCH=\"it-study\"\n" "$HOSTA" "$REMOTE_BASE" >> "$w/project/config.sh"
    cat > "$w/artifacts/exp/it-gpu.sh" <<EOF
#!/usr/bin/env bash
#EXP gpus=1 cpus=1 time=00:10:00 part=$PART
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
    mkdir -p "\$IT_DIR"; date -u +%s > "\$IT_DIR/\$AE_SHA.gpu"
'
EOF
done
cat > "$WA/artifacts/exp/it-dep.sh" <<EOF
#!/usr/bin/env bash
#EXP gpus=1 cpus=1 time=00:10:00 part=$PART after=it-gpu
# HYPOTHESIS: none -- integration test. Runs after it-gpu (afterany) and checks its own
# precondition: the parent's marker on the project path.
export IT_DIR="\$AE_ROOT/it"
phase chain "test -s \$AE_RESULTS/chain.json" '
    [ -s "\$IT_DIR/\$AE_SHA.gpu" ] || { echo "PRECONDITION FAILED: no parent marker"; exit 1; }
    printf "{\"ran_after_parent\": true, \"partition\": \"%s\", \"qos\": \"%s\", \"job\": \"%s\"}\n" \\
        "\${SLURM_JOB_PARTITION:-?}" "\${SLURM_JOB_QOS:-?}" "\$SLURM_JOB_ID" > "\$AE_RESULTS/chain.json"
'
EOF
$G -C "$P" add research && $G -C "$P" commit -q -m "research workspaces" && git -C "$P" push -q origin it-study
expect "the host repository tracks both workspaces" '[ -n "$(git -C "$P" ls-files research/ws-a/.ae-workspace research/ws-b/.ae-workspace | sed -n 2p)" ]'
RRA=$(cfg "$WA" AE_REMOTE_ROOT); RRA=${RRA#\$HOME/}; RRB=$(cfg "$WB" AE_REMOTE_ROOT); RRB=${RRB#\$HOME/}
expect "per-workspace remote roots in config" '[[ "$RRA" =~ ^ae/ae-$RUN-ws-a-[0-9a-f]{6}$ ]] && [[ "$RRB" =~ ^ae/ae-$RUN-ws-b-[0-9a-f]{6}$ ]]'

echo "== setup + doctor"
out=$("$AE" -w research/ws-a setup 2>&1); rc=$?; echo "$out" | grep -E "held|MISSING|repo:|remote:|dirty|uncommitted" | sed 's/^/        /'
expect "ae setup (ws-a) succeeds; the QOS is held" '[ $rc -eq 0 ] && grep -q "held:    $QOS" <<<"$out"'
out=$(cd /tmp && "$AE" -w research/ws-b setup 2>&1); expect "ae setup (ws-b) creates its own remote root" 'rsh "test -d \$HOME/$RRB/jobs && test -d \$HOME/$RRA/jobs"'

echo "== submit (from three working directories)"
oa=$(cd "$HC" && "$AE" -w research/ws-a submit it-gpu 2>&1); ra=$?; echo "$oa" | sed 's/^/        /'
od=$(cd / && "$AE" -w research/ws-a submit it-dep --after it-gpu 2>&1); rd=$?; echo "$od" | sed 's/^/        /'
ob=$(cd "$WA/logs" && "$AE" -w research/ws-b submit it-gpu 2>&1); rb=$?; echo "$ob" | sed 's/^/        /'
expect "three submissions accepted on $PART/$QOS" '[ $ra -eq 0 ] && [ $rd -eq 0 ] && [ $rb -eq 0 ] && ( for o in "$oa" "$od" "$ob"; do grep -q "part=$PART  qos=$QOS  gpus=1" <<<"$o" || exit 1; done )'
expect "the dependent carries afterany on its parent's job id" 'grep -q "depends on it-gpu -> --dependency=afterany:" <<<"$od"'
JA=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-gpu); JD=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-dep); JB=$(ledger_jobid "$WB/logs/LEDGER.jsonl" it-gpu)
SHA=$(git -C "$P" rev-parse HEAD); KEY=$(grep -o 'code=[0-9a-f]*' <<<"$oa" | cut -d= -f2)
log "jobs: ws-a it-gpu=$JA it-dep=$JD; ws-b it-gpu=$JB; sha=${SHA:0:7} code=$KEY"
expect "the ledgers are separate" '! grep -q "\"$JB\"" "$WA/logs/LEDGER.jsonl" && ! grep -q "\"$JA\"" "$WB/logs/LEDGER.jsonl"'
expect "pinned worktrees exist at the sha in each remote root" '[ "$(rsh "git -C \$HOME/$RRA/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA" ] && [ "$(rsh "git -C \$HOME/$RRB/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA" ]'
expect "the pinned worktree holds the code and no research workspace" 'rsh "test -f \$HOME/$RRA/code/it-gpu-$KEY/gpu_saxpy.py && test ! -e \$HOME/$RRA/code/it-gpu-$KEY/research"'

echo "== wait (ae-watch for ws-a, ae wait for ws-b; up to ${WAITH} h)"
ev=$("$HC/bin/ae-watch" -w research/ws-a --interval 30 --max-hours "$WAITH" --suppress-done 'it-' --when-complete 'it-(gpu|dep):2:ws-a' 2>&1)
log "ae-watch: $ev"
expect "ae-watch reports the ws-a group complete" 'grep -q "ALL-COMPLETE ws-a (2/2)" <<<"$ev" && ! grep -q FAIL <<<"$ev"'
wb=$(cd "$T" && "$AE" -w research/ws-b wait it-gpu $((WAITH * 3600)) 2>&1); log "ae wait: $(echo $wb)"

echo "== Slurm states"
acct=$("$AE" -w research/ws-a slurm sacct -j "$JA,$JD,$JB" -X -n -P -o JobID,State,Partition,QOS,Elapsed,NodeList 2>&1)
echo "$acct" | sed 's/^/        /'
for j in "$JA" "$JD" "$JB"; do
    expect "job $j COMPLETED on $PART/$QOS" 'grep -q "^$j|COMPLETED|$PART|$QOS|" <<<"$acct"'
done

echo "== harvest (from other working directories) and check file placement"
(cd / && "$AE" -w research/ws-a harvest) | sed 's/^/        /'
(cd "$HC" && "$AE" -w "$WB" harvest) | sed 's/^/        /'
RA="$WA/artifacts/results"; RB="$WB/artifacts/results"
jget() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1]));
for k in sys.argv[2].split("."): d=d[k]
print(d)' "$1" "$2" 2>/dev/null; }
expect "ws-a it-gpu: GPU saxpy correct" '[ "$(jget "$RA/it-gpu/gpu.json" saxpy.ok)" = True ] && [ "$(jget "$RA/it-gpu/gpu.json" saxpy.max_abs_err)" = 0.0 ]'
expect "ws-a it-gpu: ran at the pinned sha on $PART/$QOS" '[ "$(jget "$RA/it-gpu/gpu.json" sha)" = "$SHA" ] && [ "$(jget "$RA/it-gpu/gpu.json" partition)" = "$PART" ] && [ "$(jget "$RA/it-gpu/gpu.json" qos)" = "$QOS" ] && [ "$(jget "$RA/it-gpu/gpu.json" job)" = "$JA" ]'
expect "ws-a it-dep: ran after its parent" '[ "$(jget "$RA/it-dep/chain.json" ran_after_parent)" = True ] && [ "$(jget "$RA/it-dep/chain.json" job)" = "$JD" ]'
expect "ws-b it-gpu: its own job and a correct result" '[ "$(jget "$RB/it-gpu/gpu.json" job)" = "$JB" ] && [ "$(jget "$RB/it-gpu/gpu.json" saxpy.ok)" = True ]'
expect "ws-b ran its own phases (nothing reused from ws-a)" 'rsh "grep -q \"PHASE gpu -- running\" \$HOME/$RRB/out/${JB}_ae-it-gpu.out && ! grep -q \"already complete\" \$HOME/$RRB/out/${JB}_ae-it-gpu.out"'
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
o2=$("$AE" -w research/ws-a submit it-gpu --replace 2>&1); r2=$?; echo "$o2" | sed 's/^/        /'
J2=$(ledger_jobid "$WA/logs/LEDGER.jsonl" it-gpu)
expect "resubmitted with the same code id at the new commit" '[ $r2 -eq 0 ] && grep -q "code=$KEY " <<<"$o2" && grep -q "\"jobid\":\"$J2\",\"sha\":\"$SHA2\"" "$WA/logs/LEDGER.jsonl"'
w2=$("$AE" -w research/ws-a wait it-gpu $((WAITH * 3600)) 2>&1); log "ae wait: $(echo $w2)"
expect "job $J2 COMPLETED" 'grep -q "COMPLETED" <<<"$w2"'
expect "it skipped the finished phase and ran at the new commit in the same worktree" 'rsh "grep -q \"PHASE gpu -- already complete\" \$HOME/$RRA/out/${J2}_ae-it-gpu.out" && [ "$(rsh "git -C \$HOME/$RRA/code/it-gpu-$KEY rev-parse HEAD")" = "$SHA2" ]'

echo "== git cleanliness and the harness"
expect "every host-repository change is inside a workspace" '[ -z "$(git -C "$P" status --porcelain | grep -vE " research/ws-(a|b)/")" ] && [ -n "$(git -C "$P" status --porcelain)" ]'
out=$("$AE" -w research/ws-a doctor 2>&1); expect "doctor: harvested research state does not dirty the code tree" 'grep -q "dirty paths (code, blocks ae submit): 0" <<<"$out"'
expect "nothing was written into the harness" '[ "$(tree_sum "$HC")" = "$hc_before" ]'

echo "IT-RESULT run=$RUN sha=$SHA code=$KEY ws-a:it-gpu=$JA ws-a:it-dep=$JD ws-b:it-gpu=$JB ws-a:it-gpu(research-only resubmit)=${J2:-}"
echo "IT-GPU $(cat "$RA/it-gpu/gpu.json" 2>/dev/null)"
finish
