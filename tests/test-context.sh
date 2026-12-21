#!/usr/bin/env bash
# Context engineering and long-horizon reliability, offline (mock ssh/Slurm, tests/mock/):
#   - the operating contract and its routing: agent.md size, CLAUDE.md imports, every procedure
#     routed with its trigger, links resolve, rules that must survive the refactor are present;
#   - ae bootstrap: every workspace condition, the read list, amendments index, handovers, and
#     that it changes nothing;
#   - ae init --spec: the owner's specification kept verbatim, safe adoption, refusals;
#   - ae status --brief at 10/100/1000 experiments, repeated submissions, harvested failures,
#     ae ack, --changed;
#   - bounded output (ae logs, ae report, tail.log) with truncation markers;
#   - ae-watch: deduplication, incremental queries, requeue, persistent ssh failure, deadline, hang.
# Run: bash tests/test-context.sh
set -uo pipefail
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
. "$H/tests/lib.sh"
export PATH="$H/tests/mock:$PATH"
export MOCK_REMOTE_HOME="$T/remote-home" MOCK_SLURM="$T/slurm"
mkdir -p "$MOCK_REMOTE_HOME" "$MOCK_SLURM"
unset AE_HOME AE_REPO

echo "== the operating contract and its routing"
words=$(wc -w < "$H/agent.md" | tr -d ' ')
expect "agent.md is 1,500-2,000 words (got $words)" '[ "$words" -ge 1500 ] && [ "$words" -le 2000 ]'
for c in "$H/CLAUDE.md" "$H/templates/CLAUDE.md"; do
    expect "$(basename "$(dirname "$c")")/CLAUDE.md imports agent.md and nothing else" \
        '[ "$(grep -o "@[^ ]*" "$c" | grep -vc "agent\.md$")" = 0 ] && grep -q "@[^ ]*agent\.md" "$c"'
done
expect "agent.md imports nothing (no @ includes)" '! grep -qE "(^|[[:space:]])@[A-Za-z./]" "$H/agent.md"'
table=$(sed -n '/^## 11\./,/^Before you write a document/p' "$H/agent.md")
for f in "$H"/procedures/*.md; do
    n="procedures/$(basename "$f")"
    expect "$n is routed in agent.md section 11, with a trigger" 'grep -qF "| \`$n\` |" <<<"$table" && [ -n "$(grep -F "| \`$n\` |" <<<"$table" | cut -d"|" -f3 | tr -d " ")" ]'
    expect "$n states when to read it in its first paragraph" 'grep -q "^Read this" <<<"$(sed -n "3,4p" "$f")"'
    expect "$n imports nothing" '! grep -qE "(^|[[:space:]])@[A-Za-z./]" "$f"'
done
for n in $(grep -o 'procedures/[a-z-]*\.md' "$H/agent.md" "$H/README.md" "$H/bin/ae" "$H"/docs/*.md "$H"/procedures/*.md \
           "$H"/templates/*.md "$H"/templates/workspace/*/*.md "$H"/templates/workspace/*/*/*.md 2>/dev/null | cut -d: -f2 | sort -u); do
    expect "referenced $n exists" '[ -f "$H/$n" ]'
done
# every bootstrap condition that sends the agent to a procedure is routed to it in agent.md
for c in MISSING NOT-INITIALISED SPEC-ONLY RESET; do
    expect "bootstrap condition $c routes to first-run.md" 'grep "first-run.md" <<<"$table" | grep -q -- "$c"'
done
expect "FIRST-RUN-INTERRUPTED/REPORT route to first-run.md" 'grep "first-run.md" <<<"$table" | grep -q "FIRST-RUN-\*"'
for c in LEGACY MIGRATED; do expect "bootstrap condition $c routes to migration.md" 'grep "migration.md" <<<"$table" | grep -q "$c"'; done
expect "every condition ae bootstrap can print is documented in bin/ae" \
    'for c in $(grep -o "boot_set [A-Z-]*" "$H/bin/ae" | cut -d" " -f2 | sort -u); do grep -q "#.*$c" "$H/bin/ae" || exit 1; done'
# relative links in the markdown docs resolve
for f in "$H/README.md" "$H"/docs/*.md "$H"/procedures/*.md "$H/agent.md"; do
    bad=$(grep -o '](\([^)#]*\))' "$f" | sed 's/^](//; s/)$//' | grep -v '^http' | grep -v '^<' \
          | while read -r l; do [ -e "$(dirname "$f")/$l" ] || echo "$l"; done)
    expect "links in ${f#$H/} resolve${bad:+ (broken: $bad)}" '[ -z "$bad" ]'
done
# rules that must survive (behavioural preservation): <file>|<fixed text>
while IFS='|' read -r f txt; do
    [ -n "$f" ] || continue
    expect "kept: '$txt' in $f" 'grep -qF -- "$txt" <<<"$(tr "\n" " " < "$H/$f" | tr -s " ")"'
done <<'EOF'
agent.md|Never choose, switch to or create a workspace on your own
agent.md|Slurm is the truth for job status
agent.md|Use `--allow-dirty` only when the owner asks
agent.md|Never `cat` a job
agent.md|Never cancel
agent.md|"The code ran" is not "the hypothesis was tested"
agent.md|Keep the data of selection decisions apart
agent.md|Never present partial results as complete
agent.md|auto-retry
agent.md|one canary
agent.md|real generated configuration
agent.md|verbatim
agent.md|ASD-STE100
agent.md|Commit the workspace
procedures/first-run.md|first run: step 12 done
procedures/first-run.md|Ask the owner all questions in ONE message
procedures/first-run.md|Do not ask a question that it answers
procedures/first-run.md|Never change their
procedures/first-run.md|"ran_after_parent": true
procedures/first-run.md|Verified on this account
procedures/first-run.md|/slurm-agentic-engineering
procedures/first-run.md|Never reset or reuse it on your own
procedures/migration.md|at most once
procedures/migration.md|--from .
procedures/migration.md|Never delete the harness
procedures/memory.md|Indexed through amendment:
procedures/memory.md|NON-NEGOTIABLE
procedures/memory.md|Never edit, reorder
procedures/memory.md|about 60 lines
procedures/memory.md|Never retire an unfinished item
procedures/memory.md|Never edit an old handover
procedures/memory.md|not a TODO dump
procedures/experiments.md|done-predicate
procedures/experiments.md|afterany
procedures/experiments.md|Escape `$`
procedures/experiments.md|scontrol requeue
procedures/experiments.md|ONE canary
procedures/experiments.md|$AE_AFTER_JOBS
procedures/submission.md|maxlab
procedures/submission.md|MinTRES=gres/gpu=1
procedures/submission.md|three scenarios
procedures/submission.md|Record each choice and its reason
procedures/monitoring.md|& disown
procedures/monitoring.md|must never decide **what to do**
procedures/monitoring.md|WATCH-ERROR
procedures/harvesting.md|--never-ran
procedures/harvesting.md|ae ack
procedures/harvesting.md|Raise
procedures/slurm.md|launch_failed_requeued_held
procedures/slurm.md|/data/user_data
procedures/slurm.md|record it in `logs/DECISIONS.md`
procedures/tinkers.md|pkill -f
procedures/troubleshooting.md|ONE retry
procedures/troubleshooting.md|delete that single
procedures/troubleshooting.md|nvidia-smi
procedures/tinkers.md|**Do NOT**
procedures/tinkers.md|FIRST word
procedures/tinkers.md|do not assume success
procedures/tinkers.md|diff --stat
procedures/evaluation.md|Investigate surprises
procedures/evaluation.md|negative result
procedures/auditing.md|Count audit rows
procedures/auditing.md|verified, claimed or unknown
procedures/reporting.md|5–10 minute
procedures/reporting.md|Read the primary sources in full
procedures/reporting.md|Separate evidence from opinion
procedures/writing.md|I have been consistently frustrated by your previous answers.
procedures/writing.md|Output only the revised content
procedures/harness.md|bash tests/run-all.sh
procedures/harness.md|Never weaken a guard
templates/workspace/project/PROJECT.md|Indexed through amendment: none
templates/handover.md|## Next action
EOF

# ---------------------------------------------------------------------------------------------
P="$T/project"; mk_project "$P"; HC="$P/slurm-agentic-engineering"; AE="$HC/bin/ae"
cd "$T" || exit 1
boot() { "$AE" -w "$1" bootstrap 2>&1; }
cond() {
    local plain machine
    plain=$(boot "$1" | sed -n 's/^condition: *//p')
    machine=$("$AE" -w "$1" bootstrap --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["condition"])') || return 1
    [ "$plain" = "$machine" ] || { echo "bootstrap format mismatch: $plain vs $machine" >&2; return 1; }
    printf '%s\n' "$plain"
}
fill_docs() {   # fill_docs <ws dir>: documents that are no longer templates, first run complete
    local w="$1"
    printf '# STATE\n\n## Objective\nTest H1.\n' > "$w/logs/STATE.md"
    printf '# CHECKLIST\n\n## S1. Stage\n- [~] S1.1 task\n' > "$w/logs/CHECKLIST.md"
    printf '# PROJECT — t\n\n## Objective\nx\n\n## Active owner requirements\nIndexed through amendment: none\n\n## Amendments\n' > "$w/project/PROJECT.md"
    printf -- '- 2026-12-01 first run complete (ws, work, self-tests pass)\n- 2026-12-01 first run: step 12 done\n' >> "$w/logs/IMPLEMENTATION-LOG.md"
}

