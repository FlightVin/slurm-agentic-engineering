# slurm-agentic-engineering

This harness lets an AI agent (Claude Code) on your laptop run a research project on **CMU Babel**.
The agent plans the work and submits Slurm jobs that are pinned to a commit. It gives code changes
to tinkers (agents on compute nodes), brings small results home, and keeps the scientific state in
a few short documents. Slurm stays the only source of truth for job status.

**It ships tuned for Babel.** The config template, the cluster card and the cluster reference
contain Babel's measured pools, QOSes, quotas, storage layout and known traps. A new Babel project
sets two values in the workspace's `project/config.sh` and runs. To port the harness to another
cluster, edit `project/config.sh` and the cluster card; nothing in `bin/` or `lib/` names a cluster.

- **Operating manual for the agent:** [`agent.md`](agent.md). `CLAUDE.md` loads it. It also sets the
  writing standard for every document the agent writes, and lists the rules learned on Babel.
- **Design:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · **Operator Q&A:** [`docs/OPERATOR.md`](docs/OPERATOR.md)
- **History:** [`examples/`](examples/README.md) — the full record of a finished Babel study (read-only).

## Terms

- **authoritative branch** (`AE_BRANCH`): the branch whose commits runs are pinned to.
- **pinned**: a job runs an exact commit that cannot change while it is queued.
- **tinker**: a compute-side Claude agent that changes code on its own branch (`inv-<name>/<id>` by default).
- **standby**: a long-running placeholder job that holds a node, so a tinker or check can start at
  once (`AE_DBG_*` settings).
- **pool**: a partition + QOS pair: `preempt`/`preempt_qos`, `general`/`normal`, and CPU-only
  `preempt`/`preempt_cpu_qos`.
- **tier**: the pool a standby uses: `cpu`, `gpu` (preempt GPU) or `gen` (general GPU).
- **distillate**: the small result files a job writes to `$AE_RESULTS` for harvest.
- **host repository**: the project repository that contains the harness.
- **research workspace**: one directory in the host repository, for example
  `research/01-Dec-18-2026/`, that holds all research state of one study (below). The harness
  holds none.

## Research workspaces

The harness is reusable code. Each study keeps its state in its own research workspace in the
host repository. The host repository tracks `research/`; the harness stays out of its history.

```
<host repository>/
├── research/
│   └── 01-Dec-18-2026/          any name; one directory per study
│       ├── artifacts/   exp/ (recipes), inv/ (tinker briefs), results/ (harvested), figures, audits
│       ├── handover/    session handovers
│       ├── logs/        STATE, CHECKLIST, FINDINGS, DECISIONS, IMPLEMENTATION-LOG, LEDGER.jsonl, YYYY-MM.md
│       ├── project/     PROJECT.md, config.sh, cluster/ (CARD.md, BABEL.md), specifications
│       └── reports/     report.md, the primary research report
└── slurm-agentic-engineering/   this harness
```

- You name the workspace; the agent never chooses one. Every command takes it, before the
  command: `ae -w research/01-Dec-18-2026 <command>` (or `AE_HOME`). A relative path is relative
  to the host repository root, from any working directory.
- Without a workspace, `ae` refuses to run. It never falls back to the harness directory, and it
  refuses a workspace inside the harness.
- A host repository can hold several workspaces. `ae init` gives each one its own cluster
  directory (`AE_REMOTE_ROOT`), tinker branch prefix and standby names. `ae submit --replace`,
  `ae cancel` and `ae-topup` find live jobs by the workspace's ledger job ids, never by job name;
  standbys are found by their workspace-specific names.
- `ae submit` leaves every workspace out of its clean-tree check and its `--allow-dirty`
  autocommit, so research state never blocks a submission or enters a code commit. The agent
  commits workspace changes in their own commits.
- Runs are keyed by a **code id**: a hash of the commit's tree without the workspaces. A
  research-only commit therefore reuses the pinned worktree and the finished phases. Pinned
  worktrees on Babel are sparse checkouts without the workspaces, so research state does not
  fill `/home`. `ae accept` refuses a tinker branch that changes a workspace.
- A file in `research/` outside every workspace still counts as dirty code. On macOS, Finder
  can create `research/.DS_Store`; add `.DS_Store` to the host's `.git/info/exclude` (the
  agent's first run does this), or to your global git ignore file.
