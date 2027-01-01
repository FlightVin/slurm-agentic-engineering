# Handover — <YYYY-MM-DD HH:MM> UTC — <topic in a few words>

<!-- Copy to handover/<YYYY-MM-DD>T<HHMM>Z-<topic>.md (UTC) in the workspace. Rules:
     procedures/memory.md, "Handovers"; write it to agent.md section 10.
     Purpose: bridge two sessions. Only what the next session cannot get from STATE, CHECKLIST,
     FINDINGS, the report, the ledger, Slurm or git. Point to them; never copy them.
     Update STATE and CHECKLIST first. Keep it under ~60 lines; most sections are a few lines.
     Delete these comments when you fill in the file. -->

## In flight
<!-- Identifiers only: expid and job ID of submitted work, tinker ids, watcher labels to re-arm.
     Slurm is the source of truth: the next session checks them with `ae status --brief`.
     Name the agent platform you used (Codex, Claude Code, Antigravity, Grok Build), and say whether an
     ae-watch or ae-topup still runs and where (agent background task or the owner's terminal):
     the next session must run only one watcher. -->

## In the middle of
<!-- What this session was doing when it stopped, and how far it got (file, step, commit). -->

## Open questions
<!-- Specific questions: for the owner, or judgement calls still open. Point to DECISIONS.md. -->

## Next action
<!-- The one immediate next step, with the command or file to start from. -->

## Traps
<!-- What cost time in this session and can cost time again (omit if none). -->
