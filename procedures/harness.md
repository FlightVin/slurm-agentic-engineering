# Changing the harness

Read this before you change the harness (`bin/`, `lib/`, `scripts/`, `templates/`, `selftest/`,
`docs/`, `procedures/`, `agent.md`, `README.md`, the entry points `AGENTS.md` and `CLAUDE.md`,
the skills and reviewer agents in `.agents/`, `.codex/` and `.claude/`, the Grok ask rules in `.grok/`). You may adapt or fix the
harness locally when the research needs it or when it has a defect, after the owner confirms the
change.

0. Ask the owner first, in one message: the files you would change, the change, why the research
   needs it, how you will verify it, and the risk to running jobs and to reproducibility. Record
   the question and the answer in `logs/DECISIONS.md`. Without the owner's yes, change nothing in
   the harness: work around the problem in the workspace, or wait. A yes covers only the change
   you described; ask again for a different or larger one. When the owner asks for harness work
   directly, outside a study (`AGENTS.md`, "Harness maintenance"), the request is the yes for the
   change it asks for, and there is no workspace to record it in. A request to review approves
   no change: ask before you edit.
1. The harness is a separate git repository (`slurm-agentic-engineering/`). Commit harness
   changes there, never in the host repository. Push only when the owner asks. Never put research
   state in the harness: it belongs in the workspace.
2. Make the smallest change that solves the problem. Read the code you change first. Keep `bin/`
   and `lib/` free of project names. Put cluster values in `project/config.sh` and cluster facts
   in `project/cluster/CARD.md`. Workspace paths are defined once, in `lib/workspace.sh`.
3. Before you commit, run every offline suite: `bash tests/run-all.sh` in the harness directory
   (from the host root: `bash slurm-agentic-engineering/tests/run-all.sh`). Add or update a test
   for the behaviour you changed. Examine the diff. Also run `bash tests/check-offline-phase.sh`:
   it reports any change to the engine files of step 4 since the base revision of the offline
   phase. It stays in use until the owner retires it; after an engine change passes the self-tests
   of step 4, the owner may give it that commit as its new base.
4. The engine is what runs on or for the cluster: `bin/`, `lib/`, `config.example.sh`,
   `templates/exp.sh`, `templates/inv.md`, `templates/workspace/`, `templates/previous/`,
   `templates/CLAUDE.md`, `scripts/reset_project.py` and `selftest/`. After a change to the
   engine, run the Babel self-tests (`procedures/first-run.md`, step
   8: `ae-smoke`, `ae-smoke-dep`, and `ae-smoke-gen` for pool changes) and check their pass
   criteria before you use the change for real work. At minimum,
   `ae submit ae-smoke && ae submit ae-smoke-dep --after ae-smoke`, then `ae harvest`, must yield
   `artifacts/results/ae-smoke-dep/chain.json` with `"ran_after_parent": true`. Also run the
   self-tests once on every new cluster. See "Live qualification" for a separately approved
   run on disposable fixtures. Record its scope and evidence before using the change.
5. Running jobs do not change: each job script inlines the preamble at submit time. `ae` copies
   `lib/standby.sh` and the tinker files again on the next `ae pool` / `ae tinker`.
6. Record every harness change in `logs/IMPLEMENTATION-LOG.md`: date, symptom, cause, change,
   harness commit, verification, and the rule that follows. Each passing self-test run records the full harness SHA it ran with, captured as in
   `procedures/first-run.md` step 8. Outside a study
   there is no log: put the record in the harness commit message, and add the trailer
   `Babel-self-tests: due` at the end of an engine change message, after a blank line. At its start, a study session
   runs
   the Bash check below. Set `harness` to the harness path. Set `last` to the recorded SHA of
   the last passing run for this site and the required pools, or leave it empty. If Git cannot
   verify that SHA as an ancestor, check the whole current history.

   <!-- babel-self-test-check: tests/test_platforms.py runs this block -->
   ```bash
   (
     set -o pipefail
     range=HEAD
     if [[ "${last:-}" =~ ^([a-f0-9]{40}|[a-f0-9]{64})$ ]] &&
        git -C "$harness" merge-base --is-ancestor "$last" HEAD; then
       range="$last..HEAD"
     fi
     git -C "$harness" log --format='%H%x09%(trailers:key=Babel-self-tests,valueonly,separator=%x1f)%x09%s' "$range" |
       awk -F '\t' '$2 ~ /(^|\037)due(\037|$)/ { print $1, $3 }'
   )
   ```

   If it lists a commit, run step 4 before real work. Treat an error as an incomplete check.
   Update `docs/`, `procedures/` and `agent.md` when behaviour changes. Keep each rule in one
   place: agent.md holds the rules that apply at every moment; a procedure holds the steps of one
   activity; section 11 of agent.md routes to each procedure with its trigger.
7. Never change a harness file to make a result look better. Never weaken a guard (pinning,
   dirty-tree refusal, harvest cap, tinker permissions) without the owner's instruction.

## Live qualification

Ordinary harness maintenance uses the offline suites. A separate live run requires explicit
owner approval of the host, resources, test scope and budget before any cluster contact. Record
that approval and any limits in the run record. Use a private clone and disposable fixtures
outside all study workspaces. Follow the approved partition, account, node and QoS boundaries
and confirm effective scheduler requests before submission. Match actual allocation metadata
before running a workload or starting a step. Stop if any of these checks is inconclusive.

For a short probe, derive a private, expiring policy from live Babel scheduler records and the
owner's approved limits. Use the effective Unix user, eligible Slurm account, fixed route and one
verified node. Check all node memberships with `sinfo -a` and `scontrol`, including hidden
partitions and reservations. This fixture accepts nodes whose memberships are limited to
`general` and `preempt`. It rejects excluded resources and ambiguous or stale evidence.
The probe submits a held request, verifies its routing and then releases its exact ID. Before
the batch payload or a step, verify the allocation again. Use `reconcile` for an uncertain reply
and verify terminal accounting and disposal before you close the run.

Stage only the public fixture files in a fresh private `ae-probe.*` directory on Babel.
The short probe uses `babel_probe.py`, `babel_guard.py`, `babel_placement.py` and
`gpu_saxpy.py`. The general worker check also uses `babel_worker_probe.py` and a copy of
`lib/worker/runner.py` as `runner.py`. In `policy.json`, record `user`, `account`, `node`,
`route` and `expires` (epoch seconds). Set `route` to `general-gpu`, `preempt-gpu` or
`preempt-cpu`. Keep the directory and policy private. Put the run cutoff (epoch seconds)
in `deadline`. Run `python3 -E -s babel_probe.py preflight` before
`python3 -E -s babel_probe.py submit --live`. Use `reconcile` for the exact job outcome.
Verify queue absence before disposing of the directory.

The operator opts in separately to the four-job general fixture with
`bash tests/test-babel-integration.sh --live`. It has its own policy and deadline. Use this test
only for an approved account and exact non-reserved test node. Set `IT_POLICY_FILE` to a
private JSON file containing `user`, `account`, `node` and `expires` (epoch seconds).
`IT_WAIT_SECONDS` bounds queue and execution checks. Its historical record is in `docs/LIVE-COMPATIBILITY-VALIDATION.md`. Limit cleanup to resources created by this
run. Verify the outcome. Production study approvals still follow `docs/PLATFORMS.md`.

For the ongoing regression gate, run the offline suite on the release candidate. Compare
the complete file and mode diff with its upstream parent. Match enabled cluster changes to
their exact-revision qualification evidence. Keep the historical guard anchored to its
offline base and reconcile its output separately.