- A workspace path may not contain `"`, `\`, `*`, `?`, `[`, `]` or control characters, and
  git must not ignore it or any file in it (the host repository tracks it; `ae init` refuses
  and `ae doctor` warns when a rule such as `logs/`, `*.log` or `*.pt` would hide workspace
  files). The fix that keeps such project rules: add `!/research/<name>/**` (the workspace) as
  the last line of the host `.gitignore`; `ae init` prints the exact line. Expids
  and tinker ids are plain names (letters, digits, `.`, `_`, `-`).
- `lib/workspace.sh` is the single definition of the layout and of these rules.

## Quick start

```bash
cd ~/path/to/your-project          # a git repo with a GitHub remote
git clone git@github.com:FlightVin/slurm-agentic-engineering.git && cd slurm-agentic-engineering && claude
```
Then give the agent one line:

> Initialise the research workspace `research/01-Dec-18-2026/`.

To continue it in a later session: *"Resume the research workspace `research/01-Dec-18-2026/`."*
On the first start, `ae -w <workspace> paths` reports the workspace as missing (or as not
initialised, if you created its folders yourself), and the agent runs
the **First run** procedure in [`agent.md`](agent.md). In that procedure, the agent:

1. excludes the harness from your project's history and creates the workspace (`ae init`);
2. asks you a few questions in one message: authoritative branch (`AE_BRANCH`), what to do with uncommitted files,
   Babel clone path, what the project is for, pool preference, and (when you work from the host
   root) whether to install the host-root permission settings;
3. writes `project/config.sh`, clones the project on Babel, and runs `ae setup` and the self-tests;
4. verifies the GPU, CPU and time limits of `preempt` and `general`, and measures the queues;
5. writes `project/PROJECT.md` with you, and reports.

If ssh to Babel is not set up yet, the agent stops and asks (see "Before you start").

The harness's `.claude/settings.json` pre-approves every `ae`, `ae-watch`, `ae-capacity` and
`ae-topup` command, every test (`bash tests/...`, `python3 tests/...`), `bash -n`, `date`, and
read-only `git status/log/diff`. Claude Code reads it only when Claude starts in the harness directory. If
you start Claude in the host root instead, put these entries in
`<host>/.claude/settings.local.json` and add `.claude/settings.local.json` to the host's
`.git/info/exclude` (so the file never makes the tree dirty for `ae submit`).
`templates/host-settings.local.json` is that file, ready to copy (the agent offers this in its
first run). Its entries include:
`Bash(./slurm-agentic-engineering/bin/ae *)`, `Bash(./slurm-agentic-engineering/bin/ae-watch *)`,
`Bash(./slurm-agentic-engineering/bin/ae-capacity *)`, `Bash(./slurm-agentic-engineering/bin/ae-topup *)`,
the same four without the leading `./`,
`Bash(bash slurm-agentic-engineering/tests/*)`, `Bash(python3 slurm-agentic-engineering/tests/*)`.
Do not copy the harness's own `bash tests/*` and `python3 tests/*` entries: from the host root
they would match the project's own tests. The migration and reset scripts
(`scripts/*.py`) are not pre-approved: they ask each time. Run printed `ae` commands in their
relative form. Slurm access goes
through `ae slurm` (part of `ae`): it quotes every argument, so no argument can chain a remote
command. Its job control (cancel, hold, release, requeue, requeuehold, update) accepts any job of your own
Slurm user and refuses other users' jobs. Anything else (project files, `ssh`, `git push`,
`git -C <host repo> ...`) still asks. The workspace and the project code are outside the harness
directory: to let the agent edit them without a prompt per file, type `/add-dir ..` once in
Claude. Alternatively, start Claude in
the project root and say "Read and follow `slurm-agentic-engineering/agent.md`. Resume the research
workspace `research/<name>/`."

The manual steps further below are the same procedure, for reference.

> ### Let the agent do the work
> You do not have to type the `ae` commands yourself. Start Claude in the harness directory
> (`cd slurm-agentic-engineering && claude`), name the workspace, and ask in plain language. The agent knows every
> command from `agent.md`. For example:
> - *"Check the setup and tell me what is missing."*
> - *"Run `ae doctor` and tell me if anything is wrong."*
> - *"Run the Babel self-tests and tell me when they pass."* — it submits `ae-smoke`,
>   `ae-smoke-dep` and `ae-smoke-gen`, watches them with `ae-watch`, and harvests.
> - *"Help me write PROJECT.md."* — it interviews you and writes the objective, success
>   criteria, run entry point and `PROJ_DATA` path.
> - *"Write an experiment that trains X on Y and submit it."* — it writes
>   `artifacts/exp/<id>.sh` from the template, commits, submits, monitors, harvests, and records
>   the result.
> - *"Update the report"*, *"Write a handover"* — it maintains `reports/report.md` and writes
>   `handover/<YYYY-MM-DD>T<HHMM>Z-<topic>.md`.
> - *"Warm CPU standby"*, *"What is running?"*, *"Harvest and summarise"*, *"Investigate why job
>   N failed"* (it starts a tinker), *"Audit STATE against Slurm"*.
>
> Job control follows your rule (agent.md, "Running on Babel", "Job control"): the agent may start, hold, update,
> release, requeue and cancel any job of your Slurm user, and records each action on a job
> outside its workspace's ledger in `logs/DECISIONS.md`. It asks you when the choice of pool
> matters (cost, preemption risk, a large fleet).

## Before you start (once per laptop and account)

1. **ssh to Babel with connection sharing.** Every `ae` command is an ssh round trip. Without
   `ControlMaster`, each one spends 5–31 s on authentication. Add this to `~/.ssh/config`, unless
   a `Host babel` block with `ControlMaster` already exists:
   ```
   Host babel
       HostName login.babel.cs.cmu.edu
       User <andrew-id>
       ControlMaster auto
       ControlPath ~/.ssh/cm-%r@%h:%p
       ControlPersist 10m
       ServerAliveInterval 15
   Host babel-*
       User <andrew-id>
   ```
2. **Babel can reach GitHub over ssh.** Babel clones and fetches your project, and tinkers push
   tinker branches. To check, run `ssh babel 'ssh -T git@github.com'`; it must greet your GitHub user.
3. **Slurm access.** Your account needs `preempt_qos`, `preempt_cpu_qos` and, for the
   non-preemptible pool, `normal`. `ae doctor` checks this.
4. **Tools.** Laptop: bash, git, ssh, rsync, python3 ≥ 3.8, Claude Code. Babel: git (≥ 2.35, for
   the sparse pinned worktrees; Babel has 2.52) and tmux are already installed. Install Claude Code under your Babel home only if you want tinkers.

## Add the harness to a project manually (what the first run does)

The project must be a git repo with a GitHub remote, checked out on the authoritative branch (`AE_BRANCH`).

**1. Clone the harness into the project and create the workspace**
```bash
cd ~/path/to/myproject
git clone git@github.com:FlightVin/slurm-agentic-engineering.git
echo "/slurm-agentic-engineering" >> .git/info/exclude   # keep it out of the project's history (also as a symlink)
echo ".DS_Store" >> .git/info/exclude                    # macOS Finder files would block ae submit
export PATH="$PWD/slurm-agentic-engineering/bin:$PATH"     # optional; else use ./slurm-agentic-engineering/bin/ae
ae -w research/01-Dec-18-2026 init --no-claude-md
```
`ae init` creates the workspace from `templates/workspace/`: `project/config.sh` (Babel values,
plus this workspace's `AE_REMOTE_ROOT`, `AE_INV_PREFIX` and standby names), `project/PROJECT.md`,
`project/cluster/{CARD,BABEL}.md`, `logs/*.md`, `reports/report.md`, a `.gitignore` for the
watcher's bookkeeping, the `.ae-workspace` marker, and the empty directories `artifacts/{exp,inv,results}/`
and `handover/` (each with a `.gitkeep`). It never overwrites an existing file, so it also
completes an initialised workspace that lacks documents. A directory without the marker is
accepted only while it holds nothing but (empty) folders, such as the five you may create
yourself. Without `--no-claude-md`, it also writes a short `CLAUDE.md`
in the project root that imports `agent.md`. Commit the workspace. Every later command takes the
same `-w research/01-Dec-18-2026`; the examples below omit it.

**2. Set the two per-project values in `research/<name>/project/config.sh`**
```bash
AE_REMOTE_REPO='$HOME/projects/myproject'   # single quotes: $HOME expands on Babel
AE_BRANCH="main"                            # authoritative branch; runs are pinned to its commits
```
Leave everything else as it is. `ae paths` prints where each location resolves and whether the
config is complete (it works offline).

**3. Clone the project on Babel** at the path in `AE_REMOTE_REPO`
```bash
ssh babel 'mkdir -p ~/projects && git clone git@github.com:<you>/myproject.git ~/projects/myproject'
```

**4. Check the setup and run the self-tests**

Commit first and stay on `AE_BRANCH`: `ae submit` refuses uncommitted changes and untracked files.
```bash
ae setup                                    # creates ~/ae on Babel, then runs ae doctor
ae submit ae-smoke && ae submit ae-smoke-dep --after ae-smoke    # CPU pool: pinning + chaining
ae submit ae-smoke-gen                      # general pool: GPU visible + /data/user_data mounted
ae wait ae-smoke-dep 3600 && ae wait ae-smoke-gen 3600 && ae harvest
```
(The agent waits with `bin/ae-watch` instead of `ae wait`; both work.)

Pass criteria:
- `ae doctor` shows `held:` for all three QOSes, and shows the free space on `/home`.
- After the harvest, `artifacts/results/ae-smoke-dep/chain.json` contains `"ran_after_parent": true`.
- `artifacts/results/ae-smoke/pin.json` shows `"pinned": true` and `qos` `preempt_cpu_qos`.
- `artifacts/results/ae-smoke-gen/pool.json` shows `"partition": "general"` and `"user_data_mounted": "yes"`.

**4b. Verify limits and measure the queues** (the first run does this). Check the GPU, CPU,
running/submitted and wall-time limits of both pools with `sacctmgr show qos` and
`scontrol show partition`. Measure the queue state and start times. Record all of it in
`project/cluster/CARD.md` ("Verified on this account"). The docs make no claim about wait times.

**5. Describe the project** in `project/PROJECT.md`: objective, success
criteria, constraints, how a run executes (environment, entry point), and `PROJ_DATA` (for example
`/data/user_data/$USER/myproject`). The agent can write this with you.

**6. Start the orchestrator**
```bash
cd slurm-agentic-engineering && claude
```
Tell it: *"Resume the research workspace `research/01-Dec-18-2026/`."* Claude loads `CLAUDE.md` →
`agent.md`, runs `ae -w research/01-Dec-18-2026 paths`, reads `logs/STATE.md`, `logs/CHECKLIST.md`,
the newest handover, `project/cluster/CARD.md` and `project/PROJECT.md`, and runs `ae status`.
You can also start Claude in the project root, which helps when it must edit a lot of project
code. Then say: *"Read and follow `slurm-agentic-engineering/agent.md`. Resume the research
workspace `research/01-Dec-18-2026/`."*

**Update the harness later** with `git -C slurm-agentic-engineering pull`. The workspace is not in
the harness, so a pull never touches research state.

## How a run works

1. **Define.** Write `artifacts/exp/<id>.sh` from `templates/exp.sh`. It has a header such as
   `#EXP gpus=1 time=04:00:00 part=preempt` and a few `phase` steps, each with a "done" check.
2. **Submit.** `ae submit <id>` refuses a dirty tree and pushes `AE_BRANCH`. It then generates the
   Slurm script (requeue, 2-minute preemption signal), creates a detached worktree at that commit
   on Babel, submits the job, and writes the ledger line. Routing:
   - `gpus=0` → `preempt_cpu_qos`;
   - `part=general` → `normal`;
   - `part=auto` → the pool that estimates the earlier start.

   You choose the pool, or the agent chooses it by measurement. `project/cluster/CARD.md`
   ("Choosing a pool") lists the current suggestions.
3. **Preemption.** Slurm requeues the job under the same job ID, and the job skips finished phases.
   A USR1 signal is a warning: 2 minutes before a preemption, or near the time limit. On every USR1,
   the preamble writes `$AE_PREEMPT_FLAG`. The program can then save a checkpoint. If the program
   exits, its phase must call `scontrol requeue`. `templates/exp.sh` shows how.
4. **Monitor.** `ae status` asks Slurm. `ae-watch` (a plain script) wakes the agent only when a job
   fails or completes.
5. **Harvest.** `ae harvest` copies `$AE_RESULTS` home to `artifacts/results/<expid>/`
   (≤ 20 MB per experiment) and appends to `logs/FINDINGS.md`. It records the job ID, so a rerun with the same code and recipe is
   harvested again.

**Code changes on compute go through tinkers.** `ae tinker <id> < brief.md` starts a tinker on a
standby node, on branch `<AE_INV_PREFIX>/<id>` (default `inv-<workspace name>/<id>`). The tinker cannot run `sbatch`, push to `AE_BRANCH`, force-push,
run `rm -rf`, or use ssh. Read its result with `ae report <id>`; merge it with `ae accept <id>`.

A tinker needs a RUNNING standby. `ae tinker` and `ae launch` never submit one on their own,
because a standby uses GPU budget. You have three options:
- start one with `ae pool <tier>`;
- pass `--jobid <J>` to reuse an allocation you hold;
- pass `--topup`: it fills the requested tier only, up to its configured pool size (`AE_DBG_*_POOL`).
  If the new standby has not started yet, the command stops; run it again when the standby runs.

## Where things live

Everything below is inside the research workspace, and the host repository tracks it, reset
backups in `.reset-backups/` included. The workspace `.gitignore` leaves out only the watcher's
bookkeeping (`logs/.ae-watch-wm`), `.DS_Store` files and harvest staging folders (`.incoming-*`).

| path | contents |
|---|---|
| `project/config.sh` | site config (Babel values, your two lines, this workspace's remote names) |
| `project/PROJECT.md` | the science: objective, criteria, protocol, owner amendments |
| `project/cluster/CARD.md`, `project/cluster/BABEL.md` | Babel facts (card: read; reference: grep) |
| `logs/STATE.md`, `logs/CHECKLIST.md` | current scientific state; live plan |
| `logs/FINDINGS.md`, `logs/DECISIONS.md` | results (append-only); dated decisions |
| `logs/IMPLEMENTATION-LOG.md` | harness changes and operational lessons (never results) |
| `logs/LEDGER.jsonl` | one line per submission: expid, jobid, commit sha, recipe hash, code id |
| `logs/YYYY-MM.md` | monthly reasoning log |
| `artifacts/exp/`, `artifacts/inv/`, `artifacts/results/` | experiment recipes, tinker briefs, harvested distillates |
| `artifacts/figures/`, `artifacts/audits/` | plots, audits, other generated material |
| `handover/` | session handovers (`templates/handover.md`) |
| `reports/report.md` | the primary research report (`templates/workspace/reports/report.md`) |

On Babel, `~/ae/<repo>-<name>-<hash>/` (this workspace's `AE_REMOTE_ROOT`) holds pinned code
(`code/`), job scripts (`jobs/`), Slurm logs (`out/`), results before harvest (`results/`),
per-run scratch (`run/`), tinker dev worktrees (`work/`) and tinker briefs and agent logs (`inv/`).
`ae report <id>` prints a tinker's report from `work/<id>/.ae-report.md`. Datasets and checkpoints
go to `/data/user_data/$USER` (500 GB, compute nodes only). `/home` is 100 GB: never put
checkpoints there.

## Configuration (`project/config.sh`)
| variable | you set it? | Babel value / meaning |
|---|---|---|
| `AE_REMOTE_REPO` | **yes** | Babel clone of the project (single-quoted, e.g. `'$HOME/projects/x'`); shared by the project's workspaces |
| `AE_BRANCH` | **yes** | authoritative branch; runs are pinned to it; tinkers can never push to it |
| `AE_REMOTE_ROOT` | `ae init` | `'$HOME/ae/<repo>-<name>-<hash>'`: this workspace's directory on Babel |
| `AE_INV_PREFIX` | `ae init` | `inv-<name>`: tinker branch prefix in the shared git remote |
| `AE_DBG_NAME`, `AE_DBG_CPU_NAME`, `AE_DBG_GEN_NAME` | `ae init` | `ae-dbg[-cpu\|-gen]-<repo>-<name>-<hash>`: this workspace's standby job names |
| `AE_HOST` | no | `babel` (the ssh alias above) |
| `AE_PARTITION`, `AE_QOS_GPU`, `AE_QOS_CPU` | no | `preempt`, `preempt_qos`, `preempt_cpu_qos` |
| `AE_PARTITION_GEN`, `AE_QOS_GEN`, `AE_GEN_*` | no | `general`, `normal`; 8 GPUs, 10 running, 50 submitted, 2-day wall |
| `AE_DEFAULT_TIME`, `AE_DEFAULT_CPUS` | no | `08:00:00`, 4 (Babel's own default walltime is 30 min) |
| `AE_DBG_*` | no | standby: CPU ×2 (12 h), preempt GPU ×2 (24 h), general GPU ×2 (2 days) |
| `AE_DBG_EXCLUDE` | optional | nodes no standby may use, e.g. a node with a known GPU fault |
| `AE_MAX_GPUS_PER_USER`, `AE_MAX_SUBMIT` | no | 24, 100 (`preempt_qos`) |
| `AE_HARVEST_MAX_KB` | no | per-experiment harvest cap, 20480 (20 MB) |
| `AE_AGENT_CMD` | no | tinker agent command (default `claude --permission-mode acceptEdits`) |

`<name>` is the workspace path inside the host repository without `research/` (`/` becomes
`-`); `<hash>` is 6 hex digits of its absolute path. When the name loses characters (spaces,
non-ASCII letters, dots), the tinker prefix also gets the hash. `ae init` refuses a value that
another workspace of the repository already uses, and every `ae` command that loads the config
refuses to run while two workspaces share one (for example after copying a workspace).

## Commands
Every command except `help` and `paths` needs the workspace: `ae -w <workspace> <command>`.
```
ae paths | init [--no-claude-md] | setup | doctor
ae pool [cpu|gpu|gen|all] | pool <ncpu> [ngpu] | attach [cpu|gpu|gen]
ae submit <expid> [--after a,b] [--replace] [--allow-dirty]
ae status [--changed] | logs <expid> [n] | harvest [expid] | wait <expid> [s] | cancel <expid> | prune [--yes]
ae slurm <squeue|sacct|sinfo|sprio|sstat|show> [args] | slurm <cancel|hold|release|requeue|requeuehold|update> <jobid> ...
ae tinker <id> [--gpu|--gen|--preempt] [--jobid J] [--topup] < brief.md
ae investigate <id> [question] | launch <id> [--gpu|--gen] [--jobid J] [--topup] | report <id> | accept <id>
ae-watch -w <ws> [--once] [--suppress-done RE] [--when-complete RE:N:LABEL]
ae-capacity -w <ws> [hours] | ae-topup -w <ws> <queue-file> [interval]
```
`ae help` prints the full list. `ae pool cpu` holds CPU standby only. Plain `ae pool` also holds
2 GPU standby in each GPU pool, which is 4 GPUs of quota with the default sizes.

## Reset a workspace
The reset needs an existing workspace (a typo never creates one) and writes nothing when a check
fails. It restores a workspace's documents (`project/PROJECT.md`, `project/cluster/{CARD,BABEL}.md`,
`logs/{STATE,CHECKLIST,FINDINGS,DECISIONS,IMPLEMENTATION-LOG}.md`, `reports/report.md`) to the
templates. It changes nothing else: not code, git, `logs/LEDGER.jsonl`, monthly logs,
`artifacts/`, `handover/`, other workspaces, or an existing `project/config.sh`. To start a new
study, create a new workspace instead: it keeps the old one intact.
```bash
python3 slurm-agentic-engineering/scripts/reset_project.py --target . --workspace research/<name> --no-claude-md           # dry run
python3 slurm-agentic-engineering/scripts/reset_project.py --target . --workspace research/<name> --no-claude-md --apply   # backs up, then resets
```
Backups go to `<workspace>/.reset-backups/<UTC stamp>/`. A second run does nothing. The reset
also restores `logs/IMPLEMENTATION-LOG.md`, so its "first run complete" line goes; with an empty
ledger, `ae paths` then reports `first run: not recorded` (except in a migrated workspace, which
always reports `complete`), and the agent runs First run again.
With submissions in the ledger it still reports `complete`: tell the agent to rewrite
`project/PROJECT.md`, `logs/STATE.md` and `logs/CHECKLIST.md` with you (First run steps 10–11). The script
only reads git. Without `--no-claude-md` it also creates a project-root `CLAUDE.md` when there
is none; that new file makes the tree dirty for `ae submit` until you commit it.

## Migrate a legacy workspace
Before research workspaces, the state lived at the top of `slurm-agentic-engineering/` (or of
`AE_HOME`): `config.sh`, `PROJECT.md`, `cluster/`, `state/`, `exp/`, `inv/`, `results/`, `log/`.
`ae` no longer reads it there; it names the migration when it finds it. To migrate:

1. Let running jobs finish or keep them: the migrated config keeps its `AE_REMOTE_ROOT`, tinker
   prefix and standby names, so `ae status` and `ae harvest` still find them.
2. Dry run, then copy. The script copies and verifies every file byte for byte, and never changes
   or deletes the source. It refuses, and writes nothing, on any conflict.
   ```bash
   python3 slurm-agentic-engineering/scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name>
   python3 slurm-agentic-engineering/scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name> --apply
   ```
   The full map:

   | legacy | workspace |
   |---|---|
   | `config.sh`, `PROJECT.md`, `cluster/` | `project/config.sh`, `project/PROJECT.md`, `project/cluster/` |
   | `context/` | `project/context/` |
   | `state/` (with `LEDGER.jsonl`), `log/`, `.ae-watch-wm` | `logs/` |
   | `exp/`, `inv/`, `results/` | `artifacts/exp/`, `artifacts/inv/`, `artifacts/results/` |
   | `reports/`, `.reset-backups/` | `reports/`, `.reset-backups/` |

   The script lists every other entry as "not migrated" (copy what you need, for example
   into `artifacts/<name>/`). It also writes `.ae-migrated` (source and date) in the workspace,
   so `ae paths` can tell that the legacy state was migrated. A file name that exists in both
   `state/` and `log/` is refused; rename one of them first. If `AE_HOME` was the host
   repository root, use `--from .`: the destination may lie inside the legacy directory. There,
   an entry is migrated only when it holds ae's own files (`config.sh`, `state/`,
   recipes with `#EXP` lines, harvest markers, tinker briefs, `cluster/CARD.md`, monthly logs, a
   `PROJECT.md` that starts with `# PROJECT`); other entries, tracked or not, are project
   content and stay. Finder `.DS_Store` files are never copied.
   A `WARNING` line names ledger experiments whose recipe stays behind: copy those yourself.
3. Run `ae -w research/<name> init --no-claude-md` (adds missing documents such as
   `reports/report.md`; never overwrites), then `ae -w research/<name> status`. Check that every
   experiment shows its usual state.
   After the upgrade, runs are keyed by a code id instead of the short sha. A legacy
   experiment that you resubmit at the same commit therefore gets a new worktree and runs its
   phases once more; its earlier results and harvests stay as they are.
4. Commit the workspace: `git add -- research/<name>` and `git commit -m "..." -- research/<name>`
   in the host repository. Only then delete the legacy entries that the script listed in its
   step 4 from the old directory yourself (only the entries it copied; `.ae-migrated` records
   them and the `ae paths` note repeats them); never delete the harness. Old `FINDINGS.md` lines keep their legacy result
   paths as history.

## Tests
```bash
bash tests/run-all.sh                    # every offline suite below
bash tests/test-preamble.sh              # preemption-vs-walltime logic
bash tests/test-cli.sh                   # CLI entry points, paths, init, Babel defaults, permissions
python3 tests/test_reset_project.py      # init/reset: layout, per-workspace config, backups, safety
python3 tests/test_migrate_workspace.py  # legacy migration: mapping, verification, refusals
bash tests/test-workspace.sh             # selection, cwd independence, isolation, git cleanliness
bash tests/test-e2e-local.sh             # the real `ae` on the Babel defaults against mock ssh/Slurm
```
On Babel, the self-tests (`ae-smoke`, `ae-smoke-dep`, `ae-smoke-gen`) are the end-to-end tests.
Run them after any change to `bin/` or `lib/`. `bash tests/test-babel-integration.sh` runs a
complete end-to-end check (two throwaway workspaces, a small GPU job and a dependent job on the
`general` pool, harvest, file placement) and removes what it created.

## Known limits
- The tinker allowlist matches only the first word of a command (Claude Code permission rules).
  Tests need `env …` and `python …`, so both are allowed. The allowlist therefore guards against
  mistakes, not against a hostile agent. Deny rules cover the dangerous direct forms.
- `part=auto` uses `sbatch --test-only` estimates. They break a tie; they do not promise a start time.
- `AE_HOME` and `-w` select a workspace for one command. Nothing remembers the choice between
  commands: pass it every time.
