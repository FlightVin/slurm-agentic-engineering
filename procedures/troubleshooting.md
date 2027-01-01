# Troubleshooting and recovery

Read this when a job failed or hangs, when an `ae` command stops with an `ae:` error, when
`ae-watch` prints `WATCH-ERROR`, when status shows BADLEDGER or an accounting anomaly, when a
workspace document is missing, invalid or contradicts another, or when your sandbox blocked a
command. Read the evidence before you
explain anything. Prefer summaries, metrics, tables and distilled failure evidence to raw logs.

## A failed experiment

1. Read `ae logs <expid>` (a bounded tail and the per-attempt history; add `--width`, `--bytes`
   or a larger line count when the cut hides the cause; `--full` only when a slice cannot answer
   it). Never `cat` a job log. The ledger (`logs/LEDGER.jsonl`) gives the exact commit.
2. Classify: deterministic (code, configuration, data) or transient infrastructure (a stale NFS
   handle, a node fault, a full `/home`).
3. A deterministic failure stops and waits for your judgement: never auto-retry it. A transient
   infrastructure error may get ONE retry, recorded in FINDINGS with its reason. Preemption is
   not a failure: Slurm `--requeue` handles it under the same job ID.
4. Harvest the failure's evidence and record the cause (`procedures/harvesting.md`), then fix,
   resubmit or acknowledge.

## A hung job or node

The signs of a hung GPU node: the progress line stops for 10 minutes and CPU time stays flat.
Check with `ssh <node>` (`ps -o stat,wchan`, `timeout 20 nvidia-smi`), because `srun` into the
job hangs. Exclude the node in recipes and in `AE_DBG_EXCLUDE`, and add a dated line to the
card's exclude list.

## BADLEDGER and "no usable jobid"

The ledger is append-only, one JSON object per line, written by `ae submit` only. One exception:
if `ae status` shows `BADLEDGER` or `ae harvest` reports "no usable jobid", delete that single
malformed line and resubmit. Never edit a line with a valid jobid.

## Accounting anomalies

- "not in Slurm accounting (UNKNOWN)": right after a job ends this is normal; check again in a
  minute. If it persists, `ae slurm sacct -j <id>`.
- "Slurm accounting unreadable": the states are unknown, not finished. Retry; check
  `ae doctor` if it persists.
- A state that is not final while squeue does not list the job: recheck with `ae status`.

## `WATCH-ERROR` and ssh failures

`ae-watch` could not read Slurm for many checks in a row. Run `ae doctor`: it tests the ssh
ControlMaster and the round trip. A stale ControlMaster hangs rather than fails; `ae` commands
re-establish it. If ssh to Babel fails, report it to the owner. Re-arm the watcher when Slurm is
readable again.

## A command blocked by the sandbox (Codex, Antigravity, Grok Build)

A command that fails inside a sandbox usually did not reach the cluster. Typical causes: no
network, no access to `~/.ssh`, or a read-only `.git`. It is not a Slurm, ssh or job failure,
and it does not use up the one recorded retry. Not every such command did nothing: an open ssh
connection may still work in the sandbox, and `ae launch` copies files before a later step can
fail. For a submission without a job ID, follow `procedures/submission.md` to reconcile it.
Before you rerun a command that changes state, run `ae status --brief` with approval. Ask
the owner to approve the command outside the sandbox (`docs/PLATFORMS.md`, "Command classes").
If the owner declines, stop and report. Never work around the sandbox with another command. Act
on an `ae:` error only after the command ran with approval.

## `ae:` errors about the workspace

Report the error to the owner and ask. Never try another path. The same holds for the first
`ae status` (for example a copied workspace whose remote values another workspace uses: give one
of them new values only with the owner's approval).

## Workspace documents

- A document is missing (bootstrap: DOCS-MISSING): first restore a lost PROJECT.md from git
  (`git -C <host repo> checkout -- <workspace>/project/PROJECT.md`), or ask the owner; never
  rewrite the contract from memory. Then `ae init --no-claude-md` adds the other templates (it
  never overwrites); rebuild each from its sources: `git log` of the file, FINDINGS, DECISIONS,
  the ledger, Slurm.
- `config:` is INCOMPLETE: set the values it names in `project/config.sh`. INVALID (template
  placeholders left): move the file to a scratch place outside the host repository, run
  `ae init --no-claude-md`, and copy the owner's settings back. INVALID (not valid bash): repair
  the line bash names (a truncated file: compare it with git); every `ae` command that reads the
  config refuses it until then. UNVERIFIED: `ae bootstrap` and `ae paths` never run the config,
  so a line they cannot read as `KEY=value` (a command, `$(...)`, `$` inside double quotes) is
  not checked; rewrite it as a plain `KEY='value'` line.
- Two documents contradict each other: agent.md section 3 decides which one wins. Correct the
  derived document, and record the correction (a dated CORRECTION line in FINDINGS for results).
- STATE or CHECKLIST is stale or absent: rebuild it from its sources (PROJECT.md, FINDINGS,
  DECISIONS, the ledger, Slurm, git) before you start an extended sequence of experiments.
- An interrupted session left uncommitted changes: review them with
  `git -C <host repo> status -- <workspace>` and `git diff`, then commit what is correct.
- A partially completed experiment: Slurm and the ledger say what ran; harvest what finished;
  its done-predicates let a resubmission skip finished phases.