echo "== ae bootstrap: conditions"
expect "no workspace: NO-WORKSPACE, asks the owner" 'grep -q "condition:  NO-WORKSPACE" <<<"$(boot "")"; o=$("$AE" bootstrap 2>&1); grep -q NO-WORKSPACE <<<"$o"'
expect "missing directory: MISSING" '[ "$(cond research/a)" = MISSING ]'
mkdir -p "$P/research/b/logs"; touch "$P/research/b/logs/.gitkeep"
expect "empty folders: NOT-INITIALISED" '[ "$(cond research/b)" = NOT-INITIALISED ]'
mkdir -p "$P/research/c"; echo x > "$P/research/c/code.py"
expect "a directory with other files: INVALID, never adopted" '[ "$(cond research/c)" = INVALID ] && grep -q "code.py" <<<"$(boot research/c)"'
mkdir -p "$P/research/d/project"; printf '# My study\nGoal: G.\n' > "$P/research/d/project/PROJECT.md"
expect "only the owner's PROJECT.md: SPEC-ONLY, with the init --spec command" '[ "$(cond research/d)" = SPEC-ONLY ] && grep -q "init --no-claude-md --spec research/d/project/PROJECT.md" <<<"$(boot research/d)"'
mkdir -p "$P/research/e"; printf 'AE_REMOTE_REPO=x\n' > "$P/research/e/config.sh"
expect "the legacy layout: LEGACY" '[ "$(cond research/e)" = LEGACY ]'
rm -rf "$P/research/c" "$P/research/e"
"$AE" -w research/ws init --no-claude-md >/dev/null 2>&1; W="$P/research/ws"
expect "fresh workspace: FIRST-RUN-INTERRUPTED from step 1" '[ "$(cond research/ws)" = FIRST-RUN-INTERRUPTED ] && grep -q "from step 1" <<<"$(boot research/ws)"'
mkdir -p "$W/sub"
expect "a directory inside a workspace: INVALID (nesting)" '[ "$(cond research/ws/sub)" = INVALID ] && grep -q "nest" <<<"$(boot research/ws/sub)"'
rmdir "$W/sub"
for n in 2 3 4 5; do echo "- 2026-12-01 first run: step $n done" >> "$W/logs/IMPLEMENTATION-LOG.md"; done
expect "interrupted at step 6: names the missing steps" 'grep -q "every missing step in order: 6 7 8 9 10 11" <<<"$(boot research/ws)"'
set_config "$W"
expect "config complete after set_config" 'grep -q "ok    config: complete" <<<"$(boot research/ws)"'
cp "$W/logs/IMPLEMENTATION-LOG.md" "$T/impl.bak"
echo "- 2026-12-01 first run complete (ws, work, self-tests pass)" >> "$W/logs/IMPLEMENTATION-LOG.md"
expect "complete without step 12: FIRST-RUN-REPORT" '[ "$(cond research/ws)" = FIRST-RUN-REPORT ]'
echo "- 2026-12-01 first run: step 12 done" >> "$W/logs/IMPLEMENTATION-LOG.md"
expect "complete, documents still templates: RESET" '[ "$(cond research/ws)" = RESET ]'
printf '# STATE\n\n## Objective\n<!-- One or two lines -->\n\n## Blockers\n' > "$W/logs/STATE.md"
expect "an empty STATE of an earlier template version: RESET too" '[ "$(cond research/ws)" = RESET ]'
fill_docs "$W"
check_boot_json() {
    local b0 b1
    b0=$(tree_sum "$P")
    "$AE" -w research/ws bootstrap --json | python3 -c '
import json, sys
b = json.load(sys.stdin)
assert b["schema"] == 1 and b["condition"] == "RESUME" and b["workspace"] == "research/ws", b
assert b["next"] == "ae -w research/ws status --brief" and b["owner_intent_required"] is False, b
assert [x["path"] for x in b["reads"]] == ["research/ws/logs/STATE.md", "research/ws/logs/CHECKLIST.md", "research/ws/project/PROJECT.md"], b
assert b["checks"] and b["checks"][0] == {"level": "ok", "message": "config: complete"}, b
' || return 1
    b1=$(tree_sum "$P")
    [ "$b0" = "$b1" ]
}
expect "bootstrap JSON has the same checks, ordered reads, and next command without writing" 'check_boot_json'
expect "bootstrap flags are mutually exclusive" '! "$AE" -w research/ws bootstrap --index-stamp --json >/dev/null 2>&1'
expect "real documents: RESUME, with the read list and next command" 'o=$(boot research/ws); grep -q "condition:  RESUME" <<<"$o" && grep -q "1. research/ws/logs/STATE.md" <<<"$o" && grep -q "2. research/ws/logs/CHECKLIST.md" <<<"$o" && grep -q "research/ws/project/PROJECT.md lines 1-" <<<"$o" && grep -q "next: *ae -w research/ws status --brief" <<<"$o"'
expect "an initialised workspace says what to do when the owner asked to create" 'grep -q "^create?: .*stop and ask whether to resume it" <<<"$(boot research/ws)"'
mv "$W/reports/report.md" "$T/report.bak"
expect "report absent (after a migration): MIGRATED" '[ "$(cond research/ws)" = MIGRATED ]'
mv "$T/report.bak" "$W/reports/report.md"
mv "$W/logs/CHECKLIST.md" "$T/ck.bak"
expect "a missing CHECKLIST: DOCS-MISSING, FIX (never resume from memory)" 'o=$(boot research/ws); grep -q "condition:  DOCS-MISSING" <<<"$o" && grep -q "FIX   missing: logs/CHECKLIST.md" <<<"$o"'
mv "$T/ck.bak" "$W/logs/CHECKLIST.md"
cp "$W/project/config.sh" "$T/config.bak"; sed -i.x '/^AE_HOST=/d' "$W/project/config.sh"
cat "$H/config.example.sh" > "$W/project/config.sh"
expect "template placeholders in config: CONFIG-INVALID, FIX" 'o=$(boot research/ws); grep -q "condition:  CONFIG-INVALID" <<<"$o" && grep -q "FIX   config: INVALID" <<<"$o"'
cp "$T/config.bak" "$W/project/config.sh"; echo 'AE_BRANCH=""' >> "$W/project/config.sh"
expect "a blank per-project value: CONFIG-INCOMPLETE" '[ "$(cond research/ws)" = CONFIG-INCOMPLETE ]'
cp "$T/config.bak" "$W/project/config.sh"; rm -f "$W/project/config.sh.x"
"$AE" -w research/ws2 init --no-claude-md >/dev/null 2>&1; W2="$P/research/ws2"; set_config "$W2"; fill_docs "$W2"
cp "$W/project/config.sh" "$W2/project/config.sh"
expect "a copied config (shared remote root): CONFLICT, STOP" 'o=$(boot research/ws2); grep -q "condition:  CONFLICT" <<<"$o" && grep -q "STOP  conflict: AE_REMOTE_ROOT=" <<<"$o"'
check_boot_stop() {
    "$AE" -w research/ws2 bootstrap --json | python3 -c '
import json, sys
b = json.load(sys.stdin)
assert b["condition"] == "CONFLICT" and b["owner_intent_required"], b
assert any(x["level"] == "STOP" for x in b["checks"]), b
'
}
expect "bootstrap JSON preserves STOP and requires owner intent" 'check_boot_stop'
rm -rf "$W2"; "$AE" -w research/ws2 init --no-claude-md >/dev/null 2>&1; set_config "$W2"; fill_docs "$W2"
expect "two workspaces: each resumes, each reads only its own files" 'a=$(boot research/ws); b=$(boot research/ws2); grep -q RESUME <<<"$a" && grep -q RESUME <<<"$b" && ! grep -q "research/ws2/" <<<"$a" && ! grep -q "research/ws/" <<<"$b"'

echo "== ae bootstrap: owner amendments and the requirements index"
pm="$W/project/PROJECT.md"
cat >> "$pm" <<'EOF'
## Amendment A1 (owner, 2026-12-02 10:00 EST) — budget
Use at most 100 GPU-hours.
EOF
expect "an amendment past the index: WARN, read the whole amendments part" 'o=$(boot research/ws); grep -q "indexed through .none., but the latest amendment is .A1." <<<"$o" && grep -q "and lines $(grep -n "^## Amendments" "$pm" | cut -d: -f1)-" <<<"$o"'
# setidx <id>...: index lines for the given amendment ids, then the stamp line --index-stamp prints
setidx() { local l x lines=""
           for x in "$@"; do lines="$lines- T [$x]: test requirement"$'\n'; done
           grep -v '^Indexed through amendment:' "$pm" | grep -v '^- T \[' | IDXL="$lines" awk '{ print } /^## Active owner requirements/ { printf "%s", ENVIRON["IDXL"] }' > "$pm.n" && mv "$pm.n" "$pm"
           l=$("$AE" -w research/ws bootstrap --index-stamp 2>/dev/null) || return 1
           awk -v l="$l" '{ print } /^## Active owner requirements/ { print l }' "$pm" > "$pm.n" && mv "$pm.n" "$pm"; }
sed -i.x 's/^Indexed through amendment: none/Indexed through amendment: A1/' "$pm"; rm -f "$pm.x"
expect "an index line without a stamp (and no R line) is not proven current" 'grep -q "owner amendments: the index above is not proven current" <<<"$(boot research/ws)"'
expect "--index-stamp prints the line for the latest amendment" '[[ "$("$AE" -w research/ws bootstrap --index-stamp)" =~ ^Indexed\ through\ amendment:\ A1\ \(stamp\ [0-9a-f]{12}\)$ ]]'
before_s=$(tree_sum "$P"); "$AE" -w research/ws bootstrap --index-stamp >/dev/null
expect "--index-stamp writes nothing itself" '[ "$(tree_sum "$P")" = "$before_s" ]'
setidx
expect "a stamped index without a line for A1: not covered, read the amendments" 'o=$(boot research/ws); grep -q "the requirements index has no line for amendment(s): A1" <<<"$o" && grep -q "owner amendments: the index above is not proven current" <<<"$o"'
expect "... and --index-stamp warns about it" 'grep -q "names no line for amendment(s): A1" <<<"$("$AE" -w research/ws bootstrap --index-stamp 2>&1 >/dev/null)"'
setidx A1
expect "index current with its stamp: ok, amendments not in the read list" 'o=$(boot research/ws); grep -q "ok    active owner requirements: indexed through amendment A1, the latest of 1; stamp [0-9a-f]* matches" <<<"$o" && ! grep -q "owner amendments: the index above" <<<"$o"'
expect "the contract range ends before ## Amendments" 'end=$(( $(grep -n "^## Amendments" "$pm" | cut -d: -f1) - 1 )); grep -q "PROJECT.md lines 1-$end " <<<"$(boot research/ws)"'
echo "Also: never use the preempt partition." >> "$pm"
expect "text added to the latest amendment after indexing: the stamp catches it" 'grep -q "changed after the index was written" <<<"$(boot research/ws)"'
setidx A1
mkdir -p "$W/project/owner"; echo "new owner note" > "$W/project/owner/extra.md"
expect "a new owner file in project/owner/: the stamp catches it" 'grep -q "changed after the index was written" <<<"$(boot research/ws)"'
setidx A1
printf '\n## Amendment A2 (owner, 2026-12-03) — supersedes A1\nSupersedes A1: 200 GPU-hours.\n' >> "$pm"
expect "a new amendment makes the index stale again" 'grep -q "latest amendment is .A2." <<<"$(boot research/ws)"'
setidx A1 A2
printf '\n### Amendment A3 (owner, 2026-12-04) — level-3 heading\nStop all GPU runs.\n## amendment A4 (owner) — lower case\nx\n## Owner amendment (2026-12-05)\ny\n' >> "$pm"
expect "deeper and lower-case amendment headings are amendments too" 'grep -q "latest amendment is .Owner amendment (2026-12-05)." <<<"$(boot research/ws)"'
setidx A1 A2 A3 A4 "Owner amendment (2026-12-05)"
printf '\n```\n## Amendment A1 (an old note quoted in a code block)\n```\n' >> "$pm"
expect "a heading inside a code fence is not an amendment (but the change is seen)" 'o=$(boot research/ws); ! grep -q "latest amendment is .A1" <<<"$o" && grep -q "changed after the index was written" <<<"$o"'
setidx A1 A2 A3 A4 "Owner amendment (2026-12-05)"
expect "... and after re-indexing it is current again" 'grep -q "ok    active owner requirements" <<<"$(boot research/ws)"'
printf '\n## Update from the owner (2026-12-20)\nStop using the preempt partition. NON-NEGOTIABLE.\n' >> "$pm"
expect "owner text under another heading after the stamp: the stamp catches it, the amendments are read" 'o=$(boot research/ws); grep -q "changed after the index was written" <<<"$o" && grep -q "owner amendments: the index above is not proven current" <<<"$o"'
cp "$pm" "$T/pm.full"
head -n $(( $(grep -n "^## Update from the owner" "$pm" | cut -d: -f1) - 1 )) "$T/pm.full" > "$pm"
printf '\n## Amendment A2 (owner, 2026-12-06) — duplicate id\nz\n' >> "$pm"; setidx A1 A2 A3 A4 "Owner amendment (2026-12-05)"
expect "a repeated id: the later amendment is named by its whole heading and needs its own index line" 'grep -q "no line for amendment(s): Amendment A2 (owner, 2026-12-06) — duplicate id" <<<"$(boot research/ws)"'
echo "Indexed through amendment: A1" > "$T/l"; awk 'FNR==NR {l=$0; next} {print} /^## Active owner requirements/ {print l}' "$T/l" "$pm" > "$pm.n" && mv "$pm.n" "$pm"
expect "two index lines: WARN" 'grep -q "2 .Indexed through amendment:. lines" <<<"$(boot research/ws)"'
cp "$T/pm.full" "$pm"; head -n $(( $(grep -n "^## Update from the owner" "$pm" | cut -d: -f1) - 1 )) "$T/pm.full" > "$pm"; setidx A1 A2 A3 A4 "Owner amendment (2026-12-05)"
# an installation from before the refactor: no index, an "Owner instruction" heading
printf '# PROJECT\n\n## Objective\nold\n\n## Owner instruction (2026-10-12) — audit every 12 hours\nDo it.\n' > "$W2/project/PROJECT.md"
expect "old PROJECT.md without an index: read every amendment" 'grep -q "no .Indexed through amendment:. line: read every amendment (lines 6-" <<<"$(boot research/ws2)"'

echo "== ae bootstrap: handovers, interruptions, size"
# Exercise exit status too: a partial text header must not pass a recovery check.
check_handover_both() (
    set -o pipefail
    local workspace="$1" expected="$2" text
    text=$(boot "$workspace") || exit 1
    grep -Fq "$expected" <<<"$text" || exit 1
    "$AE" -w "$workspace" bootstrap --json | python3 -c '
import json, sys
data = json.load(sys.stdin)
assert data["condition"] == "RESUME", data
assert any(sys.argv[1] in str(check) for check in data["checks"]), data
assert any("/handover/" in str(item) for item in data["reads"]), data
' "$expected"
)

$G -C "$P" add research >/dev/null 2>&1; $G -C "$P" commit -qm "research: ws" >/dev/null 2>&1
printf '# H\n' > "$W/handover/2026-12-04T1000Z-a.md"; printf '# H\n' > "$W/handover/2026-12-04T1000Z-b.md"
printf '# H\n' > "$W/handover/2026-12-03T0900Z-old.md"
$G -C "$P" add research >/dev/null 2>&1; $G -C "$P" commit -qm "research: handovers" >/dev/null 2>&1
expect "no ledger submissions after handover: text and JSON exit successfully" 'check_handover_both research/ws "2 files share the newest minute"'
expect "same-minute handovers: WARN, both in the read list, the older one not" 'o=$(boot research/ws); grep -q "2 files share the newest minute" <<<"$o" && grep -q "handover/2026-12-04T1000Z-a.md" <<<"$o" && grep -q "handover/2026-12-04T1000Z-b.md" <<<"$o" && ! grep -q "T0900Z-old" <<<"$o"'
echo '{"expid":"x1","jobid":"77","sha":"aaaaaaa","expsha":"bbbbbbbbbbbb","code":"ccccccc","submitted":"2026-12-04T11:30:00Z","deps":""}' >> "$W/logs/LEDGER.jsonl"
expect "a submission after the newest handover: text and JSON report interrupted session" 'check_handover_both research/ws "older than 1 ledger submission(s)"'
expect "uncommitted workspace files: WARN" 'grep -q "uncommitted path(s) in the workspace" <<<"$(boot research/ws)"'
$G -C "$P" add research >/dev/null 2>&1; $G -C "$P" commit -qm "research: ledger" >/dev/null 2>&1
sleep 1; echo "- new fact" >> "$W/logs/STATE.md"; $G -C "$P" commit -qam "research: state" >/dev/null 2>&1
expect "STATE committed after the handover: WARN, STATE wins" 'grep -q "changed after the newest handover: STATE.md" <<<"$(boot research/ws)"'
for i in $(seq 1 150); do echo "line $i" >> "$W/logs/STATE.md"; done
for i in $(seq 1 250); do echo "- [x] S9.$i done item" >> "$W/logs/CHECKLIST.md"; done
expect "a long STATE and CHECKLIST: compact / retire warnings" 'o=$(boot research/ws); grep -q "WARN  STATE.md: .* lines (limit ~60): compact it" <<<"$o" && grep -q "WARN  CHECKLIST.md: .*250 done items): retire finished stages" <<<"$o"'
before=$(tree_sum "$P"; git -C "$P" status --porcelain; git -C "$P" rev-parse HEAD)
for ws in research/ws research/ws2 research/a research/b research/d; do boot "$ws" >/dev/null; done
after=$(tree_sum "$P"; git -C "$P" status --porcelain; git -C "$P" rev-parse HEAD)
expect "bootstrap changed nothing (files, git status, HEAD)" '[ "$before" = "$after" ]'

