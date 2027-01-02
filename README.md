# slurm-agentic-engineering

This harness lets an AI agent on your laptop run a research study on **CMU Babel**. The agent can
be **OpenAI Codex**, **Claude Code**, **Google Antigravity** or **Grok Build**
([`docs/PLATFORMS.md`](docs/PLATFORMS.md)).
The agent plans the work, submits Slurm jobs pinned to a commit, gives code changes to tinkers
(Codex, Claude Code or Grok agents on compute nodes), brings small results home, and keeps the scientific state
in a few short documents. Slurm stays the only source of truth for job status.

It ships tuned for Babel: the config template and the cluster card hold Babel's measured pools,
QOSes, quotas, storage layout and known traps. To port it to another cluster, edit the
workspace's `project/config.sh` and cluster card; nothing in `bin/` or `lib/` names a cluster.

Each study keeps all of its state in its own **research workspace**, a directory in your project
repository such as `research/01-Dec-18-2026/`. The harness holds only reusable code.

## For an agent starting here

1. Find your role in [`AGENTS.md`](AGENTS.md) (Codex, Antigravity, Grok Build) or
   [`CLAUDE.md`](CLAUDE.md) (Claude Code). To run a study, read [`agent.md`](agent.md): the
   operating contract. It is
   short, always applies, and routes you to the procedure in [`procedures/`](procedures/) that
   each action needs. To change the harness itself, start no research session.
2. The owner names the workspace and says whether to create or resume it. If not, ask.
3. Run `./slurm-agentic-engineering/bin/ae -w <workspace> bootstrap` from the project root (or
   `bin/ae -w <workspace> bootstrap` from the harness directory). It is read-only. It tells you
   the workspace's condition, which procedure to follow, and exactly what to read.
4. If the owner gave you a research specification, preserve it and build the project contract
   from it: [`procedures/first-run.md`](procedures/first-run.md).

## Quick start

