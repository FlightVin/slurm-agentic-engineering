# Operator guide

This guide answers the questions an operator asks most often, in the order they come up: what to
fill in, how to set up, how work runs, and what happens when something breaks.

## 1. What do I fill in manually?
You name the research workspace (for example `research/01-Dec-18-2026/`), and you tell the agent
whether to create it or resume it. Paths below are inside that workspace. You own two kinds of
document, which the agent drafts with you, and two config values:
- **`project/PROJECT.md`** — the science: question, hypothesis, how a run executes, where data lives, and
  what a finished experiment must emit. This is where your project plugs in. You can write it
  yourself (in `research/<name>/project/PROJECT.md` before the first run), or give the agent a
  specification file: it keeps your original verbatim in `project/owner/` and builds PROJECT.md
  from it without changing its meaning. Every later instruction you give is appended to
  PROJECT.md as a dated amendment, verbatim; the agent keeps an index of the requirements in force.
- **`artifacts/exp/<expid>.sh`** — one per experiment, about 15 lines, from `templates/exp.sh`.

The two config values are `AE_REMOTE_REPO` and `AE_BRANCH` in `project/config.sh`. `ae init` writes
the workspace's own remote root, tinker prefix and standby names. The rest of `config.sh` is
Babel's measured configuration. Edit more only if Babel's quotas change (`ae doctor` shows the
live values) or you port the harness to another cluster. Nothing else needs editing.

## 2. One-time setup
Do these steps once per project and laptop. On a new project the agent's first run does steps 2, 3, 4 and 6
for you (`procedures/first-run.md`).
1. **`~/.ssh/config`** (once per laptop). Set `ControlMaster auto`, `ControlPath ~/.ssh/cm-%r@%h:%p`,
   `ControlPersist 10m`, `ServerAliveInterval 15`, and add a `Host babel-*` wildcard for compute
   nodes. This is **mandatory**: without multiplexing, authentication took 5–31 s per command.
2. **Keep the harness out of the project's history.** Add `/slurm-agentic-engineering` and
   `.DS_Store` to the project's `.git/info/exclude` (the first also matches a symlinked harness;
   the second keeps Finder files from blocking `ae submit`). Do not exclude `research/`: the project tracks it.
   `ae` takes the host repository from the harness path you call it by. For a symlinked harness,
   call it through the symlink (or from the host root); from inside the link target, set
   `AE_REPO=<host repository>`. `ae paths` shows the result (`host repo`).
3. **`ae -w research/<name> init --no-claude-md`** creates the workspace from `templates/workspace/` (including
   the Babel `project/cluster/CARD.md` and `project/cluster/BABEL.md`, and `reports/report.md`).
   Then set `AE_REMOTE_REPO` and `AE_BRANCH` in `project/config.sh`, and commit the workspace.
   Every later command takes the same `-w research/<name>`; the commands below omit it.
4. **`ae setup`** creates `$AE_REMOTE_ROOT/{jobs,code,work,out,results,inv,run}` on the cluster
   (`~/ae/<repo>-<name>-<hash>/`). It verifies ssh,
   git remote access, the QOSes you hold, live quotas against `config.sh`, and /home space.
   With `AE_GROK_WORKER_BIN=auto` it also saves a qualified Grok build on the cluster.
5. **`ae pool cpu`** (optional, when tinkers will run) starts CPU standby capacity.
6. **Self-tests:** `ae submit ae-smoke && ae submit ae-smoke-dep --after ae-smoke`, and
   `ae submit ae-smoke-gen` for the general pool.

