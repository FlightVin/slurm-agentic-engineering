---
name: ae-monitor
description: "Arm or re-arm the ae-watch job watcher for a research workspace in the mode this agent platform supports (background task or attended mode), and handle a watcher line (JOB EVENT, expiry, WATCH-ERROR). Use when jobs are queued or running. Not for submitting or changing jobs."
---

# Monitor jobs and handle a watcher event

This skill is a shortcut. `procedures/monitoring.md` stays mandatory: read it in full before you
arm a watcher or handle an event. Paths are relative to the harness directory.

1. At the first arm of a session, check that no other `ae-watch` runs for this workspace, as
   `procedures/monitoring.md` says (the newest handover and a `ps` listing). Two watchers share
   one watermark, and one consumes the other's events. To re-arm your own watcher after it
   exited, do not ask.
2. Choose the mode for your platform (`docs/PLATFORMS.md`, "Monitoring"). Background task: only
   where a background command's exit wakes you. Attended mode otherwise: give the owner the exact
   `ae-watch` command to run in a terminal, with `--max-hours` below the next standby renewal,
   and tell them to relay its line to you.
3. When a line arrives, follow `procedures/monitoring.md`, "When an event arrives". Read the
   evidence before you explain it. Finished jobs: `procedures/harvesting.md`, then
   `procedures/evaluation.md`. Failures and `WATCH-ERROR`: `procedures/troubleshooting.md`.
4. Re-arm the watcher while jobs remain.

Never poll the queue with repeated model turns. A watcher line reports that an event happened;
only you decide what to do, after you read the evidence.
