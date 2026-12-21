# Submission, pools and fleets

Read this, together with `project/cluster/CARD.md`, before the first submission of a session,
before you choose or change a pool, and before you submit a fleet or forecast capacity.

## What `ae submit <expid> [--after a,b] [--replace]` does

1. Checks that the laptop is on `AE_BRANCH`.
2. Refuses a dirty code tree. Every research workspace is left out of the check, so research
   state never blocks a submission. A file in `research/` outside every workspace counts as code.
3. Refuses when this workspace's last job for the expid is still queued or running (by its
   ledger job id), unless `--replace` is given. Another workspace's job with the same expid does
   not count. Then it pushes and resolves the commit. With `--allow-dirty` (only when the owner
   asks), it first commits the code changes (never workspace files) to `AE_BRANCH`; if that
   fails or leaves anything dirty, it stops without submitting.
4. Refuses a commit with no project code outside the workspaces (code id `da39a3e`).
5. Resolves the pool (`gpus=0` → `preempt_cpu_qos`; `part=general` → `normal`; `part=auto` →
   the pool with the earlier estimated start), then checks that pool's submit quota. Over the
   GPU quota it only prints a note: the job pends until GPUs free.
6. Generates the job script (requeue, a 2-minute preemption signal), checks its syntax and copies
   it to the cluster. Creates a detached, sparse worktree at the commit, once per expid and code
   id.
7. With `--replace`, cancels the live job only now, after every other step passed. Then
   `sbatch`, and appends the ledger line: expid, jobid, commit `sha`, recipe hash `expsha`, code
   id `code`, deps, time.

Runs are keyed by the **code id**, a hash of the commit's tree without the research workspaces.
A research-only commit therefore reuses the pinned worktree and the finished phases; the ledger
still records the exact commit. The recipe is pinned too (`expsha`), because the clean-tree check
leaves the workspaces out. A requeue re-enters the identical tree.

Commit the workspace (agent.md, invariant 5) after a submission or a batch of them.

## Choosing a pool

Babel has two GPU pools: `preempt` (preemptible, longer wall) and `general` (not preemptible,
2-day wall), and the CPU-only `preempt_cpu_qos`. Pick a pool per experiment with
`#EXP part=preempt|general|auto`.

- No pool is prescribed. Choose by (a) the owner's stated preference, or (b) the fastest result
  by current measurement: the verified limits in CARD.md, the queue state, `part=auto`, and
  `bin/ae-capacity -w <workspace>`. If the owner has not stated a preference and the choice
  matters (cost, preemption risk, a large fleet), ask.
- Record each choice and its reason in `logs/DECISIONS.md`. The card's "Suggestions" are starting
  defaults, not rules and not owner instructions (an owner preference is a PROJECT.md amendment).
  Queue conditions change: re-measure before a large submission.
- Use the limits you verified in CARD.md, not remembered numbers.
- CPU-only work runs only on `preempt_cpu_qos`, because both GPU QOSes have
  `MinTRES=gres/gpu=1`. `ae` routes `gpus=0` there automatically. Use it for tinkers, audits,
  data checks and disk-usage scans. Measure its queue like the others.
- Ignore `maxlab*` QOSes, even when `ae doctor` shows them as held.
- `part=auto` uses `sbatch --test-only` estimates. They break a tie; they do not promise a start.

## Forecasts and fleets

- Forecast from measurements (`bin/ae-capacity -w <workspace> [hours]`): GPU-hours received,
  median wait, preemption rate. Give three scenarios: one pool only, the measured mix, and
  everything available. When the owner asked for it, report the GPU-hours before you submit a
  large fleet.
- Release a fleet only after its canary printed its first real metrics line
  (`procedures/experiments.md`).
- Keep GPUs busy. No GPU idles while a runnable study job waits. If one pool has free GPUs and
  the other has pending jobs, move the pending work when the site allows it (`procedures/slurm.md`,
  "Job control"). Stay inside the project's GPU budget.
- `bin/ae-topup -w <workspace> <queue-file> [interval]` submits an ordered queue, one
  `<expid>|<main|gen>|<after-expids or ->` per line (a relative path is relative to the
  workspace). It respects each pool's submit cap, moves a job when its pool differs from the
  line, fills an idle `general` GPU from the pending `preempt` work, waits while the code tree is
  dirty, and pauses for reconciliation if a submission returns no job ID. It prints one line per action.
  Done entries go to `<queue-file>.done` (bookkeeping only). Use an attended terminal and monitor
  its output. Run at most one per workspace. List candidates with
  `ps -eo pid,args | grep '[a]e-topup'` and confirm the workspace as for `ae-watch`
  (`procedures/monitoring.md`).
- On `TOPUP-SUBMIT-FAILED`, the process exits. Reconcile any in-flight or ambiguous
  submission before restarting or submitting by hand. Compare the ledger to the scheduler's
  own queue and accounting records for the user, using the job name and submission time to
  identify candidates. Inspect any matching job to verify workspace ownership. Brief status
  omits jobs missing from the ledger. If you cannot prove the outcome, keep submissions paused
  and record the unresolved attempt in the handover.

### Experimental durable top-up

Both modes use the workspace lease and record intent before submitting. If an SSH reply is
lost, inspect the journal with `--durable-status` and reconcile it before restarting either mode.
A workspace with an enrolled durable queue uses durable mode. The watchdog stops the submitter
on supervisor loss. The submitter checks its watchdog before dispatch and during idle waits.

Use `bin/ae-topup -w <workspace> --durable <queue-file>` only on a separately approved disposable
fixture. Use only this mode on that workspace. `--durable-status` reports the local lease, queue
digest and pending submission. `--durable-stop` requests a stop without targeting a PID. The
mode freezes the enrolled queue and records an intent before submission. An ambiguous attempt
blocks restart. The operator reconciles the exact attempt with Slurm before using
`--durable-resolve <job-id>` or `--durable-resolve confirmed-absent`. Use the latter only after
independently proving the attempt never created a job. The journal requires the former ID to
match a new ledger entry. If Slurm accepted the job before its ledger entry was recorded, keep
the queue paused and preserve the scheduler evidence. Durable top-up checks the expected
partition before submission and leaves cross-pool moves to the operator. Its status preserves
any returned route mismatch for inspection.

Use `ae-capacity --strict` in a disposable fixture to require a successful accounting response.
Exit 4 means the capacity is unknown. This mode reads plain configuration assignments.
