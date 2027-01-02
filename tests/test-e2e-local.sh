#!/usr/bin/env bash
# Local end-to-end test of the real `ae` against MOCK ssh/scp/rsync and a MOCK synchronous Slurm
# (tests/mock/). No cluster, no network: the "remote" is a temp dir, the git remote a local bare repo.
# The research workspace is research/ws1 in the host repository, and the host repository tracks it.
# Exercises: init -> config -> submit (dirty-tree refusal, push, pinned detached worktree, generated
# job script, CPU-QOS routing, ledger) -> dependent submit (--after) -> status -> harvest (FINDINGS line,
# job.sh, tail.log) -> self-test outcome (chain.json ran_after_parent) -> idempotent re-harvest ->
# submit again over the tracked, now modified workspace -> tinkers, standby, ae slurm, ae-watch.
# Run: bash tests/test-e2e-local.sh
set -uo pipefail
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
. "$H/tests/lib.sh"

export PATH="$H/tests/mock:$PATH"
export MOCK_REMOTE_HOME="$T/remote-home" MOCK_SLURM="$T/slurm"
mkdir -p "$MOCK_REMOTE_HOME"
unset AE_HOME AE_REPO

P="$T/project"; mk_project "$P"
HC="$P/slurm-agentic-engineering"; AE="$HC/bin/ae"; WS="$P/research/ws1"
expect "test copy holds no workspace" '[ ! -e "$HC/state" ] && [ ! -e "$HC/config.sh" ] && [ ! -e "$HC/research" ]'
hc_before=$(tree_sum "$HC")

echo "== init + config"
(cd "$T" && "$AE" -w research/ws1 init) >/dev/null
expect "workspace created in the host repository, not in the harness" '[ -f "$WS/logs/STATE.md" ] && [ -f "$WS/project/config.sh" ] && [ -f "$WS/reports/report.md" ] && [ -f "$WS/.ae-workspace" ]'
expect "project CLAUDE.md imports the in-project agent.md" 'grep -q "@slurm-agentic-engineering/agent.md" "$P/CLAUDE.md"'
set_config "$WS"
RR=$(mock_rroot "$WS"); ID=${RR##*/}           # this workspace's AE_REMOTE_ROOT and id
# never_ran <expid> <job>: as if Slurm never started <job>: not in the run record, no node, cancelled
never_ran() {
    local f; for f in "$RR"/results/$1/*/.ae-jobs; do [ -f "$f" ] && { grep -vx "$2" "$f" > "$f.t"; mv "$f.t" "$f"; }; done
    sed -i.bak "s/^$2|\([^|]*\)|[A-Z_]*|\(.*\)$/$2|\1|CANCELLED|\2||None/" "$MOCK_SLURM/jobs"
}
# legacy_run <expid>: results written before the run record existed (Slurm decides "ran")
legacy_run() { rm -f "$RR"/results/$1/*/.ae-jobs; }
expect "the remote root is per workspace: <repo>-<name>-<hash>" '[[ "$ID" =~ ^project-ws1-[0-9a-f]{6}$ ]]'
out=$("$AE" -w research/ws1 paths)
expect "paths: repo is the host, workspace is research/ws1, config complete" 'grep -q "host repo (REPO): *$P$" <<<"$out" && grep -q "workspace (AE_HOME): $WS (initialised)" <<<"$out" && grep -q "config: .*(complete)" <<<"$out"'
"$AE" -w research/ws1 setup >/dev/null 2>&1; expect "setup creates this workspace's remote layout" '[ -d "$RR/jobs" ] && [ -d "$RR/code" ]'
$G -C "$P" add CLAUDE.md research && $G -C "$P" commit -q -m "add CLAUDE.md and the research workspace"
expect "the host repository tracks the workspace" 'git -C "$P" ls-files --error-unmatch research/ws1/logs/STATE.md >/dev/null 2>&1'

echo "== submit refuses a dirty tree"
echo "x=1" >> "$P/main.py"
out=$("$AE" -w research/ws1 submit ae-smoke 2>&1); rc=$?; expect "dirty tree refused" '[ $rc -ne 0 ] && grep -q "working tree is dirty" <<<"$out"'
git -C "$P" checkout -q -- main.py

echo "== submit the self-test pair"
out=$("$AE" -w research/ws1 submit ae-smoke --expect-partition general 2>&1); rc=$?
expect "a queue route mismatch is refused before submission" '[ "$rc" = 6 ] && grep -q "No job was submitted" <<<"$out" && [ ! -s "$WS/logs/LEDGER.jsonl" ]'
out=$("$AE" -w research/ws1 submit ae-smoke 2>&1); rc=$?; echo "$out" | sed 's/^/        /'
expect "ae-smoke submitted" '[ $rc -eq 0 ] && grep -q "^submitted ae-smoke " <<<"$out"'
expect "gpus=0 routed to the Babel CPU QOS" 'grep -q "qos=preempt_cpu_qos" <<<"$out"'
sha=$(git -C "$P" rev-parse HEAD)
expect "ledger line written with sha + expsha" 'grep -q "\"expid\":\"ae-smoke\".*\"sha\":\"$sha\".*\"expsha\":\"[0-9a-f]\{12\}\"" "$WS/logs/LEDGER.jsonl"'
key=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2)
expect "the ledger records the code id" '[ ${#key} -eq 7 ] && grep -q "\"expid\":\"ae-smoke\".*\"code\":\"$key\"" "$WS/logs/LEDGER.jsonl"'
expect "pinned detached worktree exists at the sha, keyed by the code id" '[ "$(git -C "$RR/code/ae-smoke-$key" rev-parse HEAD)" = "$sha" ]'
expect "the pinned worktree holds the code but no research workspace" '[ -f "$RR/code/ae-smoke-$key/main.py" ] && [ ! -e "$RR/code/ae-smoke-$key/research" ]'
expect "generated job script archived" 'ls "$RR"/jobs/ae-smoke-$key-*.sh >/dev/null 2>&1'
out=$("$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke 2>&1); rc=$?
expect "ae-smoke-dep submitted with afterany on the parent's job id" '[ $rc -eq 0 ] && grep -q "after=ae-smoke" <<<"$out"'
expect "dependency flag in the generated submission" 'grep -q "depends on ae-smoke -> --dependency=afterany:" <<<"$out"'

echo "== status + harvest"
out=$("$AE" -w research/ws1 status 2>&1); expect "status reports COMPLETED, not harvested" 'grep -q "ae-smoke .*COMPLETED.*NOT HARVESTED" <<<"$out"'
out=$("$AE" -w research/ws1 harvest 2>&1); echo "$out" | sed 's/^/        /'
expect "both harvested" '[ "$(grep -c "^  harvested ae-smoke" <<<"$out")" -eq 2 ]'
R="$WS/artifacts/results"
expect "pin.json says the run was pinned to the sha" 'grep -q "\"sha\": \"$sha\", \"pinned\": true" "$R/ae-smoke/pin.json"'
expect "phase skip check recorded" 'grep -q "yes" "$R/ae-smoke/skip.txt"'
expect "chain.json: ran_after_parent true" 'grep -q "\"ran_after_parent\": true" "$R/ae-smoke-dep/chain.json"'
expect "job.sh + tail.log brought home" '[ -s "$R/ae-smoke/job.sh" ] && [ -s "$R/ae-smoke/tail.log" ]'
expect "FINDINGS line cites the workspace results path" 'grep -q "results=research/ws1/artifacts/results/ae-smoke/" "$WS/logs/FINDINGS.md"'
out=$("$AE" -w research/ws1 harvest 2>&1); expect "re-harvest is a no-op" '[ -z "$out" ]'
out=$("$AE" -w research/ws1 status --changed 2>&1); expect "status --changed is quiet when nothing is new" 'grep -qx "no change" <<<"$out"'

echo "== research state is tracked but never blocks a submission"
expect "the harvest changed tracked and untracked workspace files" 'git -C "$P" status --porcelain | grep -q "^ M research/ws1/logs/FINDINGS.md" && git -C "$P" status --porcelain | grep -q "^?? research/ws1/"'
expect "every change in the host repository is inside the workspace" '[ -z "$(git -C "$P" status --porcelain | grep -v " research/ws1/")" ]'

echo "== re-harvest after a resubmission with the same commit and recipe"
old_dep=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke-dep)
expect "marker records the job id" 'grep -qx "job=$old_dep" "$R/ae-smoke-dep/.harvested"'
out=$("$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke --replace 2>&1); rc=$?
expect "submit works over the modified workspace (clean code tree)" '[ $rc -eq 0 ] && grep -q "^submitted ae-smoke-dep " <<<"$out"'
new_dep=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke-dep)
expect "resubmission got a new job id" '[ -n "$new_dep" ] && [ "$new_dep" != "$old_dep" ]'
out=$("$AE" -w research/ws1 status 2>&1); expect "status: the new job is NOT HARVESTED" 'grep -q "ae-smoke-dep .*NOT HARVESTED" <<<"$out"'
out=$("$AE" -w research/ws1 harvest 2>&1); expect "harvest pulls the new job, and only it" 'grep -q "^  harvested ae-smoke-dep" <<<"$out" && ! grep -q "harvested ae-smoke " <<<"$out"'
expect "marker now holds the new job id" 'grep -qx "job=$new_dep" "$R/ae-smoke-dep/.harvested"'
expect "previous harvest kept apart in .prev-<oldjob>-*" 'ls -d "$R"/ae-smoke-dep/.prev-$old_dep-* >/dev/null 2>&1 && [ -f "$(ls -d "$R"/ae-smoke-dep/.prev-$old_dep-* | head -1)/chain.json" ]'
expect "new harvest has its own chain.json" '[ -f "$R/ae-smoke-dep/chain.json" ]'
expect "FINDINGS line records the new job and the previous harvest" 'grep -q "job=$new_dep .*previous=research/ws1/artifacts/results/ae-smoke-dep/.prev-$old_dep-" "$WS/logs/FINDINGS.md"'
printf '2026-01-01T00:00:00Z\n%s\n' "$(tail -2 "$R/ae-smoke-dep/.harvested" | head -1)" > "$R/ae-smoke-dep/.harvested"
out=$("$AE" -w research/ws1 harvest 2>&1); expect "legacy marker (no job= line) still counts as harvested" '[ -z "$out" ]'

