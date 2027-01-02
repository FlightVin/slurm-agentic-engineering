# Reference

Facts about the harness that a reader looks up: terms, the workspace rules, manual setup, how a
run works, where things live, the configuration, the commands, the tests and the known limits.
The agent's rules are in `agent.md` and `procedures/`; the design is in `ARCHITECTURE.md`.

## Terms

- **authoritative branch** (`AE_BRANCH`): the branch whose commits runs are pinned to.
- **pinned**: a job runs an exact commit that cannot change while it is queued.
- **orchestrator**: the laptop agent that runs a study: Codex, Claude Code, Antigravity or
  Grok Build (`docs/PLATFORMS.md`).
- **entry point**: the file a platform reads at start: `AGENTS.md` (Codex, Antigravity, Grok
  Build) or `CLAUDE.md` (Claude Code). Both lead to `agent.md`. Grok Build also loads
  `CLAUDE.md`.
- **tinker**: a compute-side agent that changes code on its own branch (`inv-<name>/<id>` by default).
  Select Codex, Claude Code or Grok with `--provider`. A new workspace has no default, unless
  your personal defaults set one.
- **standby**: a long-running placeholder job that holds a node, so a tinker or check can start at
  once (`AE_DBG_*` settings).
- **pool**: a partition + QOS pair: `preempt`/`preempt_qos`, `general`/`normal`, and CPU-only
  `preempt`/`preempt_cpu_qos`.
- **tier**: the pool a standby uses: `cpu`, `gpu` (preempt GPU) or `gen` (general GPU).
- **distillate**: the small result files a job writes to `$AE_RESULTS` for harvest.
- **host repository**: the project repository that contains the harness.
- **research workspace**: one directory in the host repository, for example
  `research/01-Dec-18-2026/`, that holds all research state of one study. The harness holds none.

## Research workspaces

```
<host repository>/
├── research/
│   └── 01-Dec-18-2026/          any name; one directory per study
│       ├── artifacts/   exp/ (recipes), inv/ (tinker briefs), results/ (harvested), figures, audits
│       ├── handover/    session handovers
│       ├── logs/        STATE, CHECKLIST, FINDINGS, DECISIONS, IMPLEMENTATION-LOG, LEDGER.jsonl, YYYY-MM.md
│       ├── project/     PROJECT.md, config.sh, cluster/ (CARD.md, BABEL.md), owner/ (the owner's original specifications)
│       └── reports/     report.md, the primary research report
└── slurm-agentic-engineering/   this harness
```

- You name the workspace; the agent never chooses one. Every command takes it, before the
  command: `ae -w research/01-Dec-18-2026 <command>` (or `AE_HOME`). A relative path is relative
  to the host repository root, from any working directory. `-w` and `AE_HOME` select a workspace
  for one command; nothing remembers the choice between commands.
- Without a workspace, `ae` refuses to run (except `help`, `paths` and `bootstrap`). It never
  falls back to the harness directory, and it refuses a workspace inside the harness.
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
- `ae init` adopts a directory without the `.ae-workspace` marker only while it holds nothing
  but folders, `.gitkeep` and `.DS_Store`, or, with `--spec <workspace>/project/PROJECT.md`, also
  the owner's own `project/PROJECT.md`. `ae init --spec <file>` keeps a verbatim copy of the
  owner's specification in `project/owner/`.
- `lib/workspace.sh` is the single definition of the layout and of these rules.

## Add the harness to a project manually (what the first run does)

The project must be a git repo with a GitHub remote, checked out on the authoritative branch.

