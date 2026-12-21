# Slurm operations on Babel: standby, job control, storage

Read this before you hold standby (`ae pool`), control jobs (`ae slurm`), move work between
pools, or clean up storage. The numbers are in `project/cluster/CARD.md` (read it; it is the
source of truth for numbers) and `project/cluster/BABEL.md` (the full reference: grep it).

## Standby

- A standby is a long-running placeholder job that holds a node, so a tinker or a check can
  start at once. Tiers: `cpu` (`preempt_cpu_qos`, 0 GPUs, a separate quota), `gpu` (preempt GPU,
  counts against the preempt GPU quota), `gen` (general GPU, not preemptible).
- Hold only the tiers the work needs: `ae pool cpu` for CPU tinkers; GPU standby only when GPU
  work is expected (`ae pool gpu`, `ae pool gen`, or `ae pool` for all three, which is 4 GPUs of
  quota with the default sizes). `ae pool <N> [M]` holds N CPU and M preempt-GPU standbys; it
  never covers `general`.
- Track each standby's expiry and renew it before it lapses: 12 h CPU, 24 h preempt GPU, 2 days
  general GPU. A preempted standby returns by itself under the same job ID. `ae pool` replaces a
  standby only when it ended for good. An ambiguous submission pauses the pool. Reconcile its
  exact comment and job accounting before you run `ae pool --confirm-absent <comment>`.
  A `launch_failed_requeued_held` reason needs an operator check of the exact job
  before any release.
- Health-check a fresh GPU standby before you launch an agent on it. `ae attach [tier]` prints
  the command to open a shell in the oldest running standby.
- Standby names are per workspace (`AE_DBG_*_NAME`). A standby saves only the dev worktrees under
  its own `AE_REMOTE_ROOT`, so a tinker must run on a standby of its own workspace.

## Job control

- The owner allows you to start, hold, update, release, requeue and cancel any job of their own
  Slurm user, including jobs you started in earlier sessions or from another workspace. Start jobs
  with `ae submit` and `ae pool`. Control them with
  `ae slurm hold|update|release|requeue|requeuehold|cancel <jobid> ...`, by job ID: it refuses
  other users' jobs and quotes every argument. `ae cancel <expid>` cancels this workspace's live
  job of an expid.
- Act on a job that is not in this workspace's ledger only for a clear reason (for example a
  stale standby or a leftover job of yours), and record it in `logs/DECISIONS.md`.
- Use `ae slurm squeue|sacct|sinfo|sprio|sstat|show ...` for read-only queries.
- Move pending work to a pool with free GPUs when the site allows it:
  `ae slurm hold <id>`, `ae slurm update <id> Partition=<p> QOS=<q>`, `ae slurm release <id>`.
  Stay inside the project's GPU budget. Never cancel running work for priority.

## Storage

- `/home` is 100 GB and is the only filesystem the login node sees. A full `/home` kills every
  running job at its next write. Never write checkpoints under `$AE_RUNDIR`.
- `/data/user_data/$USER` (500 GB) mounts on compute nodes only: inspect it from a CPU job.
  Datasets and checkpoints go to `PROJ_DATA` there.
- On Babel, this workspace's `AE_REMOTE_ROOT` (`~/ae/<repo>-<name>-<hash>`) holds `code/` (pinned
  worktrees), `jobs/` (generated job scripts), `out/` (Slurm logs; read them with `ae logs`),
  `results/` (distillates before harvest), `run/` (per-run scratch), `work/` (tinker dev
  worktrees) and `inv/` (tinker briefs and agent logs).
- Clean up compute storage only under the owner's rule for it (for example below a free-space
  threshold). `ae prune [--yes]` removes pinned worktrees of finished and harvested runs of this
  workspace only; it is a dry run without `--yes`.

## Projects and workspaces that share a remote or an account

`ae init` gives each workspace a unique `AE_INV_PREFIX` (tinker branches), `AE_REMOTE_ROOT` and
standby names in `project/config.sh`. Keep them unique when you edit them. Give each project its
own `AE_REMOTE_REPO`, and give expids a project prefix. Otherwise another workspace's standby
with the same name could be picked for your tinkers, and its results under the same remote root
could satisfy your phases' done-checks.

## Bad GPU nodes

Bad GPU nodes are real and dated. Keep the card's exclude list current, and put such nodes in
recipes (`exclude=`) and in `AE_DBG_EXCLUDE`. Fail fast in a precheck when an allocated GPU
already holds memory.
