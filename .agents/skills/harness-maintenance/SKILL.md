---
name: harness-maintenance
description: "Change or review the slurm-agentic-engineering harness itself (code, docs, tests, entry points, skills, reviewer agents) outside a study, offline, with no research workspace and no cluster access. Not for research sessions: during a study, procedures/harness.md applies instead."
---

# Maintain the harness offline

This skill is a shortcut for "Harness maintenance" in `AGENTS.md`, which stays mandatory. Paths
are relative to the harness directory.

1. Start no research session. Run no command that reaches the cluster (`docs/PLATFORMS.md`,
   "Command classes"). For separate live qualification, follow `procedures/harness.md`,
   "Live qualification", within the approved scope.
2. Read `procedures/harness.md` in full. The owner's request is its step-0 approval for the
   change it asks for; a review request approves no change. Read the code you change first, and
   `docs/ARCHITECTURE.md` for the design.
3. Before you change an engine file (`procedures/harness.md`, step 4), ask the owner whether a
   study uses this harness checkout now. End the commit message of an engine change with
   `Babel-self-tests: due` (step 6).
4. Test as `procedures/harness.md` step 3 says (`bash tests/run-all.sh`,
   `bash tests/check-offline-phase.sh`). Examine the whole diff. Update `docs/` and
   `procedures/` when behaviour changes. Push only when the owner asks.

Under Codex, `.git`, `.agents` and `.codex` of the harness are read-only in the sandbox: commits
and edits to skills or reviewer agents need approval.