```bash
cd ~/path/to/your-project          # a git repo with a GitHub remote
git clone git@github.com:FlightVin/slurm-agentic-engineering.git && cd slurm-agentic-engineering
# then start ONE agent here:
codex --sandbox workspace-write --ask-for-approval on-request -c approvals_reviewer=user -c sandbox_workspace_write.network_access=false --add-dir "$(dirname "$PWD")"
claude
agy --add-dir "$(dirname "$PWD")"
grok --permission-mode default
```
The four lines start OpenAI Codex, Claude Code, the Antigravity CLI and Grok Build. In Antigravity,
press Shift+Tab until the status bar shows no mode name (`default` mode), so it asks before
commands. Grok Build asks before each `ae` command, because `.grok/config.toml` holds ask rules
([`docs/PLATFORMS.md`](docs/PLATFORMS.md#grok-build)). `bin/ae-grok` is a shortcut for that start, and `bin/ae-codex` for the Codex start.

Codex defaults to supervised execution with approval for Babel commands and workspace commits.
For unattended CLI work in an isolated environment, see [Full access for one study](docs/PLATFORMS.md#full-access-for-one-study).
This opt-in removes command prompts and sandbox isolation. Study limits still apply.
Use the attended watcher mode until the client wake path is verified. The [platform
guide](docs/PLATFORMS.md) covers startup and approval. The [validation record](docs/LIVE-COMPATIBILITY-VALIDATION.md)
covers local evidence and remaining cluster checks.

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

You can also start the agent in the project root. With Claude Code, say: *"Read and follow
`slurm-agentic-engineering/agent.md`. Resume the research workspace `research/<name>/`."* With
Codex, Antigravity or Grok Build, first install the host `AGENTS.md` (`docs/PLATFORMS.md`,
"Host-root start"). Grok Build also needs the copy of its ask rules described there.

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
4. **Tools.** Laptop: bash, git, ssh, rsync, python3 ≥ 3.8, and one agent platform: the Codex
   CLI, Claude Code, Antigravity or Grok Build. Babel: git (≥ 2.35, for the sparse pinned worktrees; Babel
   has 2.52) and tmux are already installed. Install the compute-side client for the tinker
   you select: Claude Code, Codex or Grok. A new workspace has no default tinker.
5. **Personal defaults (optional).** To give every new workspace the same tinker settings, put
   them in `~/.config/ae/defaults.sh` (`docs/REFERENCE.md`, "Personal defaults").

## Permissions

Codex, Antigravity and Grok Build: the harness trusts nothing for you. Their sandbox and
approval rules decide, as `docs/PLATFORMS.md` explains. The harness ships no configuration for
Codex or Antigravity. For Grok Build, the ask rules in `.grok/config.toml` win over the `ae`
allow rules below. The rest of this section is about Claude Code.

The harness's `.claude/settings.json` pre-approves every `ae`, `ae-watch`, `ae-capacity` and
`ae-topup` command, the named offline test commands, `bash -n`, `date`, and
read-only `git status/log/diff`. Claude Code reads it only when Claude starts in the harness
directory. If you start Claude in the host root, copy `templates/host-settings.local.json` to
`<host>/.claude/settings.local.json` and add `.claude/settings.local.json` to the host's
`.git/info/exclude` (the agent offers this in its first run). Use the host template so the offline test permissions name paths under the harness. The migration and reset scripts (`scripts/*.py`) are not pre-approved. Slurm access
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
| [`AGENTS.md`](AGENTS.md), [`CLAUDE.md`](CLAUDE.md) | the agent, at start | entry points: role routing (Codex, Antigravity and Grok Build read `AGENTS.md`; Claude Code reads `CLAUDE.md`) |
| [`agent.md`](agent.md) | the agent, always | the operating contract and the routing table |
| [`procedures/`](procedures/) | the agent, on demand | one procedure per activity: first run, migration, memory, experiments, submission, monitoring, harvesting, Slurm, troubleshooting, tinkers, evaluation, auditing, reporting, writing, harness changes |
| [`docs/PLATFORMS.md`](docs/PLATFORMS.md) | the owner, the agent | Codex, Antigravity, Claude Code and Grok Build: start, approvals, monitoring, switching, limits |
| [`docs/REFERENCE.md`](docs/REFERENCE.md) | anyone | terms, workspace rules, manual setup, how a run works, layout, configuration, commands, tests, known limits |
| [`docs/OPERATOR.md`](docs/OPERATOR.md) | the owner | questions an operator asks |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | maintainers | the design and why |
| [`docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`](docs/DEFERRED-CLUSTER-IMPLEMENTATION.md) | maintainers | multi-platform work that waits for the cluster |
| [`docs/OFFLINE-COMPATIBILITY-VALIDATION.md`](docs/OFFLINE-COMPATIBILITY-VALIDATION.md) | maintainers | what the offline phase changed, tested and reviewed |
| [`examples/`](examples/README.md) | reference | the full record of a finished Babel study (read-only, legacy layout) |

Update the harness with `git -C slurm-agentic-engineering pull`; a pull never touches research
state. Run the offline tests with `bash tests/run-all.sh`.

## VPN and SSH jump hosts

On a new workspace, interactive `ae -w research/example init` asks whether VPN access is required. Answer yes and provide the destination alias from your personal OpenSSH configuration. Connect using your organization's VPN client and press Return. On macOS the harness opens Terminal for interactive SSH authentication through the configured jump host. Approve the prompts there and leave that window open. On other platforms interactive login uses the current terminal.

For example, configure your own hosts and account names in `~/.ssh/config`. Verify host fingerprints through your administrator before first use.

```sshconfig
Host gateway
    HostName gateway.example.org
    User gateway-user

Host compute-login
    HostName login.example.org
    User cluster-user
    ProxyJump gateway
    ControlMaster auto
    ControlPath ~/.ssh/ae-%C
    ControlPersist 48h
```

For agent-driven creation, ask the owner about VPN access and the SSH alias. With VPN connected, use `ae -w research/example init --vpn=compute-login` or select `--no-vpn`. Noninteractive init without a selection stays offline. Existing workspaces retain their configuration. The workspace records only the destination alias in AE_HOST. OpenSSH and the VPN client handle credentials and MFA.

Run `ae -w research/example connect` to check the shared session with a bounded remote command or open another login after the VPN expires. The VPN lifetime is set by the network operator. For a stale session close the old Terminal session and retry. The 48-hour SSH persistence setting applies within network and server limits. Keep a single interactive login window per alias while authentication is pending.