echo "== live jobs are found by ledger job id"
dep=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke-dep)
echo "$dep|ae-ae-smoke-dep|RUNNING" > "$MOCK_SLURM/live"
echo "$dep|ae-ae-smoke-dep|REQUEUE_HOLD" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); rc=$?
expect "a job in REQUEUE_HOLD (preempted, being requeued) still counts as live" '[ $rc -ne 0 ] && grep -q "already live as job $dep" <<<"$out"'
echo "$dep|ae-ae-smoke-dep|RUNNING" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); rc=$?
expect "a live expid is refused without --replace" '[ $rc -ne 0 ] && grep -q "already live as job $dep" <<<"$out"'
: > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 cancel ae-smoke-dep 2>&1)
expect "cancel uses the ledger job id" 'grep -qx "scancel $dep" "$MOCK_SLURM/ctl-calls" && grep -q "cancelled ae-smoke-dep ($dep)" <<<"$out"'
echo "$dep|ae-ae-smoke-dep|COMPLETED" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 cancel ae-smoke-dep 2>&1); expect "cancel of a just-finished job (still listed by squeue -j) says not live" 'grep -q "not live" <<<"$out" && [ ! -s "$MOCK_SLURM/ctl-calls" ]'
out=$("$AE" -w research/ws1 wait ae-smoke-dep 30 2>&1); rc=$?; expect "ae wait returns at once for a just-finished job" '[ $rc -eq 0 ] && grep -q "left the queue after 0s" <<<"$out"'
out=$("$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke 2>&1); rc=$?; expect "submit does not count a just-finished job as live" '[ $rc -eq 0 ]'
rm -f "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 cancel ae-smoke-dep 2>&1); expect "cancel of a finished job says not live" 'grep -q "not live" <<<"$out"'

echo "== tinker: brief piped from its own path, no silent standby"
I="$WS/artifacts/inv"
mkdir -p "$I/t1"; printf '# brief t1\nKEEP-THIS-LINE\n' > "$I/t1/brief.md"
: > "$MOCK_SLURM/sbatch-args"
out=$("$AE" -w research/ws1 tinker t1 < "$I/t1/brief.md" 2>&1); rc=$?
expect "brief survives being piped from artifacts/inv/<id>/brief.md" 'grep -q KEEP-THIS-LINE "$I/t1/brief.md"'
expect "no standby: launch stops and names the fix" '[ $rc -ne 0 ] && grep -q "ae pool cpu" <<<"$out"'
"$AE" -w research/ws1 launch t1 >/dev/null 2>&1
expect "no standby was submitted without --topup (tinker or launch)" '[ ! -s "$MOCK_SLURM/sbatch-args" ]'
out=$("$AE" -w research/ws1 launch t1 --gen --topup 2>&1)
expect "--topup submits the requested tier only, under this workspace's name" 'grep -q -- "-J ae-dbg-gen-$ID " "$MOCK_SLURM/sbatch-args" && ! grep -qE -- "-J ae-dbg(-cpu)?-$ID " "$MOCK_SLURM/sbatch-args"'

out=$("$AE" -w research/ws1 tinker t3 < /dev/null 2>&1); rc=$?
expect "empty stdin and no brief: refused, template never launched" '[ $rc -ne 0 ] && grep -q "empty brief" <<<"$out" && [ ! -e "$I/t3/brief.md" ]'
out=$("$AE" -w research/ws1 launch t1 --jobid 2>&1); rc=$?
expect "--jobid without a value is refused cleanly" '[ $rc -ne 0 ] && grep -q "needs a numeric job id" <<<"$out"'

echo "== standby exclude list"
: > "$MOCK_SLURM/sbatch-args"
echo 'AE_DBG_EXCLUDE="badnode1,badnode2"' >> "$WS/project/config.sh"
"$AE" -w research/ws1 pool cpu >/dev/null 2>&1
expect "ae pool passes AE_DBG_EXCLUDE to sbatch" 'grep -q -- "--exclude=badnode1,badnode2 .*-J ae-dbg-cpu-$ID" "$MOCK_SLURM/sbatch-args"'
expect "standby runs under this workspace's remote root" 'grep -qF -- "AE_ROOT=$RR,AE_STANDBY_PARTITION=" "$MOCK_SLURM/sbatch-args" && [ -f "$RR/standby.sh" ]'

echo "== launch creates a missing tinker branch (default prefix inv-<name>)"
mkdir -p "$I/t2"; echo "# brief t2" > "$I/t2/brief.md"
"$AE" -w research/ws1 launch t2 --jobid 4242 >/dev/null 2>&1
expect "inv-ws1/t2 pushed to origin" 'git -C "$T/origin.git" rev-parse --verify -q refs/heads/inv-ws1/t2 >/dev/null'
expect "compute-side worktree created on inv-ws1/t2" '[ "$(git -C "$RR/work/t2" rev-parse --abbrev-ref HEAD 2>/dev/null)" = "inv-ws1/t2" ]'
expect "brief copied to this workspace's remote inv/" '[ -f "$RR/inv/t2/brief.md" ]'

echo "== ae slurm (quoted, allow-listed Slurm access)"
: > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 slurm squeue -h -o '%i' 2>&1); rc=$?; expect "read-only query runs" '[ $rc -eq 0 ]'
"$AE" -w research/ws1 slurm squeue "x; touch $T/pwned" >/dev/null 2>&1
expect "a quoted ';' cannot chain a remote command" '[ ! -e "$T/pwned" ]'
own=$(grep '"expid":"ae-smoke"' "$WS/logs/LEDGER.jsonl" | head -1 | sed 's/.*"jobid":"\([^"]*\)".*/\1/')
out=$("$AE" -w research/ws1 slurm cancel "$own" 2>&1); rc=$?
expect "cancel of a ledger job runs scancel <id>" '[ $rc -eq 0 ] && grep -qx "scancel $own" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 slurm cancel 99999 2>&1); rc=$?
expect "cancel of an unknown job is refused" '[ $rc -ne 0 ] && grep -q "not yours" <<<"$out" && ! grep -q 99999 "$MOCK_SLURM/ctl-calls"'
printf '88881|other-job|RUNNING|preempt\n88882|their-job|RUNNING|preempt|someoneelse\n' > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 slurm cancel 88881 2>&1); rc=$?
expect "cancel of another job of the same Slurm user (not in the ledger) runs" '[ $rc -eq 0 ] && grep -qx "scancel 88881" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 slurm cancel 88882 2>&1); rc=$?
expect "cancel of another user's job is refused" '[ $rc -ne 0 ] && grep -q "not yours" <<<"$out" && ! grep -q 88882 "$MOCK_SLURM/ctl-calls"'
own2=$(grep '"expid":"ae-smoke-dep"' "$WS/logs/LEDGER.jsonl" | head -1 | sed 's/.*"jobid":"\([^"]*\)".*/\1/')
out=$("$AE" -w research/ws1 slurm requeue "$own2" 2>&1); rc=$?
expect "a finished job of this user is recognised through sacct" '[ $rc -eq 0 ] && grep -qx "scontrol requeue $own2" "$MOCK_SLURM/ctl-calls"'
rm -f "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 slurm cancel -u someone 2>&1); rc=$?
expect "cancel with flags (-u) is refused" '[ $rc -ne 0 ] && ! grep -q -- "-u" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 slurm update "$own" Partition=general QOS=normal 2>&1); rc=$?
expect "update with allowed keys runs scontrol update JobId=<id>" '[ $rc -eq 0 ] && grep -qx "scontrol update JobId=$own Partition=general QOS=normal" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 slurm update "$own" Comment=x 2>&1); rc=$?
expect "update with a key outside the list is refused" '[ $rc -ne 0 ] && grep -q "key not allowed" <<<"$out"'
out=$("$AE" -w research/ws1 slurm hold "$own" 2>&1); expect "hold of a ledger job runs scontrol hold <id>" 'grep -qx "scontrol hold $own" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 slurm squeue -w somenode 2>&1); rc=$?; expect "a -w after the subcommand is passed to Slurm, not read as a workspace" '[ $rc -eq 0 ]'
out=$("$AE" -w research/ws1 slurm bogus 2>&1); rc=$?; expect "unknown subcommand is refused" '[ $rc -ne 0 ]'

echo "== launch refuses the unedited template brief and a zero-size top-up"
"$AE" -w research/ws1 investigate t4 >/dev/null 2>&1
out=$("$AE" -w research/ws1 launch t4 --jobid 4242 2>&1); rc=$?
expect "template brief is refused" '[ $rc -ne 0 ] && grep -q "unedited template" <<<"$out"'
out=$("$AE" -w research/ws1 tinker t4 --jobid 4242 < /dev/null 2>&1); rc=$?
expect "tinker with empty stdin does not launch the template" '[ $rc -ne 0 ] && grep -q "unedited template" <<<"$out"'
echo 'AE_DBG_GEN_POOL=0' >> "$WS/project/config.sh"
out=$("$AE" -w research/ws1 launch t1 --gen --topup 2>&1); rc=$?
expect "--topup on a tier with pool size 0 says so" '[ $rc -ne 0 ] && grep -q "pool size 0" <<<"$out"'
sed -i.bak '/^AE_DBG_GEN_POOL=0$/d' "$WS/project/config.sh"

echo "== tinker branch prefix (AE_INV_PREFIX)"
echo 'AE_INV_PREFIX="dc-inv"' >> "$WS/project/config.sh"
mkdir -p "$I/t6"; echo "# brief t6" > "$I/t6/brief.md"
"$AE" -w research/ws1 launch t6 --jobid 4242 >/dev/null 2>&1
expect "prefixed branch dc-inv/t6 pushed to origin" 'git -C "$T/origin.git" rev-parse --verify -q refs/heads/dc-inv/t6 >/dev/null'
expect "no inv-ws1/t6 branch created" '! git -C "$T/origin.git" rev-parse --verify -q refs/heads/inv-ws1/t6 >/dev/null'
expect "compute-side worktree is on dc-inv/t6" '[ "$(git -C "$RR/work/t6" rev-parse --abbrev-ref HEAD 2>/dev/null)" = "dc-inv/t6" ]'
out=$("$AE" -w research/ws1 status 2>&1); expect "status lists dc-inv/ branches only" 'grep -q "dc-inv/t6" <<<"$out" && ! grep -qE "^  inv-ws1/" <<<"$out"'
out=$("$AE" -w research/ws1 investigate t7 2>&1); expect "investigate creates dc-inv/t7" 'grep -q "branch: dc-inv/t7" <<<"$out" && git -C "$P" rev-parse --verify -q refs/heads/dc-inv/t7 >/dev/null'
sed -i.bak '/^AE_INV_PREFIX="dc-inv"$/d' "$WS/project/config.sh"
echo 'AE_INV_PREFIX="bad prefix;x"' >> "$WS/project/config.sh"
out=$("$AE" -w research/ws1 status 2>&1); rc=$?; expect "an unsafe prefix is refused" '[ $rc -ne 0 ] && grep -q "AE_INV_PREFIX must be a plain name" <<<"$out"'
sed -i.bak '/^AE_INV_PREFIX="bad prefix;x"$/d' "$WS/project/config.sh"; rm -f "$WS/project/config.sh.bak"
out=$("$AE" -w research/ws1 status 2>&1); expect "default prefix lists inv-ws1/ branches" 'grep -qE "^  inv-ws1/t2" <<<"$out"'

