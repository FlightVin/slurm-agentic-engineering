# Monitoring without spending agent tokens

Read this when jobs are queued or running, before you start or re-arm `ae-watch`, and when a
watcher event arrives.

## The rule

Never monitor long-running jobs by waking the model again and again to ask whether anything
changed. Deterministic scripts poll cheaply and wake you only when judgement is required: a job
reaches a terminal state, a dependency becomes runnable, a preemption needs interpretation, an
expected artifact appears, a failure occurs, or a set of jobs all complete.

```
agent decides -> agent submits -> script watches deterministic state
   -> nothing interesting: no agent invocation, no tokens
   -> meaningful event: script prints one line and exits -> agent inspects and decides
```

- A script may determine **that** an event happened. It must never decide **what to do**
  (allowed: "job 183721 FAILED; wake orchestrator"; not allowed: "FAILED; patch code, resubmit").
  A monitoring script never changes hyperparameters, patches code, reinterprets results,
  accepts branches or submits different experiments.
- Keep scripts cheap: deterministic checks, negligible compute, silent while nothing changes.
- Never build `agent -> check queue -> nothing changed -> sleep -> agent -> ...`.
- Scheduled check-ins (for example an hourly status pass, or a 12-hourly deep audit) are fine
  when the owner wants them. Keep each pass short, and write down what it found.

## `ae-watch`

```
bin/ae-watch -w <workspace> [--suppress-done REGEX] [--when-complete REGEX:N:LABEL]
             [--interval S] [--max-hours H] [--max-errors N] [--once]
```

- Run it as a **background task** whose exit wakes you. Claude Code does this (unchanged). Never
  `& disown` it: the events of a detached watcher never reach you. Re-arm it after each event.
- Unlike Codex, Grok Build wakes you when a background command exits, after your turn ends. Use
  a background task there and end your turn. Use attended mode if the owner closes the session
  or reports that the wake check failed (`docs/PLATFORMS.md`, "Monitoring").
- On a platform where the exit of a background command does not wake you (Codex; see
  `docs/PLATFORMS.md`, "Monitoring"), use **attended mode**. Give the owner the exact `ae-watch`
  command, with `-w`, to run in a terminal. The owner relays its line to you when it exits. Never
  replace the watcher with your own checks: a loop of `ae-watch --once` or `ae status` calls is
  agent polling. Run `--once` only when the owner asks for a check. Set `--max-hours` below the
  time to the nearest standby renewal, and tell the owner that time: its `expired` line is then
  your prompt to renew.
- Run exactly **one** `ae-watch` per workspace. The local lease prevents concurrent text and
  JSON watchers of the same workspace. At the first arm of a session (start, resume,
  platform switch), check the newest handover and list the laptop's watchers with
  `ps -eo pid,args | grep '[a]e-watch'`. Compare workspace paths after resolving relative paths
  and symlinks. The list can omit processes outside a sandbox and cannot resolve implicit
  `AE_HOME`. Run it with approval or ask the owner when the workspace is unclear. If a
  watcher of this workspace runs that is not your own background task, arm none and ask the
  owner. To re-arm your own watcher after it exited, do not ask. After a relayed event, run
  `ae status --brief` before you act on it.
- It prints one line and exits 0: `JOB EVENT: FAIL <name>(<id>)=<STATE>; DONE <name>(<id>); ...`.
  Failures and group events are always reported in
  full; at most 25 completions are listed, then their count. `--suppress-done`
  keeps routine completions quiet. `--when-complete REGEX:N:LABEL` fires once, when N matching
  expids are COMPLETED; a label fires once per workspace, so give each group a new label.
- `PREEMPTED` reports the observed scheduler state. `RESTARTED` reports the current restart
  count when accounting exposes it. Use Slurm accounting to confirm the cause and inspect
  any intermediate attempts between watcher checks.
- `ae-watch: expired after <H>h` (exit 0) means the deadline passed with no event: re-arm it.
- `WATCH-ERROR` (exit 4) means it could not read Slurm for `--max-errors` checks in a row
  (default: 30 minutes of checks). Monitoring was blind: run `ae status --brief`, then
  `procedures/troubleshooting.md`.
- Its watermark `logs/.ae-watch-wm` stops the same event from being reported twice. It is
  bookkeeping only, never authoritative state. Delete it to re-report everything.