**1. Clone the harness into the project and create the workspace**
```bash
cd ~/path/to/myproject
git clone git@github.com:FlightVin/slurm-agentic-engineering.git
echo "/slurm-agentic-engineering" >> .git/info/exclude   # keep it out of the project's history (also as a symlink)
echo ".DS_Store" >> .git/info/exclude                    # macOS Finder files would block ae submit
export PATH="$PWD/slurm-agentic-engineering/bin:$PATH"     # optional; else use ./slurm-agentic-engineering/bin/ae
ae -w research/01-Dec-18-2026 init --no-claude-md        # add --spec <file> to keep the owner's specification
```
`ae init` creates the workspace from `templates/workspace/`: `project/config.sh` (Babel values,
plus this workspace's `AE_REMOTE_ROOT`, `AE_INV_PREFIX` and standby names), `project/PROJECT.md`,
`project/cluster/{CARD,BABEL}.md`, `logs/*.md`, `reports/report.md`, a `.gitignore` for the
watcher's bookkeeping, the `.ae-workspace` marker, and the empty directories
`artifacts/{exp,inv,results}/` and `handover/` (each with a `.gitkeep`). It never overwrites an
existing file, so it also completes an initialised workspace that lacks documents. Without
`--no-claude-md`, it also writes a short `CLAUDE.md` in the project root that imports
`agent.md`. Commit the workspace. Every later command takes the same `-w research/01-Dec-18-2026`;
the examples below omit it.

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

**4. Check the setup and run the self-tests.** Commit first and stay on `AE_BRANCH`: `ae submit`
refuses uncommitted changes and untracked files.
```bash
ae setup                                    # creates ~/ae on Babel, then runs ae doctor
ae submit ae-smoke && ae submit ae-smoke-dep --after ae-smoke    # CPU pool: pinning + chaining
ae submit ae-smoke-gen                      # general pool: GPU visible + /data/user_data mounted
ae wait ae-smoke-dep 3600 && ae wait ae-smoke-gen 3600 && ae harvest
```
(The agent waits with `bin/ae-watch` instead of `ae wait`; both work.) Pass criteria:
- `ae doctor` shows `held:` for all three QOSes, and shows the free space on `/home`.
- After the harvest, `artifacts/results/ae-smoke-dep/chain.json` contains `"ran_after_parent": true`.
- `artifacts/results/ae-smoke/pin.json` shows `"pinned": true` and `qos` `preempt_cpu_qos`.
- `artifacts/results/ae-smoke-gen/pool.json` shows `"partition": "general"` and `"user_data_mounted": "yes"`.

**4b. Verify limits and measure the queues** (the first run does this). Check the GPU, CPU,
running/submitted and wall-time limits of both pools with `sacctmgr show qos` and
`scontrol show partition`. Measure the queue state and start times. Record all of it in
`project/cluster/CARD.md` ("Verified on this account"). The docs make no claim about wait times.

**5. Describe the project** in `project/PROJECT.md`: objective, success criteria, constraints,
how a run executes (environment, entry point), and `PROJ_DATA` (for example
`/data/user_data/$USER/myproject`). The agent can write this with you.

**Update the harness later** with `git -C slurm-agentic-engineering pull`. The workspace is not in
the harness, so a pull never touches research state.

## How a run works

1. **Define.** Write `artifacts/exp/<id>.sh` from `templates/exp.sh`. It has a header such as
   `#EXP gpus=1 time=04:00:00 part=preempt` and a few `phase` steps, each with a "done" check.
2. **Submit.** `ae submit <id>` refuses a dirty tree and pushes `AE_BRANCH`. It then generates the
   Slurm script (requeue, 2-minute preemption signal), creates a detached worktree at that commit
   on Babel, submits the job, and writes the ledger line. Routing: `gpus=0` → `preempt_cpu_qos`;
   `part=general` → `normal`; `part=auto` → the pool that estimates the earlier start.
3. **Preemption.** Slurm requeues the job under the same job ID, and the job skips finished phases.
   A USR1 signal is a warning: 2 minutes before a preemption, or near the time limit. On every USR1,
   the preamble writes `$AE_PREEMPT_FLAG`. The program can then save a checkpoint. If the program
   exits, its phase must call `scontrol requeue`. `templates/exp.sh` shows how.
4. **Monitor.** `ae status` asks Slurm. `ae-watch` (a plain script) wakes the agent only when a job
   fails or completes.
5. **Harvest.** `ae harvest` copies `$AE_RESULTS` home to `artifacts/results/<expid>/`
   (≤ 20 MB per experiment) and appends to `logs/FINDINGS.md`. It records the job ID, so a rerun
   with the same code and recipe is harvested again.

**Code changes on compute go through tinkers.** Start a tinker with
`ae tinker <id> --provider codex < brief.md`, `--provider claude`, or `--provider grok`.
A new workspace has no default, unless your personal defaults set one. The tinker works on a standby node, on branch
`<AE_INV_PREFIX>/<id>`. A scoped tinker cannot submit jobs, push to `AE_BRANCH`,
force-push, or use ssh. Read its result with `ae report <id>`. Merge it with
`ae accept <id>`. A tinker needs a RUNNING standby: start one with `ae pool <tier>`, pass
`--jobid <J>` to reuse an allocation you hold, or pass `--topup` (it fills the requested tier
only, up to `AE_DBG_*_POOL`; if the new standby has not started yet, run the command again).

## Where things live

Everything below is inside the research workspace, and the host repository tracks it, reset
backups in `.reset-backups/` included. The workspace `.gitignore` leaves out only the watcher's
bookkeeping (`logs/.ae-watch-wm`), `.DS_Store` files and harvest staging folders (`.incoming-*`).

| path | contents | written by |
|---|---|---|
| `project/PROJECT.md` | the contract: objective, criteria, protocol, active owner requirements, amendments | owner + agent |
| `project/owner/` | the owner's original specifications, verbatim (`ae init --spec`) | `ae init`, never edited |
| `project/config.sh` | site config (Babel values, your two lines, this workspace's remote names) | owner + `ae init` |
| `project/cluster/CARD.md`, `BABEL.md` | Babel facts (card: read; reference: grep) | agent adds dated facts to the card |
| `logs/STATE.md`, `logs/CHECKLIST.md` | current scientific state; live plan | agent |
| `logs/FINDINGS.md`, `logs/DECISIONS.md` | results (append-only); dated decisions | `ae` + agent |
| `logs/IMPLEMENTATION-LOG.md` | harness changes and operational lessons (never results) | agent |
| `logs/LEDGER.jsonl` | one line per submission: expid, jobid, commit sha, recipe hash, code id, deps, time | `ae submit` only |
| `logs/YYYY-MM.md` | monthly reasoning log; retired checklist stages | agent |
| `artifacts/exp/`, `artifacts/inv/`, `artifacts/results/` | recipes, tinker briefs, harvested distillates | agent, `ae` |
| `artifacts/figures/`, `artifacts/audits/`, `artifacts/<topic>/` | plots, audits, investigation notes | agent |
| `handover/` | session handovers (`templates/handover.md`) | agent |
| `reports/report.md` | the primary research report | agent |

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
| `AE_HOST` | no | `babel` (the ssh alias in the README) |
| `AE_PARTITION`, `AE_QOS_GPU`, `AE_QOS_CPU` | no | `preempt`, `preempt_qos`, `preempt_cpu_qos` |
| `AE_PARTITION_GEN`, `AE_QOS_GEN`, `AE_GEN_*` | no | `general`, `normal`; 8 GPUs, 10 running, 50 submitted, 2-day wall |
| `AE_DEFAULT_TIME`, `AE_DEFAULT_CPUS` | no | `08:00:00`, 4 (Babel's own default walltime is 30 min) |
| `AE_DBG_*` | no | standby: CPU ×2 (12 h), preempt GPU ×2 (24 h), general GPU ×2 (2 days) |
| `AE_DBG_EXCLUDE` | optional | nodes no standby may use, e.g. a node with a known GPU fault |
| `AE_MAX_GPUS_PER_USER`, `AE_MAX_SUBMIT` | no | 24, 100 (`preempt_qos`) |
| `AE_HARVEST_MAX_KB` | no | per-experiment harvest cap, 20480 (20 MB) |
| `AE_AGENT_CMD` | no | tinker agent command (default `claude --permission-mode acceptEdits`) |
| `AE_CLAUDE_WORKER_AUTH_FILE` | for Claude | credential file on compute: a long-lived `sk-ant-oat` token from `claude setup-token`, a `.json` login, or an Anthropic API key; falls back to `AE_WORKER_AUTH_FILE` |
| `AE_GROK_WORKER_AUTH_FILE` | for Grok | dedicated xAI API key file on compute; no fallback to `AE_WORKER_AUTH_FILE`; do not use `~/.grok/auth.json` |
| `AE_GROK_WORKER_MODEL` | no | `grok-4.7` (default), `grok-4.7-latest` or `grok-4.5` |
| `AE_GROK_WORKER_EFFORT` | no | reasoning effort: `low`, `medium`, `high` (default) or `xhigh` |
| `AE_GROK_WORKER_BIN` | no | `auto` (a saved qualified build, below) or the absolute path of a pinned Grok binary on compute; falls back to `AE_WORKER_BIN`, then `PATH` |

`<name>` is the workspace path inside the host repository without `research/` (`/` becomes
`-`); `<hash>` is 6 hex digits of its absolute path. When the name loses characters (spaces,
non-ASCII letters, dots), the tinker prefix also gets the hash. `ae init` refuses a value that
another workspace of the repository already uses, and every `ae` command that loads the config
refuses to run while two workspaces share one (for example after copying a workspace).

Environment settings: `AE_BRIEF_MAX` (lines per group in `ae status --brief`, default 15);
`AE_WATCH_FULL_EVERY` (every how many checks `ae-watch` asks for the whole ledger, default 10);
`AE_WATCH_SSH_TIMEOUT` (seconds before `ae-watch` stops a hung ssh call, default 120);
`AE_DEFAULTS_FILE` (another personal defaults file, below).

### Personal defaults

Personal defaults give every new workspace the same worker settings. Put them in
`~/.config/ae/defaults.sh` on the laptop:

```sh
AE_WORKER_PROVIDER=grok
AE_GROK_WORKER_AUTH_FILE=/home/<user>/.config/ae/grok-worker-api-key
AE_GROK_WORKER_BIN=auto
```

`ae init` copies these lines to the end of a new workspace's `project/config.sh`, under a
`PERSONAL DEFAULTS` comment, and prints them. The first run asks you to confirm them. Every
other command reads only `project/config.sh`, so each session and agent sees the same values.

| accepted setting | value |
|---|---|
| `AE_WORKER_PROVIDER` | `codex`, `claude` or `grok` (`grok` needs `AE_GROK_WORKER_AUTH_FILE`) |
| `AE_CODEX_WORKER_AUTH_FILE`, `AE_CLAUDE_WORKER_AUTH_FILE`, `AE_GROK_WORKER_AUTH_FILE` | absolute path of the credential file on the cluster |
| `AE_GROK_WORKER_MODEL`, `AE_GROK_WORKER_EFFORT` | the values in the table above |
| `AE_GROK_WORKER_BIN` | `auto` or an absolute path on the cluster |
| `AE_WORKER_BIN` | absolute path on the cluster |

- Write one `KEY=value` per line. Comments, `export` and quotes are allowed. `$HOME` and `~`
  are not expanded.
- Give paths only. The host repository tracks `project/config.sh`. `ae init` refuses text that
  looks like an API key.
- The file must be yours, at most 16 KB, and not writable by others (use mode 0600).
- `ae init` parses the file and never runs it. Any other setting or an invalid value stops
  `ae init` before it writes anything.
- Existing and migrated workspaces never get these settings. Add them to such a workspace by
  hand. A later change to the file affects only new workspaces.
- `ae init --no-defaults` skips the file once. `AE_DEFAULTS_FILE` names another file by its
  absolute path; an empty value turns personal defaults off.

### Saved Grok builds

With `AE_GROK_WORKER_BIN=auto`, the harness keeps its own copy of a qualified Grok build in
`~/.local/share/ae/grok-builds/` on the cluster. All your workspaces there share that copy.

- `ae setup` looks for a usable saved copy. If none exists, it checks `grok` on `PATH`, in
  `~/.local/bin` and in `~/.grok/bin`, and saves the first qualified build. A failure here does
  not stop `ae setup`.
- `ae launch` does the same on the standby and records the copy's path in the manifest.
- `ae doctor` reports the build and saves nothing.
- A usable saved copy stays in use. To move to a newer qualified build, install that build and
  delete the old copy. The next `ae setup` or `ae launch` saves the new one.
- Each copy is named `grok-<version>-<build>` and is never replaced. The worker checks the
  build again at every start. One copy takes a few hundred MB in your home directory.

## Commands

Every command except `help`, `paths` and `bootstrap` needs the workspace: `ae -w <workspace> <command>`.
```
ae bootstrap [--index-stamp | --json] | paths | init [--no-claude-md | --instructions=none|agents|claude|both] [--spec <file>] [--no-defaults] | setup | doctor
ae pool [cpu|gpu|gen|all] | pool <ncpu> [ngpu] | attach [cpu|gpu|gen]
ae submit <expid> [--after a,b] [--replace] [--allow-dirty]
ae status [--brief|--changed] | logs <expid> [n] [--width W] [--bytes B] [--full]
ae harvest [expid] | harvest <expid> --never-ran | ack <expid>... -m "<reason>"
ae wait <expid> [s] | cancel <expid> | prune [--yes]
ae slurm <squeue|sacct|sinfo|sprio|sstat|show> [args] | slurm <cancel|hold|release|requeue|requeuehold|update> <jobid> ...
ae tinker <id> [--provider codex|claude|grok] [--gpu|--gen|--preempt] [--jobid J] [--topup] < brief.md
ae investigate <id> [question] | launch <id> [--provider codex|claude|grok] [--gpu|--gen] [--jobid J] [--topup] | report <id> [--full] | accept <id> [--expected-head SHA]
ae-watch -w <ws> [--once] [--suppress-done RE] [--when-complete RE:N:LABEL] [--max-errors N]
ae-capacity -w <ws> [hours] | ae-topup -w <ws> <queue-file> [interval]
ae-grok [-m MODEL] [--effort E] [-c] ["prompt"]
ae-codex [-m MODEL] [--effort E] [--last] ["prompt"]
```
`ae help` prints the full list. `ae pool cpu` holds CPU standby only. Plain `ae pool` also holds
2 GPU standby in each GPU pool, which is 4 GPUs of quota with the default sizes.

Bounded output: `ae logs` shows the last 60 lines, each cut at 400 bytes, 16 KB in all;
`ae report` the first 120 lines (for a Grok worker, the end of the report and the verifier output); the harvested `tail.log` 40 lines of at most 1000 bytes, 16 KB. Each
ends with an `[ae: truncated ...]` line when it left anything out; `--full`, `--width` and
`--bytes` give more.

## Tests

```bash
bash tests/run-all.sh                    # every offline suite below
bash tests/test-preamble.sh              # preemption-vs-walltime logic
bash tests/test-cli.sh                   # CLI entry points, paths, init, Babel defaults, permissions
python3 tests/test_reset_project.py      # init/reset: layout, per-workspace config, backups, safety
python3 tests/test_migrate_workspace.py  # legacy migration: mapping, verification, refusals
bash tests/test-workspace.sh             # selection, cwd independence, isolation, git cleanliness
bash tests/test-e2e-local.sh             # the real `ae` on the Babel defaults against mock ssh/Slurm
bash tests/test-context.sh               # bootstrap, --spec, status --brief at scale, ack, bounded output, ae-watch, doc routing
python3 tests/test_platforms.py          # entry points, skills, reviewer agents, platform docs, start lines, host AGENTS.md install
```
`bash tests/check-offline-phase.sh [<base revision>]` is not part of the suite. It checks that the
engine files (`procedures/harness.md`, step 4) are unchanged since a base revision (default
`58e81aa`, the start of the offline phase). `procedures/harness.md` step 3 says when to run it and
when it retires.
On Babel, the self-tests (`ae-smoke`, `ae-smoke-dep`, `ae-smoke-gen`) are the end-to-end tests.
Run them after any change to the engine (`procedures/harness.md`, step 4).
After separate live qualification approval, the opt-in Babel fixture exercises two throwaway
workspaces, a general GPU parent and dependency, harvest and phase reuse. Supply the private
policy file described in `procedures/harness.md`. The validation record tracks pool qualification.
`tests/test_worker_provider.py` also runs `tests/test_grok_worker.py`,
`tests/test_grok_isolation.py` and `tests/test_personal_defaults.py`. On an approved compute allocation,
`tests/integration/grok_canary.py` qualifies one Grok build for the worker
(`procedures/tinkers.md`).

## Scoped workers

| capability | Codex | Claude Code | Grok |
|---|---|---|---|
| inspect | read-only tree, shell commands | read and search tools | read-only tree, read and search tools |
| edit | shell commands | file tools | file tools and shell commands |
| scratch space for commands | none (`/tmp` denied) | no commands | private `/tmp` |
| network for commands | none | no commands | none; a relay to one API |
| credential | mounted for the client, denied to commands | mounted for the client | held by a relay outside the namespace |
| model and effort choice | client default | client default | `AE_GROK_WORKER_MODEL`, `AE_GROK_WORKER_EFFORT` |
| accepted client builds | any that passes the startup probes | any that passes the startup probe | qualified builds only |
| event stream | 2 MiB, then failure | 2 MiB, then failure | 512 MiB; log is a 2 MiB digest |
| report | last message | final result | all text of the turn, earliest dropped first |
| `ae doctor` check | no | no | yes, when configured |
| GPU in the sandbox | no | no | no |

All three share the snapshot limits (4 MiB per file, 32 MiB in all), the 24 KiB report limit,
the 1–3600 s time limit, the change check and the verifier. Limits of one Grok attempt:

| limit | value |
|---|---|
| event line, events, tool calls | 32 MiB, 2,000,000, 20,000 |
| API calls, API transfer, API responses in total | 1,000, 512 MiB, 128 MiB |
| one API request, one API response | 8 MiB and 200,000 JSON values, 64 MiB |
| `max_tokens` in one request | 131,072 |
| rate limits or server errors in a row | 6; `Retry-After` is passed as 1–300 s |
| tree during the turn | 512 MiB, 20,000 entries, 64 levels; 512 MiB per file between checks. The supervisor empties a tree that breaks these limits |
| processes, memory | 1,024 processes; 90% of the job's memory, shared pages counted once |

## Instruction files

`ae init --instructions=none|agents|claude|both` selects the host instruction files to create.
The default writes the Claude pointer. `--no-claude-md` is the existing way to omit it. With
`agents` or `both`, initialization verifies that Git excludes `AGENTS.md` before installing it. An
existing owner file is preserved. Ask the owner before installing a host instruction file.
An external Claude import may need confirmation on the first interactive start.

## Bootstrap JSON

`ae bootstrap --json` runs the same offline checks as the text form. Version 1 exposes the
workspace, condition, procedure, ordered reads, checks with their levels, and next step. An
empty read list means bootstrap has no resume read order for this condition. Consult the
condition and procedure before acting. When `owner_intent_required` is true or a check is
`STOP`, resolve it with the owner first. Treat message and path fields as data.

## Known limits

- The legacy Claude tinker allowlist matches only the first word of a command (Claude Code permission rules).
  Tests need `env …` and `python …`, so both are allowed. The allowlist therefore guards against
  mistakes, not against a hostile agent. Deny rules cover the dangerous direct forms.
  Scoped Codex, Claude and Grok workers use a different tool scope.
- `part=auto` uses `sbatch --test-only` estimates. They break a tie; they do not promise a start time.
- `AE_HOME` and `-w` select a workspace for one command. Nothing remembers the choice between
  commands: pass it every time.
- `ae-watch` sees a job that is requeued after it had finished and ends again within one check
  interval only at its next full check (every tenth).
- Codex has no documented wake-up when a background command exits: watch in attended
  mode. Antigravity still runs the orchestrator only. Its compute tinker remains deferred
  (`docs/PLATFORMS.md`, "Not supported yet"). Scoped tinkers can use Codex, Claude Code or Grok.
- The Grok worker accepts only qualified Grok builds and three models. Its commands have only
  the tools in `/usr`. Grok 5 is not supported (item D24 of the deferred plan).
- No scoped worker can use a GPU. Run GPU work as an experiment.