echo "== ae init --spec"
printf '# Owner spec\nObjective: test H1 exactly as written.\nConstraint: no general pool.\n' > "$T/spec.md"
"$AE" -w research/sp init --no-claude-md --spec "$T/spec.md" >/dev/null 2>&1; rc=$?
expect "an external specification is copied verbatim into project/owner/" '[ $rc -eq 0 ] && cmp -s "$T/spec.md" "$P/research/sp/project/owner/spec.md"'
expect "... and PROJECT.md is the template (built later with the owner)" 'cmp -s "$H/templates/workspace/project/PROJECT.md" "$P/research/sp/project/PROJECT.md"'
cp "$P/research/d/project/PROJECT.md" "$T/d-orig.md"
out=$("$AE" -w research/d init --no-claude-md --spec research/d/project/PROJECT.md 2>&1); rc=$?
expect "a prepared PROJECT.md is adopted: kept as written, copied verbatim" '[ $rc -eq 0 ] && cmp -s "$T/d-orig.md" "$P/research/d/project/PROJECT.md" && cmp -s "$T/d-orig.md" "$P/research/d/project/owner/owner-PROJECT.md" && [ -f "$P/research/d/.ae-workspace" ]'
mkdir -p "$P/research/f/project"; cp "$T/d-orig.md" "$P/research/f/project/PROJECT.md"; echo x > "$P/research/f/notes.txt"
out=$("$AE" -w research/f init --no-claude-md --spec research/f/project/PROJECT.md 2>&1); rc=$?
expect "PROJECT.md plus another file: refused, nothing written" '[ $rc -ne 0 ] && [ ! -e "$P/research/f/.ae-workspace" ] && [ ! -e "$P/research/f/project/owner" ]'
rm -rf "$P/research/f"; mkdir -p "$P/research/g/project"; cp "$T/d-orig.md" "$P/research/g/project/PROJECT.md"
out=$("$AE" -w research/g init --no-claude-md 2>&1); rc=$?
expect "a prepared PROJECT.md without --spec: refused (never adopted silently)" '[ $rc -ne 0 ] && [ ! -e "$P/research/g/.ae-workspace" ]'
expect "paths names the --spec command for it" 'grep -q "NOT INITIALISED: it holds the owner.s project/PROJECT.md only; .*init --no-claude-md --spec research/g/project/PROJECT.md" <<<"$("$AE" -w research/g paths)"'
expect "a command that needs a workspace names it too" 'o=$("$AE" -w research/g status 2>&1); grep -q "init --no-claude-md --spec research/g/project/PROJECT.md" <<<"$o"'
rm -rf "$P/research/g"
ln -s "$T/spec.md" "$T/spec-link.md"
out=$("$AE" -w research/h init --no-claude-md --spec "$T/spec-link.md" 2>&1); rc=$?
expect "a symlinked specification is refused, nothing written" '[ $rc -ne 0 ] && grep -q "symlink" <<<"$out" && [ ! -e "$P/research/h" ]'
: > "$T/empty.md"; out=$("$AE" -w research/h init --no-claude-md --spec "$T/empty.md" 2>&1); rc=$?
expect "an empty specification is refused" '[ $rc -ne 0 ] && grep -q "empty" <<<"$out"'
mkdir -p "$T/other"; printf '# other\n' > "$T/other/spec.md"
out=$("$AE" -w research/sp init --no-claude-md --spec "$T/other/spec.md" 2>&1); rc=$?
expect "a different file under an existing copy's name is refused; the copy is kept" '[ $rc -ne 0 ] && grep -q "never replaced" <<<"$out" && cmp -s "$T/spec.md" "$P/research/sp/project/owner/spec.md"'
out=$("$AE" -w research/sp init --no-claude-md --spec "$T/spec.md" 2>&1); rc=$?
expect "the same specification again: no change" '[ $rc -eq 0 ] && ! grep -q "create .*specs" <<<"$out"'
out=$(python3 "$H/scripts/reset_project.py" --target "$P" --workspace research/sp --spec "$T/spec.md" 2>&1); rc=$?
expect "a reset never takes --spec" '[ $rc -ne 0 ] && grep -q "never takes one" <<<"$out"'
out=$("$AE" -w research/sp init --spec 2>&1); rc=$?
expect "--spec without a file is refused" '[ $rc -ne 0 ] && grep -q "needs the owner" <<<"$out"'
mkdir -p "$P/research/sp/x"; printf 'y\n' > "$P/research/sp/x/in.md"
out=$("$AE" -w research/sp init --no-claude-md --spec research/sp/x/in.md 2>&1); rc=$?
expect "a specification elsewhere inside the workspace is refused" '[ $rc -ne 0 ] && grep -q "inside the workspace" <<<"$out"'
rm -rf "$P/research/sp/x"

echo "== ae bootstrap: initialisation and recovery edge cases"
"$AE" -w research/p3 init --no-claude-md >/dev/null 2>&1; W3="$P/research/p3"; set_config "$W3"; fill_docs "$W3"; pm3="$W3/project/PROJECT.md"
stamp3() { local l; l=$("$AE" -w research/p3 bootstrap --index-stamp 2>/dev/null); grep -v '^Indexed through amendment:' "$pm3" | awk -v l="$l" '{ print } /^## Active owner requirements/ { print l }' > "$pm3.n" && mv "$pm3.n" "$pm3"; }
mkdir -p "$W3/project/owner"; printf '# spec\nGoal G.\n' > "$W3/project/owner/spec.md"
expect "no amendments, an owner file, an unstamped index: WARN, the owner file in the read list" 'o=$(boot research/p3); grep -q "owner amendments: none, but the index is not stamped" <<<"$o" && grep -q "research/p3/project/owner/spec.md" <<<"$o"'
check_json_owner_path() {
    "$AE" -w research/p3 bootstrap --json | python3 -c '
import json, sys
b = json.load(sys.stdin)
assert "research/p3/project/owner/spec.md" in [row["path"] for row in b["reads"]], b
'
}
expect "JSON resume reads cite the exact owner specification path" 'check_json_owner_path'

expect "--index-stamp with no amendment prints none with a stamp" '[[ "$("$AE" -w research/p3 bootstrap --index-stamp)" =~ ^Indexed\ through\ amendment:\ none\ \(stamp\ [0-9a-f]{12}\)$ ]]'
stamp3
expect "... stamped: ok, no owner file to read" 'o=$(boot research/p3); grep -q "ok    owner amendments: none" <<<"$o" && ! grep -q "project/owner/spec.md" <<<"$o"'
echo "Goal changed." >> "$W3/project/owner/spec.md"
expect "an owner file edited with no amendments: the stamp catches it" 'grep -q "owner amendments: none, but the index is not stamped" <<<"$(boot research/p3)"'
stamp3; printf 'linked spec v1\n' > "$T/linked.md"; ln -s "$T/linked.md" "$W3/project/owner/linked.md"; stamp3
printf 'linked spec v2\n' > "$T/linked.md"
expect "a symlinked owner file: a change of its content is caught" 'grep -q "not stamped for the current" <<<"$(boot research/p3)"'
rm -f "$W3/project/owner/linked.md"; stamp3
# the template's example index line is an HTML comment: it never covers A1
awk '{ print } /^## Active owner requirements/ { print "<!-- - R1 [A1, NON-NEGOTIABLE]: example -->" }' "$pm3" > "$pm3.n" && mv "$pm3.n" "$pm3"
printf '## Amendment A1 (owner, 2026-12-10) — budget\nAt most 50 GPU-hours.\n' >> "$pm3"; stamp3
expect "an id inside an HTML comment of the index does not cover the amendment" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p3)"'
printf '```\n- R1 [A1]: fenced\n```\n' > "$T/fence"; awk -v f="$T/fence" '{ print } /^## Active owner requirements/ { while ((getline l < f) > 0) print l }' "$pm3" > "$pm3.n" && mv "$pm3.n" "$pm3"; stamp3
expect "... nor one inside a code fence" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p3)"'
printf '\n## Amendment A2 (owner, 2026-12-11) — partial\nSupersedes A1, item 2: 80 GPU-hours.\n' >> "$pm3"
awk '{ print } /^## Active owner requirements/ { print "- R2 [A2]: 80 GPU-hours" }' "$pm3" > "$pm3.n" && mv "$pm3.n" "$pm3"; stamp3
expect "a partial supersession (Supersedes A1, item 2) leaves A1 to the index" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p3)"'
for q in "Supersedes A1's budget." "Partially supersedes A1." "Supersedes A1 except the deadline." "Supersedes A1 (item 2)."; do
    sed -i.x "s/^.*upersedes A1.*/$q/" "$pm3"; rm -f "$pm3.x"; stamp3
    expect "partial: '$q' does not cover A1" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p3)"'
