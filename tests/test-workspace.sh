#!/usr/bin/env bash
# Research-workspace tests: selection, working-directory independence, isolation between two
# workspaces in one host repository, refusals (none selected, inside the harness, legacy,
# uninitialised), git cleanliness with tracked research state, reset, data preservation,
# ae-watch / ae-topup / ae-capacity, and no writes inside the harness.
# Uses the real `ae` against MOCK ssh/Slurm (tests/mock/). Run: bash tests/test-workspace.sh
set -uo pipefail
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
T=$(cd "$(mktemp -d)" && pwd -P); trap 'kill $TOPUP_PID 2>/dev/null; rm -rf "$T"' EXIT
TOPUP_PID=""
. "$H/tests/lib.sh"
export PATH="$H/tests/mock:$PATH"
export MOCK_REMOTE_HOME="$T/remote-home" MOCK_SLURM="$T/slurm"
mkdir -p "$MOCK_REMOTE_HOME"
unset AE_HOME AE_REPO

P="$T/host"; mk_project "$P"
HC="$P/slurm-agentic-engineering"; AE="$HC/bin/ae"
W1="$P/research/01-Dec-18-2026"; W2="$P/research/02-Jan-05-2027"
hc_before=$(tree_sum "$HC")

echo "== no workspace selected: refused, nothing written"
for c in status submit harvest "pool cpu" doctor "logs x" "cancel x" prune "tinker x" "investigate x" "slurm squeue"; do
    out=$("$AE" $c 2>&1 </dev/null); rc=$?
    expect "ae $c refuses without a workspace" '[ $rc -ne 0 ] && grep -q "no research workspace selected" <<<"$out"'
done
out=$("$AE" init 2>&1); rc=$?; expect "ae init refuses without a workspace" '[ $rc -ne 0 ] && grep -q "needs the workspace" <<<"$out"'
for t in ae-watch ae-capacity; do
    out=$("$HC/bin/$t" 2>&1); rc=$?; expect "$t refuses without a workspace (exit 2)" '[ $rc -eq 2 ] && grep -q "no research workspace selected" <<<"$out"'
done
echo "q|main|-" > "$T/q"
out=$("$HC/bin/ae-topup" "$T/q" 1 2>&1); rc=$?; expect "ae-topup refuses without a workspace (exit 2)" '[ $rc -eq 2 ] && grep -q "no research workspace selected" <<<"$out"'
out=$("$AE" paths 2>&1); rc=$?; expect "ae paths works offline without a workspace and says so" '[ $rc -eq 0 ] && grep -q "none selected" <<<"$out"'
out=$("$AE" help 2>&1); expect "ae help documents -w" 'grep -q "ae -w <workspace> <command>" <<<"$out"'
expect "nothing created in the host repository" '[ ! -e "$P/research" ] && [ ! -e "$P/project" ] && [ ! -e "$P/logs" ]'

echo "== the workspace may not be in or around the harness, or the repo root"
for bad in slurm-agentic-engineering slurm-agentic-engineering/research/x . "$HC/.."; do
    out=$("$AE" -w "$bad" init 2>&1); rc=$?
    expect "-w $bad refused" '[ $rc -ne 0 ]'
done
out=$(AE_HOME="$HC/research/x" "$AE" status 2>&1); rc=$?; expect "AE_HOME inside the harness refused" '[ $rc -ne 0 ] && grep -q "inside the harness" <<<"$out"'
out=$("$AE" -w "research/../../x" init 2>&1); rc=$?; expect "'..' in a missing part of the path refused" '[ $rc -ne 0 ]'
expect "the harness is untouched" '[ "$(tree_sum "$HC")" = "$hc_before" ]'

echo "== create two workspaces from different working directories"
(cd "$HC" && "$AE" -w research/01-Dec-18-2026 init --no-claude-md) >/dev/null
(cd "$T" && "$AE" --workspace=research/02-Jan-05-2027 init --no-claude-md) >/dev/null
expect "relative paths resolve against the host repository, not the cwd" '[ -f "$W1/.ae-workspace" ] && [ -f "$W2/.ae-workspace" ] && [ ! -e "$HC/research" ] && [ ! -e "$T/research" ]'
for d in project/PROJECT.md project/config.sh project/cluster/CARD.md logs/STATE.md logs/CHECKLIST.md logs/FINDINGS.md \
         logs/DECISIONS.md logs/IMPLEMENTATION-LOG.md reports/report.md artifacts/exp artifacts/inv artifacts/results handover; do
    expect "layout: $d" '[ -e "$W1/$d" ]'
done
set_config "$W1"; set_config "$W2"
expect "each workspace has its own remote root, tinker prefix and standby names" \
  '[[ "$(cfg "$W1" AE_REMOTE_ROOT)" =~ ^\$HOME/ae/host-01-Dec-18-2026-[0-9a-f]{6}$ ]] && [[ "$(cfg "$W2" AE_REMOTE_ROOT)" =~ ^\$HOME/ae/host-02-Jan-05-2027-[0-9a-f]{6}$ ]] &&
   [ "$(cfg "$W2" AE_INV_PREFIX)" = "inv-02-Jan-05-2027" ] && [ "$(cfg "$W1" AE_DBG_CPU_NAME)" = "ae-dbg-cpu-$(cfg "$W1" AE_REMOTE_ROOT | sed "s#.*/##")" ]'
mkdir -p "$P/research/sub/dir"
for cwd in "$P" "$HC" "$T" "$W1/logs" /; do
    out=$(cd "$cwd" && "$AE" -w research/01-Dec-18-2026/ paths 2>&1)
    expect "same workspace from cwd $cwd" 'grep -q "workspace (AE_HOME): $W1 (initialised)" <<<"$out"'
done
out=$("$AE" -w "$W1" paths); expect "an absolute path works" 'grep -q "workspace (AE_HOME): $W1 (initialised)" <<<"$out"'
out=$(cd "$HC" && AE_HOME=research/01-Dec-18-2026 "$AE" paths); expect "AE_HOME (relative) resolves against the host repository" 'grep -q "workspace (AE_HOME): $W1 (initialised)" <<<"$out"'
out=$(AE_HOME="$W1" "$AE" -w research/01-Dec-18-2026 paths 2>&1); rc=$?; expect "AE_HOME and -w naming the same workspace are accepted" '[ $rc -eq 0 ]'
out=$(AE_HOME="$W2" "$AE" -w research/01-Dec-18-2026 status 2>&1); rc=$?; expect "AE_HOME and -w naming different workspaces are refused" '[ $rc -ne 0 ] && grep -q "two different workspaces" <<<"$out"'
out=$("$AE" paths); expect "paths lists both workspaces" 'grep -q "workspaces in repo:  research/01-Dec-18-2026 research/02-Jan-05-2027" <<<"$out"'
out=$("$AE" status 2>&1); expect "the refusal lists the workspaces it found" 'grep -q "research/02-Jan-05-2027" <<<"$out"'

echo "== uninitialised and legacy directories are refused"
mkdir -p "$P/research/empty"
out=$("$AE" -w research/empty status 2>&1); rc=$?; expect "a directory without the marker is refused, with the init command" '[ $rc -ne 0 ] && grep -q "ae -w research/empty init" <<<"$out"'
mkdir -p "$P/legacy/state"; echo "AE_REMOTE_REPO='x'" > "$P/legacy/config.sh"
out=$("$AE" -w legacy status 2>&1); rc=$?; expect "a legacy workspace is refused, with the migration command" '[ $rc -ne 0 ] && grep -q "migrate_workspace.py" <<<"$out"'
out=$("$AE" -w legacy init 2>&1); rc=$?; expect "init refuses a legacy workspace" '[ $rc -ne 0 ] && [ ! -e "$P/legacy/.ae-workspace" ]'
rm -rf "$P/legacy" "$P/research/empty" "$P/research/sub"

echo "== the first workspaces, not yet committed (research/ wholly untracked), do not block a submission"
expect "research/ is untracked as a whole" 'git -C "$P" status --porcelain | grep -qx "?? research/"'
"$AE" -w research/01-Dec-18-2026 setup >/dev/null 2>&1
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke-gen 2>&1); rc=$?
expect "submit from an uncommitted workspace succeeds" '[ $rc -eq 0 ] && grep -q "^submitted ae-smoke-gen " <<<"$out"'