echo "== ae-watch (event watcher)"
W="$HC/bin/ae-watch"
out=$("$W" -w research/ws1 --once 2>&1); rc=$?
expect "first pass reports both completions" '[ $rc -eq 0 ] && grep -q "DONE ae-ae-smoke(" <<<"$out" && grep -q "DONE ae-ae-smoke-dep(" <<<"$out"'
expect "watermark lives in the workspace logs/" '[ -s "$WS/logs/.ae-watch-wm" ]'
out=$("$W" -w research/ws1 --once 2>&1); rc=$?; expect "watermark: nothing re-reported (exit 3)" '[ $rc -eq 3 ] && [ -z "$out" ]'
rm -f "$WS/logs/.ae-watch-wm"
out=$("$W" -w research/ws1 --once --suppress-done 'ae-smoke' --when-complete 'ae-smoke:2:selftest' 2>&1)
expect "suppressed completions + one group event" '! grep -q "DONE" <<<"$out" && grep -q "ALL-COMPLETE selftest (2/2)" <<<"$out"'
expect "the workspace .gitignore keeps the watermark out of git" '[ -z "$(git -C "$P" status --porcelain --ignored=no -- research/ws1/logs/.ae-watch-wm)" ] && git -C "$P" check-ignore -q research/ws1/logs/.ae-watch-wm'

echo "== recipe pinning"
cp "$HC/selftest/ae-smoke.sh" "$WS/artifacts/exp/ae-smoke.sh"; echo "# edit" >> "$WS/artifacts/exp/ae-smoke.sh"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); new=$(grep -o 'recipe=[0-9a-f]*' <<<"$out" | cut -d= -f2)
old=$(grep '"expid":"ae-smoke"' "$WS/logs/LEDGER.jsonl" | head -1 | sed 's/.*"expsha":"\([^"]*\)".*/\1/')
expect "the workspace recipe takes precedence and changes expsha at the same project sha" '[ -n "$new" ] && [ "$new" != "$old" ]'
expect "the code tree stays clean (workspace changes never count)" '[ -z "$(git -C "$P" status --porcelain | grep -v " research/ws1/")" ]'

echo "== --allow-dirty commits code, never research state"
$G -C "$P" add research/ws1/logs/FINDINGS.md            # staged research state must stay out too
echo "y=2" >> "$P/main.py"
out=$("$AE" -w research/ws1 submit ae-smoke --replace --allow-dirty 2>&1); rc=$?
expect "submit with --allow-dirty succeeds" '[ $rc -eq 0 ]'
expect "the autocommit holds main.py and nothing from the workspace" '[ "$(git -C "$P" show --name-only --format= HEAD)" = "main.py" ]'
expect "workspace changes are still uncommitted" 'git -C "$P" status --porcelain | grep -q "research/ws1/logs/FINDINGS.md"'

echo "== Babel second pool routing"
out=$("$AE" -w research/ws1 submit ae-smoke-gen 2>&1)
expect "part=general -> general partition, normal QOS, 1 GPU" 'grep -q "^submitted ae-smoke-gen .*part=general  qos=normal  gpus=1" <<<"$out"'
expect "generated job carries the general partition + GRES" 'grep -q "^#SBATCH -p general" "$RR"/jobs/ae-smoke-gen-*.sh && grep -q "^#SBATCH --gres=gpu:1" "$RR"/jobs/ae-smoke-gen-*.sh'

echo "== a research-only commit keeps the code id: same worktree, finished phases skipped"
k1=$(grep '"expid":"ae-smoke"' "$WS/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"code":"\([^"]*\)".*/\1/')
"$AE" -w research/ws9 init --no-claude-md >/dev/null                     # a workspace that appears later
$G -C "$P" add -- research && $G -C "$P" commit -q -m "research: notes, new workspace ws9" -- research
sha3=$(git -C "$P" rev-parse HEAD); nwt=$(ls -d "$RR"/code/ae-smoke-* | wc -l)
expect "that commit changed research state only" '[ "$(git -C "$P" diff --name-only HEAD~1 HEAD | grep -cvE "^research/ws(1|9)/")" -eq 0 ]'
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
k2=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2); j3=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
expect "same code id, new commit in the ledger" '[ $rc -eq 0 ] && [ -n "$k1" ] && [ "$k2" = "$k1" ] && grep -q "\"jobid\":\"$j3\",\"sha\":\"$sha3\"" "$WS/logs/LEDGER.jsonl"'
expect "the existing worktree moved to the new commit; no worktree was added" '[ "$(git -C "$RR/code/ae-smoke-$k1" rev-parse HEAD)" = "$sha3" ] && [ "$(ls -d "$RR"/code/ae-smoke-* | wc -l)" -eq "$nwt" ]'
jd=$("$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke 2>&1 | sed -n 's/.*job=\([0-9]*\).*/\1/p')
expect "the self-test child finds the parent's marker across a research-only commit (same code id)" '[ -n "$jd" ] && grep -q "^$jd|ae-ae-smoke-dep|COMPLETED|" "$MOCK_SLURM/jobs"'
expect "the reused worktree also leaves out the workspace added since" '[ ! -e "$RR/code/ae-smoke-$k1/research/ws9" ] && [ -f "$RR/code/ae-smoke-$k1/main.py" ]'
expect "the self-test phases reran for the new job (keyed by job) and the pin check held" 'grep -q "PHASE skipcheck -- running" "$RR/out/${j3}_ae-ae-smoke.out" && grep -q "PHASE pin -- running" "$RR/out/${j3}_ae-ae-smoke.out" && ! grep -q "PIN MISMATCH" "$RR/out/${j3}_ae-ae-smoke.out" && grep -q "\"job\": \"$j3\"" "$RR/results/ae-smoke/$k1-"*/pin.json'
echo "y=9" >> "$P/main.py"; $G -C "$P" commit -q -am "code change"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); k4=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2)
expect "a code change gives a new code id and a new worktree" '[ -n "$k4" ] && [ "$k4" != "$k1" ] && [ -d "$RR/code/ae-smoke-$k4" ]'

echo "== first-run detection, names, ownership, dirty --replace, --allow-dirty hook"
out=$("$AE" -w research/ws9 paths); expect "a fresh workspace reports first run: not recorded (the template comment does not count)" 'grep -q "first run: *not recorded" <<<"$out"'
echo "Note: step 11 writes the first run complete line." >> "$P/research/ws9/logs/IMPLEMENTATION-LOG.md"
out=$("$AE" -w research/ws9 paths); expect "an undated mention of the phrase does not count" 'grep -q "first run: *not recorded" <<<"$out"'
echo "- 2026-12-18 first run: step 2 done" >> "$P/research/ws9/logs/IMPLEMENTATION-LOG.md"; echo '{"expid":"x","jobid":"1","sha":"abc"}' > "$P/research/ws9/logs/LEDGER.jsonl"
out=$("$AE" -w research/ws9 paths); expect "an interrupted first run stays not recorded even after a submission" 'grep -q "first run: *not recorded" <<<"$out"'
echo "- 2026-12-19 first run complete (workspace, branch, self-tests)" >> "$P/research/ws9/logs/IMPLEMENTATION-LOG.md"
out=$("$AE" -w research/ws9 paths); expect "a dated first run complete entry counts" 'grep -q "first run: *complete" <<<"$out"'
out=$("$AE" -w research/ws1 paths); expect "a workspace with submissions and no first-run entries (legacy) counts as complete" 'grep -q "first run: *complete" <<<"$out"'
rm -f "$P/research/ws9/logs/LEDGER.jsonl"
for bad in "../x" ".hidden" "a/b" 'a;b'; do
    out=$("$AE" -w research/ws1 investigate "$bad" 2>&1); rc=$?; expect "tinker id '$bad' refused" '[ $rc -ne 0 ] && grep -q "invalid tinker id" <<<"$out"'
done
out=$("$AE" -w research/ws1 submit "../../x" 2>&1); rc=$?; expect "expid '../../x' refused" '[ $rc -ne 0 ] && grep -q "invalid expid" <<<"$out"'
expect "no stray files from refused names" '[ ! -e "$WS/artifacts/x" ] && [ ! -e "$HC/x" ] && [ ! -e "$P/x" ]'
out=$("$AE" -w research/ws1 -w research/ws9 paths 2>&1); rc=$?; expect "the workspace given twice is refused" '[ $rc -ne 0 ] && grep -q "given twice" <<<"$out"'
jl=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
printf '%s|ae-ae-smoke|RUNNING|preempt|someoneelse\n' "$jl" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 slurm cancel "$jl" 2>&1); rc=$?; expect "a ledger job id that Slurm lists under another user is refused" '[ $rc -ne 0 ] && grep -q "not yours" <<<"$out" && [ ! -s "$MOCK_SLURM/ctl-calls" ]'
rm -f "$MOCK_SLURM/live"; echo "77771|other|COMPLETED|0:0|someoneelse" >> "$MOCK_SLURM/jobs"
out=$("$AE" -w research/ws1 slurm requeue 77771 2>&1); rc=$?; expect "a finished job of another user (sacct) is refused" '[ $rc -ne 0 ] && grep -q "not yours" <<<"$out"'
printf '%s|ae-ae-smoke|RUNNING|preempt\n' "$jl" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"; echo "d=1" >> "$P/main.py"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace on a dirty tree stops before cancelling the live job" '[ $rc -ne 0 ] && grep -q "working tree is dirty" <<<"$out" && [ ! -s "$MOCK_SLURM/ctl-calls" ]'
rm -f "$MOCK_SLURM/live"
printf '#!/bin/sh\necho hooked >> "$(git rev-parse --show-toplevel)/side.txt"\n' > "$P/.git/hooks/pre-commit"; chmod +x "$P/.git/hooks/pre-commit"
echo "side" > "$P/side.txt"; $G -C "$P" add side.txt; $G -C "$P" commit -q --no-verify -m side; n=$(wc -l < "$WS/logs/LEDGER.jsonl")
out=$("$AE" -w research/ws1 submit ae-smoke --replace --allow-dirty 2>&1); rc=$?
expect "--allow-dirty stops when the tree is still dirty after its commit (a hook changed a file)" '[ $rc -ne 0 ] && grep -q "still dirty after the autocommit" <<<"$out" && [ "$(wc -l < "$WS/logs/LEDGER.jsonl")" -eq "$n" ]'
rm -f "$P/.git/hooks/pre-commit"; git -C "$P" checkout -q -- side.txt

