# Experiment design and recipes

Read this when you design or change an experiment: before you write or edit an
`artifacts/exp/<expid>.sh`, choose dependencies, or release a new run family.

## Design

1. Start from the question. Write the hypothesis in the recipe (`# HYPOTHESIS:`) and in
   CHECKLIST. Say which result would support it and which would refute it.
2. Read the amendment text of every owner requirement that bears on the experiment (the index
   line is only a pointer).
3. Plan the controls, the baselines, the ablations and the sanity checks with the experiment,
   not after it. An experiment without the comparison that interprets it does not test anything.
4. Check that the experiment distinguishes the hypotheses, and list the implementation or
   evaluation artifacts that could produce the same result. Add the check that excludes each.
5. Keep the data that drives selection decisions apart from the data of reported evaluation, as
   `project/PROJECT.md` specifies.
6. Decide what the job must emit to `$AE_RESULTS` (a small distillate: metrics, tables, the
   numbers that the report needs) and what stays on compute storage.

## Recipes

- Write one `artifacts/exp/<expid>.sh` per experiment, from `templates/exp.sh`. It has a header
  line such as `#EXP gpus=1 cpus=4 time=08:00:00 part=preempt` and a few `phase` steps:
  `phase <name> "<done-predicate>" "<command>"`. Header keys: `gpus`, `cpus`, `time`, `mem`,
  `part=preempt|general|auto`, `gtype`, `constraint`, `exclude`, `after=<expid,...>`.
- Give expids a project prefix and use plain names (letters, digits, `.`, `_`, `-`).
- Every phase needs a cheap done-predicate, so a requeue skips finished work in seconds.
  Export every variable a phase uses.
- Write anything that a later experiment consumes to a project path on compute storage
  (`PROJ_DATA`), never to `$AE_RESULTS`. `$AE_RESULTS` is keyed per run, so another experiment
  cannot find it.
- Escape `$` in double-quoted phase strings. Otherwise the shell expands the variable when it
  defines the phase, not when the phase runs. Grep the generated recipe for unescaped variables.
- Requeue after a checkpoint: a job that saves a checkpoint on the preemption notice and exits
  ends FAILED, and Slurm does not requeue it. Make the recipe call `scontrol requeue` on that
  exit code (`templates/exp.sh` shows the pattern).
- Pin node features for reproduction. Nodes with different CPU instruction sets can give
  different simulator states. Set the same `constraint=` (for example `avx512f`) on every pool.
- Fail fast in a precheck when an allocated GPU already holds memory.
- Run the full test suite as its own job, not on a shared standby (about 32 GB): it runs out of
  memory when a tinker also runs tests there.

## Dependencies

Use `--after <expid>` (or `after=` in the header). `ae submit` turns it into `afterany`, and each
child checks its own precondition (`$AE_AFTER_JOBS` holds the parent job ids). If a parent fails
or is cancelled, its dependents become runnable. Before they start without their input, hold
them (`ae slurm hold <id>`) or re-point them (`ae slurm update <id> Dependency=afterok:<new>`).
Submit pre-declared chains up front with `--after`, so they need no supervision.

## Canary runs and generated configuration

- A run family is a set of runs that share one new code path or configuration. Release a new
  run family as ONE canary first: a single first run. Wait for its first real training or
  metrics line (`ae logs <expid>`) before you release the rest.
- A change that adds a configuration key or touches the training or run path must come with a
  test that validates the **real generated configuration**, not only unit fixtures.
- Before a fleet, check the generated recipe and job script of the canary (the harvested
  `artifacts/results/<expid>/job.sh` is the complete script).