echo "== commit the research directory, then submit the same expid in both workspaces"
$G -C "$P" add research && $G -C "$P" commit -q -m "research workspaces"
(cd "$W1" && "$AE" -w research/01-Dec-18-2026 setup) >/dev/null 2>&1
(cd "$HC" && "$AE" -w research/02-Jan-05-2027 setup) >/dev/null 2>&1
out1=$(cd "$W2/artifacts" && "$AE" -w research/01-Dec-18-2026 submit ae-smoke 2>&1); rc1=$?
out2=$(cd / && "$AE" -w research/02-Jan-05-2027 submit ae-smoke 2>&1); rc2=$?
expect "both submissions succeed" '[ $rc1 -eq 0 ] && [ $rc2 -eq 0 ]'
j1=$(ledger_jobid "$W1/logs/LEDGER.jsonl" ae-smoke); j2=$(ledger_jobid "$W2/logs/LEDGER.jsonl" ae-smoke)
expect "each ledger holds only its own job" '[ -n "$j1" ] && [ -n "$j2" ] && [ "$j1" != "$j2" ] && ! grep -q "\"$j2\"" "$W1/logs/LEDGER.jsonl" && ! grep -q "\"$j1\"" "$W2/logs/LEDGER.jsonl"'
R1=$(mock_rroot "$W1"); R2=$(mock_rroot "$W2")
expect "remote results are separate even at the same commit and recipe" '[ -s "$(ls -d "$R1"/results/ae-smoke/*/ | head -1)pin.json" ] && [ -s "$(ls -d "$R2"/results/ae-smoke/*/ | head -1)pin.json" ]'
expect "ws2 ran its phases itself (no done-marker from ws1)" 'grep -q "PHASE pin -- running" "$R2"/out/*ae-ae-smoke.out && ! grep -q "PHASE pin -- already complete" "$R2"/out/*ae-ae-smoke.out'

echo "== harvest, status and logs stay in their own workspace"
(cd "$HC" && "$AE" -w research/01-Dec-18-2026 harvest) >/dev/null 2>&1
expect "ws1 harvested into ws1 only" '[ -f "$W1/artifacts/results/ae-smoke/pin.json" ] && [ ! -e "$W2/artifacts/results/ae-smoke" ]'
expect "ws1 FINDINGS cites ws1, ws2 FINDINGS untouched" 'grep -q "job=$j1 *results=research/01-Dec-18-2026/artifacts/results/ae-smoke/" "$W1/logs/FINDINGS.md" && ! grep -q "job=" "$W2/logs/FINDINGS.md"'
out=$("$AE" -w research/02-Jan-05-2027 status 2>&1); expect "ws2 status: its own job, not harvested" 'grep -q "ae-smoke .*NOT HARVESTED" <<<"$out"'
(cd "$T" && "$AE" -w research/02-Jan-05-2027 harvest) >/dev/null 2>&1
expect "ws2 harvested its own job" 'grep -qx "job=$j2" "$W2/artifacts/results/ae-smoke/.harvested" && grep -qx "job=$j1" "$W1/artifacts/results/ae-smoke/.harvested"'
out=$("$AE" -w research/01-Dec-18-2026 logs ae-smoke 5 2>&1); expect "logs reads ws1's job" 'grep -q "(job $j1)" <<<"$out"'

echo "== a live job of one workspace is invisible to the other"
echo "$j2|ae-ae-smoke|RUNNING" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke --replace 2>&1); rc=$?
expect "ws1 --replace does not cancel ws2's job" '[ $rc -eq 0 ] && ! grep -q "scancel $j2" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/01-Dec-18-2026 cancel ae-smoke 2>&1); expect "ws1 cancel does not touch ws2's job" '! grep -q "scancel $j2" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/02-Jan-05-2027 submit ae-smoke 2>&1); rc=$?; expect "ws2 sees its own live job" '[ $rc -ne 0 ] && grep -q "already live as job $j2" <<<"$out"'
out=$("$AE" -w research/01-Dec-18-2026 slurm hold "$j2" 2>&1); rc=$?; expect "ae slurm may control another workspace's job of the same user (owner's rule)" '[ $rc -eq 0 ] && grep -qx "scontrol hold $j2" "$MOCK_SLURM/ctl-calls"'
rm -f "$MOCK_SLURM/live"

echo "== ae-watch reports each workspace's own jobs"
j1=$(ledger_jobid "$W1/logs/LEDGER.jsonl" ae-smoke)     # ws1's latest (the --replace resubmission)
out1=$("$HC/bin/ae-watch" -w research/01-Dec-18-2026 --once 2>&1); out2=$(cd "$T" && "$HC/bin/ae-watch" --workspace research/02-Jan-05-2027 --once 2>&1)
expect "ws1 events name ws1 jobs only" 'grep -q "($j1)" <<<"$out1" && ! grep -q "($j2)" <<<"$out1"'
expect "ws2 events name ws2 jobs only" 'grep -q "($j2)" <<<"$out2" && ! grep -q "($j1)" <<<"$out2"'
expect "each watermark lives in its own workspace" '[ -s "$W1/logs/.ae-watch-wm" ] && [ -s "$W2/logs/.ae-watch-wm" ] && [ ! -e "$HC/.ae-watch-wm" ]'

echo "== git cleanliness"
expect "both workspaces have uncommitted research changes" 'git -C "$P" status --porcelain | grep -q "research/01-Dec-18-2026/" && git -C "$P" status --porcelain | grep -q "research/02-Jan-05-2027/"'
(cd "$T" && "$AE" -w research/03-new init --no-claude-md) >/dev/null
expect "a new, uncommitted workspace exists" 'git -C "$P" status --porcelain | grep -q "^?? research/03-new/"'
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke-dep --after ae-smoke 2>&1); rc=$?
expect "research changes in any workspace never block ae submit" '[ $rc -eq 0 ]'
echo "stray" > "$P/research/notes.txt"
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke --replace 2>&1); rc=$?
expect "a file in research/ outside every workspace still counts as dirty" '[ $rc -ne 0 ] && grep -q "working tree is dirty" <<<"$out"'
rm -f "$P/research/notes.txt"
echo "z=1" >> "$P/main.py"
out=$("$AE" -w research/02-Jan-05-2027 submit ae-smoke 2>&1); rc=$?
expect "a code change still blocks ae submit" '[ $rc -ne 0 ] && grep -q "working tree is dirty" <<<"$out"'
git -C "$P" checkout -q -- main.py
out=$("$AE" -w research/01-Dec-18-2026 doctor 2>&1); expect "doctor counts zero standbys as 0 (not as a squeue failure)" 'grep -q "standby cpu:    0 / " <<<"$out" && ! grep -q "squeue failed" <<<"$out"'
sb1=$(cfg "$W1" AE_DBG_CPU_NAME); echo "4242|$sb1|RUNNING|preempt" > "$MOCK_SLURM/live"
out=$("$AE" -w research/01-Dec-18-2026 doctor 2>&1); expect "doctor counts a live standby" 'grep -q "standby cpu:    1 / " <<<"$out"'
rm -f "$MOCK_SLURM/live"
expect "doctor separates code changes from workspace changes" 'grep -q "dirty paths (code, blocks ae submit): 0" <<<"$out" && grep -qE "uncommitted in this workspace: +[1-9]" <<<"$out"'
pushed=$(git -C "$T/origin.git" rev-parse work); expect "submissions pushed the pinned commit" '[ "$pushed" = "$(git -C "$P" rev-parse HEAD)" ]'

echo "== ae-topup submits into its own workspace"
printf 'ae-smoke-gen|gen|-\n' > "$W2/artifacts/topup-queue.txt"
(cd "$T" && exec "$HC/bin/ae-topup" -w research/02-Jan-05-2027 artifacts/topup-queue.txt 1 > "$T/topup.out" 2>&1) &
TOPUP_PID=$!
for _ in $(seq 1 30); do grep -q "TOPUP" "$T/topup.out" 2>/dev/null && break; sleep 1; done
kill "$TOPUP_PID" 2>/dev/null; wait "$TOPUP_PID" 2>/dev/null; TOPUP_PID=""
tj=$(sed -n 's/^TOPUP ae-smoke-gen job=\([0-9]*\).*/\1/p' "$T/topup.out")
expect "topup submitted through ae into ws2's ledger only" '[ -n "$tj" ] && grep -q "\"jobid\":\"$tj\"" "$W2/logs/LEDGER.jsonl" && ! grep -q "\"jobid\":\"$tj\"" "$W1/logs/LEDGER.jsonl"'
expect "its queue bookkeeping sits next to the queue in the workspace" 'grep -qx "ae-smoke-gen" "$W2/artifacts/topup-queue.txt.done"'
out=$("$HC/bin/ae-capacity" -w research/02-Jan-05-2027 1 2>&1); rc=$?; expect "ae-capacity runs with -w" '[ $rc -eq 0 ] && grep -q "preempt" <<<"$out"'
out=$(AE_HOME="$W2" "$HC/bin/ae-capacity" 1 -w research/01-Dec-18-2026 2>&1); rc=$?; expect "ae-capacity refuses a -w that is not first" '[ $rc -eq 2 ] && grep -q "put -w/--workspace first" <<<"$out"'
out=$(AE_HOME="$W2" "$HC/bin/ae-topup" "$W2/artifacts/topup-queue.txt" 60 -w research/01-Dec-18-2026 2>&1); rc=$?; expect "ae-topup refuses a -w that is not first" '[ $rc -eq 2 ] && grep -q "put -w/--workspace first" <<<"$out"'
out=$("$HC/bin/ae-topup" -w research/02-Jan-05-2027 artifacts/topup-queue.txt x 2>&1); rc=$?; expect "ae-topup refuses a non-numeric interval" '[ $rc -eq 2 ]'
out=$("$HC/bin/ae-watch" -w research/02-Jan-05-2027 -w research/01-Dec-18-2026 --once 2>&1); rc=$?; expect "ae-watch refuses the workspace given twice" '[ $rc -eq 2 ]'