echo "== half-made worktree, accept renames, slurm quoting, .git, harness never committed, failed harvest copy"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); k5=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2)
git -C "$MOCK_REMOTE_HOME/projrepo" worktree remove --force "$RR/code/ae-smoke-$k5"
git -C "$MOCK_REMOTE_HOME/projrepo" fetch -q origin
git -C "$MOCK_REMOTE_HOME/projrepo" worktree add -q --no-checkout --detach "$RR/code/ae-smoke-$k5" "$(git -C "$P" rev-parse HEAD)"
expect "(setup) a half-made worktree: HEAD set, no files" '[ -z "$(ls -A "$RR/code/ae-smoke-$k5" | grep -vx .git)" ]'
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?; j6=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
expect "submit completes a half-made worktree instead of running with no code" '[ $rc -eq 0 ] && [ -f "$RR/code/ae-smoke-$k5/main.py" ] && ! grep -q "EMPTY WORKTREE" "$RR/out/${j6}_ae-ae-smoke.out"'
echo "edited by a job" >> "$RR/code/ae-smoke-$k5/main.py"
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1
expect "a resubmission resets a tracked file that a job changed in the pinned worktree" '[ -f "$RR/code/ae-smoke-$k5/main.py" ] && ! grep -q "edited by a job" "$RR/code/ae-smoke-$k5/main.py"'
PFX=$(cfg "$WS" AE_INV_PREFIX)
git -C "$P" checkout -q -b "$PFX/mv"; git -C "$P" mv research/ws1/logs/DECISIONS.md decisions-copy.md
$G -C "$P" commit -q -m "move a research file"; git -C "$P" push -q origin "$PFX/mv"; git -C "$P" checkout -q work
out=$("$AE" -w research/ws1 accept mv 2>&1); rc=$?
expect "accept refuses a branch that moves a workspace file out (rename)" '[ $rc -ne 0 ] && grep -q "research/ws1/logs/DECISIONS.md" <<<"$out" && [ -f "$WS/logs/DECISIONS.md" ]'
out=$("$AE" -w research/ws1 slurm cancel "1;touch $T/pw" 2>&1); rc=$?; expect "ae slurm cancel refuses a non-numeric id" '[ $rc -ne 0 ] && [ ! -e "$T/pw" ]'
out=$("$AE" -w research/ws1 slurm update "1;touch $T/pw" QOS=x 2>&1); rc=$?; expect "ae slurm update refuses a non-numeric id" '[ $rc -ne 0 ] && [ ! -e "$T/pw" ]'
out=$("$AE" -w .git/ws paths 2>&1); rc=$?; expect "ae itself refuses a workspace under .git" '[ $rc -ne 0 ] && [ ! -e "$P/.git/ws" ]'
sed -i.bak '/slurm-agentic-engineering/d' "$P/.git/info/exclude"
expect "(setup) the harness now shows as untracked" 'git -C "$P" status --porcelain | grep -q "slurm-agentic-engineering"'
echo "h=1" >> "$P/main.py"
out=$("$AE" -w research/ws1 submit ae-smoke --replace --allow-dirty 2>&1); rc=$?
expect "the harness never enters an autocommit, even when the host does not exclude it" '[ $rc -eq 0 ] && [ "$(git -C "$P" show --name-only --format= HEAD)" = "main.py" ] && ! git -C "$P" ls-files --error-unmatch slurm-agentic-engineering >/dev/null 2>&1'
mv "$P/.git/info/exclude.bak" "$P/.git/info/exclude"
"$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke --replace >/dev/null 2>&1
jd=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke-dep)
out=$(MOCK_RSYNC_FAIL=1 "$AE" -w research/ws1 harvest ae-smoke-dep 2>&1)
expect "a failed copy is never marked harvested" 'grep -q "failed (rsync) -- NOT marking harvested" <<<"$out" && ! grep -qx "job=$jd" "$R/ae-smoke-dep/.harvested"'
out=$("$AE" -w research/ws1 harvest ae-smoke-dep 2>&1); expect "the next harvest copies and marks it" 'grep -q "harvested ae-smoke-dep" <<<"$out" && grep -qx "job=$jd" "$R/ae-smoke-dep/.harvested"'

echo "== live states, worktree guard, quoted names, dirty message, sparse tinker worktree, legacy first run"
dep=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke-dep)
for st in PENDING RUNNING SUSPENDED COMPLETING CONFIGURING REQUEUED REQUEUE_HOLD REQUEUE_FED RD SPECIAL_EXIT STOPPED RESIZING SIGNALING STAGE_OUT; do
    echo "$dep|ae-ae-smoke-dep|$st" > "$MOCK_SLURM/live"
    out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); rc=$?
    expect "a job in state $st counts as live" '[ $rc -ne 0 ] && grep -q "already live as job $dep" <<<"$out"'
done
echo "$dep|ae-ae-smoke-dep|RUNNING|preempt|someoneelse" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); rc=$?
expect "a job id that Slurm lists under another user is not this workspace's live job" '[ $rc -eq 0 ] && grep -q "^submitted ae-smoke-dep " <<<"$out"'
rm -f "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); k7=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2)
git -C "$MOCK_REMOTE_HOME/projrepo" worktree remove --force "$RR/code/ae-smoke-$k7"
mkdir -p "$RR/code/ae-smoke-$k7"; echo keep > "$RR/code/ae-smoke-$k7/note.txt"
echo "local edit" > "$MOCK_REMOTE_HOME/projrepo/clone-local.txt"; ch=$(git -C "$MOCK_REMOTE_HOME/projrepo" rev-parse HEAD)
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "a directory that is not a worktree is refused, and nothing is reset" '[ $rc -ne 0 ] && grep -q "is not a worktree" <<<"$out" && [ -f "$MOCK_REMOTE_HOME/projrepo/clone-local.txt" ] && [ "$(git -C "$MOCK_REMOTE_HOME/projrepo" rev-parse HEAD)" = "$ch" ] && [ -f "$RR/code/ae-smoke-$k7/note.txt" ]'
mv "$RR/code/ae-smoke-$k7" "$T/not-a-worktree"; mv "$MOCK_REMOTE_HOME/projrepo/clone-local.txt" "$T/"
printf 'x\n' > "$WS/logs/we\"ird.md"; $G -C "$P" add -- research/ws1 && $G -C "$P" commit -q -m "research: odd name" -- research/ws1
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1)
expect "a research file with a quoted name keeps the code id" 'grep -q "code=$k7 " <<<"$out"'
git -C "$P" checkout -q -b "$PFX/q"; printf 'y\n' > "$WS/logs/we\"ird2.md"; git -C "$P" add -- "research/ws1/logs/we\"ird2.md"; $G -C "$P" commit -q -m "tinker writes research"
git -C "$P" push -q origin "$PFX/q"; git -C "$P" checkout -q work
out=$("$AE" -w research/ws1 accept q 2>&1); rc=$?
expect "accept sees a research file with a quoted name" '[ $rc -ne 0 ] && grep -q "changes research workspace files" <<<"$out"'
echo "stray" > "$P/stray.txt"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "the dirty-tree refusal names the path" '[ $rc -ne 0 ] && grep -q "?? stray.txt" <<<"$out"'
mv "$P/stray.txt" "$T/stray.txt"
expect "a tinker worktree holds the code but no research workspace" '[ -f "$RR/work/t2/main.py" ] && [ ! -e "$RR/work/t2/research" ]'
printf '%s\n' "- 2025-01-01 first-run setup (legacy harness)" > "$P/research/ws9/logs/IMPLEMENTATION-LOG.md"
out=$("$AE" -w research/ws9 paths); expect "a legacy dated first-run setup entry counts as complete" 'grep -q "first run: *complete" <<<"$out"'