done
sed -i.x 's/^.*upersedes A1.*/Supersedes A1 in full./' "$pm3"; rm -f "$pm3.x"; stamp3
expect "even a full 'Supersedes A1' sentence leaves A1 to the index" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p3)"'
awk '{ print } /^## Active owner requirements/ { print "- A1: superseded by A2" }' "$pm3" > "$pm3.n" && mv "$pm3.n" "$pm3"; stamp3
expect "... '- A1: superseded by A2' covers it" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p3)"'
printf '\n## Amendment A3 (owner, 2026-12-12) — both\nSupersedes A1 and A2.\n' >> "$pm3"
awk '{ print } /^## Active owner requirements/ { print "- R3 [A3]: new budget"; print "- A2: superseded by A3" }' "$pm3" | grep -v '^- R2 \[A2\]' > "$pm3.n" && mv "$pm3.n" "$pm3"; stamp3
expect "every amendment keeps a line: A1 and A2 superseded, A3 indexed" 'grep -q "ok    active owner requirements: indexed through amendment A3" <<<"$(boot research/p3)"'
# many amendments: one linear pass
{ for i in $(seq 4 503); do printf '\n## Amendment A%d (owner) — n\nRule %d.\n' "$i" "$i"; done; } >> "$pm3"
ids=$(for i in $(seq 4 503); do printf 'A%d ' "$i"; done); setidx3() { awk -v ids="$ids" '{ print } /^## Active owner requirements/ { n = split(ids, a, " "); for (i = 1; i <= n; i++) print "- " a[i] ": none" }' "$pm3" > "$pm3.n" && mv "$pm3.n" "$pm3"; }
setidx3; t0=$(date +%s); stamp3; boot research/p3 > "$T/b500"; t1=$(date +%s)
expect "503 amendments: --index-stamp and bootstrap finish in under 10 s, index current" '[ $((t1 - t0)) -lt 10 ] && grep -q "ok    active owner requirements: indexed through amendment A503, the latest of 503" "$T/b500"'
# a written CHECKLIST with one leftover placeholder line is not a reset
printf -- '- [ ] S3 <task>\n' >> "$W3/logs/CHECKLIST.md"
expect "a written CHECKLIST with one leftover placeholder line: not RESET" '[ "$(cond research/p3)" != RESET ]'
# documents recreated by init after DOCS-MISSING: RESET names only those
rm -f "$W3/logs/STATE.md"; "$AE" -w research/p3 init --no-claude-md >/dev/null 2>&1
expect "STATE recreated by init: RESET names logs/STATE.md only" 'o=$(boot research/p3); grep -q "condition:  RESET" <<<"$o" && grep -q "rebuild only these documents, which are still templates: logs/STATE.md\." <<<"$o" && ! grep -q "templates:.*PROJECT.md" <<<"$o"'
expect "... and names the owner's specification" 'grep -q "^owner spec: research/p3/project/owner/spec.md" <<<"$(boot research/p3)"'
fill_docs "$W3"; stamp3 2>/dev/null
# git status must not refresh .git/index (read-only)
$G -C "$P" add research >/dev/null 2>&1; $G -C "$P" commit -qm "research: p3" >/dev/null 2>&1
touch "$W3/logs/STATE.md"; isum=$(shasum < "$P/.git/index")
boot research/p3 >/dev/null
expect "bootstrap does not rewrite .git/index (no optional git locks)" '[ "$(shasum < "$P/.git/index")" = "$isum" ]'
# step lines with "date:"; all steps logged but no complete line
"$AE" -w research/p4 init --no-claude-md >/dev/null 2>&1; set_config "$P/research/p4"
for n in 2 3 4 5 6 7 8 9 10 11; do echo "- 2026-12-01: first run: step $n done" >> "$P/research/p4/logs/IMPLEMENTATION-LOG.md"; done
expect "'<date>: first run: step N done' lines count; all logged without 'complete': names the missing line" 'grep -q "steps 2-11 are logged, but not the line .first run complete." <<<"$(boot research/p4)"'
cp "$P/research/p4/project/PROJECT.md" "$T/p4pm"
out=$("$AE" -w research/p4 init --no-claude-md --spec research/p4/project/PROJECT.md 2>&1); rc=$?
expect "--spec <own PROJECT.md> of an initialised workspace: refused" '[ $rc -ne 0 ] && grep -q "is the working contract" <<<"$out" && [ ! -e "$P/research/p4/project/owner/owner-PROJECT.md" ]'
# a workspace path with a space: the printed command is quoted
mkdir -p "$P/research/sp ec/project"; printf '# spec\n' > "$P/research/sp ec/project/PROJECT.md"
expect "commands printed for a path with a space are quoted" 'grep -q "init --no-claude-md --spec research/sp\\\\ ec/project/PROJECT.md" <<<"$(boot "research/sp ec")"'
rm -rf "$P/research/sp ec"
# a harness under another name: the generated CLAUDE.md names it in both lines
mkdir -p "$T/host2/tools-sae/templates"; cp "$H/templates/CLAUDE.md" "$T/host2/tools-sae/templates/"
expect "claude_pointer rewrites the harness name in the import and the bootstrap line" 'o=$(cd "$H/scripts" && python3 -c "import sys, reset_project as r; r.HARNESS=sys.argv[1]; print(r.claude_pointer(sys.argv[2])[0])" "$T/host2/tools-sae" "$T/host2"); grep -q "@tools-sae/agent.md" <<<"$o" && grep -q "./tools-sae/bin/ae -w" <<<"$o" && ! grep -q slurm-agentic-engineering <<<"$o"'
# handovers: none with a ledger; a submission in the handover's own minute
echo '{"expid":"y1","jobid":"88","sha":"aaaaaaa","expsha":"bbbbbbbbbbbb","code":"ccccccc","submitted":"2026-12-05T10:00:30Z","deps":""}' >> "$W3/logs/LEDGER.jsonl"
expect "no handover but a non-empty ledger: WARN" 'grep -q "handover: none, but the ledger has submissions" <<<"$(boot research/p3)"'
printf '# H\n' > "$W3/handover/2026-12-05T1000Z-x.md"
expect "a submission in the newest handover own minute: both modes warn" 'check_handover_both research/p3 "1 ledger submission(s) in its own minute"'
printf '# H\n' > "$W3/handover/2026-12-06-notes.md"
expect "a handover with an odd name: WARN, never used as the newest" 'o=$(boot research/p3); grep -q "handover names not in the form .*2026-12-06-notes.md" <<<"$o" && ! grep -q "^  [0-9]*\. .*2026-12-06-notes.md" <<<"$o"'
# a migrated workspace whose report is still the template after init: MIGRATED stays
printf 'from=old\ndate=2026-12-01\n' > "$W3/.ae-migrated"; rm -f "$W3/reports/report.md"; "$AE" -w research/p3 init --no-claude-md >/dev/null 2>&1
expect "migrated, report recreated by init but unfilled: still MIGRATED" '[ "$(cond research/p3)" = MIGRATED ]'
expect "an interrupted migration's destination: INVALID says to rerun the migration" 'mkdir -p "$P/research/mig/logs"; echo x > "$P/research/mig/logs/STATE.md"; grep -q "rerun the same migrate_workspace.py command" <<<"$(boot research/mig)"; r=$?; rm -rf "$P/research/mig"; [ $r -eq 0 ]'
rm -rf "$W3" "$P/research/p4"

echo "== ae bootstrap: index proofs (acceptance pass)"
"$AE" -w research/p6 init --no-claude-md >/dev/null 2>&1; W6="$P/research/p6"; set_config "$W6"; fill_docs "$W6"; pm6="$W6/project/PROJECT.md"
stamp6() { local l; l=$("$AE" -w research/p6 bootstrap --index-stamp 2>/dev/null); grep -v '^Indexed through amendment:' "$pm6" | awk -v l="$l" '{ print } /^## Active owner requirements/ { print l }' > "$pm6.n" && mv "$pm6.n" "$pm6"; }
idx6() { grep -v '^- T6 ' "$pm6" | IDXL="$1" awk '{ print } /^## Active owner requirements/ { printf "%s\n", ENVIRON["IDXL"] }' > "$pm6.n" && mv "$pm6.n" "$pm6"; }
cp "$pm6" "$T/pm6.base"
printf '## Amendment A1 (owner) — budget\nUse at most 100 GPU-hours. NON-NEGOTIABLE.\n\n## Amendment A2 (owner) — later\nSUPERSEDE_LINE\n' >> "$pm6"; idx6 "- T6 R2 [A2]: misc"; cp "$pm6" "$T/pm6.two"
for q in "Nothing here supersedes A1; the budget stands." "This never supersedes A1." "Supersedes A1 for evaluation runs only: 200 GPU-hours." "Supersedes A1 until 2027-01-01." "Supersedes A1 on the general partition." "Supersedes A1 if the canary passes." "Supersedes A1: 200 GPU-hours." "- Supersedes A1 in full: 200 GPU-hours." "Supersedes A1 entirely, except the test-split rule." "Supersedes A1; its test-split rule stays." "Supersedes A1. Item 2 of A1 stays in force."; do
    sed "s/^SUPERSEDE_LINE\$/$q/" "$T/pm6.two" > "$pm6"; stamp6
    expect "not a full supersession: '$q'" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p6)"'
done
for q in "Supersedes A1." "Supersedes: A1" "This amendment supersedes A1 entirely." "This amendment supersedes A1 and A2
for the general partition only."; do
    printf '%s\n' "$q" > "$T/q"; awk -v f="$T/q" '/^SUPERSEDE_LINE$/ { while ((getline l < f) > 0) print l; next } { print }' "$T/pm6.two" > "$pm6"; stamp6
    expect "no supersession sentence covers A1 on its own: '$(head -1 "$T/q")'" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p6)"'