## 3. What command starts the orchestrator?
Start one agent in `<repo>/slurm-agentic-engineering`: `claude` for Claude Code, or Codex,
Antigravity or Grok Build with the command lines in `docs/PLATFORMS.md` ("Start"), which also
explains their approvals and limits. `bin/ae-grok` starts Grok Build there in ask mode, and `bin/ae-codex` starts Codex CLI there in supervised mode. Then say *"Resume the research workspace `research/<name>/`."*
(or *"Create the research workspace `research/<name>/` from my specification `<file>`."* for a new
one). There is no server. The harness's `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex,
Antigravity, Grok Build) leads to `agent.md`, the short operating contract; the agent reads the
procedures in `procedures/` only when an action needs them. Codex, Antigravity or Grok Build
started in the project root needs the host `AGENTS.md`, and Grok Build also a copy of its ask
rules (`docs/PLATFORMS.md`, "Host-root start").
If you start Claude in the project root instead, either say "Read and follow
`slurm-agentic-engineering/agent.md`" first, or give the project a `CLAUDE.md` that imports
`agent.md`: `ae init` without `--no-claude-md` writes one. Commit it in the host repository: an
untracked `CLAUDE.md` makes the tree dirty, and `ae submit` refuses a dirty tree. The session
runs `ae -w <workspace> bootstrap` (read-only), reads what it lists (`logs/STATE.md`,
`logs/CHECKLIST.md`, the newest handover, and the contract part of `project/PROJECT.md`), runs
`ae status --brief`, and is ready to work. Add `slurm-agentic-engineering/bin` to `PATH`, or
call `./slurm-agentic-engineering/bin/ae`.

## 4. How do I specify a hypothesis/experiment?
Tell Claude in plain words. It writes `artifacts/exp/<expid>.sh`:
```bash
#EXP gpus=1 cpus=4 time=08:00:00 after=<other-expid>
# HYPOTHESIS: <one or two lines>
phase <name> "<done-predicate>" "<command>"
```
`after=<other-expid>` is the same as `ae submit --after`.
`ae` routes `gpus=0` to the CPU QOS automatically. The done-predicate makes a requeue cheap: a
finished phase must be skippable in seconds.

## 5. How does it start and brief a tinker?
```
ae tinker <id> < brief.md          # branch + brief + launch, one step
ae tinker <id> --gpu < brief.md    # GPU standby; scoped workers still see no GPU
```
The brief (from `templates/inv.md`, saved in `artifacts/inv/<id>/brief.md`) states the Objective, the Scope, a **Do NOT** section, a
Success criterion as an exact command, and the report format. Select the compute client with
`--provider codex`, `--provider claude` or `--provider grok`, or set `AE_WORKER_PROVIDER`. A new
workspace has no default, unless your personal defaults set one (`docs/REFERENCE.md`,
"Personal defaults"). `procedures/tinkers.md` explains the setup of each client and the
Grok worker. `ae doctor` checks a configured Grok worker.
A scoped tinker receives the brief and a private snapshot. It cannot submit jobs, push to the
authoritative branch, force-push, or ssh out. An existing `AE_AGENT_CMD` keeps the legacy
Claude Code launcher, its allowlist and its git commands.

## 6. How does validated code get promoted?
```
ae report <id>     # its report + the commits on its branch
ae accept <id>     # squash-merge into the authoritative branch, push
```
You review before you accept. `ae accept` refuses while anything is staged, because the squash
commit takes the whole index, and it refuses a branch that changes research workspace files. The tinker branch (`<AE_INV_PREFIX>/<id>`) stays as the archive of work in progress.
A failed investigation is simply never accepted; nothing is deleted.

## 7. How does it launch an experiment?
```
ae submit <expid> [--after a,b] [--replace]
```
The steps, in order:
1. Check that the laptop is on `AE_BRANCH`.
2. Refuse a dirty code tree (every research workspace is left out of the check).
3. Refuse if this workspace's last job for the expid is still queued or running, by its ledger job
   id, unless `--replace` is given. Another workspace's job with the same expid does not count.
   Then push and resolve the sha. With `--allow-dirty`, commit the code changes first (never
   workspace files); if that commit fails or leaves anything dirty, stop without submitting.