echo "== tinker worktree guard, squeue errors"
mkdir -p "$I/tg"; printf '# brief tg\n' > "$I/tg/brief.md"
git -C "$RR/work" init -q; echo keep > "$RR/work/f"; git -C "$RR/work" add f; $G -C "$RR/work" commit -q -m enclosing
eh=$(git -C "$RR/work" rev-parse HEAD); mkdir -p "$RR/work/tg"; echo "local" > "$RR/work/f"
out=$("$AE" -w research/ws1 launch tg --jobid 4242 2>&1); rc=$?
expect "launch refuses a work/<id> that is not a worktree, and the enclosing repository is untouched" '[ $rc -ne 0 ] && grep -q "is not a worktree" <<<"$out" && [ "$(cat "$RR/work/f")" = local ] && [ "$(git -C "$RR/work" rev-parse HEAD)" = "$eh" ]'
mv "$RR/work/.git" "$T/enclosing-git"; mv "$RR/work/f" "$T/enclosing-f"; mv "$RR/work/tg" "$T/enclosing-tg"
out=$(MOCK_SQUEUE_ERROR="Invalid job state specified" "$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "a squeue error stops a submission instead of reading as not live" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out"'
: > "$MOCK_SLURM/ctl-calls"
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 cancel ae-smoke 2>&1); rc=$?
expect "a squeue error stops ae cancel (it never reads as not live)" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out" && [ ! -s "$MOCK_SLURM/ctl-calls" ]'
jh=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); mk="$R/ae-smoke/.harvested"; cp "$mk" "$T/mk.saved" 2>/dev/null || true
echo "$jh|ae-ae-smoke|RUNNING|preempt" > "$MOCK_SLURM/live"
rm -f "$mk"; out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1)
expect "harvest skips a job that is still running" '[ ! -e "$mk" ] && ! grep -q "harvested ae-smoke" <<<"$out"'
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 harvest 2>&1); rc=$?
expect "a squeue error stops ae harvest before it marks anything" '[ $rc -ne 0 ] && [ ! -e "$mk" ]'
k8=$(grep '"expid":"ae-smoke"' "$WS/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"code":"\([^"]*\)".*/\1/')
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 prune --yes 2>&1); rc=$?
expect "a squeue error stops ae prune before it removes anything" '[ $rc -ne 0 ] && [ -d "$RR/code/ae-smoke-$k8" ]'
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 wait ae-smoke 30 2>&1); rc=$?
expect "a squeue error stops ae wait (it never reads as left the queue)" '[ $rc -ne 0 ] && ! grep -q "left the queue" <<<"$out"'
: > "$MOCK_SLURM/sbatch-args"
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 pool cpu 2>&1); rc=$?
expect "a squeue error stops ae pool before it submits standbys" '[ $rc -ne 0 ] && [ ! -s "$MOCK_SLURM/sbatch-args" ]'
echo "7777|ae-dbg-cpu-$ID|REQUEUED|preempt" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/sbatch-args"
out=$("$AE" -w research/ws1 pool 1 2>&1)
expect "a standby that is being requeued still counts (no extra standby)" 'grep -q "1 alive" <<<"$out" && ! grep -q -- "-J ae-dbg-cpu-$ID" "$MOCK_SLURM/sbatch-args"'
rm -f "$MOCK_SLURM/live"
cp "$MOCK_SLURM/jobs" "$T/jobs.saved"; sed -i.bak "s/^$jh|\([^|]*\)|[A-Z_]*|/$jh|\1|RUNNING|/" "$MOCK_SLURM/jobs"
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1)
expect "harvest skips a job whose Slurm state is not final, even when it left the queue" 'grep -q "not finished in Slurm" <<<"$out" && [ ! -e "$mk" ]'
cp "$T/jobs.saved" "$MOCK_SLURM/jobs"
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1); expect "then a finished job is harvested again" '[ -e "$mk" ]'
jr=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); echo "$jr|ae-ae-smoke|RUNNING|preempt" > "$MOCK_SLURM/live"; n=$(wc -l < "$WS/logs/LEDGER.jsonl"); nj=$(wc -l < "$MOCK_SLURM/jobs")
out=$(MOCK_SCANCEL_FAIL=1 "$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace stops when scancel fails (no second job beside the live one)" '[ $rc -ne 0 ] && grep -q "scancel $jr failed" <<<"$out" && [ "$(wc -l < "$WS/logs/LEDGER.jsonl")" -eq "$n" ] && [ "$(wc -l < "$MOCK_SLURM/jobs")" -eq "$nj" ]'
: > "$MOCK_SLURM/ctl-calls"
out=$(MOCK_SSH_FAIL_MATCH=sparse-checkout "$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace cancels nothing when the worktree step fails" '[ $rc -ne 0 ] && grep -q "could not materialise" <<<"$out" && ! grep -q scancel "$MOCK_SLURM/ctl-calls"'
rm -f "$MOCK_SLURM/live"
mkdir -p "$I/ts"; printf '# brief ts\n' > "$I/ts/brief.md"
# a git that fails "fetch" only in the host repository (the mock cluster's git keeps working)
mkdir -p "$T/nofetch"; cat > "$T/nofetch/git" <<EOF
#!/bin/sh
if [ "\$1" = -C ] && [ "\$(cd "\$2" 2>/dev/null && pwd -P)" = "$(cd "$P" && pwd -P)" ]; then
    for a in "\$@"; do [ "\$a" = fetch ] && exit 1; done
fi
exec $(command -v git) "\$@"
EOF
chmod +x "$T/nofetch/git"; : > "$MOCK_SLURM/ctl-calls"
out=$(PATH="$T/nofetch:$PATH" "$AE" -w research/ws1 launch ts --jobid 4242 2>&1); rc=$?
expect "launch stops when it cannot fetch the tinker branch (never a worktree with every workspace)" '[ $rc -ne 0 ] && grep -q "cannot fetch" <<<"$out" && ! grep -q "^srun" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/ws1 launch ts --jobid 4242 2>&1); rc=$?; expect "a launch whose srun succeeds exits 0" '[ $rc -eq 0 ] && grep -q "agent running" <<<"$out"'
out=$(MOCK_SRUN_FAIL=1 "$AE" -w research/ws1 launch ts --jobid 4242 2>&1); rc=$?; expect "a launch whose srun fails exits non-zero" '[ $rc -ne 0 ] && grep -q "tinker did not start" <<<"$out"'
: > "$T/ssh-grok.log"
out=$(MOCK_SSH_LOG="$T/ssh-grok.log" "$AE" -w research/ws1 launch ts --provider grok --jobid 4242 2>&1); rc=$?
expect "launch --provider grok contacts the cluster before it stops" '[ $rc -ne 0 ] && grep -q "scoped worker requires" <<<"$out" && [ -s "$T/ssh-grok.log" ]'
: > "$T/ssh-grok.log"
out=$(MOCK_SSH_LOG="$T/ssh-grok.log" "$AE" -w research/ws1 tinker grokstop --provider grok --jobid 4242 <<<'# brief' 2>&1); rc=$?
expect "tinker --provider grok no longer stops before investigate" '! grep -q "Grok worker isolation is not qualified" <<<"$out"'
expect "tinker --provider grok reaches the scoped launch" '[ $rc -ne 0 ] && grep -q "scoped worker requires" <<<"$out" && [ -f "$I/grokstop/brief.md" ]'
echo '{}' > "$I/ts/worker.json"
out=$(AE_WORKER_AUTH_FILE=/shared/key "$AE" -w research/ws1 launch ts --provider grok --jobid 4242 2>&1); rc=$?
expect "a Grok worker never uses the shared credential file" '[ $rc -ne 0 ] && grep -q "set AE_GROK_WORKER_AUTH_FILE" <<<"$out"'
out=$(AE_GROK_WORKER_AUTH_FILE=/own/key AE_GROK_WORKER_MODEL=grok-5 "$AE" -w research/ws1 launch ts --provider grok --jobid 4242 2>&1); rc=$?
expect "an unsupported Grok model stops the launch" '[ $rc -ne 0 ] && grep -q "not a supported Grok worker model" <<<"$out"'
out=$(AE_GROK_WORKER_AUTH_FILE=/own/key AE_GROK_WORKER_EFFORT=max "$AE" -w research/ws1 launch ts --provider grok --jobid 4242 2>&1); rc=$?
expect "an unsupported Grok effort stops the launch" '[ $rc -ne 0 ] && grep -q "AE_GROK_WORKER_EFFORT must be" <<<"$out"'
mkdir -p "$T/wargs"; cat > "$T/wargs/python3" <<EOF
#!/bin/sh
case "\$*" in *workflow.py*) printf '%s\n' "\$*" > "$T/wargs/out"; exit 0;; esac
exec $(command -v python3) "\$@"
EOF
chmod +x "$T/wargs/python3"
wargs() { rm -f "$T/wargs/out"; env PATH="$T/wargs:$PATH" AE_GROK_WORKER_AUTH_FILE=/own/key AE_WORKER_AUTH_FILE=/shared/key "$@" >/dev/null 2>&1; cat "$T/wargs/out" 2>/dev/null; }
out=$(wargs AE_GROK_WORKER_BIN=/pin/grok AE_WORKER_BIN=/shared/bin AE_GROK_WORKER_EFFORT=low "$AE" -w research/ws1 launch ts --provider grok --jobid 4242)
expect "a Grok worker prefers AE_GROK_WORKER_BIN and passes its effort" 'grep -q -- "--provider-bin /pin/grok --model grok-4.7 --effort low " <<<"$out"'
out=$(wargs AE_WORKER_BIN=/shared/bin "$AE" -w research/ws1 launch ts --provider grok --jobid 4242)
expect "a Grok worker falls back to AE_WORKER_BIN" 'grep -q -- "--provider-bin /shared/bin --model grok-4.7 --effort high " <<<"$out"'
for other in codex claude; do
    out=$(wargs AE_GROK_WORKER_BIN=/pin/grok AE_WORKER_BIN=/shared/bin AE_GROK_WORKER_EFFORT=bogus "$AE" -w research/ws1 launch ts --provider $other --jobid 4242)
    expect "a $other worker ignores the Grok settings" 'grep -q -- "--provider-bin /shared/bin --account" <<<"$out"'
done
out=$("$AE" -w research/ws1 doctor 2>&1)
expect "doctor has no Grok section without Grok settings" 'grep -q "== capacity ==" <<<"$out" && ! grep -q "grok worker" <<<"$out"'
out=$(AE_GROK_WORKER_AUTH_FILE=/own/missing-key AE_GROK_WORKER_BIN=/pin/missing-grok "$AE" -w research/ws1 doctor 2>&1); rc=$?
expect "doctor checks a configured Grok worker" '[ $rc -eq 0 ] && grep -q "== grok worker ==" <<<"$out" && grep -q "grok worker: NOT READY" <<<"$out"'
out=$("$AE" -w research/ws1 launch ts --provider codex --jobid 4242 2>&1); rc=$?
expect "a Codex worker keeps its credential message" '[ $rc -ne 0 ] && grep -q "set the remote credential file for the codex worker" <<<"$out"'
out=$(wargs AE_WORKER_PROVIDER=grok AE_GROK_WORKER_BIN=auto "$AE" -w research/ws1 launch ts --jobid 4242)
expect "launch passes AE_GROK_WORKER_BIN=auto to the Grok workflow" 'grep -q -- "--provider grok .*--provider-bin auto --model" <<<"$out"'
out=$(wargs AE_GROK_WORKER_BIN=auto "$AE" -w research/ws1 launch ts --provider codex --jobid 4242)
expect "a Codex worker ignores AE_GROK_WORKER_BIN=auto" 'grep -q -- "--provider-bin  --account" <<<"$out"'
mkdir -p "$T/kargs"; cat > "$T/kargs/python3" <<EOF
#!/bin/sh
case "\$*" in *grok_doctor.py*) printf '%s\n' "\$*" >> "$T/kargs/out"; exit 0;; esac
exec $(command -v python3) "\$@"
EOF
chmod +x "$T/kargs/python3"
kargs() { rm -f "$T/kargs/out"; env PATH="$T/kargs:$PATH" AE_GROK_WORKER_AUTH_FILE=/own/key "$@" >/dev/null 2>&1 || echo failed; cat "$T/kargs/out" 2>/dev/null; }
out=$(kargs AE_GROK_WORKER_BIN=auto "$AE" -w research/ws1 setup)
expect "setup saves a Grok build with auto, then checks it" '[ "$(grep -c -- "--keep" <<<"$out")" = 1 ] && head -1 <<<"$out" | grep -q -- "--keep" && tail -1 <<<"$out" | grep -q -- "--bin auto "'
out=$(kargs AE_GROK_WORKER_BIN=auto "$AE" -w research/ws1 doctor)
expect "doctor never saves a Grok build" 'grep -q -- "--bin auto " <<<"$out" && ! grep -q -- "--keep" <<<"$out"'
out=$(kargs AE_GROK_WORKER_BIN=/pin/grok "$AE" -w research/ws1 setup)
expect "setup saves no Grok build without auto" 'grep -q -- "--bin /pin/grok " <<<"$out" && ! grep -q -- "--keep" <<<"$out"'
rm -f "$I/ts/worker.json"
: > "$T/ssh-order.log"
out=$(MOCK_SSH_LOG="$T/ssh-order.log" "$AE" -w research/ws1 launch ts --bogus 2>&1); rc=$?
expect "launch still opens the link before it parses options" '[ $rc -ne 0 ] && grep -q "unknown launch option" <<<"$out" && [ -s "$T/ssh-order.log" ]'
: > "$T/ssh-codex.log"
out=$(MOCK_SSH_LOG="$T/ssh-codex.log" "$AE" -w research/ws1 launch ts --provider codex --jobid 4242 2>&1); rc=$?
expect "launch --provider codex still contacts the cluster before it stops" '[ $rc -ne 0 ] && grep -q "scoped worker requires" <<<"$out" && [ -s "$T/ssh-codex.log" ]'
: > "$T/ssh-claude.log"
out=$(MOCK_SSH_LOG="$T/ssh-claude.log" "$AE" -w research/ws1 launch ts --jobid 4242 2>&1); rc=$?
expect "the default Claude tinker launch still contacts the cluster" '[ $rc -eq 0 ] && grep -q "agent running" <<<"$out" && [ -s "$T/ssh-claude.log" ]'

