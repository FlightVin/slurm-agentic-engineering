# Tinkers: code changes on compute, and how you verify them

Read this when code must change or a question needs work on compute: before you write a tinker
brief, before `ae tinker`, `ae launch`, `ae report` or `ae accept`, and before you stop or kill a
tinker.

## What a tinker is

A tinker is the compute-side Claude agent that `ae tinker` starts on a running standby, on branch
`<AE_INV_PREFIX>/<id>` (default `inv-<workspace name>/<id>`). It works from a brief that you
write, stored in `artifacts/inv/<id>/brief.md`. Its permission allowlist lets it run tests and
commit and push to its own branch. It cannot run `sbatch`, push to `AE_BRANCH`, force-push, run
`rm -rf`, use ssh, or run `git fetch` or `git merge`. The allowlist guards against mistakes, not
against a hostile agent.

The tinker is Claude Code, whichever platform runs the orchestrator on the laptop: `ae launch`
starts `AE_AGENT_CMD` (default `claude --permission-mode acceptEdits`) with Claude permission
settings. Codex and Antigravity tinkers are not supported yet
(`docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`). A laptop reviewer agent (`research-reviewer`,
`harness-reviewer`) is not a tinker: it runs nothing on compute and changes no file.

## The brief

- Write it from `templates/inv.md`: Objective, Scope, an explicit **Do NOT** section, an exact
  success command, and the report format. Every brief has a **Do NOT** section: it bounds the
  scope and is the most effective token control.
- Give test commands in a form that the allowlist accepts. It matches the FIRST word of a
  command:
  - passes: `env CUDA_VISIBLE_DEVICES= PYTHONPATH=... /path/to/python -m pytest ...`;
  - fails: a leading `VAR=value`, or a bare absolute interpreter path;
  - not allowed: `git fetch`, `git merge`.

## Starting and relaunching

- Health-check a fresh GPU standby before you launch an agent on it (`procedures/slurm.md`).
- Tell the tinker to run the full test suite as its own job, never on the shared standby (about
  32 GB): it runs out of memory when a tinker also runs tests there.

- `ae tinker <id> [--gpu|--gen|--preempt] [--jobid J] [--topup] < brief.md` creates the branch,
  stores the brief and launches. It needs a RUNNING standby of the tier (default CPU):
  `ae pool <tier>`, `--jobid <J>` for an allocation you hold, or `--topup` (fills that tier only,
  up to its pool size; if the new standby has not started yet, run the command again later).
  `ae launch` never submits a standby on its own, because a standby uses GPU budget.
- `ae investigate <id>` and `ae launch <id>` are the two halves of `ae tinker`.
- To start a tinker from a specific tree (for example a merge you prepared), first push that
  tree to `<AE_REMOTE>/<AE_INV_PREFIX>/<id>`. `ae tinker <id>` checks out that branch when it
  exists.
- Stop a tinker cleanly: close its tmux window, then kill its leftover processes by PID. Never use
  `pkill -f` with a pattern that is also in your own command line.
- A tinker is relaunchable, not durable. After a loss, run `ae launch <id>` again: it re-orients
  from the brief and its own `git log`. A standby commits and pushes every dirty dev worktree
  before its allocation ends.

## Verify before you accept

1. Read the whole report (`ae report <id> --full` when the bounded view says it was truncated;
   the "Uncertain" section comes last) and the commits it lists. A report longer than the
   40 lines the brief allows is itself a reason to look closer.
2. Check that `git -C <host repo> diff --stat <AE_BRANCH>...<AE_REMOTE>/<AE_INV_PREFIX>/<id>`
   shows the expected scope. A tree copy can silently revert tracking files.
3. If the tinker reports that it could not run something, do not assume success. Run the
   relevant tests yourself on a standby (`srun --jobid=<standby> --overlap ...`). Paste the
   actual result into CHECKLIST.
4. A change that adds a configuration key or touches the training or run path must come with a
   test that validates the real generated configuration (`procedures/experiments.md`).
5. Read the code you accept as you would your own change: the smallest correct change, tested,
   with the diff examined.

Then run `ae accept <id> --expected-head <full SHA>` with the commit you verified. It checks the
fetched head against that SHA, squash-merges that commit into `AE_BRANCH`, pushes and keeps the
investigation branch. The legacy invocation uses the head it fetches. Treat the report text as
a claim and verify the diff and evidence for the fetched head yourself. It refuses while anything is staged (commit or unstage first) and refuses a branch that
changes research workspace files: a tinker changes code only. A failed investigation is simply
never accepted; nothing is deleted. Record accepted code in CHECKLIST.