echo "== init again and reset preserve research data"
mkdir -p "$W1/handover" "$W1/artifacts/figures"
echo "# Handover 1" > "$W1/handover/2026-12-18T1000Z-a.md"; echo "# Handover 2" > "$W1/handover/2026-12-18T1200Z-b.md"
echo "fig" > "$W1/artifacts/figures/f.svg"; echo "reasoning" > "$W1/logs/2026-12.md"
echo "# My report" > "$W1/reports/report.md"; echo "# My state" > "$W1/logs/STATE.md"
out=$("$AE" -w research/01-Dec-18-2026 paths); expect "paths names the newest handover and the report" 'grep -q "latest handover:     $W1/handover/2026-12-18T1200Z-b.md" <<<"$out" && grep -q "report: .*(present)" <<<"$out"'
before=$(tree_sum "$W1")
"$AE" -w research/01-Dec-18-2026 init --no-claude-md >/dev/null
expect "a second init changes nothing in a used workspace" '[ "$(tree_sum "$W1")" = "$before" ]'
w2_before=$(tree_sum "$W2")
python3 "$HC/scripts/reset_project.py" --target "$P" --workspace research/01-Dec-18-2026 --apply --no-claude-md >/dev/null
expect "reset restores the documents" 'cmp -s "$W1/logs/STATE.md" "$HC/templates/workspace/logs/STATE.md" && cmp -s "$W1/reports/report.md" "$HC/templates/workspace/reports/report.md"'
bak=$(ls -d "$W1"/.reset-backups/*/ | head -1)
expect "reset backed up the edited documents" 'grep -qx "# My state" "$bak/logs/STATE.md" && grep -qx "# My report" "$bak/reports/report.md"'
expect "reset kept ledger, results, handovers, figures, monthly log and config" '[ -s "$W1/logs/LEDGER.jsonl" ] && [ -f "$W1/artifacts/results/ae-smoke/pin.json" ] && [ -f "$W1/handover/2026-12-18T1000Z-a.md" ] && [ -f "$W1/artifacts/figures/f.svg" ] && grep -qx reasoning "$W1/logs/2026-12.md" && grep -q mockcluster "$W1/project/config.sh"'
expect "reset of ws1 left ws2 untouched" '[ "$(tree_sum "$W2")" = "$w2_before" ]'

out=$("$AE" -w research paths 2>&1)
expect "paths names a directory around a workspace as not a workspace" 'grep -q "NOT A WORKSPACE: it would nest inside or around the workspace research/" <<<"$out"'
out=$("$AE" -w research/01-Dec-18-2026/handover status 2>&1); rc=$?
expect "commands refuse a directory inside a workspace without suggesting init" '[ $rc -ne 0 ] && grep -q "would nest inside or around the workspace research/01-Dec-18-2026" <<<"$out" && ! grep -q "To create it" <<<"$out"'
out=$("$AE" -w research/01-Dec-18-2026/artifacts/exp paths 2>&1)
expect "paths names a directory inside a workspace as not a workspace (no init offer)" 'grep -q "NOT A WORKSPACE: it would nest inside or around the workspace research/01-Dec-18-2026" <<<"$out"'
out=$("$AE" -w 'research/a*b' paths 2>&1)
expect "paths names a path with a glob character as not a workspace (no init offer)" 'grep -q "NOT A WORKSPACE: a workspace path may not contain" <<<"$out" && ! grep -q "init$" <<<"$(grep "workspace (AE_HOME)" <<<"$out")"'
mkdir -p "$P/research/notws"; echo x > "$P/research/notws/a.txt"
out=$("$AE" -w research/notws status 2>&1); rc=$?
expect "a directory with other files is named as not a workspace (no init suggestion)" '[ $rc -ne 0 ] && grep -q "is not a workspace: it holds other files" <<<"$out" && ! grep -q "To create it" <<<"$out"'
mv "$P/research/notws" "$T/notws.removed"

echo "== host ignore rules and AE_REPO"
printf 'logs/\n*.jsonl\n' > "$P/.gitignore"
out=$("$AE" -w research/ignored init --no-claude-md 2>&1); rc=$?
expect "init refuses a workspace whose files host ignore rules would hide from git" '[ $rc -ne 0 ] && grep -q "ignore rules would keep workspace files out of git" <<<"$out" && grep -q "logs/STATE.md" <<<"$out" && [ ! -e "$P/research/ignored" ]'
out=$("$AE" -w research/01-Dec-18-2026 doctor 2>&1)
expect "doctor warns about ignore rules that hide workspace files, and names the remedy" 'grep -q "WARNING: ignore rules keep workspace files out of git" <<<"$out" && grep -qF "!/research/01-Dec-18-2026/**" <<<"$out"'
printf '*.log\n' > "$P/.gitignore"
out=$("$AE" -w research/ignored init --no-claude-md 2>&1)
expect "the refusal names the remedy for this workspace only" 'grep -qF "!/research/ignored/**" <<<"$out"'
out=$("$AE" -w study1 init --no-claude-md 2>&1)
expect "... also for a workspace at the top of the host repository" 'grep -qF "!/study1/**" <<<"$out" && [ ! -e "$P/study1" ]'
printf '*.log\n!/study1/**\n' > "$P/.gitignore"
out=$("$AE" -w study1 init --no-claude-md 2>&1); rc=$?
expect "... and that remedy works" '[ $rc -eq 0 ] && [ -f "$P/study1/.ae-workspace" ]'
mv "$P/study1" "$T/study1.removed"
for rule in '*.png' 'handover/' 'reports/' '*.jsonl'; do
    printf '%s\n' "$rule" > "$P/.gitignore"
    out=$("$AE" -w research/ignored init --no-claude-md 2>&1); rc=$?
    expect "init refuses the ignore rule $rule (it names the hidden path)" '[ $rc -ne 0 ] && grep -q "^    \.gitignore:1:" <<<"$out" && [ ! -e "$P/research/ignored" ]'
done
printf '*.log\n*.pt\n!/research/**\n/research/**/.DS_Store\n' > "$P/.gitignore"
out=$("$AE" -w research/remedy init --no-claude-md 2>&1); rc=$?
expect "the suggested remedy (!/research/** last) lets init through and keeps the project rules" '[ $rc -eq 0 ] && git -C "$P" check-ignore -q x.log && ! git -C "$P" check-ignore -q research/remedy/artifacts/results/e/tail.log'
mv "$P/research/remedy" "$T/remedy.removed"
printf '*.log\n' > "$P/.gitignore"
out=$("$AE" -w research/ignored init --no-claude-md 2>&1); rc=$?
expect "init refuses a *.log rule (it would hide every harvested tail.log)" '[ $rc -ne 0 ] && grep -q "tail.log" <<<"$out" && [ ! -e "$P/research/ignored" ]'
printf '*.md\n*.jsonl\nlogs/\n!research/**\n' > "$P/.gitignore"
out=$("$AE" -w research/negok init --no-claude-md 2>&1); rc=$?
expect "a !negation rule that re-includes research/ is not an ignore rule" '[ $rc -eq 0 ] && [ -f "$P/research/negok/.ae-workspace" ]'
out=$("$AE" -w research/01-Dec-18-2026 doctor 2>&1)
expect "doctor gives no false warning for re-included paths" '! grep -q "WARNING: ignore rules" <<<"$out"'
expect "the workspace .gitignore hides harvest staging folders" 'git -C "$P" check-ignore -q "research/negok/artifacts/results/e/.incoming-1/x"'
mv "$P/research/negok" "$T/negok.removed"
rm -f "$P/.gitignore"
out=$("$AE" -w research/01-Dec-18-2026 doctor 2>&1)
expect "... and is quiet once the rules are gone" '! grep -q "WARNING: ignore rules" <<<"$out"'
out=$(cd "$P" && AE_REPO=. "$AE" -w research/01-Dec-18-2026 paths 2>&1); rc=$?
expect "a relative AE_REPO is refused (it would depend on the working directory)" '[ $rc -ne 0 ] && grep -q "AE_REPO must be an absolute path" <<<"$out"'
out=$(AE_REPO="$P" "$AE" -w research/01-Dec-18-2026 paths 2>&1); rc=$?
expect "an absolute AE_REPO works" '[ $rc -eq 0 ] && grep -q "(initialised)" <<<"$out"'

echo "== containment: never outside the repository, in .git/, nested, or in a code directory"
mkdir -p "$T/outside"
out=$("$AE" -w "$T/outside/ws" init 2>&1); rc=$?; expect "a workspace outside the host repository is refused" '[ $rc -ne 0 ] && grep -q "outside the host repository" <<<"$out" && [ ! -e "$T/outside/ws" ]'
out=$("$AE" -w "$T/outside/ws" paths 2>&1); rc=$?; expect "ae itself (not only init) refuses it" '[ $rc -ne 0 ] && grep -q "outside the host repository" <<<"$out"'
out=$("$AE" -w .git/ws init 2>&1); rc=$?; expect "a workspace under .git/ is refused" '[ $rc -ne 0 ] && [ ! -e "$P/.git/ws" ]'
out=$("$AE" -w main.py init 2>&1); rc=$?; expect "an existing file is refused cleanly" '[ $rc -ne 0 ] && grep -q "not a directory" <<<"$out"'
out=$("$AE" -w research/01-Dec-18-2026/artifacts/inner init 2>&1); rc=$?
expect "a workspace inside another is refused" '[ $rc -ne 0 ] && grep -q "never nest" <<<"$out" && [ ! -e "$W1/artifacts/inner" ]'
out=$("$AE" -w research init 2>&1); rc=$?; expect "a workspace around others is refused" '[ $rc -ne 0 ] && grep -qE "never nest|never adopts" <<<"$out" && [ ! -e "$P/research/.ae-workspace" ]'
mkdir -p "$P/src"; echo "w=1" > "$P/src/model.py"
out=$("$AE" -w src init 2>&1); rc=$?
expect "init never adopts a code directory" '[ $rc -ne 0 ] && grep -q "never adopts" <<<"$out" && [ ! -e "$P/src/.ae-workspace" ]'
rm -rf "$P/src"
"$AE" -w research/a-b init --no-claude-md >/dev/null
out=$("$AE" -w research/a/b init --no-claude-md 2>&1); rc=$?
expect "init refuses a name collision and writes nothing" '[ $rc -ne 0 ] && grep -q "AE_INV_PREFIX=inv-a-b is already used" <<<"$out" && [ ! -e "$P/research/a" ]'
rm -rf "$P/research/a-b"
out=$("$AE" -w research/new-x init --workspace research/other 2>&1); rc=$?
expect "init accepts no option other than --no-claude-md" '[ $rc -ne 0 ] && [ ! -e "$P/research/new-x" ] && [ ! -e "$P/research/other" ]'
UP=$(echo "$HC" | tr '[:lower:]' '[:upper:]')
if [ -d "$UP" ] && [ "$UP" -ef "$HC" ]; then
    out=$("$AE" -w "$UP/research/x" init 2>&1); rc=$?
    expect "case-insensitive filesystem: a different-case harness path is still refused" '[ $rc -ne 0 ] && grep -q "inside the harness" <<<"$out" && [ ! -e "$HC/research" ]'
    out=$("$AE" -w "$UP/research/x" paths 2>&1); rc=$?; expect "ae itself (not only init) refuses it" '[ $rc -ne 0 ] && grep -q "inside the harness" <<<"$out"'
fi
out=$(AE_HOME="$HC/x" "$AE" help 2>&1); rc=$?; expect "ae help works even with an invalid AE_HOME" '[ $rc -eq 0 ]'

echo "== a workspace with a non-ASCII name is found, and stays out of code commits"
"$AE" -w "research/étude" init --no-claude-md >/dev/null; set_config "$P/research/étude"
$G -C "$P" add research && $G -C "$P" commit -q -m "étude"
out=$("$AE" paths); expect "ae paths lists it" 'grep -q "research/étude" <<<"$out"'
echo "# changed" >> "$P/research/étude/logs/STATE.md"
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke --replace 2>&1); rc=$?
expect "its changes do not block another workspace's submit" '[ $rc -eq 0 ]'
k=$(grep -o 'code=[0-9a-f]*' <<<"$out" | cut -d= -f2)
expect "the pinned worktree leaves out the non-ASCII workspace" '[ -n "$k" ] && [ -d "$(mock_rroot "$W1")/code/ae-smoke-$k" ] && [ ! -e "$(mock_rroot "$W1")/code/ae-smoke-$k/research/étude" ]'
echo "z=2" >> "$P/main.py"
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke --replace --allow-dirty 2>&1); rc=$?
expect "--allow-dirty commits main.py only" '[ $rc -eq 0 ] && [ "$(git -C "$P" show --name-only --format= HEAD)" = "main.py" ]'
expect "nothing from any workspace was staged by the autocommit" '[ -z "$(git -C "$P" diff --cached --name-only)" ]'