echo "== exact expids, --replace order, failed copies and cancels, ssh drops, final states, handover line"
cp "$HC/selftest/ae-smoke.sh" "$WS/artifacts/exp/run.1.sh"; cp "$HC/selftest/ae-smoke.sh" "$WS/artifacts/exp/runx1.sh"
echo '# runx1 differs, so a regex lookup of run.1 would read the wrong recipe hash' >> "$WS/artifacts/exp/runx1.sh"
"$AE" -w research/ws1 submit run.1 >/dev/null 2>&1
echo "# change between run.1 and runx1" >> "$P/main.py"; git -C "$P" commit -qam "code between run.1 and runx1"
"$AE" -w research/ws1 submit runx1 >/dev/null 2>&1
ja=$(grep -F '"expid":"run.1",' "$WS/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"jobid":"\([^"]*\)".*/\1/'); jb=$(ledger_jobid "$WS/logs/LEDGER.jsonl" runx1)
printf '%s|ae-run.1|RUNNING\n%s|ae-runx1|RUNNING\n' "$ja" "$jb" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 cancel run.1 2>&1)
expect "cancel run.1 cancels run.1's job, never runx1's" 'grep -qx "scancel $ja" "$MOCK_SLURM/ctl-calls" && ! grep -q "$jb" "$MOCK_SLURM/ctl-calls"'
: > "$MOCK_SLURM/ctl-calls"; git -C "$P" remote set-url origin "$T/gone.git"
out=$("$AE" -w research/ws1 submit runx1 --replace 2>&1); rc=$?
expect "--replace cancels nothing when a later step (the push) fails" '[ $rc -ne 0 ] && [ ! -s "$MOCK_SLURM/ctl-calls" ]'
git -C "$P" remote set-url origin "$T/origin.git"
out=$(MOCK_SCANCEL_FAIL=1 "$AE" -w research/ws1 cancel runx1 2>&1); rc=$?
expect "ae cancel reports a failed scancel" '[ $rc -ne 0 ] && ! grep -q "^cancelled" <<<"$out"'
rm -f "$MOCK_SLURM/live"
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 status 2>&1); rc=$?
expect "ae status stops on a squeue error" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out"'
out=$(MOCK_SSH_FAIL_MATCH=squeue "$AE" -w research/ws1 harvest 2>&1); rc=$?
expect "a dropped ssh connection to squeue stops harvest (no answer)" '[ $rc -ne 0 ] && grep -q "no answer from" <<<"$out"'
"$AE" -w research/ws1 submit runx1 --replace >/dev/null 2>&1; jc=$(ledger_jobid "$WS/logs/LEDGER.jsonl" runx1)
out=$(MOCK_RSYNC_PARTIAL=1 "$AE" -w research/ws1 harvest runx1 2>&1); rc=$?
expect "a copy cut off half-way is never marked harvested" '[ $rc -eq 1 ] && grep -q "NOT marking harvested" <<<"$out" && ! grep -qx "job=$jc" "$R/runx1/.harvested" 2>/dev/null'
out=$(MOCK_SSH_FAIL_MATCH="du -sk" "$AE" -w research/ws1 harvest runx1 2>&1); rc=$?
expect "an unreadable remote result is never read as empty" '[ $rc -eq 1 ] && grep -q "cannot read its remote results" <<<"$out" && ! grep -qx "job=$jc" "$R/runx1/.harvested" 2>/dev/null'
for st in "CANCELLED by 501" PREEMPTED; do
    "$AE" -w research/ws1 submit runx1 --replace >/dev/null 2>&1; jc=$(ledger_jobid "$WS/logs/LEDGER.jsonl" runx1)
    cp "$MOCK_SLURM/jobs" "$T/jobs.saved"; sed -i.bak "s/^$jc|\([^|]*\)|[A-Z_]*|/$jc|\1|$st|/" "$MOCK_SLURM/jobs"
    out=$("$AE" -w research/ws1 harvest runx1 2>&1)
    expect "a job in final state '$st' is harvested" 'grep -qx "job=$jc" "$R/runx1/.harvested"'
    cp "$T/jobs.saved" "$MOCK_SLURM/jobs"
done
out=$(MOCK_SCP_FAIL=1 "$AE" -w research/ws1 launch ts --jobid 4242 2>&1); rc=$?
expect "launch stops when copying the tinker files fails" '[ $rc -ne 0 ] && grep -q "copying the tinker files" <<<"$out"'
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 launch ts --topup 2>&1); rc=$?
expect "launch --topup shows the squeue error" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out"'
mkdir -p "$WS/handover"; echo "# h" > "$WS/handover/2026-12-19T0100Z-b.md"; echo "# old" > "$WS/handover/2026-12-18T2300Z-a.md"
out=$("$AE" -w research/ws1 paths 2>&1)
expect "paths names the newest handover exactly once" 'grep -qx "latest handover: *$WS/handover/2026-12-19T0100Z-b.md" <<<"$out"'
mkdir -p "$T/fake-tmux"; printf '#!/bin/sh\ncase "$*" in *has-session*) exit 0;; *list-windows*) exit 0;; esac\nexit 0\n' > "$T/fake-tmux/tmux"; chmod +x "$T/fake-tmux/tmux"
mkdir -p "$T/tl/work/x" "$T/tl/inv/x"; git -C "$T/tl/work/x" init -q; echo b > "$T/tl/inv/x/bootstrap.md"; echo r > "$T/tl/inv/x/brief.md"; echo '{}' > "$T/tl/tinker-permissions.json"
out=$(PATH="$T/fake-tmux:$PATH" SLURM_JOB_ID=1 bash "$HC/lib/tinker-launch.sh" x "$T/tl" 2>&1); rc=$?
expect "tinker-launch.sh exits 1 when the agent window does not start" '[ $rc -eq 1 ] && grep -q "FAILED to start" <<<"$out"'

