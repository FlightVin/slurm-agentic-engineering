---
name: ae-session
description: "Start, resume or recover a Slurm research study (a research workspace run with the ae harness) at session start, after a compaction or an interruption, or after a switch from another agent platform. Routes to agent.md and ae bootstrap; never submits work. Not for harness maintenance."
---

# Start, resume or recover a research session

This skill is a shortcut. `agent.md` and the procedure that `ae bootstrap` names stay mandatory.
Paths are relative to the harness directory (`slurm-agentic-engineering/`).

1. If the full text of `agent.md` is not in your context, read all of it now.
2. The owner names the research workspace and says whether to create or to resume it. If either
   is missing, ask. Never choose one.
3. Run `bin/ae -w "<workspace>" bootstrap` (from the host root:
   `./slurm-agentic-engineering/bin/ae -w "<workspace>" bootstrap`). It is read-only and offline.
4. Act on its condition as `agent.md` section 6 says. RESUME: read what it lists, nothing else
   yet. Another condition: read the procedure it names in full, follow it, run bootstrap again.
   A STOP check: report it to the owner and wait.
5. Run the session-start check of `procedures/harness.md` step 6 (`agent.md` section 11 routes
   it). If it lists a commit, run the Babel self-tests of step 4 before real work.
6. Run `ae status --brief`. It reaches the cluster: ask for approval outside your sandbox
   (`docs/PLATFORMS.md`, "Command classes"). Reconcile it with STATE, CHECKLIST and the newest
   handover. Arm the watcher as `procedures/monitoring.md` says.

Do not submit, cancel, accept or harvest as part of this skill.