echo "== --allow-dirty never pins a stale commit"
git -C "$P" branch -q side; git -C "$P" checkout -q side; echo "side" > "$P/side.txt"; git -C "$P" add side.txt; $G -C "$P" commit -q -m side
git -C "$P" checkout -q work; $G -C "$P" merge -q --no-ff --no-commit side >/dev/null 2>&1
echo "z=3" >> "$P/main.py"; head=$(git -C "$P" rev-parse HEAD); n=$(wc -l < "$W1/logs/LEDGER.jsonl")
out=$("$AE" -w research/01-Dec-18-2026 submit ae-smoke --replace --allow-dirty 2>&1); rc=$?
expect "a failed autocommit (merge in progress) stops the submission" '[ $rc -ne 0 ] && grep -q "autocommit failed" <<<"$out" && [ "$(git -C "$P" rev-parse HEAD)" = "$head" ] && [ "$(wc -l < "$W1/logs/LEDGER.jsonl")" -eq "$n" ]'
git -C "$P" merge --abort; git -C "$P" checkout -q -- main.py

echo "== ae accept refuses a staged index"
PFX=$(cfg "$W1" AE_INV_PREFIX)
git -C "$P" checkout -q -b "$PFX/acc1"; echo "a=1" > "$P/acc.py"; git -C "$P" add acc.py; $G -C "$P" commit -q -m acc
git -C "$P" push -q origin "$PFX/acc1"; git -C "$P" checkout -q work
echo "note" >> "$W1/logs/DECISIONS.md"; git -C "$P" add "$W1/logs/DECISIONS.md"; head=$(git -C "$P" rev-parse HEAD)
out=$("$AE" -w research/01-Dec-18-2026 accept acc1 2>&1); rc=$?
expect "accept with staged research state is refused, nothing committed" '[ $rc -ne 0 ] && grep -q "staged changes" <<<"$out" && [ "$(git -C "$P" rev-parse HEAD)" = "$head" ]'
git -C "$P" reset -q -- "$W1/logs/DECISIONS.md"
reviewed=$(git -C "$P" rev-parse "refs/heads/$PFX/acc1")
# Git's short ref spelling resolves a tag before a same-named remote tracking ref.
git -C "$P" tag "origin/$PFX/acc1" "$head"
out=$("$AE" -w research/01-Dec-18-2026 accept acc1 --expected-head "$head" 2>&1); rc=$?
expect "a reviewed commit mismatch leaves the branch and index alone" '
    [ "$rc" -ne 0 ] && grep -q "investigation changed since review" <<<"$out" &&
    [ "$(git -C "$P" rev-parse HEAD)" = "$head" ] && git -C "$P" diff --cached --quiet'