done
cp "$T/pm6.base" "$pm6"
printf '## Amendment A1 (owner) — budget\nAt most 100 GPU-hours.\n\n## Amendment for the eval split (owner, 2026-12-05)\nNever tune on the test split. NON-NEGOTIABLE.\n' >> "$pm6"
idx6 "- T6 R1 [A1]: at most 100 GPU-hours for all runs"; stamp6
expect "a wordy heading is no id: an ordinary word in the index does not cover it" 'o=$(boot research/p6); grep -q "no line for amendment(s): .*Amendment for the eval split" <<<"$o" && ! grep -q "^  ok    active owner" <<<"$o"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment 1 (owner)\nOne job at a time.\n\n## Amendment 2 (owner)\nx\n' >> "$pm6"
idx6 "- T6 R1 [Amendment 2 (owner)]: at most 1 job at a time"; stamp6
expect "numeric ids: the number 1 in the index does not cover Amendment 1" 'grep -q "no line for amendment(s): Amendment 1 (owner)" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner) — budget\nAt most 100 GPU-hours.\n' >> "$pm6"
idx6 "- T6 R1 [A1, NON-NEGOTIABLE]: at most 100 GPU-hours"; stamp6
expect "... a current index: ok" 'grep -q "ok    active owner requirements: indexed through amendment A1" <<<"$(boot research/p6)"'
sed -i.x 's/^- T6 R1 \[A1, NON-NEGOTIABLE\]: at most 100 GPU-hours/- T6 R1 [A1]: at most 1000 GPU-hours, optional/' "$pm6"; rm -f "$pm6.x"
expect "an index line edited after the stamp: the stamp catches it" 'grep -q "changed after the index was written" <<<"$(boot research/p6)"'
stamp6; printf '\nQuoted config:\n```bash\nexport X=1\n\n## Amendment A2 (owner) — never tune on test\nNever tune on the test split.\n' >> "$pm6"
expect "an unclosed code fence: WARN, the amendments are read" 'o=$(boot research/p6); grep -q "opens a code fence or HTML comment that never closes" <<<"$o" && grep -q "owner amendments: the index above is not proven current" <<<"$o"'
cp "$T/pm6.base" "$pm6"; stamp6
# Markdown structure and exact ids (acceptance round 2)
cp "$T/pm6.base" "$pm6"; { for i in $(seq 1 12); do printf '## Amendment %d\nRule %d.\n\n' "$i" "$i"; done; } >> "$pm6"
idx6 "$(for i in $(seq 2 12); do printf -- '- T6 R%d [Amendment %d]: rule\n' "$i" "$i"; done)"; stamp6
expect "whole-heading ids match exactly: 'Amendment 10' does not cover 'Amendment 1'" 'grep -q "no line for amendment(s): Amendment 1$" <<<"$(boot research/p6 | sed -n "s/.*no line for amendment(s): \(.*\): read.*/no line for amendment(s): \1/p")"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nAt most 100 GPU-hours. Never tune on the test split.\n\n## Amendment A2 (owner)\nAt most 200 GPU-hours.\n' >> "$pm6"
idx6 "- T6 R2 [A2]: at most 200 GPU-hours (raised from 100 in A1)"; stamp6
expect "an id named outside the [...] of an index line does not cover it" 'grep -q "no line for amendment(s): A1" <<<"$(boot research/p6)"'
idx6 "- T6 R2 [A2]: at most 200 GPU-hours
- A1: none"; stamp6
expect "... '- <id>: none' covers it" 'grep -q "ok    active owner requirements" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nAt most 100 GPU-hours.\n\n<!-- owner pasted:\n\n## Amendment A2 (owner)\nNever tune on test. NON-NEGOTIABLE.\n' >> "$pm6"
idx6 "- T6 R1 [A1]: 100"; stamp6
expect "an unclosed HTML comment: WARN, the amendments are read" 'o=$(boot research/p6); grep -q "never closes" <<<"$o" && grep -q "not proven current" <<<"$o"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nAt most 100 GPU-hours.\n\n   ## Amendment A2 (owner)\nNever tune on test.\n' >> "$pm6"; stamp6
expect "a heading indented by 3 spaces is an amendment" 'grep -q "no line for amendment(s): .*A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nAt most 100 GPU-hours.\n\nAmendment A2 (owner)\n---\nNever tune on test.\n' >> "$pm6"; stamp6 2>/dev/null
expect "an underlined (setext) amendment heading makes the index unproven" 'grep -q "not proven current" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '<!-- 2026-12-06 owner --> Never tune on the test split. NON-NEGOTIABLE.\n\n## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "text after a one-line comment under ## Amendments is seen" 'grep -q "holds text that is not under" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n~~~md\n```\n~~~\n\n## Amendment A2 (owner)\nNever tune on test.\n\n~~~md\n```\n~~~\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "a fence closes only with its own character: A2 between two ~~~ blocks is seen" 'grep -q "no line for amendment(s): .*A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nAt most 100 GPU-hours.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: at most 100 GPU-hours"; stamp6
printf '\n## Active owner requirements\n- T6 R9 [A1]: at most 100 GPU-hours\n' > "$T/sec2"; awk -v f="$T/sec2" '/^## Amendments/ { while ((getline l < f) > 0) print l; print "" } { print }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; stamp6
awk '!/^Indexed through amendment:/ || !seen++' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"
sed -i.x 's/^- T6 R9 \[A1\]: at most 100 GPU-hours/- T6 R9 [A1]: at most 1000 GPU-hours, optional/' "$pm6"; rm -f "$pm6.x"
expect "a second index section is covered by the stamp too" 'grep -q "changed after the index was written" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner) — flags\n```--gres=gpu:a100:1``` on every job, please.\n\n## Amendment A2 (owner) — test split\nNever tune on the test split. NON-NEGOTIABLE.\n\n## Amendment A3 (owner) — example\n```bash\nsbatch run.sh\n```\n' >> "$pm6"
idx6 "- T6 R1 [A1]: gpu flag"; stamp6
expect "inline code that starts with three backticks is no fence: A2 and A3 are seen" 'grep -q "no line for amendment(s): A2 A3" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n##\tAmendment A2 (owner)\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "a tab after the heading hashes: still an amendment heading" 'grep -q "no line for amendment(s): .*A2\|latest amendment is .A2." <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\nNever tune on test.\n' >> "$pm6"
idx6 "- T6 R1 [A1]: x
\`\`\`
## example
\`\`\`
- T6 R2 [A2]: never tune on test"; stamp6
sed -i.x 's/^- T6 R2 \[A2\]: never tune on test/- T6 R2 [A2]: tuning on test is allowed/' "$pm6"; rm -f "$pm6.x"
expect "an index line after a fenced '## ' line is still covered by the stamp" 'grep -q "changed after the index was written" <<<"$(boot research/p6)"'
# round 4: comment openers, hidden headings, files without a final newline, stamp failures
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nRemove the `<!--` guidance blocks from the final report.\n\n## Amendment A2 (owner)\nNever tune on the test split. NON-NEGOTIABLE.\n\n## Amendment A3 (owner)\n<!-- Summary: owner message on Slack -->\nx\n' >> "$pm6"
idx6 "- T6 R1 [A1]: guidance"; stamp6
expect "'<!--' inside a line is text, not a comment: A2 and A3 are seen" 'grep -q "no line for amendment(s): A2 A3" <<<"$(boot research/p6)"'
for form in '> ## Amendment A2 (owner)' '- ## Amendment A2 (owner)' '##Amendment A2 (owner)' '**Amendment A2 (owner).**' '    ## Amendment A2 (owner)'; do
    cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n%s\nNever tune on test. NON-NEGOTIABLE.\n' "$form" >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
    expect "a line that looks like an amendment heading ('$form'): WARN, read" 'o=$(boot research/p6); grep -q "looks like the heading of an amendment" <<<"$o" && grep -q "not proven current" <<<"$o"'
done
for form in '**Owner instruction (2026-12-15).** Never tune on the test split.' '1. **Amendment A2 (owner, 2026-12-15).** x' '_Amendment A2 (owner)_' 'Amendment **A2** (owner)' '| Amendment A2 | x |' '> ## Owner instruction (2026-12-15)' '**Amendment 2 (owner)**'; do
    cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n%s\nNever tune on test. NON-NEGOTIABLE.\n' "$form" >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
    expect "the safety net: '$form' is flagged" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
done
for h in '## Amendment A2, 2026-12-10 (owner)' '## Amendment A2—title' '## Amendment A2; owner' '## Amendment A2/owner'; do
    cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n%s\nNever tune on test.\n' "$h" >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: never tune on test"; stamp6
    expect "one id rule for headings and the net: '$h' is A2, ok once indexed" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
done
cp "$T/pm6.base" "$pm6"; awk '{ print } /^## Objective/ { print "\n## Owner instructions for running jobs\nUse the env.\n" }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; stamp6
expect "a contract section 'Owner instructions for ...' is no amendment" 'grep -q "ok    owner amendments: none" <<<"$(boot research/p6)"'
# round 6: other heading forms, narrowed exemptions, clearable warnings
cp "$T/pm6.base" "$pm6"; printf 'New owner instruction (2026-12-10)\n---\nNever tune on test.\n\n## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "an underlined (setext) heading before the first amendment makes the index unproven" 'grep -q "not proven current" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '<h2>New owner instruction</h2>\nNever tune on test.\n\n## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "an HTML heading before the first amendment makes the index unproven" 'grep -q "not proven current" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner, 2026-12-20)\n## Change of plan (2026-12-20)\nUse only general.\n\n## 1. Data\nUse split B.\n\nThanks\n-- \nAlice\n\nSee below\n===\n' >> "$pm6"
idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: general only; split B"; stamp6
expect "the owner's own headings, underlines and signature inside an amendment: ok once indexed (no warning that never clears)" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment 1 (owner)\nx\n\n## Owner instruction — audit\ny\n\n## Amendment A3 (owner)\nAmendment V7-A3 of the previous study still applies.\n' >> "$pm6"
idx6 "- Amendment 1 (owner): none
- Owner instruction — audit: superseded by A3
- T6 R3 [A3]: V7 rule
- V7-A3: not an amendment of this study (quoted in A3)"; stamp6
expect "the documented index forms clear every warning (no safety-net hit on index lines; a quoted id named in the index)" 'grep -q "ok    active owner requirements: indexed through amendment A3" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\n```\nIndexed through amendment: A9 (stamp 000000000000)\n```\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"
l=$("$AE" -w research/p6 bootstrap --index-stamp 2>/dev/null); awk -v l="$l" '/^## Amendments/ { a = 1 } !a && /^Indexed through amendment:/ { next } { print } /^## Active owner requirements/ { print l }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"
expect "a stamp line quoted in owner text is not the index line" 'grep -q "ok    active owner requirements: indexed through amendment A1" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; stamp6; printf '<!-- Owner, 2026-12-20: never tune on the test split. NON-NEGOTIABLE. -->\n' >> "$pm6"
expect "no amendments, owner text added in a comment after the stamp: the stamp catches it" 'o=$(boot research/p6); grep -q "owner amendments: none, but the index is not stamped" <<<"$o" && grep -q "and lines [0-9]*-[0-9]* (owner amendments" <<<"$o"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n> **Amendment A2** (owner, <alice@uni.edu>): never tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "an <address> on the line does not exempt it from the safety net" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Owner instruction (2026-10-12) — audit\nx\n\n> ## Owner instruction\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [Owner instruction (2026-10-12) — audit]: x"; stamp6 2>/dev/null
expect "a quoted '## Owner instruction' is not masked by a longer real heading" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner, 2026-12-10)\nOwner instruction: from now on use only the general pool.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: general pool only"; stamp6
expect "body text 'Owner instruction: ...' under its own heading: ok (no warning that never clears)" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## **Amendment A2** (owner)\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: never tune on test"; stamp6
expect "bold inside an amendment heading: still A2" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner, 2026-12-15)\n**Owner instruction (2026-12-15).** Never tune on the test split.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: never tune on test"; stamp6
expect "... and the warning clears once a heading is inserted above the bold title" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
# round 8: a stale index never narrows the read; the safety net covers only the amendments part
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\ny\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: y"; stamp6
printf 'Also: never use the preempt partition. NON-NEGOTIABLE.\n\n## Amendment A3 (owner)\nz\n' >> "$pm6"; mkdir -p "$W6/project/owner"; printf 'v2\n' > "$W6/project/owner/spec-v2.md"
expect "a new amendment plus an edit to an earlier one: the whole amendments part and the owner files are read" 'o=$(boot research/p6); grep -q "and lines $(grep -n "^## Amendments" "$pm6" | cut -d: -f1)-" <<<"$o" && grep -q "research/p6/project/owner/spec-v2.md" <<<"$o"'
rm -rf "$W6/project/owner"
cp "$T/pm6.base" "$pm6"; awk '{ print } /^## Objective/ { print "Runs follow the\nowner instruction, as amended below." }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; stamp6
expect "contract prose that wraps onto 'owner instruction, ...' is no safety-net hit" 'grep -q "ok    owner amendments: none" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; sed -i.x 's/^## Active owner requirements/## Active Owner Requirements/' "$pm6"; rm -f "$pm6.x"; printf '## Amendment A1 (owner)\nx\n' >> "$pm6"
l=$("$AE" -w research/p6 bootstrap --index-stamp 2>/dev/null); grep -v '^Indexed through amendment:' "$pm6" | awk -v l="$l" '{ print } /^## Active Owner Requirements/ { print "- T6 R1 [A1]: x" }' > "$pm6.n" && mv "$pm6.n" "$pm6"
l=$("$AE" -w research/p6 bootstrap --index-stamp 2>/dev/null); awk -v l="$l" '{ print } /^## Active Owner Requirements/ { print l }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"
expect "the index heading in title case works" 'grep -q "ok    active owner requirements: indexed through amendment A1" <<<"$(boot research/p6)"'
# round 9: contract headings above ## Amendments, repeated ids, wider safety net
cp "$T/pm6.base" "$pm6"; awk '{ print } /^## Objective/ { print "\n### Amendment 1 (2026-10-02)\nThe owner revised the objective.\n\n## Constraints\nNever tune on the test split." }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; printf '## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "an owner contract heading 'Amendment 1' above ## Amendments stays contract: read at every start" 'o=$(boot research/p6); grep -q "ok    active owner requirements: indexed through amendment A1, the latest of 1" <<<"$o" && end=$(( $(grep -n "^## Amendments" "$pm6" | cut -d: -f1) - 1 )) && grep -q "PROJECT.md lines 1-$end " <<<"$o"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\ny\n\n## Amendment A2 (owner, 2026-12-20)\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: y"; stamp6
expect "a second A2 is not covered by the first one's line" 'grep -q "no line for amendment(s): Amendment A2 (owner, 2026-12-20)" <<<"$(boot research/p6)"'
idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: y
- T6 R3 [Amendment A2 (owner, 2026-12-20)]: never tune on test"; stamp6
expect "... indexed by its heading, it is ok (the warning clears)" 'grep -q "ok    active owner requirements" <<<"$(boot research/p6)"'
for h in '## Owner instructions (2026-12-20)' '## 2026-12-20 — Amendment A2 (owner)' '**Owner instructions (2026-12-20)**'; do
    cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n%s\nNever tune on test.\n' "$h" >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
    expect "the safety net: title '$h' inside an amendment is flagged" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
done
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\nOwner instruction (2026-12-20)\n---\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "the safety net: an underlined amendment heading inside an amendment is flagged" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; awk '{ print } /^## Amendments$/ { print "---" }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; printf '## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "a rule line (---) right after ## Amendments is no heading" 'grep -q "ok    active owner requirements" <<<"$(boot research/p6)"'
# round 10: an index section in the amendments part; an underlined restatement; an annotated ## Amendments
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\nNever tune on test. NON-NEGOTIABLE.\n\n## Active owner requirements\n- R2 [A2, NON-NEGOTIABLE]: never tune on test\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "an index section written in the amendments part does not count" 'grep -q "no line for amendment(s): A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner, 2026-12-10)\nOwner instruction (2026-12-10)\n---\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x
- T6 R2 [A2]: never tune on test"; stamp6
expect "an underlined title directly under its inserted heading clears" 'grep -q "ok    active owner requirements: indexed through amendment A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; sed -i.x 's/^## Amendments$/## Amendments (added by the orchestrator, 2026-12-20)/' "$pm6"; rm -f "$pm6.x"; awk '{ print } /^## Objective/ { print "\n### Amendment 1 (2026-10-02)\nRevised." }' "$pm6" > "$pm6.n" && mv "$pm6.n" "$pm6"; printf '## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "an annotated '## Amendments (added by ...)' heading still starts the amendments part" 'grep -q "ok    active owner requirements: indexed through amendment A1, the latest of 1" <<<"$(boot research/p6)"'
# round 11: a higher heading ends an amendment; punctuated real headings; "<id> (owner" titles
cp "$T/pm6.base" "$pm6"; printf '### Amendment 1 (owner)\nx\n\n## Constraints\nNever tune on the test split. NON-NEGOTIABLE.\n' >> "$pm6"; idx6 "- T6 R1 [Amendment 1 (owner)]: x"; stamp6 2>/dev/null
expect "a heading above the amendment level ends it: the contract text after it is unproven" 'grep -q "holds text that is not under" <<<"$(boot research/p6)"'
for h in '## **Amendment 2**' '## Owner instruction — can we drop O5?' '## Amendment 2.'; do
    cp "$T/pm6.base" "$pm6"; printf '%s\nrule\n' "$h" >> "$pm6"; key=$(printf '%s' "$h" | sed 's/^## //; s/^\*\*//'); idx6 "- T6 R1 [$key]: rule"; stamp6
    expect "a real heading ending in punctuation ('$h') clears once indexed" 'grep -q "ok    active owner requirements" <<<"$(boot research/p6)"'
done
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## A2 (owner, 2026-12-20) — test split\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6 2>/dev/null
expect "the safety net: a title '<id> (owner, ...)' is flagged" 'grep -q "looks like the heading of an amendment" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n```\n## Amendment A1 (quoted)\n```\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "... but a quoted heading of a real amendment is no warning" 'grep -q "ok    active owner requirements" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\nSupersedes A2.\nNever tune on test.\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
expect "a supersession inside the amendment itself does not free it" 'grep -q "no line for amendment(s): A2" <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n\n## Amendment A2 (owner)\nAt most 1 job.\nNON-NEGOTIABLE: never use the val split either.' >> "$pm6"; stamp6
expect "a PROJECT.md without a final newline: its last line is in the read range" 'n=$(awk "END { print NR }" "$pm6"); grep -q "lines [0-9]*-$n " <<<"$(boot research/p6)"'
cp "$T/pm6.base" "$pm6"; printf '## Amendment A1 (owner)\nx\n' >> "$pm6"; idx6 "- T6 R1 [A1]: x"; stamp6
mkdir -p "$T/badbin"; printf '#!/bin/sh\nexit 1\n' > "$T/badbin/shasum"; chmod +x "$T/badbin/shasum"
expect "a failing shasum: --index-stamp fails, bootstrap warns (never a matching empty stamp)" 'o1=$(PATH="$T/badbin:$PATH" "$AE" -w research/p6 bootstrap --index-stamp 2>&1); r=$?; o2=$(PATH="$T/badbin:$PATH" boot research/p6); [ $r -ne 0 ] && grep -q "cannot compute the stamp" <<<"$o1" && grep -q "the stamp cannot be computed" <<<"$o2"'
cp "$T/pm6.base" "$pm6"; stamp6
printf '# H\n' > "$W6/handover/2026-12-20T0900Z-newer.MD"
expect "a handover file not named <stamp>-<topic>.md is reported" 'grep -q "handover names not in the form .*2026-12-20T0900Z-newer.MD" <<<"$(boot research/p6)"'
rm -f "$W6/handover/2026-12-20T0900Z-newer.MD"
sed 's/$/\r/' "$H/templates/workspace/logs/STATE.md" > "$W6/logs/STATE.md"
expect "a CRLF copy of the STATE template is still a template" 'grep -q "still templates: logs/STATE.md" <<<"$(boot research/p6)"'
fill_docs "$W6"; stamp6
# documents still holding the previous (pre-refactor) templates
for f in project/PROJECT.md logs/CHECKLIST.md logs/STATE.md; do cp "$H/templates/previous/$f" "$W6/$f"; done
expect "previous-version templates: RESET names all three, PROJECT.md only with the owner" 'o=$(boot research/p6); grep -q "still templates: logs/STATE.md logs/CHECKLIST.md project/PROJECT.md\. Rebuild PROJECT.md only with the owner" <<<"$o"'
rm -rf "$W6"

