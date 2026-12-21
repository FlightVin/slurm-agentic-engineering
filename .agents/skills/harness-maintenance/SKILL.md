---
name: harness-maintenance
description: Change or review the slurm-agentic-engineering harness itself (code, docs, tests, entry points, skills, reviewer agents) offline, with no research workspace and no cluster access.
---

# Maintain the harness offline

This skill is a shortcut for `AGENTS.md` section 3. Paths are relative to the harness directory.

1. Start no research session. Run no command that reaches the cluster
   (`docs/PLATFORMS.md`, "Command classes"). Never run `tests/test-babel-integration.sh`.
2. Read `procedures/harness.md`. The owner's request is its step-0 approval. Read the code you
   change first, and `docs/ARCHITECTURE.md` for the design.
3. A change to the engine changes cluster behaviour: `bin/`, `lib/`, `config.example.sh`,
   `templates/exp.sh`, `templates/inv.md`, `templates/workspace/`, `templates/previous/`,
   `templates/CLAUDE.md`, `scripts/reset_project.py`, `selftest/`. Before real use it needs the
   Babel self-tests (`procedures/harness.md`, step 4). Say that they are still due.
4. Keep one contract. `agent.md` stays within 1,500–2,000 words. `AGENTS.md`, `CLAUDE.md` and
   the skills only route. The reviewer bodies in `.codex/agents/`, `.agents/agents/` and
   `.claude/agents/` stay identical.
5. Run `bash tests/run-all.sh`. Examine the whole diff. Update `docs/` and `procedures/` when
   behaviour changes. Commit in the harness repository; push only when the owner asks.

Under Codex, `.agents/` and `.codex/` are read-only in the sandbox: editing them needs approval.