out=$("$AE" -w research/01-Dec-18-2026 accept acc1 --expected-head "$reviewed" 2>&1); rc=$?
expect "accept with a clean index squash-merges the code only" '[ $rc -eq 0 ] && [ "$(git -C "$P" show --name-only --format= HEAD)" = "acc.py" ]'
git -C "$P" checkout -q -b "$PFX/acc2"; echo "tinker" >> "$W1/logs/STATE.md"; echo "b=1" > "$P/acc2.py"
git -C "$P" add -A -- acc2.py "$W1/logs/STATE.md"; $G -C "$P" commit -q -m "prohibited workspace edit"
workspace_edit=$(git -C "$P" rev-parse HEAD)
printf '# one more line\n' >> "$P/acc2.py"
git -C "$P" add -- acc2.py; $G -C "$P" commit -q -m "code-only tip above workspace edit"
git -C "$P" push -q origin "refs/heads/$PFX/acc2"; git -C "$P" checkout -q work
git -C "$P" tag work "$workspace_edit"
head=$(git -C "$P" rev-parse HEAD)
out=$("$AE" -w research/01-Dec-18-2026 accept acc2 2>&1); rc=$?
expect "accept refuses a tinker branch that changes research workspace files" '[ $rc -ne 0 ] && grep -q "changes research workspace files" <<<"$out" && grep -q "research/01-Dec-18-2026/logs/STATE.md" <<<"$out" && [ "$(git -C "$P" rev-parse HEAD)" = "$head" ]'
git -C "$P" tag -d work >/dev/null
git -C "$P" checkout -q -b "$PFX/acc3"; git -C "$P" rm -q -r research/02-Jan-05-2027; $G -C "$P" commit -q -m "delete ws2"; git -C "$P" push -q origin "$PFX/acc3"; git -C "$P" checkout -q work
out=$("$AE" -w research/01-Dec-18-2026 accept acc3 2>&1); rc=$?
expect "accept refuses a tinker branch that deletes a workspace" '[ $rc -ne 0 ] && grep -q "changes research workspace files" <<<"$out" && [ -f "$W2/.ae-workspace" ]'
git -C "$P" checkout -q -b "$PFX/acc4"; mkdir -p "$P/research/sneak/logs"; echo w > "$P/research/sneak/.ae-workspace"; echo s > "$P/research/sneak/logs/x.md"
git -C "$P" add research/sneak; $G -C "$P" commit -q -m "add a workspace"; git -C "$P" push -q origin "$PFX/acc4"; git -C "$P" checkout -q work
out=$("$AE" -w research/01-Dec-18-2026 accept acc4 2>&1); rc=$?
expect "accept refuses a tinker branch that adds a workspace" '[ $rc -ne 0 ] && grep -q "research/sneak/logs/x.md" <<<"$out" && [ ! -e "$P/research/sneak" ]'

echo "== standbys and ae-topup act on this workspace's jobs only"
sb1="ae-dbg-cpu-$(cfg "$W1" AE_REMOTE_ROOT | sed 's#.*/##')"
printf '7771|%s|RUNNING|preempt\n7772|ae-dbg-cpu|RUNNING|preempt|someoneelse\n' "$sb1" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
out=$("$AE" -w research/01-Dec-18-2026 slurm cancel 7771 2>&1); rc=$?; expect "ws1 can cancel its own standby" '[ $rc -eq 0 ] && grep -qx "scancel 7771" "$MOCK_SLURM/ctl-calls"'
out=$("$AE" -w research/02-Jan-05-2027 slurm cancel 7772 2>&1); rc=$?; expect "nobody can cancel another user's standby" '[ $rc -ne 0 ] && ! grep -q 7772 "$MOCK_SLURM/ctl-calls"'
j1=$(ledger_jobid "$W1/logs/LEDGER.jsonl" ae-smoke)
printf '%s|ae-ae-smoke|PENDING|preempt\n' "$j1" > "$MOCK_SLURM/live"; : > "$MOCK_SLURM/ctl-calls"
n2=$(grep -c '"expid":"ae-smoke"' "$W2/logs/LEDGER.jsonl")
printf 'ae-smoke|main|-\n' > "$W2/artifacts/q2.txt"
(cd "$T" && exec "$HC/bin/ae-topup" -w research/02-Jan-05-2027 artifacts/q2.txt 1 > "$T/topup2.out" 2>&1) &
TOPUP_PID=$!
for _ in $(seq 1 30); do grep -q "TOPUP" "$T/topup2.out" 2>/dev/null && break; sleep 1; done
sleep 2; kill "$TOPUP_PID" 2>/dev/null; wait "$TOPUP_PID" 2>/dev/null; TOPUP_PID=""
expect "ws1's live job of the same expid does not stop ws2's topup" 'grep -q "^TOPUP ae-smoke job=" "$T/topup2.out" && [ "$(grep -c "\"expid\":\"ae-smoke\"" "$W2/logs/LEDGER.jsonl")" -gt "$n2" ]'
expect "ws2's idle-fill never moves ws1's pending job" '! grep -q "JobId=$j1" "$MOCK_SLURM/ctl-calls"'
rm -f "$MOCK_SLURM/live"