out=$("$AE" -w research/ws1 harvest run.1 2>&1)
sha1=$(grep -F '"expid":"run.1",' "$WS/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"sha":"\([^"]*\)".*/\1/')
expect "harvest of run.1 reads run.1's own ledger row (exact match), not runx1's" '[ -f "$R/run.1/pin.json" ] && grep "\*\*run.1\*\*" "$WS/logs/FINDINGS.md" | tail -1 | grep -q "sha=$sha1 "'

echo "== submit cap per pool, harvest edge cases, attach, handover names, ae-topup exact match"
cp "$WS/project/config.sh" "$T/config.saved"; echo 'AE_MAX_SUBMIT=1' >> "$WS/project/config.sh"
echo "5555|other|RUNNING|preempt" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke 2>&1); rc=$?
expect "the submit cap refuses a full pool" '[ $rc -ne 0 ] && grep -q "cap 1" <<<"$out"'
jr=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
printf '5555|other|RUNNING|preempt\n%s|ae-ae-smoke|RUNNING|general\n' "$jr" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace into a full pool is refused when the replaced job sits in another pool" '[ $rc -ne 0 ] && grep -q "cap 1" <<<"$out" && ! grep -q scancel "$MOCK_SLURM/ctl-calls"'
printf '%s|ae-ae-smoke|RUNNING|preempt\n' "$jr" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace succeeds when the replaced job frees its own pool's slot" '[ $rc -eq 0 ] && grep -q "^submitted ae-smoke" <<<"$out"'
cp "$T/config.saved" "$WS/project/config.sh"; rm -f "$MOCK_SLURM/live"
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 attach 2>&1); rc=$?
expect "ae attach stops on a squeue error (never 'no standby')" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out"'
out=$(MOCK_SQUEUE_ERROR="Socket timed out" "$AE" -w research/ws1 launch ts 2>&1); rc=$?
expect "ae launch (no --jobid) stops on a squeue error (never 'no standby')" '[ $rc -ne 0 ] && grep -q "squeue failed" <<<"$out" && ! grep -q "no RUNNING standby" <<<"$out"'
cp "$HC/selftest/ae-smoke.sh" "$WS/artifacts/exp/big.sh"; "$AE" -w research/ws1 submit big >/dev/null 2>&1
jb=$(ledger_jobid "$WS/logs/LEDGER.jsonl" big); rd=$(ls -d "$(mock_rroot "$WS")"/results/big/*/ | head -1)
head -c 20000 /dev/zero > "$rd/blob.bin"
echo 'AE_HARVEST_MAX_KB=1' >> "$WS/project/config.sh"
out=$("$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "the harvest cap refuses an oversized result" '[ $rc -eq 1 ] && grep -q "cap -- NOT pulling" <<<"$out" && [ ! -e "$R/big/.harvested" ]'
cp "$T/config.saved" "$WS/project/config.sh"; rm -f "$rd/blob.bin"
out=$(MOCK_SSH_FAIL_MATCH="ls -1" "$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "a failed count of remote results is never read as empty" '[ $rc -eq 1 ] && grep -q "cannot read its remote results" <<<"$out" && [ ! -e "$R/big/.harvested" ]'
mv "$rd" "$T/big-results"
out=$(MOCK_SSH_FAIL_MATCH=".ae-jobs" "$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "an unreadable run record or results directory stops the harvest (exit 1)" '[ $rc -eq 1 ] && grep -q "cannot read its remote results" <<<"$out" && [ ! -e "$R/big/.harvested" ]'
out=$("$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "a job without a results directory is reported for a decision, not marked (exit 1)" '[ $rc -eq 1 ] && grep -q "did not run its script here: no results directory" <<<"$out" && grep -q -- "--never-ran" <<<"$out" && [ ! -e "$R/big/.harvested" ]'
out=$("$AE" -w research/ws1 harvest --never-ran 2>&1); rc=$?
expect "--never-ran needs an expid" '[ $rc -ne 0 ] && grep -q "usage: ae harvest <expid> --never-ran" <<<"$out"'
out=$("$AE" -w research/ws1 harvest big --never-ran 2>&1); rc=$?
expect "the agent records it with --never-ran: nothing copied, marker job=- nostart=<job>, FINDINGS never-ran" '[ $rc -eq 0 ] && grep -q "recorded big: job $jb never ran" <<<"$out" && grep -qx "nostart=$jb" "$R/big/.harvested" && grep -qx "job=-" "$R/big/.harvested" && grep "job=$jb " "$WS/logs/FINDINGS.md" | grep -q never-ran'
out=$("$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "the never-ran record is final: a second harvest is silent, one FINDINGS line" '[ $rc -eq 0 ] && [ -z "$out" ] && [ "$(grep -c "job=$jb .*never-ran" "$WS/logs/FINDINGS.md")" -eq 1 ]'
mv "$T/big-results" "$rd"
"$AE" -w research/ws1 submit big --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit big >/dev/null 2>&1
jb2=$(ledger_jobid "$WS/logs/LEDGER.jsonl" big)
out=$(MOCK_RSYNC_FAIL=1 "$AE" -w research/ws1 harvest big 2>&1)
expect "a failed re-harvest leaves the previous harvest and its marker untouched" 'grep -q "NOT marking harvested" <<<"$out" && grep -qx "nostart=$jb" "$R/big/.harvested" && ! ls -d "$R"/big/.prev-* "$R"/big/.incoming-* >/dev/null 2>&1'
out=$(MOCK_RSYNC_EMPTY=1 "$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "a copy that brings nothing is never marked harvested" '[ $rc -eq 1 ] && grep -q "NONE were copied" <<<"$out" && grep -qx "nostart=$jb" "$R/big/.harvested" && ! ls -d "$R"/big/.incoming-* >/dev/null 2>&1'
out=$("$AE" -w research/ws1 harvest big 2>&1)
expect "then the re-harvest succeeds" 'grep -qx "job=$jb2" "$R/big/.harvested"'
echo "# notes" > "$WS/handover/README.md"
out=$("$AE" -w research/ws1 paths 2>&1)
expect "latest handover ignores files without a dated name" 'grep -qx "latest handover: *$WS/handover/2026-12-19T0100Z-b.md" <<<"$out"'
jx=$(ledger_jobid "$WS/logs/LEDGER.jsonl" runx1); echo "$jx|ae-runx1|RUNNING|preempt" > "$MOCK_SLURM/live"
printf 'run.1|main|-\n' > "$WS/artifacts/tq.txt"
git -C "$P" add -A -- research >/dev/null 2>&1; git -C "$P" commit -qm "ws state" -- research >/dev/null 2>&1
( exec "$HC/bin/ae-topup" -w research/ws1 artifacts/tq.txt 1 > "$T/tq.out" 2>&1 ) &
TQ=$!; for _ in $(seq 1 30); do grep -q "^TOPUP" "$T/tq.out" 2>/dev/null && break; sleep 1; done
kill "$TQ" 2>/dev/null; wait "$TQ" 2>/dev/null
expect "ae-topup submits run.1 while only runx1 is live (exact match)" 'grep -q "^TOPUP run.1 job=" "$T/tq.out"'
j1=$(grep -F '"expid":"run.1",' "$WS/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"jobid":"\([^"]*\)".*/\1/')
echo "$j1|ae-run.1|RUNNING|preempt" > "$MOCK_SLURM/live"; printf 'run.1|main|-\n' > "$WS/artifacts/tq2.txt"
git -C "$P" add -A -- research >/dev/null 2>&1; git -C "$P" commit -qm "ws state" -- research >/dev/null 2>&1
( exec "$HC/bin/ae-topup" -w research/ws1 artifacts/tq2.txt 1 > "$T/tq2.out" 2>&1 ) &
TQ=$!; for _ in $(seq 1 30); do grep -qx "run.1" "$WS/artifacts/tq2.txt.done" 2>/dev/null && break; sleep 1; done
kill "$TQ" 2>/dev/null; wait "$TQ" 2>/dev/null
expect "ae-topup counts this workspace's own live job as submitted (no failed resubmit)" 'grep -qx "run.1" "$WS/artifacts/tq2.txt.done" && ! grep -q "TOPUP-SUBMIT-FAILED" "$T/tq2.out"'
rm -f "$MOCK_SLURM/live"

echo "== caps after pool resolution, failed sbatch after --replace, staged re-harvest, PREEMPTED"
cp "$WS/project/config.sh" "$T/config.saved"
echo 'AE_GEN_MAX_SUBMIT=1' >> "$WS/project/config.sh"; echo "5556|other|RUNNING|general" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit ae-smoke-gen 2>&1); rc=$?
expect "the general pool is checked against AE_GEN_MAX_SUBMIT" '[ $rc -ne 0 ] && grep -q "general: already 1 jobs submitted (cap 1)" <<<"$out"'
cp "$T/config.saved" "$WS/project/config.sh"; echo 'AE_MAX_SUBMIT=1' >> "$WS/project/config.sh"
printf '#EXP gpus=0 part=general time=00:10:00\necho hi\n' > "$WS/artifacts/exp/cpugen.sh"
echo "5555|other|RUNNING|preempt" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 submit cpugen 2>&1); rc=$?
expect "a gpus=0 part=general job is counted on the pool it goes to (preempt)" '[ $rc -ne 0 ] && grep -q "preempt: already 1 jobs submitted (cap 1)" <<<"$out"'
cp "$T/config.saved" "$WS/project/config.sh"
jr=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); echo "$jr|ae-ae-smoke|RUNNING|preempt" > "$MOCK_SLURM/live"; n=$(wc -l < "$WS/logs/LEDGER.jsonl")
out=$(MOCK_SBATCH_FAIL=1 "$AE" -w research/ws1 submit ae-smoke --replace 2>&1); rc=$?
expect "--replace + failed sbatch: says the old job was cancelled, writes no ledger row" '[ $rc -ne 0 ] && grep -q "submission outcome unknown (job $jr was cancelled first)" <<<"$out" && [ "$(wc -l < "$WS/logs/LEDGER.jsonl")" -eq "$n" ]'
rm -f "$MOCK_SLURM/live"
"$AE" -w research/ws1 submit big --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit big >/dev/null 2>&1
jb3=$(ledger_jobid "$WS/logs/LEDGER.jsonl" big); rd=$(ls -d "$(mock_rroot "$WS")"/results/big/*/ | head -1); echo n > "$rd/0new.txt"
before=$(tree_sum "$R/big")
out=$(MOCK_RSYNC_PARTIAL=1 "$AE" -w research/ws1 harvest big 2>&1)
expect "a partial re-harvest changes nothing in the previous harvest (no new file, no staging left)" '[ "$(tree_sum "$R/big")" = "$before" ] && grep -qx "job=$jb2" "$R/big/.harvested"'
mkdir -p "$R/big/ro/sub"; echo keep > "$R/big/ro/sub/data.txt"; chmod 555 "$R/big/ro"
before=$(tree_sum "$R/big")
out=$("$AE" -w research/ws1 harvest big 2>&1); rc=$?
expect "a previous harvest that cannot move aside is left intact, and nothing is marked" '[ $rc -eq 1 ] && grep -q "could not move the previous harvest aside" <<<"$out" && grep -qx keep "$R/big/ro/sub/data.txt" && [ "$(tree_sum "$R/big")" = "$before" ]'
chmod 755 "$R/big/ro"
out=$("$AE" -w research/ws1 harvest big 2>&1)
expect "after fixing the permissions, the re-harvest succeeds and keeps the old files in .prev-*" 'grep -qx "job=$jb3" "$R/big/.harvested" && [ -f "$R/big/0new.txt" ] && cat "$R"/big/.prev-*/ro/sub/data.txt | grep -qx keep'
rm -f "$rd/0new.txt"
"$AE" -w research/ws1 submit big --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit big >/dev/null 2>&1
jb4=$(ledger_jobid "$WS/logs/LEDGER.jsonl" big); echo "$jb4|ae-big|PREEMPTED|preempt" > "$MOCK_SLURM/live"
out=$("$AE" -w research/ws1 harvest big 2>&1)
expect "a job listed as PREEMPTED (about to requeue) is live: not harvested" '! grep -qx "job=$jb4" "$R/big/.harvested"'
rm -f "$MOCK_SLURM/live"

echo "== re-harvest without a marker, read-only results, leftover staging, exit status"
printf '#EXP gpus=0 cpus=1 time=00:10:00\nphase w "test -s $AE_RESULTS/sub/a.txt" '"'"'mkdir -p $AE_RESULTS/sub; echo $SLURM_JOB_ID > $AE_RESULTS/sub/a.txt; echo m > $AE_RESULTS/metrics.json'"'"'\n' > "$WS/artifacts/exp/sx.sh"
"$AE" -w research/ws1 submit sx >/dev/null 2>&1; "$AE" -w research/ws1 harvest sx >/dev/null 2>&1; jx1=$(ledger_jobid "$WS/logs/LEDGER.jsonl" sx)
rm -f "$R/sx/.harvested"
out=$("$AE" -w research/ws1 harvest sx 2>&1); rc=$?
expect "a re-harvest after deleting the marker moves the old files aside (no mixing, no stuck staging)" '[ $rc -eq 0 ] && grep -qx "job=$jx1" "$R/sx/.harvested" && ls -d "$R"/sx/.prev-unmarked-* >/dev/null 2>&1 && ! ls -d "$R"/sx/.incoming-* >/dev/null 2>&1 && [ -f "$R/sx/sub/a.txt" ]'
mkdir -p "$R/sx/.incoming-20260101T000000Z-999999/x"; echo stale > "$R/sx/.incoming-20260101T000000Z-999999/x/f"
mkdir -p "$R/sx/.incoming-20260101T000000Z-$$"   # a harvest that is still running (this shell's pid)
now=$(date -u +%s); for d in 0 1 2 3 4 5; do   # a previous-content folder already named for these seconds
    pn="$R/sx/.prev-unmarked-$(date -u -r $((now + d)) +%Y%m%dT%H%M%SZ)"; mkdir -p "$pn/sub"; echo old > "$pn/sub/a.txt"; done
rm -f "$R/sx/.harvested"; out=$("$AE" -w research/ws1 harvest sx 2>&1)
expect "a leftover staging folder is removed, and never counted as results" 'grep -q "removed the leftover staging folder" <<<"$out" && [ ! -e "$R/sx/.incoming-20260101T000000Z-999999" ] && grep -qx "job=$jx1" "$R/sx/.harvested"'
expect "... but not the staging folder of a harvest that is still running" '[ -d "$R/sx/.incoming-20260101T000000Z-$$" ]'
rmdir "$R/sx/.incoming-20260101T000000Z-$$"
printf '#EXP gpus=0 cpus=1 time=00:10:00\nphase w "test -s $AE_RESULTS/ro/a.txt" '"'"'mkdir -p $AE_RESULTS/ro; echo $SLURM_JOB_ID > $AE_RESULTS/ro/a.txt; chmod 555 $AE_RESULTS/ro'"'"'\n' > "$WS/artifacts/exp/rox.sh"
"$AE" -w research/ws1 submit rox >/dev/null 2>&1; out=$("$AE" -w research/ws1 harvest rox 2>&1)
"$AE" -w research/ws1 submit rox --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit rox >/dev/null 2>&1; jr2=$(ledger_jobid "$WS/logs/LEDGER.jsonl" rox)
out=$(MOCK_RSYNC_PARTIAL=1 "$AE" -w research/ws1 harvest rox 2>&1); rc=$?
expect "a failed copy of a read-only tree leaves no staging folder, and harvest exits 1" '[ $rc -eq 1 ] && ! ls -d "$R"/rox/.incoming-* >/dev/null 2>&1'
out=$("$AE" -w research/ws1 harvest rox 2>&1); rc=$?
expect "a job that wrote a read-only results folder is re-harvested" '[ $rc -eq 0 ] && grep -qx "job=$jr2" "$R/rox/.harvested"'
chmod -R u+w "$R/rox" "$(mock_rroot "$WS")/results/rox" 2>/dev/null
if command -v chflags >/dev/null; then
    "$AE" -w research/ws1 submit sx --replace >/dev/null 2>&1; jx3=$(ledger_jobid "$WS/logs/LEDGER.jsonl" sx)
    out=$(MOCK_RSYNC_IMMUTABLE=1 "$AE" -w research/ws1 harvest sx 2>&1); rc=$?
    expect "a new copy that cannot move into place is undone: previous content and marker back, exit 1" '[ $rc -eq 1 ] && grep -q "could not move the new copy into place" <<<"$out" && grep -qx "job=$jx1" "$R/sx/.harvested" && [ -f "$R/sx/sub/a.txt" ] && [ -f "$R/sx/metrics.json" ]'
    chflags -R nouchg "$R/sx" 2>/dev/null; rm -rf "$R"/sx/.incoming-*
    out=$("$AE" -w research/ws1 harvest sx 2>&1); expect "... and the next harvest succeeds" 'grep -qx "job=$jx3" "$R/sx/.harvested"'
fi

echo "== jobs that did not run their script, lone self-test child, Slurm accounting failures"
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
"$AE" -w research/ws1 harvest ae-smoke >/dev/null 2>&1; jold=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
expect "harvest leaves the cluster-side run record out of the local results" '[ -f "$R/ae-smoke/pin.json" ] && [ ! -e "$R/ae-smoke/.ae-jobs" ]'
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
jns=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); never_ran ae-smoke "$jns"
mkdir -p "$T/rec"; printf '%s0\n' "$jns" > "$T/rec/extra"; for f in "$RR"/results/ae-smoke/*/.ae-jobs; do cat "$T/rec/extra" >> "$f"; done   # a longer id, not this job
out=$(MOCK_SSH_FAIL_MATCH=".ae-jobs" "$AE" -w research/ws1 harvest ae-smoke 2>&1); rc=$?
expect "an unreadable run record is never read as ran (exit 1, earlier harvest kept)" '[ $rc -eq 1 ] && grep -q "cannot read its remote results" <<<"$out" && grep -qx "job=$jold" "$R/ae-smoke/.harvested"'
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1); rc=$?
expect "a job missing from the run record is reported, never given earlier results (exit 1)" '[ $rc -eq 1 ] && grep -q "did not run its script here: not in its run record" <<<"$out" && grep -qx "job=$jold" "$R/ae-smoke/.harvested" && ! grep -q "nostart" "$R/ae-smoke/.harvested" && grep -q "\"job\": \"$jold\"" "$R/ae-smoke/pin.json"'
out=$("$AE" -w research/ws1 harvest ae-smoke --never-ran 2>&1); rc=$?
expect "--never-ran records it and keeps the earlier harvest in place" '[ $rc -eq 0 ] && grep -qx "nostart=$jns" "$R/ae-smoke/.harvested" && grep -qx "job=$jold" "$R/ae-smoke/.harvested" && grep -q "\"job\": \"$jold\"" "$R/ae-smoke/pin.json"'
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1); expect "... and status counts it as done (a second harvest is silent)" '[ -z "$out" ]'
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
jnew=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1); rc=$?
expect "the next job that runs is harvested normally (the earlier harvest moves aside)" '[ $rc -eq 0 ] && grep -qx "job=$jnew" "$R/ae-smoke/.harvested" && ls -d "$R"/ae-smoke/.prev-$jold-* >/dev/null 2>&1'
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
jleg=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); legacy_run ae-smoke
out=$("$AE" -w research/ws1 harvest ae-smoke 2>&1); rc=$?
expect "results from before the run record existed are harvested as before" '[ $rc -eq 0 ] && grep -qx "job=$jleg" "$R/ae-smoke/.harvested"'
"$AE" -w research/ws1 submit ae-smoke-dep >/dev/null 2>&1   # with its parent's marker: a chain.json at this code
rm -f "$(mock_rroot "$WS")"/selftest/*.parent    # the parent's marker is gone; chain.json from earlier jobs remains
out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); jl=$(sed -n 's/.*job=\([0-9]*\).*/\1/p' <<<"$out")
expect "a self-test child without its parent's marker fails, never reusing an old chain.json" '[ -n "$jl" ] && grep -q "^$jl|ae-ae-smoke-dep|FAILED|" "$MOCK_SLURM/jobs" && grep -q "PRECONDITION FAILED" "$(mock_rroot "$WS")/out/${jl}_ae-ae-smoke-dep.out"'
out=$(MOCK_SSH_FAIL_MATCH=sacct "$AE" -w research/ws1 harvest 2>&1); rc=$?
expect "an unreadable Slurm accounting stops harvest (exit 1), never reads as not finished" '[ $rc -eq 1 ] && grep -q "cannot read Slurm accounting" <<<"$out"'
grep -v "^$jl|" "$MOCK_SLURM/jobs" > "$T/jobs.nolist"; cp "$MOCK_SLURM/jobs" "$T/jobs.saved"; cp "$T/jobs.nolist" "$MOCK_SLURM/jobs"
out=$("$AE" -w research/ws1 harvest ae-smoke-dep 2>&1); rc=$?
expect "a finished job that accounting does not list is reported (exit 1)" '[ $rc -eq 1 ] && grep -q "does not list job $jl" <<<"$out"'
cp "$T/jobs.saved" "$MOCK_SLURM/jobs"
cp "$WS/logs/LEDGER.jsonl" "$T/ledger.saved"; echo '{"expid":"nojob","jobid":"","sha":"x"}' >> "$WS/logs/LEDGER.jsonl"
out=$("$AE" -w research/ws1 harvest nojob 2>&1); rc=$?
expect "a ledger row without a usable jobid makes harvest exit 1" '[ $rc -eq 1 ] && grep -q "no usable jobid" <<<"$out"'
cp "$T/ledger.saved" "$WS/logs/LEDGER.jsonl"

