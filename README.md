# slurm-agentic-engineering

This harness lets an AI agent (Claude Code) on your laptop run a research study on **CMU Babel**.
The agent plans the work, submits Slurm jobs pinned to a commit, gives code changes to tinkers
(agents on compute nodes), brings small results home, and keeps the scientific state in a few
short documents. Slurm stays the only source of truth for job status.

It ships tuned for Babel: the config template and the cluster card hold Babel's measured pools,
QOSes, quotas, storage layout and known traps. To port it to another cluster, edit the
workspace's `project/config.sh` and cluster card; nothing in `bin/` or `lib/` names a cluster.

Each study keeps all of its state in its own **research workspace**, a directory in your project
repository such as `research/01-Dec-18-2026/`. The harness holds only reusable code.

## For an agent starting here

1. Read [`agent.md`](agent.md): the operating contract. It is short, always applies, and routes
   you to the procedure in [`procedures/`](procedures/) that each action needs.
2. The owner names the workspace and says whether to create or resume it. If not, ask.
3. Run `./slurm-agentic-engineering/bin/ae -w <workspace> bootstrap` from the project root (or
   `bin/ae -w <workspace> bootstrap` from the harness directory). It is read-only. It tells you
   the workspace's condition, which procedure to follow, and exactly what to read.
4. If the owner gave you a research specification, preserve it and build the project contract
   from it: [`procedures/first-run.md`](procedures/first-run.md).

## Quick start

```bash
cd ~/path/to/your-project          # a git repo with a GitHub remote
git clone git@github.com:FlightVin/slurm-agentic-engineering.git && cd slurm-agentic-engineering && claude
```

Start a new study from your specification (a file anywhere, or `research/<name>/project/PROJECT.md`
that you prepared):

> Create the research workspace `research/01-Dec-18-2026/` from my specification `~/specs/study.md`.

Resume it in a later session:

> Resume the research workspace `research/01-Dec-18-2026/`.

On a new workspace, the agent keeps a verbatim copy of your specification, builds
`project/PROJECT.md` from it, and asks you once, in one message, only what the specification
leaves open: the authoritative branch, uncommitted files, the Babel clone path, the pool
preference, and (from the host root) the permission settings. It then clones the project on
Babel, runs the self-tests, measures the queue limits, and reports. Without a specification it
also asks what the project is for and writes PROJECT.md with you.

You can also start Claude in the project root. Then say: *"Read and follow
`slurm-agentic-engineering/agent.md`. Resume the research workspace `research/<name>/`."*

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
   the sparse pinned worktrees; Babel has 2.52) and tmux are already installed. Install Claude
   Code under your Babel home only if you want tinkers.

## Permissions

The harness's `.claude/settings.json` pre-approves every `ae`, `ae-watch`, `ae-capacity` and
`ae-topup` command, every test (`bash tests/...`, `python3 tests/...`), `bash -n`, `date`, and
read-only `git status/log/diff`. Claude Code reads it only when Claude starts in the harness
directory. If you start Claude in the host root, copy `templates/host-settings.local.json` to
`<host>/.claude/settings.local.json` and add `.claude/settings.local.json` to the host's
`.git/info/exclude` (the agent offers this in its first run). Do not copy the harness's own
`bash tests/*` and `python3 tests/*` entries: from the host root they would match the project's
own tests. The migration and reset scripts (`scripts/*.py`) are not pre-approved. Slurm access
goes through `ae slurm`, which quotes every argument; its job control accepts any job of your own
Slurm user and refuses other users' jobs. Anything else (project files, `ssh`, `git push`,
`git -C <host repo> ...`) still asks. To let the agent edit the workspace and the project code
without a prompt per file, type `/add-dir ..` once in Claude.

The agent may start, hold, update, release, requeue and cancel any job of your Slurm user, and
records each action on a job outside its workspace's ledger in `logs/DECISIONS.md`. It asks you
when the choice of pool matters (cost, preemption risk, a large fleet).

The agent may adapt or fix the harness for the research, but only after you approve each change:
it describes the files, the change, the reason and the risk, and records your answer in
`logs/DECISIONS.md`. It commits the change in the harness repository and pushes only when you ask
(`procedures/harness.md`).

## What you can ask

You do not type `ae` commands yourself. Name the workspace and ask in plain language, for
example: *"Check the setup and tell me what is missing"*, *"Run the Babel self-tests"*,
*"Write an experiment that trains X on Y and submit it"*, *"What is running?"*, *"Harvest and
summarise"*, *"Investigate why job N failed"*, *"Update the report"*, *"Write a handover"*,
*"Audit STATE against Slurm"*.

## Documentation

| file | for | contents |
|---|---|---|
| [`agent.md`](agent.md) | the agent, always | the operating contract and the routing table |
| [`procedures/`](procedures/) | the agent, on demand | one procedure per activity: first run, migration, memory, experiments, submission, monitoring, harvesting, Slurm, troubleshooting, tinkers, evaluation, auditing, reporting, writing, harness changes |
| [`docs/REFERENCE.md`](docs/REFERENCE.md) | anyone | terms, workspace rules, manual setup, how a run works, layout, configuration, commands, tests, known limits |
| [`docs/OPERATOR.md`](docs/OPERATOR.md) | the owner | questions an operator asks |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | maintainers | the design and why |
| [`examples/`](examples/README.md) | reference | the full record of a finished Babel study (read-only, legacy layout) |

Update the harness with `git -C slurm-agentic-engineering pull`; a pull never touches research
state. Run the offline tests with `bash tests/run-all.sh`.