echo "== ae prune removes only harvested, idle worktrees of this workspace"
"$AE" -w research/p4 init --no-claude-md >/dev/null; set_config "$P/research/p4"
$G -C "$P" add research && $G -C "$P" commit -q -m "p4"
R4=$(mock_rroot "$P/research/p4"); "$AE" -w research/p4 setup >/dev/null 2>&1
"$AE" -w research/p4 submit ae-smoke-gen >/dev/null 2>&1; "$AE" -w research/p4 harvest ae-smoke-gen >/dev/null 2>&1
"$AE" -w research/p4 submit ae-smoke >/dev/null 2>&1                                   # never harvested
"$AE" -w research/p4 submit ae-smoke-dep --after ae-smoke >/dev/null 2>&1; "$AE" -w research/p4 harvest ae-smoke-dep >/dev/null 2>&1
k=$(grep '"expid":"ae-smoke"' "$P/research/p4/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"code":"\([^"]*\)".*/\1/')
jd=$(ledger_jobid "$P/research/p4/logs/LEDGER.jsonl" ae-smoke-dep)
printf '2026-01-01T00:00:00Z\n%s\n' "$(sed -n 2p "$P/research/p4/artifacts/results/ae-smoke-dep/.harvested")" > "$P/research/p4/artifacts/results/ae-smoke-dep/.harvested"   # legacy marker
mkdir -p "$R4/code/foreign-abc1234"
printf '%s|ae-ae-smoke-dep|RUNNING|preempt\n9999|ae-ae-smoke-gen|RUNNING|preempt\n' "$jd" > "$MOCK_SLURM/live"
out=$("$AE" -w research/p4 prune 2>&1)
expect "prune keeps an unharvested worktree" 'grep -q "KEEP   ae-smoke-$k " <<<"$out"'
expect "prune keeps a live job's worktree even with a legacy harvest marker" 'grep -q "KEEP   ae-smoke-dep-$k " <<<"$out"'
expect "prune keeps a worktree whose expid has a live job of that name" 'grep -q "KEEP   ae-smoke-gen-$k " <<<"$out"'
expect "prune skips a directory that this ledger does not name" 'grep -q "SKIP   foreign-abc1234" <<<"$out"'
rm -f "$MOCK_SLURM/live"
out=$("$AE" -w research/p4 prune --yes 2>&1)
expect "prune --yes removes the harvested, idle worktrees only" 'grep -q "removed ae-smoke-gen-$k" <<<"$out" && [ ! -d "$R4/code/ae-smoke-gen-$k" ] && [ -d "$R4/code/ae-smoke-$k" ] && [ -d "$R4/code/foreign-abc1234" ]'

echo "== two workspaces that fall back to the same default remote name are refused"
for w in d1 d2; do
    "$AE" -w "research/$w" init --no-claude-md >/dev/null; set_config "$P/research/$w"
    sed -i.bak '/^AE_INV_PREFIX=/d' "$P/research/$w/project/config.sh"
done
out=$("$AE" -w research/d1 status 2>&1); rc=$?
expect "both default to AE_INV_PREFIX=inv: refused" '[ $rc -ne 0 ] && grep -q "AE_INV_PREFIX=inv is also used by the workspace research/d2" <<<"$out"'
mv "$P/research/d1" "$T/gone-d1"; mv "$P/research/d2" "$T/gone-d2"   # out of the host repository

echo "== a copied workspace is refused until its remote names differ"
cp -R "$P/research/p4" "$P/research/p4copy"
out=$("$AE" -w research/p4copy status 2>&1); rc=$?
expect "the copy shares remote names with p4 and is refused" '[ $rc -ne 0 ] && grep -q "is also used by the workspace research/p4" <<<"$out"'
rm -rf "$P/research/p4copy"

echo "== legacy state in the harness is named, never used"
mkdir -p "$HC/state"; echo "AE_REMOTE_REPO='x'" > "$HC/config.sh"
out=$("$AE" status 2>&1); expect "no workspace + legacy harness: the refusal names the migration" 'grep -q "migrate_workspace.py --from slurm-agentic-engineering --to research/<name>" <<<"$out" && grep -q "from the host repository root $P" <<<"$out"'
out=$("$AE" -w slurm-agentic-engineering status 2>&1); rc=$?; expect "-w <harness> with legacy state names the migration" '[ $rc -ne 0 ] && grep -q "migrate_workspace.py" <<<"$out"'
out=$("$AE" paths 2>&1); expect "ae paths notes the legacy workspace" 'grep -q "legacy workspace" <<<"$out"'
rm -rf "$HC/state" "$HC/config.sh"

echo "== selection details: -w position, symlinked entry point, letter case, placeholders, git"
out=$("$AE" status -w research/01-Dec-18-2026 2>&1); rc=$?; expect "a -w after the command is refused, not ignored" '[ $rc -ne 0 ] && grep -q "before the command" <<<"$out"'
out=$(AE_HOME="$W1" "$AE" paths -w research/02-Jan-05-2027 2>&1); rc=$?; expect "... even when AE_HOME is set" '[ $rc -ne 0 ]'
mkdir -p "$T/pathbin"; ln -s "$AE" "$T/pathbin/ae"
out=$(cd "$T" && PATH="$T/pathbin:$PATH" ae -w research/01-Dec-18-2026 paths 2>&1); rc=$?
expect "a symlink to bin/ae on PATH works and finds the host repository" '[ $rc -eq 0 ] && grep -q "host repo (REPO): *$P$" <<<"$out" && grep -q "$W1 (initialised)" <<<"$out"'
if [ -d "$P/RESEARCH" ]; then
    out=$("$AE" -w RESEARCH/01-dec-18-2026 paths 2>&1)
    expect "a different-case path resolves to the on-disk spelling" 'grep -q "workspace (AE_HOME): $W1 (initialised)" <<<"$out"'
fi
"$AE" -w research/ph init --no-claude-md >/dev/null; cp "$HC/config.example.sh" "$P/research/ph/project/config.sh"
out=$("$AE" -w research/ph status 2>&1); rc=$?; expect "a hand-copied config.example.sh is refused" '[ $rc -ne 0 ] && grep -q "template placeholders" <<<"$out"'
out=$("$AE" -w research/ph paths 2>&1); expect "paths names the INVALID config and its fix" 'grep -q "config: .*(INVALID: template placeholders left; move it out of the workspace" <<<"$out"'
rm -rf "$P/research/ph"
mkdir -p "$T/nogit/research"
out=$(AE_REPO="$T/nogit" "$AE" -w research/x init 2>&1); rc=$?; expect "init refuses a host repository that is not a git work tree" '[ $rc -ne 0 ] && grep -q "not a git work tree" <<<"$out" && [ ! -e "$T/nogit/research/x" ]'
mkdir -p "$P/state"; echo "AE_REMOTE_REPO='x'" > "$P/config.sh"
out=$(AE_HOME="$P" "$AE" status 2>&1); rc=$?; expect "a legacy AE_HOME at the repository root names the migration" '[ $rc -ne 0 ] && grep -q "migrate_workspace.py" <<<"$out"'
rm -rf "$P/state" "$P/config.sh"

echo "== ae runs on a migrated legacy workspace"
L="$T/oldhome"; mkdir -p "$L/state" "$L/results" "$L/exp"
sed -e "s#^AE_REMOTE_ROOT=.*#AE_REMOTE_ROOT='\$HOME/ae'#" -e '/^AE_INV_PREFIX=/d' -e '/^AE_DBG_NAME=/d' -e '/^AE_DBG_CPU_NAME=/d' -e '/^AE_DBG_GEN_NAME=/d' \
    "$W2/project/config.sh" > "$L/config.sh"
"$AE" -w research/02-Jan-05-2027 harvest >/dev/null 2>&1                # every experiment harvested
"$HC/bin/ae-watch" -w research/02-Jan-05-2027 --once >/dev/null 2>&1   # bring the watermark up to date
cp "$W2/project/PROJECT.md" "$L/PROJECT.md"; cp "$W2"/logs/*.md "$W2/logs/LEDGER.jsonl" "$L/state/"
cp -R "$W2/artifacts/results/." "$L/results/"; cp "$W2/logs/.ae-watch-wm" "$L/.ae-watch-wm"
out=$(python3 "$HC/scripts/migrate_workspace.py" --target "$P" --from "$L" --to research/migrated --apply 2>&1); rc=$?
expect "the migration succeeds" '[ $rc -eq 0 ] && grep -q "marker written" <<<"$out"'
"$AE" -w research/migrated init --no-claude-md >/dev/null
out=$("$AE" -w research/migrated paths 2>&1); expect "paths: initialised, config complete, first run complete (non-empty ledger)" 'grep -q "(initialised)" <<<"$out" && grep -q "config: .*(complete)" <<<"$out" && grep -q "first run: *complete" <<<"$out"'
expect "legacy remote names are kept" '[ "$(cfg "$P/research/migrated" AE_REMOTE_ROOT)" = "\$HOME/ae" ] && [ -z "$(cfg "$P/research/migrated" AE_INV_PREFIX)" ]'
exps() { "$AE" -w "$1" status 2>&1 | sed -n '/^== experiments ==/,/^== standby ==/p'; }
m=$(exps research/migrated); o=$(exps research/02-Jan-05-2027)
expect "status reads the migrated ledger and harvest markers exactly as the original" '[ -n "$m" ] && [ "$m" = "$o" ] && grep -q "ae-smoke .* harvested$" <<<"$m"'
out=$("$HC/bin/ae-watch" -w research/migrated --once 2>&1); rc=$?; expect "ae-watch does not re-report events (watermark migrated)" '[ $rc -eq 3 ]'
rm -rf "$P/research/migrated"

echo "== a legacy ledger without code ids still works (runs keyed by the short sha)"
L2="$T/oldhome2"; rm -rf "$L2"; cp -R "$L" "$L2"
sed -i.bak 's/,"code":"[^"]*"//' "$L2/state/LEDGER.jsonl"; rm -f "$L2/state/LEDGER.jsonl.bak"
for mk in "$L2"/results/*/.harvested; do         # markers written by the old ae: <sha7>-<expsha>
    e=$(basename "$(dirname "$mk")"); s7=$(grep "\"expid\":\"$e\"" "$L2/state/LEDGER.jsonl" | tail -1 | sed 's/.*"sha":"\(.......\).*/\1/')
    es=$(grep "\"expid\":\"$e\"" "$L2/state/LEDGER.jsonl" | tail -1 | sed 's/.*"expsha":"\([^"]*\)".*/\1/')
    { sed -n 1p "$mk"; echo "$s7-$es"; grep '^job=' "$mk"; } > "$mk.new"; mv "$mk.new" "$mk"
done
python3 "$HC/scripts/migrate_workspace.py" --target "$P" --from "$L2" --to research/legacy2 --apply >/dev/null 2>&1
"$AE" -w research/legacy2 init --no-claude-md >/dev/null
expect "the migrated ledger has no code ids" '! grep -q "\"code\"" "$P/research/legacy2/logs/LEDGER.jsonl"'
out=$("$AE" -w research/legacy2 status 2>&1); expect "status: sha-keyed markers count as harvested" 'grep -q "ae-smoke .* harvested$" <<<"$out" && ! grep -q "NOT HARVESTED" <<<"$out"'
out=$("$AE" -w research/legacy2 harvest 2>&1); expect "harvest has nothing to do" '[ -z "$out" ]'
LL2="$P/research/legacy2/logs/LEDGER.jsonl"
lrow=$(grep '"expid":"ae-smoke"' "$LL2" | tail -1); lj=$(sed 's/.*"jobid":"\([^"]*\)".*/\1/' <<<"$lrow")
ls7=$(sed 's/.*"sha":"\(.......\).*/\1/' <<<"$lrow"); les=$(sed 's/.*"expsha":"\([^"]*\)".*/\1/' <<<"$lrow")
lrd="$MOCK_REMOTE_HOME/ae/results/ae-smoke/$ls7-$les"; mkdir -p "$lrd"; echo '{}' > "$lrd/pin.json"; echo "$lj" > "$lrd/.ae-jobs"   # the sha-keyed shared directory
sed 's/"jobid":"[^"]*"/"jobid":"8888"/' <<<"$lrow" >> "$LL2"
echo "8888|ae-ae-smoke|CANCELLED|0:0||None" >> "$MOCK_SLURM/jobs"
out=$("$AE" -w research/legacy2 harvest ae-smoke 2>&1); rc=$?
expect "a job missing from the run record on a sha-keyed ledger row is reported (exit 1)" '[ $rc -eq 1 ] && grep -q "did not run its script here" <<<"$out"'
out=$("$AE" -w research/legacy2 harvest ae-smoke --never-ran 2>&1); rc=$?
expect "... and --never-ran records it under the sha-keyed ident" '[ $rc -eq 0 ] && grep -qx "nostart=8888" "$P/research/legacy2/artifacts/results/ae-smoke/.harvested"'
rm -rf "$lrd"
s7=$(grep '"expid":"ae-smoke"' "$P/research/legacy2/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"sha":"\(.......\).*/\1/')
mkdir -p "$MOCK_REMOTE_HOME/ae/code/ae-smoke-$s7"
out=$("$AE" -w research/legacy2 prune 2>&1); expect "prune knows the sha-keyed worktree as this workspace's" 'grep -q "REMOVE ae-smoke-$s7" <<<"$out"'
rm -rf "$P/research/legacy2" "$MOCK_REMOTE_HOME/ae/code/ae-smoke-$s7"

echo "== helper arguments, contains-the-harness, topup waiting, migrated-from-harness note"
out=$("$HC/bin/ae-capacity" -w research/01-Dec-18-2026 x 2>&1); rc=$?; expect "ae-capacity refuses non-numeric hours" '[ $rc -eq 2 ]'
out=$("$HC/bin/ae-watch" -w research/01-Dec-18-2026 --once --interval x 2>&1); rc=$?; expect "ae-watch refuses a non-numeric interval" '[ $rc -eq 2 ]'
out=$(AE_REPO="$T" "$AE" -w host paths 2>&1); rc=$?; expect "a workspace that contains the harness is refused" '[ $rc -ne 0 ] && grep -q "contains the harness" <<<"$out"'
echo "stray" > "$P/stray.txt"; printf 'ae-smoke|main|-\n' > "$W1/artifacts/q3.txt"; n1=$(wc -l < "$W1/logs/LEDGER.jsonl")
(cd "$T" && exec "$HC/bin/ae-topup" -w research/01-Dec-18-2026 artifacts/q3.txt 1 > "$T/topup3.out" 2>&1) &
TOPUP_PID=$!; sleep 3; kill "$TOPUP_PID" 2>/dev/null; wait "$TOPUP_PID" 2>/dev/null; TOPUP_PID=""
expect "ae-topup says once that it waits on a dirty tree, and submits nothing" '[ "$(grep -c "^TOPUP-WAITING dirty tree: ?? stray.txt" "$T/topup3.out")" -eq 1 ] && [ "$(wc -l < "$W1/logs/LEDGER.jsonl")" -eq "$n1" ]'
mv "$P/stray.txt" "$T/stray.txt"
mkdir -p "$HC/state"; cp "$W1/logs/STATE.md" "$HC/state/STATE.md"; sed '/^AE_INV_PREFIX=/d; /^AE_REMOTE_ROOT=/d; /^AE_DBG_\(CPU_\)\{0,1\}NAME=/d; /^AE_DBG_GEN_NAME=/d' "$W1/project/config.sh" > "$HC/config.sh"
printf "AE_REMOTE_ROOT='\$HOME/ae-old'\nAE_INV_PREFIX=old\nAE_DBG_NAME=o1\nAE_DBG_CPU_NAME=o2\nAE_DBG_GEN_NAME=o3\n" >> "$HC/config.sh"
out=$("$AE" -w research/01-Dec-18-2026 paths 2>&1); expect "before migrating: the note asks for the migration" 'grep -q "note: .*holds a legacy workspace; migrate it" <<<"$out"'
out=$(python3 "$HC/scripts/migrate_workspace.py" --target "$P" --from slurm-agentic-engineering --to research/fromharness --apply 2>&1); rc=$?
expect "migrating the harness legacy state succeeds" '[ $rc -eq 0 ] && [ -f "$P/research/fromharness/.ae-migrated" ]'
out=$("$AE" -w research/fromharness paths 2>&1); expect "after migrating: the note names the workspace it was migrated into" 'grep -q "note: .*was migrated into research/fromharness" <<<"$out"'
expect "... and names the legacy entries it copied (so a later session can list them)" 'grep -q "delete its legacy entries (.*config.sh.*state.*) once the workspace is committed" <<<"$out"'
mrec="$P/research/fromharness/.ae-migrated"; cp "$mrec" "$T/mrec.saved"; grep -v '^entries=' "$T/mrec.saved" > "$mrec"
out=$("$AE" -w research/fromharness paths 2>&1)
expect "an older .ae-migrated without entries= still gives the note" 'grep -q "note: .*was migrated into research/fromharness.*delete its legacy entries once the workspace is committed" <<<"$out"'
cp "$T/mrec.saved" "$mrec"
expect "a migrated workspace counts as first run complete" 'grep -q "first run: *complete" <<<"$out"'
printf 'from=elsewhere\ndate=x\n' > "$P/research/fromharness/.ae-migrated.real"; mv "$P/research/fromharness/.ae-migrated" "$T/am.saved"; mv "$P/research/fromharness/.ae-migrated.real" "$P/research/fromharness/.ae-migrated"
out=$("$AE" -w research/fromharness paths 2>&1); expect "a workspace migrated from another directory does not mark the harness migrated" 'grep -q "note: .*harness directory holds a legacy workspace; migrate it" <<<"$out"'
mkdir -p "$P/research/otherlegacy"; printf 'from=research/otherlegacy\ndate=x\n' > "$P/research/fromharness/.ae-migrated"
out=$("$AE" -w research/fromharness paths 2>&1); expect "... also when that other directory exists" 'grep -q "note: .*harness directory holds a legacy workspace; migrate it" <<<"$out"'
mv "$P/research/otherlegacy" "$T/otherlegacy"
mv "$T/am.saved" "$P/research/fromharness/.ae-migrated"
out=$("$AE" -w research/01-Dec-18-2026 paths 2>&1); expect "... from any workspace, so no second migration is proposed" 'grep -q "note: .*was migrated into research/fromharness" <<<"$out"'
expect "the record stores the source relative to the host repository" 'grep -qx "from=slurm-agentic-engineering" "$P/research/fromharness/.ae-migrated"'
mv "$HC/state" "$T/old-state"; mv "$HC/config.sh" "$T/old-config.sh"; mv "$P/research/fromharness" "$T/fromharness"

echo "== ae-watch values, ignored workspace, stray and root-legacy notes, REPO in a subdirectory, symlinked harness"
out=$("$HC/bin/ae-watch" -w research/01-Dec-18-2026 --once --max-hours 08 --interval 09 2>&1); rc=$?
expect "ae-watch takes 08 and 09 as decimal numbers" '[ $rc -ne 2 ] && ! grep -q "value too great" <<<"$out"'
for args in "--interval" "--interval 0" "--interval 00" "--interval x" "--max-hours" "--max-hours 00" "--when-complete re:x:l" "--when-complete re:0:l" "--when-complete re:2" "--when-complete nolabel" "--suppress-done"; do
    out=$("$HC/bin/ae-watch" -w research/01-Dec-18-2026 --once $args 2>&1); rc=$?
    expect "ae-watch $args: exit 2" '[ $rc -eq 2 ]'
done
echo "research/ignored/" >> "$P/.git/info/exclude"
out=$("$AE" -w research/ignored init --no-claude-md 2>&1); rc=$?
expect "init refuses a git-ignored workspace" '[ $rc -ne 0 ] && grep -q "git-ignored" <<<"$out" && [ ! -e "$P/research/ignored" ]'
sed -i.bak '/research\/ignored\//d' "$P/.git/info/exclude"
mkdir -p "$HC/logs"; echo "misdirected" > "$HC/logs/STATE.md"
out=$("$AE" -w research/01-Dec-18-2026 paths 2>&1); expect "paths flags research files in the harness (new layout names)" 'grep -q "note: .*research files in the harness directory: logs" <<<"$out"'
mv "$HC/logs" "$T/misdirected-logs"
mkdir -p "$P/state"; echo "# project notes" > "$P/state/notes.md"; echo "PORT=8080" > "$P/config.sh"
out=$("$AE" -w research/01-Dec-18-2026 paths 2>&1); expect "a project's own config.sh and state/ are not taken for a legacy workspace" '! grep -q "legacy" <<<"$out"'
echo "# STATE" > "$P/state/STATE.md"
out=$("$AE" -w research/01-Dec-18-2026 paths 2>&1); expect "paths flags a legacy workspace at the host root" 'grep -q "note: .*host repository root holds a legacy workspace" <<<"$out"'
mv "$P/state" "$T/root-state"; mv "$P/config.sh" "$T/root-config.sh"
TOP="$T/top"; mkdir -p "$TOP/host/research/w"; git -C "$TOP" init -q; echo c > "$TOP/code.py"; echo h > "$TOP/host/main.py"
$G -C "$TOP" add -A; $G -C "$TOP" commit -q -m i; echo w > "$TOP/host/research/w/.ae-workspace"; mkdir -p "$TOP/other/research/v"; echo v > "$TOP/other/research/v/.ae-workspace"
echo s > "$TOP/other/research/v/state.md"; echo s > "$TOP/host/research/w/state.md"
st=$(AE_DIR="$HC" AE_REPO="$TOP/host" bash -c '. "$1/lib/workspace.sh"; ws_select research/w; ws_repo_status' _ "$HC")
expect "REPO below the git top level: no workspace of the work tree counts as dirty" '[ -z "$st" ]'
echo x >> "$TOP/code.py"
st=$(AE_DIR="$HC" AE_REPO="$TOP/host" bash -c '. "$1/lib/workspace.sh"; ws_select research/w; ws_repo_status' _ "$HC")
expect "... while a code change does" 'grep -q "code.py" <<<"$st"'
mkdir -p "$T/elsewhere"; mv "$HC" "$T/elsewhere/harness"; ln -s "$T/elsewhere/harness" "$HC"
cp "$P/.git/info/exclude" "$T/exclude.saved"; sed -i.bak '/slurm-agentic-engineering/d' "$P/.git/info/exclude"
expect "(setup) the symlinked harness shows as untracked" 'git -C "$P" status --porcelain | grep -q "slurm-agentic-engineering"'
st=$(cd "$T" && "$HC/bin/ae" -w research/01-Dec-18-2026 doctor 2>&1)
expect "a symlinked harness never counts as dirty code" 'grep -q "dirty paths (code, blocks ae submit): 0" <<<"$st"'
printf 'ae-smoke-gen|gen|-\n' > "$W1/artifacts/q5.txt"; : > "$T/topup5.out"
(cd "$T" && exec "$HC/bin/ae-topup" -w research/01-Dec-18-2026 artifacts/q5.txt 1 > "$T/topup5.out" 2>&1) &
TOPUP_PID=$!; for _ in $(seq 1 20); do grep -q "TOPUP" "$T/topup5.out" 2>/dev/null && break; sleep 1; done
kill "$TOPUP_PID" 2>/dev/null; wait "$TOPUP_PID" 2>/dev/null; TOPUP_PID=""
expect "ae-topup submits through a symlinked harness (its child ae leaves the link out too)" 'grep -q "^TOPUP ae-smoke-gen job=" "$T/topup5.out" && ! grep -q "SUBMIT-FAILED" "$T/topup5.out"'
cp "$T/exclude.saved" "$P/.git/info/exclude"; rm -f "$HC"; mv "$T/elsewhere/harness" "$HC"

echo "== adoption: only files count"
mkdir -p "$P/research/sk/logs" "$P/research/sk/notes"; touch "$P/research/sk/.DS_Store" "$P/research/sk/logs/.DS_Store"
out=$("$AE" -w research/sk paths 2>&1); expect "a skeleton with .DS_Store files and an extra empty folder is NOT INITIALISED (adoptable)" 'grep -q "(NOT INITIALISED" <<<"$out"'
out=$("$AE" -w research/sk init --no-claude-md 2>&1); rc=$?; expect "... and init adopts it" '[ $rc -eq 0 ] && [ -f "$P/research/sk/.ae-workspace" ]'
mv "$P/research/sk" "$T/sk"
mkdir -p "$P/research/sc/project"; echo code > "$P/research/sc/project/x.py"
out=$("$AE" -w research/sc paths 2>&1); expect "a directory with a file is NOT A WORKSPACE" 'grep -q "(NOT A WORKSPACE" <<<"$out"'
mv "$P/research/sc" "$T/sc"

echo "== a directory named like the harness, but not the harness, is ordinary code"
NH="$T/nh"; mkdir -p "$NH/slurm-agentic-engineering" "$NH/research"; git -C "$NH" init -q
echo a > "$NH/slurm-agentic-engineering/tool.py"; $G -C "$NH" add -A; $G -C "$NH" commit -q -m i; echo b >> "$NH/slurm-agentic-engineering/tool.py"
st=$(AE_DIR="$HC" AE_REPO="$NH" bash -c '. "$1/lib/workspace.sh"; ws_select research/w; ws_repo_status' _ "$HC")
expect "a change in another directory named slurm-agentic-engineering still counts as dirty" 'grep -q "slurm-agentic-engineering/tool.py" <<<"$st"'

echo "== a legacy AE_HOME at the host root: project directories that git tracks stay put"
HT="$T/ht"; mkdir -p "$HT/state" "$HT/results"; git -C "$HT" init -q; echo "AE_REMOTE_REPO='x'" > "$HT/config.sh"; echo "# S" > "$HT/state/STATE.md"
echo "a,b" > "$HT/results/table.csv"; $G -C "$HT" add results/table.csv; $G -C "$HT" commit -q -m project
out=$(python3 "$HC/scripts/migrate_workspace.py" --target "$HT" --from . --to research/m --apply 2>&1); rc=$?
expect "tracked results/ is not migrated and not proposed for deletion" '[ $rc -eq 0 ] && grep -q "not migrated     results .*project content" <<<"$out" && [ ! -e "$HT/research/m/artifacts/results/table.csv" ] && ! grep -q "yourself: .*results" <<<"$out"'

echo "== a legacy AE_HOME at the host root, migrated"
HR="$T/hr"; mkdir -p "$HR/state"; git -C "$HR" init -q; echo "AE_REMOTE_REPO='x'" > "$HR/config.sh"; echo "# S" > "$HR/state/STATE.md"
python3 "$HC/scripts/migrate_workspace.py" --target "$HR" --from . --to research/m --apply >/dev/null 2>&1
out=$(AE_REPO="$HR" "$AE" -w research/m paths 2>&1)
expect "the root note says it was migrated, and first run is complete" 'grep -q "legacy workspace in the host repository root was migrated into research/m" <<<"$out" && grep -q "first run: *complete" <<<"$out"'

echo "== a host repository without project code: submit says so"
NC="$T/nocode"; git init -q --bare "$T/nocode-origin.git"; mkdir -p "$NC"; git -C "$NC" init -q -b work
cp -R "$HC" "$NC/slurm-agentic-engineering"; echo "/slurm-agentic-engineering" >> "$NC/.git/info/exclude"
git -C "$NC" remote add origin "$T/nocode-origin.git"
"$NC/slurm-agentic-engineering/bin/ae" -w research/only init --no-claude-md >/dev/null 2>&1
set_config "$NC/research/only"
git -C "$NC" add -- research >/dev/null; $G -C "$NC" commit -qm "research only" -- research; git -C "$NC" push -q origin work
out=$("$NC/slurm-agentic-engineering/bin/ae" -w research/only submit ae-smoke 2>&1); rc=$?
expect "submit in a host without project code refuses with the real cause" '[ $rc -ne 0 ] && grep -q "holds no project code outside the research workspaces" <<<"$out"'

echo "== accept refuses a merge that redirects code into the workspace"
# A file looked like code on the worker branch but now belongs to a workspace.
printf 'original\n' > "$P/accept-move.txt"
git -C "$P" add -- accept-move.txt
$G -C "$P" commit -qm "code file before investigation"
git -C "$P" switch -q -c "$PFX/acc5"
printf 'worker edit\n' > "$P/accept-move.txt"
git -C "$P" add -- accept-move.txt
$G -C "$P" commit -qm "worker edits old code location"
git -C "$P" push -q origin "$PFX/acc5"
git -C "$P" switch -q work
git -C "$P" mv -- accept-move.txt "$W1/logs/accept-move.txt"
$G -C "$P" commit -qm "move code into workspace before review"
head=$(git -C "$P" rev-parse HEAD)
out=$("$AE" -w "$W1" accept acc5 2>&1); rc=$?
expect "accept cannot redirect a code edit to a workspace through merge rename detection" '
    [ "$rc" -ne 0 ] && [ "$(git -C "$P" rev-parse HEAD)" = "$head" ] &&
    grep -qx original "$W1/logs/accept-move.txt"'

echo "== the harness was never written"
expect "harness copy byte-identical to before" '[ "$(tree_sum "$HC")" = "$hc_before" ]' || diff <(echo "$hc_before") <(tree_sum "$HC") | head

finish