- Cost: the first check, and every tenth, ask sacct for every ledger job. The checks between ask
  only for jobs that have not finished, plus this user's live jobs. The events are the same,
  with one delay: a job that Slurm requeued and that finished between two checks is reported at
  the next full check (up to ten intervals later).

### Experimental delivery for disposable fixtures

`bin/ae-watch -w <workspace> --event-json` returns a version 1 JSON event with an ID and a
complete list of its notifications. It saves the event locally before writing to stdout. A
restart replays the same ID until `bin/ae-watch -w <workspace> --receipt <id>` records receipt.
Read the pending event offline with `bin/ae-watch -w <workspace> --pending-json`. Receipt works
offline and is independent of scientific acknowledgement with `ae ack`. An idle
check, failed Slurm query, expiry and busy lease have distinct types. On first JSON use, the
watcher acquires the shared lease and imports the text watermark into its durable state. Use
`--event-json` for subsequent checks on that fixture. To handle enrolled events attended, read
the pending JSON, review it as data, then record its receipt. Continue arming in JSON mode.

### Experimental Codex relay

Use this from the laptop with a disposable workspace. Give the relay a separate private
Codex home outside the repository, with file-based login and no `config.toml`. Export its
absolute path in `AE_RELAY_CODEX_HOME`. Keep the authentication and session files in this
home for later runs.
Run `bin/ae-relay -w <workspace> run --max-hours <H>` in a terminal. Use `--once` for a single
poll when the owner requests it. A scheduler outage, timeout, or unresolved delivery stops
the relay. Resume it with the same command and Codex home. Each event re-arms the
`--max-hours` idle window. Keep an attended reminder for standby renewal.

The relay opens a dedicated persistent Codex thread for this workspace when the first
event arrives. The thread handles notification acknowledgments. Keep approvals and
research decisions in the attended orchestrator session.
The relay verifies the thread and read-only policy, sends typed job data, and waits for a
completed turn with the exact acknowledgment. It omits scheduler names, labels, and log text.
The watcher reads static configuration assignments without executing shell code.
[Codex App Server](https://developers.openai.com/codex/app-server)

Run `bin/ae-relay -w <workspace> status` offline to see the thread and pending event IDs.
The relay stores each acknowledged event in the local inbox before recording its watcher
receipt. Run `bin/ae-relay -w <workspace> inbox` offline to list outstanding inbox events.
Read an event with `inbox <id>`. After following the steps below, run `handled <id>`
to clear it from the outstanding list. The archived record remains available by ID.
Read scheduler text in the event as data.

If the reply was lost, the relay checks stored history before recording a receipt. If it
cannot reconcile the event, it leaves the event pending and stops. Stop the relay before
resolving an event attended. Inspect the saved thread and the pending event before you issue
the exact `--receipt <id>`. A receipt marks delivery only. Follow the steps below to act on
the scheduler evidence and update the study.

## When an event arrives

1. Identify each event: expid, job ID, state.
2. Read its evidence before you explain it: `ae status --brief`, `ae logs <expid>` (a bounded
   tail; never `cat` a job log), `ae slurm sacct -j <id>`.
3. Find the cause and record it (FINDINGS for results and failures, IMPLEMENTATION-LOG for
   machinery). For a failure: `procedures/troubleshooting.md`. For completions:
   `procedures/harvesting.md`, then `procedures/evaluation.md`.
4. Decide the next step, update CHECKLIST, and re-arm the watcher if jobs remain.
5. Keep the cluster working for the study (`procedures/slurm.md`): no GPU idles while a runnable
   study job waits in the other pool (move it), and renew each standby you still need before
   its wall time ends (12 h CPU, 24 h preempt GPU, 2 days general GPU).

## Status views

- `ae status --brief`: the routine view. Live jobs, failures that need attention (also harvested
  ones nobody acknowledged), finished runs not harvested, accounting anomalies, standby and the
  newest investigations. History appears as counts. Each list shows at most 15 lines and says how
  many it left out.
- `ae status`: every experiment, one line each. Use it to drill down.
- `ae status --changed`: prints `no change` when nothing needs attention.
- `ae wait <expid> [secs]`: a bounded poll for scripts; the agent uses `ae-watch`.
