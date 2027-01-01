---
name: ae-handover
description: "End a research session, or hand a study over to another agent platform (Codex, Claude Code, Antigravity, Grok Build), so the next session can resume from the workspace documents alone. Updates the documents, records the watcher, writes a handover and commits the workspace. Not a substitute for the procedures."
---

# End a session or switch agent platform

This skill is a shortcut. `procedures/memory.md` ("Handovers" and "At a milestone and at session
end") stays mandatory: read it in full first. Paths are relative to the harness directory.

1. Update FINDINGS, STATE and CHECKLIST first, so that the handover is not newer than the facts
   it points to.
2. Stop each `ae-watch` and `ae-topup` that you started for this workspace. Ask the owner to stop
   the ones in their terminal, or record in the handover which one still runs and where.
   Reconcile any in-flight top-up submission as described in `procedures/submission.md`.
3. Write a new `handover/<YYYY-MM-DD>T<HHMM>Z-<topic>.md` from `templates/handover.md`. Name the
   agent platform you used and the watcher state under "In flight".
4. Commit the workspace (`agent.md`, invariant 5). For this Git write follow the session approval mode
   in `docs/PLATFORMS.md`, "Command classes".

The next session, on any platform, starts again from `agent.md` and `ae bootstrap`. Chat history
and vendor memory are never evidence: the workspace documents, Slurm, git and the ledger are.