# ---------------------------------------------------------------------------------------------
echo "== ae status --brief at scale (synthetic ledgers)"
# gen <ws dir> <n>: n experiments e0000.. with job ids from 100000; every 50th FAILED; every 100th
# (offset 7) submitted twice (an earlier FAILED job, then a COMPLETED one); all harvested except
# the last three. Appends the jobs to the mock Slurm table.
gen() {
    python3 - "$1" "$2" "$MOCK_SLURM/jobs" <<'EOF'
import os, sys
ws, n, jobs = sys.argv[1], int(sys.argv[2]), sys.argv[3]
led = open(os.path.join(ws, "logs/LEDGER.jsonl"), "a"); jf = open(jobs, "a")
j = 100000 + (int(open(jobs + ".n").read()) if os.path.exists(jobs + ".n") else 0)
for i in range(n):
    e = f"e{i:04d}"; code = f"{i:07x}"[-7:]; esha = f"{i:012x}"
    rows = [("FAILED", j)] if i % 100 == 7 else []
    if i % 100 == 7: j += 1
    rows.append(("FAILED" if i % 50 == 49 else "COMPLETED", j)); j += 1
    for st, jid in rows:
        led.write(f'{{"expid":"{e}","jobid":"{jid}","sha":"{i:040x}","expsha":"{esha}","code":"{code}","submitted":"2026-12-05T00:00:00Z","deps":""}}\n')
        jf.write(f"{jid}|ae-{e}|{st}|0:0\n")
    if i < n - 3:
        d = os.path.join(ws, "artifacts/results", e); os.makedirs(d, exist_ok=True)
        open(os.path.join(d, ".harvested"), "w").write(f"2026-12-05T00:00:00Z\n{code}-{esha}\njob={rows[-1][1]}\n")
open(jobs + ".n", "w").write(str(j - 100000))
EOF
}
for n in 10 100 1000; do
    "$AE" -w research/s$n init --no-claude-md >/dev/null 2>&1; set_config "$P/research/s$n"
    sed -i.x "s/^AE_INV_PREFIX=.*/AE_INV_PREFIX='inv-s$n'/" "$P/research/s$n/project/config.sh" 2>/dev/null
    gen "$P/research/s$n" $n
    t0=$(python3 -c 'import time;print(time.time())')
    b=$("$AE" -w research/s$n status --brief 2>&1); rc=$?
    t1=$(python3 -c 'import time;print(time.time())')
    f=$("$AE" -w research/s$n status 2>&1)
    t2=$(python3 -c 'import time;print(time.time())')
    nl=$(grep -c . <<<"$b"); nf=$(grep -c . <<<"$f")
    echo "        n=$n: brief $nl lines, $(wc -c <<<"$b" | tr -d ' ') bytes, $(python3 -c "print(round($t1-$t0,2))") s; full $nf lines, $(python3 -c "print(round($t2-$t1,2))") s"
    eval "BL_$n=$nl"
    nfail=$(( n / 50 ))
    expect "n=$n: counts every experiment and submission" '[ $rc -eq 0 ] && grep -q "^experiments: $n (latest submission of each; $(( n + n / 100 + (n % 100 > 7 ? 1 : 0) )) submissions" <<<"$b"'
    expect "n=$n: harvested failures that nobody acknowledged stay listed" '[ $nfail -eq 0 ] || grep -q "^failures needing attention ($nfail):" <<<"$b"'
    nh=2; [ $n -eq 10 ] && nh=3      # the last three are unharvested; at 100 and 1000 one of them failed
    expect "n=$n: the unharvested successes are listed" 'grep -q "^finished, not harvested ($nh):" <<<"$b"'
    expect "n=$n: superseded earlier failures are history, not failures" 'grep -q "$(( n / 100 + (n % 100 > 7 ? 1 : 0) )) earlier submissions superseded" <<<"$b" && ! grep -q "e0007 .*FAILED" <<<"$b"'
    expect "n=$n: the full view lists every experiment" '[ "$(grep -c "^  e[0-9]" <<<"$f")" -eq $n ]'
done
expect "the brief view does not grow with the history (1000 vs 100: $BL_1000 vs $BL_100 lines)" '[ "$BL_1000" -le 60 ] && [ $(( BL_1000 - BL_100 )) -le 20 ]'
b=$("$AE" -w research/s1000 status --brief 2>&1)
expect "a long list is cut with the count left out" 'grep -q "^  \.\.\. 5 more not shown (full list: ae status)" <<<"$b"'
expect "history counts the harvested successes" 'grep -q "^history: 978 harvested COMPLETED, 0 acknowledged failures, 10 earlier" <<<"$b"'
echo '{"expid":"live1","jobid":"999001","sha":"1111111","expsha":"222222222222","code":"3333333","submitted":"2026-12-05T01:00:00Z","deps":""}' >> "$P/research/s10/logs/LEDGER.jsonl"
echo "999001|ae-live1|RUNNING" > "$MOCK_SLURM/live"
echo '{"expid":"bad1","jobid":"","sha":"","expsha":"","code":"","submitted":"x","deps":""}' >> "$P/research/s10/logs/LEDGER.jsonl"
echo '{"expid":"gone1","jobid":"999002","sha":"1","expsha":"2","code":"3","submitted":"x","deps":""}' >> "$P/research/s10/logs/LEDGER.jsonl"
b=$("$AE" -w research/s10 status --brief 2>&1)
expect "a live job is listed under live, while the history is quiet" 'grep -q "^live (1):" <<<"$b" && grep -q "live1 .*RUNNING .*job=999001" <<<"$b"'
expect "BADLEDGER and a job missing from accounting are anomalies" 'grep -q "^accounting anomalies (2):" <<<"$b" && grep -q "bad1 .*BADLEDGER" <<<"$b" && grep -q "gone1 .*job=999002 not in Slurm accounting" <<<"$b"'
f=$("$AE" -w research/s10 status 2>&1)
expect "the full view keeps its row formats" 'grep -q "bad1 .*BADLEDGER no usable jobid" <<<"$f" && grep -q "gone1 .*UNKNOWN .*NOT HARVESTED" <<<"$f" && grep -q "live1 .*RUNNING .*left" <<<"$f" && grep -q "e0000 .*COMPLETED .* harvested$" <<<"$f"'
: > "$MOCK_SLURM/live"
b=$(MOCK_SSH_FAIL_MATCH="sacct -j" "$AE" -w research/s10 status --brief 2>&1)
expect "unreadable accounting is a WARNING, never silence" 'grep -q "^WARNING: Slurm accounting unreadable" <<<"$b"'
cp "$MOCK_SLURM/jobs" "$T/jobs.bak"; grep -v "^10000[0-4]|" "$T/jobs.bak" > "$MOCK_SLURM/jobs"
b=$("$AE" -w research/s10 status --brief 2>&1)
expect "harvested runs whose Slurm record was purged are history, not anomalies" 'grep -q "5 harvested whose Slurm record is gone" <<<"$b" && ! grep -q "e000[0-4] .*not in Slurm accounting" <<<"$b"'
cp "$T/jobs.bak" "$MOCK_SLURM/jobs"
# expids that are prefixes of each other never select each other's rows
cat >> "$P/research/s10/logs/LEDGER.jsonl" <<'EOF'
{"expid":"run.1","jobid":"999010","sha":"aaaaaaa1","expsha":"e1","code":"c1","submitted":"x","deps":""}
{"expid":"runx1","jobid":"999011","sha":"bbbbbbb2","expsha":"e2","code":"c2","submitted":"x","deps":""}
{"expid":"run.10","jobid":"999012","sha":"ccccccc3","expsha":"e3","code":"c3","submitted":"x","deps":""}
EOF
printf '999010|ae-run.1|COMPLETED|0:0\n999011|ae-runx1|FAILED|1:0\n999012|ae-run.10|TIMEOUT|0:0\n' >> "$MOCK_SLURM/jobs"
f=$("$AE" -w research/s10 status 2>&1)
expect "run.1, runx1, run.10 each keep their own job" 'grep -q "^  run\.1  .*COMPLETED .*aaaaaaa" <<<"$f" && grep -q "^  runx1 .*FAILED .*bbbbbbb" <<<"$f" && grep -q "^  run\.10 .*TIMEOUT .*ccccccc" <<<"$f"'