4. Resolve the pool (`part=general|auto`), then check its submit quota: refuse when it is full (the
   job being replaced counts as freed only when it is in that pool). Over the GPU quota, only
   print a note: the job pends.
5. Generate a self-contained job script, check its syntax, and copy it to the cluster.
6. Create a **detached worktree** at that sha (once per expid and code id; a sparse checkout without the research workspaces).
7. With `--replace`, cancel the live job now, after every other step passed. Then `sbatch`, and
   write the ledger line, which records the project `sha` and the recipe `expsha`.

Dependencies use `afterany`, and each job checks its own precondition. Related commands:
`ae cancel <expid>`, `ae slurm ...` (quoted Slurm queries; job control on any job of your Slurm user), `ae attach [tier]`, and `ae investigate <id>` / `ae launch <id>` (the two
halves of `ae tinker`).

## 8. How do results return?
The job writes small distillates to `$AE_RESULTS`. Then run:
```
ae harvest          # anything finished and not yet harvested
```
Runs are keyed by the code id (a hash of the commit's tree without the research workspaces),
so a research-only commit keeps the same `$AE_RESULTS` and pinned worktree.

For each finished experiment, `ae harvest`:
- rsyncs into `artifacts/results/<expid>/` and appends one line to `logs/FINDINGS.md`;
- saves a 40-line log tail;
- copies the generated job script to `artifacts/results/<expid>/job.sh`, so the folder fully describes what
  produced it.

It marks nothing it could not read or copy: an ssh failure, a failed or partial rsync, or a remote
with artifacts of which none were copied leaves the experiment unharvested. It copies into a
staging folder first and touches the previous harvest only after the copy is verified, so a
failed re-harvest leaves the previous one as it was. If the previous harvest cannot be moved
aside (for example a read-only folder), nothing changes and harvest says how to fix it. Content
without a marker (after you deleted `.harvested` to re-harvest) moves aside to `.prev-unmarked-*`.
A staging folder left by an interrupted harvest is removed by the next one. `ae harvest` exits 1
when a finished job could not be harvested, or when Slurm accounting cannot be read. The job
preamble records each job that runs in `.ae-jobs` in its results directory, which all jobs of the
same code and recipe share. A job not in that record (or without a results directory) did not
run its script there: harvest copies nothing, says so, and exits 1. The agent decides why and
what to do: resubmit, or `ae harvest <expid> --never-ran` to record it (FINDINGS `never-ran`;
the marker gains `nostart=<job>`; the folder keeps what it holds). Results written before the
record existed are harvested as before. The
marker `artifacts/results/<expid>/.harvested` holds the code id, the recipe hash and the job id, so a
resubmission with the same code and recipe is harvested again. The previous harvest moves to
`artifacts/results/<expid>/.prev-<oldjob>-<time>/`. Such a resubmission writes to the same `$AE_RESULTS` directory
on the cluster, so phases whose done-check already passes are skipped. To recompute them, change the
recipe (a new `expsha`) or remove the old outputs first.

The harvest is capped at `AE_HARVEST_MAX_KB` per experiment (default 20 MB). If a job wants to
return more, fix the job; raise the cap only as a deliberate decision. Checkpoints and datasets
never come home.

## 9. How does it decide the next experiment?
You and Claude read `artifacts/results/` and `logs/FINDINGS.md`, update `logs/STATE.md` and
`reports/report.md`, and write the next `artifacts/exp/*.sh`. Submit pre-declared chains up front
with `--after`, so they need no supervision. Record judgement calls in `logs/DECISIONS.md`.

**Automatic harvest:** run `bin/ae-watch -w <workspace>` as a background task (Claude Code). It
wakes the agent only when a job ends, and the agent then runs `ae harvest`. Under Codex, the
agent asks you to run the watcher in a terminal and to paste its line back when it exits
(attended mode, `docs/PLATFORMS.md`, "Monitoring"). Do not build an agent polling loop
(`procedures/monitoring.md`). A scheduled check-in (for example Claude Code's `/loop`) is fine
when the owner asks for one.

**Failures stay visible.** A harvested failure stays under "failures needing attention" in
`ae status --brief` until the agent resubmits it or records its review with
`ae ack <expid> -m "<reason>"` (a FINDINGS line). Successes appear as counts, so the routine view
stays short however long the study runs; `ae status` lists every experiment.

## 10. How does standby work?
Babel has three standby tiers:
- **CPU** — `preempt_cpu_qos`, 0 GPUs, separate quota.
- **preempt GPU** — each uses 1 of the preempt GPU quota.
- **general GPU** — each uses 1 of the general GPU quota; not preemptible.

Start times are not fixed; the agent measures them on the first run (`project/cluster/CARD.md`).
`ae pool cpu` holds CPU standby only. Plain `ae pool` also holds GPU standby in both pools (4 GPUs
of quota with the default sizes), and `--gpu` takes whichever GPU standby is running. Which tiers to
hold is the owner's preference or the agent's measured choice. Tinkering defaults to CPU.

Each standby holds a long-lived tmux server, and tinkers attach to it as windows. Recovery works
as follows:
- Because of `--requeue`, a preempted standby returns under the same JobID by itself.
- `ae pool` replaces a standby only when it ends for good, normally at its wall-time limit (12 h
  CPU / 24 h preempt GPU / 2 days general GPU).
- `ae launch` stops if no standby is running. `ae launch <id> --topup` fills that tier only, up to its pool size.
- `AE_DBG_EXCLUDE` in config.sh keeps standbys off known-bad nodes.

## 11. What happens after preemption/reboot?
- **Experiment preempted** → Slurm requeues the same JobID. The pinned worktree is unchanged, and
  finished phases skip in seconds. You do nothing.
- **Standby preempted** → it returns by itself under the same JobID. Before it ends, it **commits and pushes
  every dirty dev worktree**.
- **Tinker lost** → run `ae launch <id>` again. The tinker re-orients from the brief and
  its own `git log`.
- **Laptop restarted** → start the agent in `<repo>/slurm-agentic-engineering` (any platform), and
  name the workspace to resume. The session held no state; the newest handover says where it
  stopped. To change platform mid-study, ask for a handover first (`docs/PLATFORMS.md`,
  "Switching platforms during a study").
- **A job genuinely FAILED** → read `ae logs <expid>` for a bounded slice, and `logs/LEDGER.jsonl`
  for the exact sha. The harness never retries it automatically; this is by design.

## 12. What does a fresh session read first?
`CLAUDE.md` → `agent.md` (auto-loaded; Claude Code), or `AGENTS.md` → `agent.md` (read in full;
Codex, Antigravity, Grok Build) → `bin/ae -w <workspace> bootstrap`. Bootstrap is
read-only and offline. It names the workspace's condition (for example RESUME, MISSING,
FIRST-RUN-INTERRUPTED, LEGACY, RESET, CONFLICT), the procedure to follow, and the exact files and
line ranges to read: on a resume, `logs/STATE.md`, `logs/CHECKLIST.md`, the newest handover(s)
and the contract part of `project/PROJECT.md` (plus the amendments when the requirements index is
not proven current). Then `ae status --brief`. The cluster card, FINDINGS, the report and the
procedures are read on demand (agent.md section 11).

## 13. Can several studies share one project?
Yes. Create one workspace per study (`ae -w research/<name> init --no-claude-md`). Each has its own config,
ledger, cluster directory, tinker branch prefix and standby names, so their jobs, results and
branches never mix. Commands act only on the workspace you name. To start a fresh study, create a
new workspace rather than resetting an old one. Run `ae setup` once for each new workspace: it
creates the workspace's own cluster directory (`ae submit` also creates the folders it writes to).
