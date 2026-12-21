# Changing the harness

Read this before you change the harness (`bin/`, `lib/`, `scripts/`, `templates/`, `selftest/`,
`docs/`, `procedures/`, `agent.md`, `README.md`, the entry points `AGENTS.md` and `CLAUDE.md`,
the skills and reviewer agents in `.agents/`, `.codex/` and `.claude/`). You may adapt or fix the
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
   self-tests once on every new cluster. `tests/test-babel-integration.sh` runs a complete
   end-to-end check on the `general` pool in throwaway workspaces
   (`IT_PARTITION=general IT_QOS=normal bash tests/test-babel-integration.sh`).
5. Running jobs do not change: each job script inlines the preamble at submit time. `ae` copies
   `lib/standby.sh` and the tinker files again on the next `ae pool` / `ae tinker`.
6. Record every harness change in `logs/IMPLEMENTATION-LOG.md`: date, symptom, cause, change,
   harness commit, verification, and the rule that follows. Each passing self-test run (step 4,
   or `procedures/first-run.md` step 8) records the harness commit it ran with. Outside a study
   there is no log: put the record in the harness commit message, and end the message of an
   engine change with the line `Babel-self-tests: due` on its own. At its start, a study session
   runs
   `git -C <harness> log -E --grep='^Babel-self-tests: due$' --format='%h %s' <last>..HEAD`,
   where `<last>` is the harness commit of the last passing self-test run in its log (without
   one, leave out `<last>..`). If this lists a commit, the session runs step 4 before real work.
   Update `docs/`, `procedures/` and `agent.md` when behaviour changes. Keep each rule in one
   place: agent.md holds the rules that apply at every moment; a procedure holds the steps of one
   activity; section 11 of agent.md routes to each procedure with its trigger.
7. Never change a harness file to make a result look better. Never weaken a guard (pinning,
   dirty-tree refusal, harvest cap, tinker permissions) without the owner's instruction.