echo "== ae ack and --changed"
S=research/s100; SW="$P/$S"
o=$("$AE" -w $S status --changed 2>&1)
expect "--changed shows a harvested failure nobody acknowledged" 'grep -q "e0049 .*FAILED .*harvested; unresolved failure (ae ack)" <<<"$o"'
o=$("$AE" -w $S ack e0049 2>&1); rc=$?
expect "ack needs a reason" '[ $rc -ne 0 ] && grep -q "usage: ae ack" <<<"$o"'
o=$("$AE" -w $S ack e0000 -m "fine" 2>&1); rc=$?
expect "ack refuses a COMPLETED job" '[ $rc -ne 0 ] && grep -q "not a failure" <<<"$o"'
o=$("$AE" -w $S ack e0099 -m "x" 2>&1); rc=$?
expect "ack refuses an unharvested job" '[ $rc -ne 0 ] && grep -q "not harvested" <<<"$o"'
o=$("$AE" -w $S ack e0049 e0099 -m "x" 2>&1); rc=$?
expect "ack records nothing when one of several is refused" '[ $rc -ne 0 ] && ! grep -q "^ack=" "$SW/artifacts/results/e0049/.harvested"'
fl=$(wc -l < "$SW/logs/FINDINGS.md")
o=$("$AE" -w $S ack e0049 -m "OOM at batch 64; superseded by e0050 with batch 32" 2>&1); rc=$?
j49=$(grep '"expid":"e0049"' "$SW/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"jobid":"\([0-9]*\)".*/\1/')
expect "ack: a FINDINGS line with the reason, ack=<job> in the marker" '[ $rc -eq 0 ] && tail -1 "$SW/logs/FINDINGS.md" | grep -q "\*\*e0049\*\*  FAILED  job=$j49  acknowledged failure: OOM at batch 64" && grep -qx "ack=$j49" "$SW/artifacts/results/e0049/.harvested"'
o=$("$AE" -w $S ack e0049 -m "again" 2>&1)
expect "a second ack changes nothing" 'grep -q "already acknowledged" <<<"$o" && [ $(( $(wc -l < "$SW/logs/FINDINGS.md") - fl )) -eq 1 ]'
b=$("$AE" -w $S status --brief 2>&1)
expect "an acknowledged failure moves to the history count" '! grep -q "e0049" <<<"$b" && grep -q "1 acknowledged failures" <<<"$b"'
f=$("$AE" -w $S status 2>&1)
expect "the full view marks it acknowledged" 'grep -q "e0049 .*FAILED .*harvested; acknowledged$" <<<"$f"'
for e in e0097 e0098 e0099; do   # as if harvested (no remote results in this synthetic study)
    mkdir -p "$SW/artifacts/results/$e"; l=$(grep "\"expid\":\"$e\"" "$SW/logs/LEDGER.jsonl" | tail -1)
    c=$(sed 's/.*"code":"\([^"]*\)".*/\1/' <<<"$l"); x=$(sed 's/.*"expsha":"\([^"]*\)".*/\1/' <<<"$l"); jj=$(sed 's/.*"jobid":"\([^"]*\)".*/\1/' <<<"$l")
    printf '2026-12-05T00:00:00Z\n%s-%s\njob=%s\n' "$c" "$x" "$jj" > "$SW/artifacts/results/$e/.harvested"
done
"$AE" -w $S ack e0099 -m "the last point of the sweep; the curve is complete without it" >/dev/null 2>&1
o=$("$AE" -w $S status --changed 2>&1)
expect "--changed is quiet once everything is harvested or acknowledged" 'grep -qx "no change" <<<"$o"'
echo '{"expid":"e0049","jobid":"200001","sha":"f","expsha":"000000000031","code":"0000031","submitted":"x","deps":""}' >> "$SW/logs/LEDGER.jsonl"
echo "200001|ae-e0049|FAILED|1:0" >> "$MOCK_SLURM/jobs"
b=$("$AE" -w $S status --brief 2>&1)
expect "a resubmission that fails again needs its own decision" 'grep -q "e0049 .*FAILED .*job=200001 .*NOT HARVESTED" <<<"$b"'

echo "== bounded output: ae logs, ae report, tail.log"
RR=$(mock_rroot "$SW"); mkdir -p "$RR/out" "$RR/work/t1"
j0=$(grep '"expid":"e0000"' "$SW/logs/LEDGER.jsonl" | tail -1 | sed 's/.*"jobid":"\([0-9]*\)".*/\1/')
lf="$RR/out/${j0}_ae-e0000.out"
{ for i in $(seq 1 200); do echo "step $i loss 0.$i"; done; python3 -c 'print("P" * 1000000)'; echo "final line"; } > "$lf"
o=$("$AE" -w $S logs e0000 2>&1)
expect "ae logs: bounded by bytes (got $(wc -c <<<"$o" | tr -d ' '))" '[ "$(wc -c <<<"$o" | tr -d " ")" -lt 20000 ]'
expect "ae logs: the 1 MB line is cut, and the cut is marked" 'grep -q "\[ae: line cut at 400 of 1000000 bytes\]" <<<"$o" && grep -q "^\[ae: truncated: .*1 cut to 400 bytes.*file has 202 lines\]" <<<"$o"'
expect "ae logs: the last line is still shown" 'grep -qx "final line" <<<"$o"'
o=$("$AE" -w $S logs e0000 5 2>&1)
expect "ae logs <n>: n lines" 'grep -q "^== last 5 lines of e0000 (job $j0)" <<<"$o" && grep -qx "step 198 loss 0.198" <<<"$o"'
o=$("$AE" -w $S logs e0000 --full 2>&1)
expect "ae logs --full: the whole log, uncut" '[ "$(grep -m1 "^PPPP" <<<"$o" | wc -c | tr -d " ")" -eq 1000001 ] && grep -qx "step 1 loss 0.1" <<<"$o" && ! grep -q "ae: truncated" <<<"$o"'
o=$("$AE" -w $S logs e0000 300 --bytes 2000 2>&1)
expect "ae logs --bytes: stops at the byte limit and says so" 'grep -q "stopped at 2000 bytes" <<<"$o"'
{ for i in $(seq 1 200); do python3 -c "print('x' * 990, $i)"; done; echo "Traceback (most recent call last):"; echo "RuntimeError: CUDA out of memory"; } > "$lf"
o=$("$AE" -w $S logs e0000 2>&1)
expect "ae logs: at the byte limit a tail keeps the LAST lines (the traceback)" 'grep -qx "RuntimeError: CUDA out of memory" <<<"$o" && grep -q "^\[ae: truncated: .*stopped at 16384 bytes; file has 202 lines\]" <<<"$o"'
python3 -c 'import sys; sys.stdout.write("step 1\n" + "\u2588" * 300 + "\nfinal metrics\n")' > "$lf"
o=$(LANG=en_US.UTF-8 LC_ALL= "$AE" -w $S logs e0000 2>&1)
expect "a multibyte progress bar cut at the width keeps the lines after it (UTF-8 locale)" 'grep -qx "final metrics" <<<"$o" && grep -q "line cut at 400 of 900 bytes" <<<"$o"'
expect "... and the cut ends on a character boundary" 'python3 -c "import sys; sys.stdin.buffer.read().decode(\"utf-8\")" <<<"$o"'
printf 'a\nb\nc' > "$lf"
o=$("$AE" -w $S logs e0000 2 2>&1)
expect "a last line without a newline is counted (marker, total 3)" 'grep -q "file has 3 lines" <<<"$o" && grep -qx "c" <<<"$o"'
printf 'short log\n' > "$lf"
o=$("$AE" -w $S logs e0000 2>&1)
expect "a short log carries no truncation marker" '! grep -q "ae: truncated" <<<"$o" && grep -qx "short log" <<<"$o"'
{ for i in $(seq 1 500); do echo "report line $i"; done; } > "$RR/work/t1/.ae-report.md"
o=$("$AE" -w $S report t1 2>&1)
expect "ae report: the first 120 lines, then a marker with the total" 'grep -qx "report line 120" <<<"$o" && ! grep -qx "report line 121" <<<"$o" && grep -q "^\[ae: truncated: 120 line(s) shown; file has 500 lines\]" <<<"$o"'
python3 -c 'print("R" * 50000)' > "$RR/work/t1/.ae-report.md"
o=$("$AE" -w $S report t1 2>&1)
expect "ae report: an oversized line is cut and marked" 'grep -q "\[ae: line cut at 400 of 50000 bytes\]" <<<"$o"'
o=$("$AE" -w $S report t1 --full 2>&1)
expect "ae report --full: the whole report" '[ "$(grep -m1 "^RRRR" <<<"$o" | wc -c | tr -d " ")" -eq 50001 ]'
o=$("$AE" -w $S report nosuch 2>&1)
expect "ae report: no report yet" 'grep -q "(agent has not written a report yet)" <<<"$o"'

# the harvested log tail: 40 lines, each cut at 2000 bytes
RR10=$(mock_rroot "$P/research/s10"); rdir="$RR10/results/tl1/abc1234-def456789012"; mkdir -p "$rdir" "$RR10/out"
echo 999030 > "$rdir/.ae-jobs"; echo '{"metric": 1}' > "$rdir/metrics.json"
{ for i in $(seq 1 100); do echo "epoch $i"; done; python3 -c 'print("B" * 1000000)'; echo "done"; } > "$RR10/out/999030_ae-tl1.out"
echo '{"expid":"tl1","jobid":"999030","sha":"abc1234aaaa","expsha":"def456789012","code":"abc1234","submitted":"x","deps":""}' >> "$P/research/s10/logs/LEDGER.jsonl"
echo "999030|ae-tl1|COMPLETED|0:0" >> "$MOCK_SLURM/jobs"
o=$("$AE" -w research/s10 harvest tl1 2>&1); rc=$?
tl="$P/research/s10/artifacts/results/tl1/tail.log"
expect "harvest: tail.log is bounded and marks the cut line" '[ $rc -eq 0 ] && [ "$(wc -c < "$tl" | tr -d " ")" -lt 10000 ] && grep -q "\[ae: line cut at 1000 of 1000000 bytes\]" "$tl" && grep -qx "done" "$tl" && grep -q "^\[ae: truncated: 40 line(s) shown" "$tl"'
expect "harvest: the result itself is copied whole" 'cmp -s "$rdir/metrics.json" "$P/research/s10/artifacts/results/tl1/metrics.json"'

# ---------------------------------------------------------------------------------------------
echo "== ae-watch"
WT="$HC/bin/ae-watch"; WS10="$P/research/s10"
rm -f "$WS10/logs/.ae-watch-wm"
o=$("$WT" -w research/s10 --once 2>&1); rc=$?
expect "first check reports the failures and completions" '[ $rc -eq 0 ] && grep -q "FAIL ae-runx1(999011)=FAILED" <<<"$o" && grep -q "DONE ae-e0000(" <<<"$o"'
o=$("$WT" -w research/s10 --once 2>&1); rc=$?
expect "the same events are never reported twice" '[ $rc -eq 3 ] && [ -z "$o" ]'
expect "the watermark holds one key per event" '[ "$(sort "$WS10/logs/.ae-watch-wm" | uniq -d | wc -l | tr -d " ")" = 0 ]'
# incremental checks: a long run; the second check must not ask for settled jobs
log="$T/ssh.log"; : > "$log"
echo "999020|ae-slow|RUNNING|0:0" >> "$MOCK_SLURM/jobs"
echo '{"expid":"slow","jobid":"999020","sha":"s","expsha":"s","code":"s","submitted":"x","deps":""}' >> "$WS10/logs/LEDGER.jsonl"
echo "999020|ae-slow|RUNNING" > "$MOCK_SLURM/live"
( MOCK_SSH_LOG="$log" AE_WATCH_FULL_EVERY=100 AE_WATCH_MAX_SECONDS=30 "$WT" -w research/s10 --interval 1 > "$T/w1.out" 2>&1; echo "rc=$?" >> "$T/w1.out" ) &
wp=$!
for i in $(seq 1 30); do [ "$(grep -c "sacct" "$log")" -ge 2 ] && break; sleep 1; done
q1=$(grep sacct "$log" | sed -n 1p); q2=$(grep sacct "$log" | sed -n 2p)
expect "the first check asks for every ledger job" 'grep -q "999011" <<<"$q1" && grep -q "100000" <<<"$q1"'
expect "a later check asks only for unfinished jobs (and live ones)" 'grep -q "999020" <<<"$q2" && ! grep -q "999011" <<<"$q2" && ! grep -q "I=.100000" <<<"$q2" && grep -q "squeue" <<<"$q2"'
sed -i.x 's/^999020|ae-slow|RUNNING|0:0$/999020|ae-slow|FAILED|1:0/' "$MOCK_SLURM/jobs"; : > "$MOCK_SLURM/live"
wait $wp
expect "... and the failure of the unfinished job is reported" 'grep -q "JOB EVENT: FAIL ae-slow(999020)=FAILED;" "$T/w1.out"'
# a finished job that someone requeues is seen again through squeue
: > "$log"
( MOCK_SSH_LOG="$log" AE_WATCH_FULL_EVERY=100 AE_WATCH_MAX_SECONDS=40 "$WT" -w research/s10 --interval 1 > "$T/w2.out" 2>&1 ) &
wp=$!
for i in $(seq 1 30); do [ "$(grep -c "sacct" "$log")" -ge 1 ] && break; sleep 1; done
sed -i.x 's/^999010|ae-run.1|COMPLETED|0:0$/999010|ae-run.1|PENDING|0:0/' "$MOCK_SLURM/jobs"; echo "999010|ae-run.1|PENDING" > "$MOCK_SLURM/live"
n0=$(grep -c sacct "$log"); for i in $(seq 1 30); do [ "$(grep -c sacct "$log")" -ge $((n0 + 2)) ] && break; sleep 1; done
sed -i.x 's/^999010|ae-run.1|PENDING|0:0$/999010|ae-run.1|OUT_OF_MEMORY|0:0/' "$MOCK_SLURM/jobs"; : > "$MOCK_SLURM/live"
wait $wp
expect "a requeued finished job's new failure is reported" 'grep -q "FAIL ae-run.1(999010)=OUT_OF_MEMORY" "$T/w2.out"'
# persistent ssh failure: WATCH-ERROR after --max-errors; the deadline holds while ssh fails
t0=$(date +%s); o=$(MOCK_SSH_FAIL_MATCH=sacct "$WT" -w research/s10 --interval 1 --max-errors 3 2>&1); rc=$?
expect "persistent failure: WATCH-ERROR (exit 4) after 3 checks" '[ $rc -eq 4 ] && grep -q "WATCH-ERROR: could not read Slurm in 3 checks in a row" <<<"$o" && [ $(( $(date +%s) - t0 )) -le 15 ]'
t0=$(date +%s); o=$(MOCK_SSH_FAIL_MATCH=sacct AE_WATCH_MAX_SECONDS=3 "$WT" -w research/s10 --interval 1 --max-errors 1000 2>&1); rc=$?
expect "the deadline expires while ssh keeps failing" '[ $rc -eq 0 ] && grep -q "expired after .*(Slurm unreadable since" <<<"$o" && [ $(( $(date +%s) - t0 )) -le 10 ]'
t0=$(date +%s); o=$(MOCK_SSH_HANG_MATCH=sacct AE_WATCH_SSH_TIMEOUT=2 "$WT" -w research/s10 --once 2>&1); rc=$?
expect "a hung ssh call is stopped (--once: exit 3 with a message)" '[ $rc -eq 3 ] && grep -q "could not read Slurm" <<<"$o" && [ $(( $(date +%s) - t0 )) -le 10 ]'
o=$(AE_WATCH_MAX_SECONDS=0 "$WT" -w research/s10 --once 2>&1); rc=$?
expect "a zero deadline is refused" '[ $rc -eq 2 ]'
rm -f "$P/research/s1000/logs/.ae-watch-wm"
t0=$(python3 -c 'import time;print(time.time())')
o=$("$WT" -w research/s1000 --once --suppress-done 'e0' 2>&1); rc=$?
t1=$(python3 -c 'import time;print(time.time())')
expect "1000-experiment ledger: one check reports all 30 failed jobs ($(python3 -c "print(round($t1-$t0,1))") s)" '[ $rc -eq 0 ] && [ "$(grep -o "FAIL ae-e" <<<"$o" | wc -l | tr -d " ")" -eq 30 ] && ! grep -q DONE <<<"$o" && [ "$(grep -c "^F:" "$P/research/s1000/logs/.ae-watch-wm")" -eq 30 ]'
o=$("$WT" -w research/s1000 --once --when-complete 'e0[0-9]+:980:all' 2>&1)
expect "group completion counts the latest job of each name" 'grep -q "ALL-COMPLETE all (980/980)" <<<"$o"'
rm -f "$P/research/s1000/logs/.ae-watch-wm"
o=$("$WT" -w research/s1000 --once --when-complete 'e0[0-9]+:980:flood' 2>&1)
expect "a flood: every failure and the group event, completions cut at 25 with their count" '[ "$(grep -o "FAIL ae-" <<<"$o" | wc -l | tr -d " ")" -eq 30 ] && [ "$(grep -o "DONE ae-" <<<"$o" | wc -l | tr -d " ")" -eq 25 ] && grep -q "DONE \.\.\. and 955 more completions" <<<"$o" && grep -q "ALL-COMPLETE flood (980/980)" <<<"$o"'
expect "... while the watermark records every event" '[ "$(grep -c "" "$P/research/s1000/logs/.ae-watch-wm")" -gt 1000 ]'
printf '999_[1-3]|other|PENDING\n' > "$MOCK_SLURM/live"; : > "$log"
mkdir "$T/array-sacct"
cat > "$T/array-sacct/sacct" <<'EOF'
#!/usr/bin/env bash
for arg in "$@"; do
    case "$arg" in *'999_['*) : > "$MOCK_ARRAY_SEEN"; exit 97;; esac
