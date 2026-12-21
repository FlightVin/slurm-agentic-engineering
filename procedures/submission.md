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
  dirty, and never retries a failed submission. It prints one line per action; done entries go
  to `<queue-file>.done` (bookkeeping only). It runs until it is stopped, so its exit never wakes
  you: read its output at each watcher event. Run at most one per workspace; check for one as for
  `ae-watch` (`procedures/monitoring.md`). Claude Code: run it as a background task. On a
  platform whose background output you cannot read later, give the owner the exact command to
  run in a terminal, or do not use `ae-topup`. Never leave it running detached or unwatched.
  After it stops, run `ae status --brief` before you submit by hand: a job submitted just before
  the stop may lack its ledger line.