"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
jp=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke); rm -f "$(mock_rroot "$WS")/selftest/$jp.parent"
out=$("$AE" -w research/ws1 submit ae-smoke-dep 2>&1); jl=$(sed -n 's/.*job=\([0-9]*\).*/\1/p' <<<"$out")
expect "the self-test child never takes another ae-smoke job's marker" '[ -n "$jl" ] && grep -q "^$jl|ae-ae-smoke-dep|FAILED|" "$MOCK_SLURM/jobs"'
out=$("$AE" -w research/ws1 harvest nosuchexp 2>&1); rc=$?
expect "harvest of a never-submitted expid says so (not a ledger repair)" '[ $rc -eq 1 ] && grep -q "never submitted (not in the ledger)" <<<"$out" && ! grep -q "no usable jobid" <<<"$out"'

"$AE" -w research/ws1 submit ae-smoke --replace >/dev/null 2>&1 || "$AE" -w research/ws1 submit ae-smoke >/dev/null 2>&1
jsm=$(ledger_jobid "$WS/logs/LEDGER.jsonl" ae-smoke)
out=$("$AE" -w research/ws1 submit ae-smoke-dep --after ae-smoke-gen,ae-smoke 2>&1); jmp=$(sed -n 's/.*job=\([0-9]*\).*/\1/p' <<<"$out")
expect "with several --after parents, the child finds the one that left a marker" '[ -n "$jmp" ] && grep -q "^$jmp|ae-ae-smoke-dep|COMPLETED|" "$MOCK_SLURM/jobs" && grep -q "AE_AFTER_JOBS=.* $jsm'"'"'" "$RR"/jobs/ae-smoke-dep-*.sh'

rm -rf "$RR/jobs" "$RR/out"
out=$("$AE" -w research/ws1 submit big --replace 2>&1 || "$AE" -w research/ws1 submit big 2>&1); rc=$?
expect "submit creates the cluster folders it writes to (a workspace without ae setup)" '[ $rc -eq 0 ] && [ -d "$RR/jobs" ] && grep -q "^submitted big" <<<"$out"'

echo "== the harness was never written"
expect "harness copy byte-identical to before" '[ "$(tree_sum "$HC")" = "$hc_before" ]'

finish