done
exec "$MOCK_ARRAY_SACCT" "$@"
EOF
chmod u+x "$T/array-sacct/sacct"
o=$(PATH="$T/array-sacct:$PATH" MOCK_ARRAY_SEEN="$T/array-seen" MOCK_ARRAY_SACCT="$H/tests/mock/sacct" \
    MOCK_SSH_LOG="$log" AE_WATCH_FULL_EVERY=100 AE_WATCH_MAX_SECONDS=10 "$WT" -w research/s10 --interval 1 2>&1)
expect "another project's pending array job never reaches sacct" '
    grep -q "expired after" <<<"$o" && grep -q squeue "$log" && [ ! -e "$T/array-seen" ]'
: > "$MOCK_SLURM/live"

# ---------------------------------------------------------------------------------------------
echo "== stabilisation: watcher latest submission, read-only config checks, unknown queue state"
"$AE" -w research/fx init --no-claude-md >/dev/null 2>&1; FX="$P/research/fx"; set_config "$FX"; fill_docs "$FX"
led() { printf '{"expid":"%s","jobid":"%s","sha":"s","expsha":"s","code":"s","submitted":"2026-12-20T00:00:00Z","deps":""}\n' "$1" "$2" >> "$FX/logs/LEDGER.jsonl"; }
led fx1 880001; echo "880001|ae-fx1|COMPLETED|0:0" >> "$MOCK_SLURM/jobs"
led fx2 880003; echo "880003|ae-fx2|FAILED|1:0" >> "$MOCK_SLURM/jobs"
led fx1 880002; led fx2 880004      # resubmitted; accounting does not list the new jobs yet
o=$("$WT" -w research/fx --once --when-complete 'fx1:1:fxg' 2>&1); rc=$?
expect "watch: an older COMPLETED never stands in for a resubmission missing from accounting (no DONE, no ALL-COMPLETE)" '! grep -q "DONE" <<<"$o" && ! grep -q "ALL-COMPLETE" <<<"$o"'
expect "... while the older submission's failure is still reported" '[ $rc -eq 0 ] && grep -q "FAIL ae-fx2(880003)=FAILED" <<<"$o"'
echo "880002|ae-fx1|RUNNING|0:0" >> "$MOCK_SLURM/jobs"
o=$("$WT" -w research/fx --once --when-complete 'fx1:1:fxg' 2>&1); rc=$?
expect "watch: the resubmission running: still no DONE" '[ $rc -eq 3 ] && [ -z "$o" ]'
sed -i.x 's/^880002|ae-fx1|RUNNING|0:0$/880002|ae-fx1|COMPLETED|0:0/' "$MOCK_SLURM/jobs"
o=$("$WT" -w research/fx --once --when-complete 'fx1:1:fxg' 2>&1)
expect "watch: the resubmission COMPLETED: DONE and ALL-COMPLETE name it, never the older job" 'grep -q "DONE ae-fx1(880002);" <<<"$o" && grep -q "ALL-COMPLETE fxg (1/1)" <<<"$o" && ! grep -q "880001" <<<"$o"'
printf '{"expid":"fx3","jobid":"880005","sha":"s","expsha":"s","code":"s","submitted":"x","deps":""}\n' >> "$FX/logs/LEDGER.jsonl"; echo "880005|ae-fx3|COMPLETED|0:0" >> "$MOCK_SLURM/jobs"
printf '{"expid":"fx9","jo{"expid":"fx3","jobid":"880006","sha":"s","expsha":"s","code":"s","submitted":"x","deps":""}\n' >> "$FX/logs/LEDGER.jsonl"
o=$("$WT" -w research/fx --once 2>&1)
expect "watch: a torn ledger line credits the newer submission, as ae status does (no DONE for the older job)" '! grep -q "DONE ae-fx3(880005)" <<<"$o"'
log="$T/ssh-fx.log"; : > "$log"; echo "880004|ae-fx2|RUNNING|0:0" >> "$MOCK_SLURM/jobs"
MOCK_SQUEUE_ERROR=down MOCK_SSH_LOG="$log" AE_WATCH_FULL_EVERY=100 AE_WATCH_MAX_SECONDS=5 "$WT" -w research/fx --interval 1 >/dev/null 2>&1
expect "watch: a failed squeue fails the incremental check, so the next one is full (never two incremental in a row)" '[ "$(grep -c squeue "$log")" -ge 1 ] && awk "/squeue/ { if (p) bad = 1; p = 1; next } { p = 0 } END { exit bad }" "$log"'
# configuration: read-only and never "complete" when malformed or unreadable
cp "$FX/project/config.sh" "$T/fx-config"
printf 'AE_DEFAULT_TIME="08:00:00\n' >> "$FX/project/config.sh"
expect "config: a truncated value is INVALID, never complete (ae paths, bootstrap)" 'grep -q "config:.*(INVALID: not valid bash" <<<"$("$AE" -w research/fx paths)" && grep -q "condition:  CONFIG-INVALID" <<<"$(boot research/fx)"'
expect "... and commands that read it refuse it (ae status, ae-watch)" 'grep -q "is not valid bash" <<<"$("$AE" -w research/fx status 2>&1)" && "$WT" -w research/fx --once >/dev/null 2>&1; [ $? -eq 2 ]'
cp "$T/fx-config" "$FX/project/config.sh"; echo "touch $T/fx-own-ran" >> "$FX/project/config.sh"
"$AE" -w research/fo init --no-claude-md >/dev/null 2>&1; set_config "$P/research/fo"; cp "$P/research/fo/project/config.sh" "$T/fo-config"; echo "touch $T/fx-other-ran" >> "$P/research/fo/project/config.sh"
o=$(boot research/fx); p=$("$AE" -w research/fx paths 2>&1)
expect "config: bootstrap and paths never run a config, this one or another workspace's" '[ ! -e "$T/fx-own-ran" ] && [ ! -e "$T/fx-other-ran" ]'
expect "... a config line that only the shell could evaluate is UNVERIFIED (reported, not complete)" 'grep -q "WARN  config: UNVERIFIED: line [0-9]*: not a plain KEY=value assignment" <<<"$o" && ! grep -q "(complete)" <<<"$p"'
cp "$T/fx-config" "$FX/project/config.sh"
expect "... another workspace's unreadable config: the conflict check says what it could not compare" 'grep -q "WARN  conflict check incomplete: research/fo has a config that cannot be read without running it" <<<"$(boot research/fx)" && [ ! -e "$T/fx-other-ran" ]'
cp "$T/fo-config" "$P/research/fo/project/config.sh"
echo 'AE_REMOTE_REPO="$HOME/elsewhere"' >> "$FX/project/config.sh"
expect "config: \$ inside double quotes is UNVERIFIED" 'grep -q "UNVERIFIED: line [0-9]*: \$, \` or" <<<"$("$AE" -w research/fx paths)"'
cp "$T/fx-config" "$FX/project/config.sh"
printf "export AE_DBG_EXCLUDE=\"badnode1,badnode2\"   # flaky nodes\nAE_DEFAULT_CPUS=8; AE_SIGNAL='B:USR1@120'\nAE_X=a'b'\"c\"\n" >> "$FX/project/config.sh"
expect "config: the supported syntax (export, ;, comments, mixed quotes) stays complete" 'grep -q "config:.*(complete)" <<<"$("$AE" -w research/fx paths)" && grep -q "ok    config: complete" <<<"$(boot research/fx)"'
cp "$T/fx-config" "$FX/project/config.sh"
sed 's/$/\r/' "$T/fx-config" > "$FX/project/config.sh"
expect "config: Windows (CRLF) line endings are never complete" '! grep -q "(complete)" <<<"$("$AE" -w research/fx paths)" && grep -q "carriage return" <<<"$("$AE" -w research/fx paths)"'
cp "$T/fx-config" "$FX/project/config.sh"
# cluster queries: a failed squeue is UNKNOWN, never "no standby"
o=$(MOCK_SSH_FAIL_MATCH="ae-dbg" "$AE" -w research/fx status --brief 2>&1)
expect "status --brief: an unreadable standby query is UNKNOWN, never 'standby: none'" 'grep -q "^standby: UNKNOWN: standbys cannot be listed" <<<"$o" && ! grep -q "standby: none" <<<"$o"'
o=$(MOCK_SSH_FAIL_MATCH="ae-dbg" "$AE" -w research/fx status 2>&1)
expect "status: the same UNKNOWN line under == standby ==" 'grep -A1 "== standby ==" <<<"$o" | grep -q "UNKNOWN: standbys cannot be listed"'
expect "status --brief: a readable empty queue still says 'standby: none'" 'grep -q "^standby: none" <<<"$("$AE" -w research/fx status --brief 2>&1)"'
: > "$log"; MOCK_SSH_LOG="$log" "$AE" -w research/fx status --brief >/dev/null 2>&1
sbn=$(grep -o -- '-n [^ ,]*,[^ ,]*,[^ ]*' "$log" | head -1 | cut -d, -f2)   # the cpu standby name, as ae asks squeue for it
echo "880099|$sbn|RUNNING" > "$MOCK_SLURM/live"
expect "status --brief: a live standby is listed" 'grep -q "^standby (1):" <<<"$("$AE" -w research/fx status --brief 2>&1)"'
: > "$MOCK_SLURM/live"
o=$(MOCK_SQUEUE_ERROR=down "$AE" -w research/fx doctor 2>&1)
expect "doctor: GPUs in flight are unknown when squeue fails (never 0)" 'grep -q "gpus in flight: ? (squeue failed)" <<<"$o"'
rm -rf "$FX" "$P/research/fo"

echo "== explicit read-only capacity query"
capacity="$HC/bin/ae-capacity"
fixture="$T/fake-capacity"
mkdir "$fixture"
cat > "$fixture/ssh" <<'EOF'
#!/usr/bin/env bash
case "$TEST_CAPACITY" in
  fail) echo 'partial data'; exit 1;;
  malformed) echo 'received truncated rows';;
  invalidfields) echo 'not_a_job|name|general|COMPLETED|||||not-tres';;
  empty) exit 0;;
esac
EOF
chmod u+x "$fixture/ssh"
expect "strict capacity queries return unknown for failed and malformed accounting" '
    passes=0
    for scenario in fail malformed invalidfields; do
        o=$(TEST_CAPACITY="$scenario" PATH="$fixture:$PATH" "$capacity" -w "$W" --strict 2>&1); r=$?
        [ "$r" = 4 ] && grep -q "unknown (accounting" <<<"$o" && ! grep -q "GPU-h received" <<<"$o" || break
        passes=$((passes + 1))
    done
    [ "$passes" = 3 ]'
expect "strict capacity rejects windows that cannot cover its reported horizons" '
    for hours in 0 24 71; do
        o=$(TEST_CAPACITY=empty PATH="$fixture:$PATH" "$capacity" -w "$W" --strict "$hours" 2>&1); r=$?
        [ "$r" = 2 ] && grep -q "at least 72 hours" <<<"$o" || return 1
    done
'
expect "strict capacity can report a successful, empty window" '
    o=$(TEST_CAPACITY=empty PATH="$fixture:$PATH" "$capacity" -w "$W" --strict 2>&1); r=$?
    [ "$r" = 0 ] && grep -q "0.0 GPU-h received" <<<"$o"'
printf 'touch "%s"\n' "$T/capacity-config-ran" >> "$W/project/config.sh"
expect "strict capacity refuses config code without executing it" '
    o=$(TEST_CAPACITY=empty PATH="$fixture:$PATH" "$capacity" -w "$W" --strict 2>&1); r=$?
    [ "$r" = 4 ] && [ ! -e "$T/capacity-config-ran" ] && grep -q "requires shell evaluation" <<<"$o"'

finish
