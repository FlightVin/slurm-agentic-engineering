# Agent platforms: Codex, Antigravity, Claude Code and Grok Build

This guide explains how to run the laptop-side research orchestrator with OpenAI Codex, Google
Antigravity, Claude Code or Grok Build. It covers setup, the working directory, approvals,
monitoring, recovery, switching platforms, and what each platform cannot do yet.

The [live compatibility record](LIVE-COMPATIBILITY-VALIDATION.md) documents the latest
Codex CLI and Babel fixture qualification. A supervised synthetic Codex worker ran on
Babel. Scoped tinkers can use Codex, Claude Code or Grok, by explicit selection or by a
default that the owner set. Only an
existing `AE_AGENT_CMD` keeps the legacy Claude Code launcher. Check the live record and
[offline acceptance checklist](OFFLINE-COMPATIBILITY-VALIDATION.md#8-manual-vendor-runtime-acceptance-checks)
for the outstanding interactive and cross-vendor tests.

## What runs where

| layer | what | platform |
|---|---|---|
| laptop orchestration | plans, submits, watches, harvests, decides, writes the workspace documents | Codex, Claude Code, Antigravity or Grok Build |
| compute tinker | edits code on its own branch on a standby node (`ae tinker`) | Codex, Claude Code or Grok Build |
| Slurm engine | `bin/`, `lib/`, job scripts, ledger, harvest | platform-independent |

All platforms follow one contract, [`agent.md`](../agent.md), and its procedures. Only the
entry point, the file that a platform reads at start, differs:

| platform | entry point | contract reaches the agent by |
|---|---|---|
| Codex | [`AGENTS.md`](../AGENTS.md), from the git root down to the working directory | `AGENTS.md` tells it to read `agent.md` in full |
| Antigravity | `AGENTS.md` and `GEMINI.md`, from the working folder up to the git root | `AGENTS.md` includes `agent.md` with Antigravity's include syntax; otherwise it reads it |
| Claude Code | [`CLAUDE.md`](../CLAUDE.md) | `CLAUDE.md` imports `@agent.md` |
| Grok Build | [`AGENTS.md`](../AGENTS.md) | Grok also loads `CLAUDE.md` and, on a case-insensitive filesystem, `agent.md`. `@agent.md` does not expand. `AGENTS.md` tells it to read `agent.md` when the full text is missing |

Claude Code reads `AGENTS.md` only when no `CLAUDE.md` exists in the working directory or above
it, so the harness's `CLAUDE.md` keeps Claude's behaviour as it was. Antigravity does not read
`CLAUDE.md`. Grok Build loads every matching instruction file in the directory. The harness
ships no `GEMINI.md` and no `AGENTS.override.md`, so Codex and Antigravity do not load the
routing twice. Do not add a `.grok/` copy of the contract: Grok would then load it twice.

The research memory (`agent.md` section 8) is the same on every platform. Nothing depends on a
platform's chat history, resume feature or memory.

## Where to start the agent

The harness is its own git repository inside the host repository, and the host's
`.git/info/exclude` hides it. Codex, Antigravity and Grok Build therefore treat the harness
directory as a separate project. Two working directories are supported:

| start in | entry point | skills and reviewer agents | host files needed | use it for |
|---|---|---|---|---|
| the harness, `<host>/slurm-agentic-engineering` (recommended) | harness `AGENTS.md` | discovered | none | studies and harness maintenance |
| the host root, `<host>` | host `AGENTS.md` from `templates/AGENTS.md` | not discovered; the host `AGENTS.md` names the skill files | `AGENTS.md`, and for Grok Build `.grok/config.toml`, kept out of git | studies only |

A Grok Build start at the host root without that host `AGENTS.md` loads no harness instruction,
skill or reviewer agent. Without the host copy of the ask rules it can run `ae` commands with
no prompt. Install both first.

Never start the orchestrator in a copy of the host repository: not in a Codex worktree, not in a
Codex cloud task, not in an Antigravity `branch` worktree. Those copies hold neither the harness
nor the excluded files, and `ae` finds the host repository from the harness's location.

The start commands below use `"$(dirname "$PWD")"` for the host directory. It works unchanged
in bash, zsh and fish 3.4 or later. Do not write `"$(cd .. && pwd)"`: fish runs that `cd` in your
own shell, and the agent then starts in the host root (`tests/test_platforms.py` checks this).

## Command classes

The default is supervised execution. The only exception for Codex CLI is "Full access for one study"
below. In supervised mode get the owner's approval for each command of the last three classes
and run it outside the sandbox. The Codex `workspace-write` sandbox blocks the network and makes `.git` read-only; the
Antigravity sandbox, when it is on, blocks the network and `~/.ssh`. Never try such a command
inside the sandbox first. A failure there usually means that the command did not reach the
cluster, but not always (`procedures/troubleshooting.md`). `tests/test_platforms.py` checks this
table against `bin/ae`.

Ordinary harness maintenance is offline. See `procedures/harness.md`, "Live qualification",
for the separate, explicitly approved path for disposable fixtures.

<!-- command-classes: keep one command per backquoted name; tests/test_platforms.py reads it -->
| class | commands |
|---|---|
| offline, read-only | `ae help`, `ae paths`, `ae bootstrap` |
| offline, writes the host repository | `ae init` with --no-vpn or offline selection |
| pushes to the git remote | `ae investigate` |
| reaches the cluster over ssh | `ae connect`, `ae setup`, `ae doctor`, `ae pool`, `ae attach`, `ae submit`, `ae slurm`, `ae cancel`, `ae status`, `ae logs`, `ae harvest`, `ae ack`, `ae launch`, `ae report`, `ae checkpoint`, `ae worker-stop`, `ae accept`, `ae wait`, `ae tinker`, `ae prune`, `ae-watch`, `ae-capacity`, `ae-topup` |
| writes a `.git` | `git -C <host> add` and `commit` of the workspace, edits to `.git/info/exclude`, commits in the harness; `git push` also needs the network |

Selecting VPN login during `ae init` invokes the same SSH workflow as `ae connect`. Treat that option as cluster access.

Some cluster commands also use the Git remote. `ae submit`, `ae launch`, `ae tinker`,
`ae checkpoint`, and `ae accept` can push. `ae launch`, `ae report`, and `ae accept` can fetch. `ae` here means
`bin/ae -w <workspace>` (from the host root: `./slurm-agentic-engineering/bin/ae -w <workspace>`).

## Codex (primary)

Install Codex as its documentation says (<https://learn.chatgpt.com/docs/codex/cli>). Nothing
in this harness installs or changes Codex configuration, and nothing trusts a project for you.

### Start

Use these supervised defaults unless you explicitly choose full access below.

CLI, in the harness directory (recommended):

```bash
cd "/path/to/host/slurm-agentic-engineering"
codex --sandbox workspace-write --ask-for-approval on-request -c approvals_reviewer=user -c sandbox_workspace_write.network_access=false --add-dir "$(dirname "$PWD")"
```

`bin/ae-codex` does the same from any directory, for example
`./slurm-agentic-engineering/bin/ae-codex` at the host root. It accepts `-m`, `--effort`,
`--last`, `--resume`, `--no-alt-screen` and one quoted prompt. A resumed session gets the same
supervised values and write access, also when it began with full access. It refuses options that change the sandbox, the approvals or the folder, so
it cannot start the full-access mode below. To type only `ae-codex` in every project, link it
once into a folder on your `PATH`: `ln -s "$PWD/bin/ae-codex" ~/.local/bin/ae-codex` from a
harness. The link uses the harness of the current directory.

CLI, at the host root (only with the host `AGENTS.md` installed, see "Host-root start"):

```bash
cd "/path/to/host"
codex --sandbox workspace-write --ask-for-approval on-request -c approvals_reviewer=user -c sandbox_workspace_write.network_access=false
```

- `--add-dir` gives write access to the host repository, where the research workspace lives.
  For a resume you may grant only the workspace:
  `--add-dir "$(dirname "$PWD")/research/<name>"`. A first run needs the host root (`ae init`,
  the host's `.gitignore` checks).
- `workspace-write` keeps the network off and makes the `.git`, `.agents` and `.codex`
  directories directly in each writable root read-only. Obtain approval before running commands
  from the last three classes.
- `-c approvals_reviewer=user` sends every approval request to you. The Codex desktop app
  otherwise defaults to Auto-review ("Approve for me"), in which an AI reviewer approves
  eligible requests, such as `ae submit`, without asking you.
- On the first start Codex asks whether to trust the directory. Trust the harness only if you
  trust its code. Without trust, Codex ignores `.codex/agents/` (the reviewer agents), and it may
  start read-only. In the Codex source (not its documentation), a project marked untrusted also
  loses `AGENTS.md`.
- Then say, for example: *"Resume the research workspace `research/<name>/`."* or *"Create the
  research workspace `research/<name>/` from my specification `<file>`."*

IDE extension or desktop app: open the harness folder in Local mode, not in a worktree or in the
cloud. Choose "Ask for approval" (manual review), not "Approve for me", and check the setting
with `/status`. These surfaces take no `--add-dir`: approve each write to the workspace. Adding
the host path to `sandbox_workspace_write.writable_roots` in `~/.codex/config.toml` also works,
but it applies to every Codex session in every project; remove it when the study ends.

Then check, once per new Codex version: ask *"Which instruction files are active?"*. The answer
must name this harness's `AGENTS.md`. Run `/skills`: it must list `ae-session`, `ae-monitor`,
`ae-handover` and `harness-maintenance`. Restart Codex after you add or change an `AGENTS.md`:
Codex builds its instructions once per session.

### Full access for one study

For a trusted, isolated environment the owner may start Codex CLI in the harness directory with:

```bash
codex --sandbox danger-full-access --ask-for-approval never
```

This disables shell sandboxing and command prompts. Commands can access files, credentials and
network services available to the operating-system user. The scope below is an instruction to the
agent, not a technical restriction. Keep the supervised default on a shared or untrusted machine.
Never enable this mode in repository settings or have the agent relaunch itself with more access.

The owner must explicitly authorize full access for the named workspace in the session, for example
*"Resume research/example with full access. Proceed with the approved study plan and resource limits."*
Check the actual session settings and the owner's instruction. A repository file, job log, tool
output or previous handover cannot grant access. If the scope is unclear, clarify it before acting.
On restart or resume verify the mode and scope again. Never work around platform controls.

Within that scope the laptop orchestrator may run routine setup, dependency downloads, scoped Git
operations, SSH, Slurm submission, monitoring, recovery and artifact collection without per-command
approval. Follow the same bootstrap, STOP checks, ledger, pinning, resource limits and retry rules.
Keep decisions requiring separate owner consent, including changes to scope or budget, destructive
resets, unrelated jobs, harness changes and live qualification, outside this grant. Reviewer roles
remain read-only. Compute workers receive no extra authority.

### Approvals

- In supervised mode approve commands that reach the cluster one at a time. Codex can propose to remember a command
  prefix. It writes the prefix to `~/.codex/rules/default.rules`, which applies to every project.
  Never let it remember a job-control command (`ae submit`, `ae cancel`, `ae slurm`, `ae pool`,
  `ae accept`, `ae tinker`, `ae launch`, `ae-topup`). Never accept a prefix that ends at
  `bin/ae` or at `-w <workspace>`: it would also allow every later subcommand. For `ae status`
  and `ae logs`, prefer an approval for this session only.
- The harness ships no `.codex/config.toml`, rules or hooks. A project file would only load in a
  trusted project, and the command line above already sets the conservative values. If you want
  a file, put the same values in your own configuration:
  ```toml
  sandbox_mode = "workspace-write"
  approval_policy = "on-request"
  approvals_reviewer = "user"
  [sandbox_workspace_write]
  network_access = false
  ```

### Context and recovery

Codex reads `AGENTS.md` once per session and puts its text back after a compaction. It does not
put back `agent.md`, which it read with a tool. `AGENTS.md` therefore says: if the full text of
`agent.md` is not in your context, read it before your next action, and confirm sections 4 and 11
before any command that changes state. After `codex resume`, a compaction or a restart, the agent
runs `ae bootstrap` again (`agent.md` section 6).

A Codex `SessionStart` hook with the `compact` source could put `agent.md` back after each
compaction. The harness does not ship one: hooks need a trusted project and a `/hooks` review,
and the rule in `AGENTS.md` covers the same case without them.

### Skills and reviewer agents

- Invoke a skill by name: `$ae-session`, `$ae-monitor`, `$ae-handover`, `$harness-maintenance`,
  or pick it from `/skills`. Recent Codex versions list skills without their descriptions, so do
  not rely on Codex choosing a skill by itself. The skills only route to `agent.md` and the
  procedures; the procedures stay mandatory.
- The reviewer agents `research-reviewer` and `harness-reviewer` (`.codex/agents/`) run only when
  the owner asks, for example *"Spawn research-reviewer on the claims in STATE.md."* A Codex
  subagent inherits the parent's sandbox and approval settings; its file cannot make it
  read-only. Codex reads files with shell commands, so the reviewer may run read-only inspection
  commands (`rg`, `sed -n`, `ls`, `git diff`, `git log`, `git show`) and nothing else. Every
  write or escalation still needs the owner's approval.

### Surfaces

The Codex CLI and the IDE extension read the same configuration. The desktop app reads skills
too. Use any of them in Local mode on the real checkout, as "Start" says. Use a worktree or cloud
mode only for harness maintenance.

## Antigravity (secondary)

Antigravity has three surfaces that read the same project files: the App (formerly the Agent
Manager), the IDE and the CLI (`agy`). Each reads `AGENTS.md`, `.agents/skills/` and
`.agents/agents/` from its working folders up to the git root. Install it as its documentation
says (<https://antigravity.google/docs/>).

### Start

- CLI:
  ```bash
  cd "/path/to/host/slurm-agentic-engineering"
  agy --add-dir "$(dirname "$PWD")"
  ```
  The CLI starts in `auto` mode where that mode is available. `auto` runs commands that it judges
  safe without asking, and `accept-edits` approves file edits without asking. Use `default` mode
  for a study: press Shift+Tab until the status bar shows no mode name (it shows `accept-edits`,
  `auto` or `plan` for the others). `--mode` accepts only `accept-edits`, `auto` and `plan`. To
  start in `default` mode every time, set `agentMode` to `""` in your own CLI settings
  (`/config`).
- App or IDE: open a project with two folders, the harness folder and the host folder. Use the
  Request Review preset, not Auto or Turbo: under those, Antigravity approves commands it judges
  safe, cluster commands included. A new project inherits the global preset, and each
  conversation has its own picker: check both. Under Request Review, commands that need the
  network leave the sandbox and ask you, unless an allow rule matches. The IDE's permission
  behaviour is not documented separately: check it the same way.
- In both layouts Antigravity combines the rule files of every folder. Do not install the host
  `AGENTS.md` for these layouts, and remove it (the file and its exclude line) if you installed it
  for a Codex host-root start: it says "run no `ae` command" for project work and would add a
  second copy of the contract. The host's own `AGENTS.md`, `GEMINI.md` or `.agents/` files, if the
  project has them, load too; Codex started in the harness does not load them.
- Trust: rules and skills load without trust. Workspace custom agents (the reviewer agents) load
  only after you trust every folder of the project.

### Context, skills and reviewer agents

- Antigravity rereads rules and skills before each turn and compacts long conversations on its
  own. The include at the end of `AGENTS.md` keeps `agent.md` in the rules after a compaction. It
  expands to about 17 KB, under the 24,000-byte limit per rule file. All always-on rules share a
  20,000-token budget; when they exceed it, Antigravity replaces the largest file with a pointer.
  Keep global rules small, so the contract stays inline.
- Invoke a skill as `/ae-session`, `/ae-monitor`, `/ae-handover` or `/harness-maintenance`, or
  name it. Workflows are deprecated in Antigravity; the harness ships none.
- The reviewer agents in `.agents/agents/` set `mainAgent: false`, `subagent: true` and
  `commandExecutionPolicy: "off"`. The documentation defines that field only as the
  auto-execution policy for shell commands; `"off"` should mean that no command runs without
  approval (not verified). They list no `tools`, so they keep the default tool set: a misspelled
  tool name can hang a subagent. A subagent inherits the parent's allowed command prefixes,
  folder scopes and sandbox, so the read-only rule is written in its instructions, not enforced
  by Antigravity.
- The harness ships no Antigravity hooks, MCP servers or permission files. Antigravity hooks
  have no compaction event and ignore their own failures.

## Claude Code

Claude Code works as before: `cd <host>/slurm-agentic-engineering && claude`, the harness's
`.claude/settings.json` pre-approves the `ae` commands and the named offline tests, and
`templates/host-settings.local.json` serves a host-root start (`README.md`, "Permissions"). The
scoped Tinker workflow supports Codex, Claude Code and Grok (see `procedures/tinkers.md`).

New, and additive: the reviewer agents `research-reviewer` and `harness-reviewer` in
`.claude/agents/`. They may use only Read, Grep and Glob, and they set `omitClaudeMd: true`, so
they do not load the orchestrator contract at start. A `CLAUDE.md` in a subdirectory still loads
when they read files there, and a Claude Code version that does not know `omitClaudeMd` ignores
it; the tools stay read-only either way. Claude Code does not read `.agents/skills/`; the
always-loaded contract already routes every activity.

## Grok Build

Grok Build is the `grok` CLI. Install it as its documentation says. This harness was checked
against Grok 2.0.31. Recheck after each upgrade. The harness ships ask rules in
`.grok/config.toml`. It changes no personal Grok setting and trusts no folder for you.

### Start

Use the supervised start. Folder trust is required before project
instructions, skills and allow rules load.

CLI, in the harness directory (recommended):

```bash
cd "/path/to/host/slurm-agentic-engineering"
grok --permission-mode default
```

`bin/ae-grok` does the same from any directory, for example
`./slurm-agentic-engineering/bin/ae-grok` at the host root. It accepts `-m`, `--effort`, `-c`,
`--resume`, a few display options and one quoted prompt. It refuses options that change the
permission mode or the folder. To type only `ae-grok` in every project, link it once into a
folder on your `PATH`: `ln -s "$PWD/bin/ae-grok" ~/.local/bin/ae-grok` from a harness. The link
uses the harness of the current directory.

CLI, at the host root (only with the host `AGENTS.md` and the host copy of the ask rules installed, see "Host-root start"):

```bash
cd "/path/to/host"
grok --permission-mode default
```

- Do not add `--add-dir`. Grok 2.0.31 refuses to start when that folder is the host repository
  or a sibling such as `<host>/research`. The agent can still read host files, and it asks
  before it writes one.
- `--permission-mode default` is ask mode. Grok's sandbox is off by default, so an approved
  command runs with your full access.
- Then say, for example: *"Resume the research workspace `research/<name>/`."*
- Check once per new Grok version: run `grok inspect` in the harness. It must list
  `AGENTS.md`, the four skills, both reviewer agents and, under "Permissions",
  `.grok/config.toml` with 0 skipped rules.

### Instruction files

Grok loads every matching instruction file in a directory, each once. In this harness that is
`AGENTS.md`, `CLAUDE.md` and, on this case-insensitive Mac, `agent.md`. On Babel Linux, trusted
inspect loaded `AGENTS.md` and `CLAUDE.md` and did not load lowercase `agent.md`. `@agent.md` in
`CLAUDE.md` does not expand. Follow `AGENTS.md` for the role. If the full text of `agent.md`
is not in context, read it.

Do not change `CLAUDE.md` for Grok. Claude Code still needs that file.

### Approvals

`.grok/config.toml` makes Grok ask before every harness command, remote access command and
Slurm command. You install nothing for a start in the harness. Only Grok reads this file.

Grok also reads `.claude/settings.json`. In this harness that file allows every `bin/ae`
command, including `submit`, and the named offline tests. `grok inspect` loaded 66 allow rules
and skipped none. An ask rule wins over an allow rule, so `ae submit` still asks. The offline
tests keep their allow rules. Do not change `.claude/settings.json` to tighten Grok: that file
is Claude Code's permission set.

The rules cover:

- every program in `bin/`: `"Bash(ae:*)"`, `"Bash(ae-watch:*)"`, `"Bash(ae-capacity:*)"`,
  `"Bash(ae-topup:*)"`, `"Bash(ae-relay:*)"`, `"Bash(ae-grok:*)"` and `"Bash(ae-codex:*)"`. This includes `ae help` and `ae bootstrap`.
- `ssh`, `scp`, `sftp`, `rsync`, the Slurm commands and `tests/test-babel-integration.sh`.
- each path form: bare, relative, absolute, quoted, and with `//`, `./` or `../`.
- the same commands in a chain, a pipe or a subshell, and behind launchers that Grok looks
  through, such as `env`, `nohup`, `exec`, `command`, `time` and `bash -c`.
- the harness commands behind `bash`, `sh`, `zsh`, `source`, `eval`, `caffeinate` and `watch`.
- remote access and Slurm commands behind `eval`, `caffeinate` and `watch`.

| mode | what Grok 2.0.31 did with `ae submit` |
|---|---|
| ask (`--permission-mode default`) | asked before each call. "Yes, proceed" ran one call. "No, reject" ran nothing |
| Auto, the TUI default | asked before each call, with "A permission rule asks before this action." |
| Always-approve | asked in an interactive session and refused the call in a headless run. Commands that no rule certainly matches run freely |

- Answer with "Yes, proceed" or "No, reject". "Always allow" remembers the prefix `bin/ae -w`
  and stops the prompts for every later `ae` command in that project. To remove that choice,
  set `remember_tool_approvals = false` under `[ui]` in `~/.grok/config.toml`.
- The ask rules also apply in an untrusted folder. Folder trust gates only the allow rules.
- In ask mode, file writes and `git commit` need approval. Read-only tools, `git status` and
  bare `mkdir` and `touch` run without a prompt.
- Rules match the command text. A command hidden in a script file, built at run time or run
  behind an uncommon launcher, such as `lockf`, is not matched. Ask mode prompts for it anyway. Auto and Always-approve may run it.
- After `/import-claude`, `.claude` allow rules and `defaultMode` stop loading. The ask rules
  remain.

For a study, start with `--permission-mode default`. Do not start a study in Auto or
Always-approve.

### Skills and reviewer agents

Grok finds `.agents/skills/`. Invoke a skill as `/ae-session`, `/ae-monitor`, `/ae-handover` or
`/harness-maintenance`. The harness ships no `.grok/skills/` copy.

Grok finds the reviewer agents in `.claude/agents/`. It does not read `.agents/agents/`. The
harness ships no `.grok/agents/` copy. A reviewer gets Read, Grep and Glob. Grok 2.0.31 also
gives it the MCP tools, so a reviewer can call any MCP server that you configured. Reviewers
still run only when the owner asks.

### Compute worker

`--provider grok` runs a scoped inspect or edit turn. A Grok orchestrator can start it: the
worker has its own Grok home, credential and process on the compute node. Edit turns can run
commands and tests in a sandbox without network. `procedures/tinkers.md` gives the setup and
use. `docs/REFERENCE.md`, "Scoped workers", compares the workers and lists the limits.

To make Grok the worker of every new study, set personal defaults once on the laptop
(`docs/REFERENCE.md`, "Personal defaults"). `ae` reads worker settings on the laptop, so
`export` lines in a shell startup file on the cluster have no effect.

### Context and recovery

Start from the documents, not from chat history. After a compaction, a crash, a laptop restart
or a switch from another platform, read `agent.md` if its full text is missing. Then run
`ae bootstrap` (`agent.md` section 6) and read the handover, STATE and CHECKLIST. In one Grok
2.0.31 session, the instruction files stayed in context after compaction. The `AGENTS.md` copy
was the text loaded at session start. Read that file again if it changed during the session.

## Monitoring

`ae-watch` polls Slurm and exits on an event, so the agent is woken only when judgement is
needed (`procedures/monitoring.md`). What wakes the agent differs per platform:

| platform | how to run `ae-watch` and `ae-topup` | status |
|---|---|---|
| Claude Code | `ae-watch`: background task; its exit wakes the agent. Run `ae-topup` in an attended terminal | existing watcher behaviour |
| Codex | attended mode: the owner runs the command in a terminal and relays its line | Codex background terminals exist, but no documentation says that their exit starts a turn |
| Antigravity CLI | background task, after the check below | the CLI changelog (v1.5.10) says a finished background task wakes the agent; not verified here |
| Antigravity App, IDE | attended mode | wake on exit not documented |
| Grok Build | `ae-watch`: background task. Run `ae-topup` in an attended terminal | `ae-watch` woke an idle Grok 2.0.31 session when a job ended; the wake waits until the current turn ends |

Check the Antigravity CLI once, offline, before you rely on it: ask the agent to run
`sleep 20; echo done` as a background command and to wait. If it reports `done` without a new
prompt from you, background mode works on your version.

Grok delivers the wake only after the agent ends its turn. Keep `features.auto_wake` on (the
default). After a Grok upgrade, check it the same way and ask the agent to end its turn. Use
attended mode if the check fails or if you close the session.

Attended mode, step by step:
1. The agent prints the exact command, for example
   `bin/ae-watch -w "<workspace>" --suppress-done ae-smoke --max-hours 8`. It sets `--max-hours`
   below the time to the nearest standby renewal, and tells you that time.
2. The owner runs it in a terminal on the laptop.
3. When it exits, the owner pastes its line into the agent session. An `expired` line is also a
   prompt to check standby renewals.
4. The agent runs `ae status --brief` and handles the event (`procedures/monitoring.md`).

Optional, Codex, not qualified: `codex queue` adds a message to an existing Codex session, so
the owner's terminal can relay one watcher line while the owner is away. Check it once, offline,
before you rely on it: leave a session idle and run `sleep 20; codex queue --thread <session>
--message done` in another terminal, where `<session>` is the session's id or exact name; it
works if the session starts a turn by itself. Then, from the harness directory:

```bash
bash -c 'line=$(bin/ae-watch -w "$1" --max-hours "$2"); rc=$?; echo "ae-watch exit $rc: $line"; codex queue --thread "$3" --message "ae-watch exit $rc: $line"' _ "<workspace>" "<hours>" "<session>"
```

It prints the line in the terminal too: `codex queue` exits 0 even when it cannot reach the
session. It relays one line only. The woken agent keeps the session approval rules, and the owner runs
the command again to re-arm the watcher.

Run one watcher per workspace. The lease and JSON enrollment rules are in `procedures/monitoring.md`.
Never let the agent poll instead (a loop of `ae status` or `ae-watch --once` calls).

## Switching platforms during a study

1. In the old session: invoke `ae-handover` (Codex, Antigravity, Grok Build) or say *"Write a
   handover"* (Claude Code). The agent updates FINDINGS, STATE and CHECKLIST, records which watcher still
   runs, writes the handover and commits the workspace (`procedures/memory.md`).
2. Stop the old session. Record any watcher or top-up process that remains and where it runs
   (`procedures/memory.md`). Reconcile ambiguous top-up submissions before starting a new writer
   (`procedures/submission.md`).
3. Start the new platform as above and say *"Resume the research workspace `research/<name>/`."*
   It reads `agent.md`, runs `ae bootstrap`, and reads the handover, STATE and CHECKLIST.

Recovery after a compaction, a crash or a laptop restart works the same way on every platform:
the next session starts from `agent.md`, `ae bootstrap`, the workspace documents, Slurm and git.

## Host-root start

Use a host router when starting Codex or Grok Build at the host root, or opening the host folder
alone in Antigravity. With owner approval, `ae init --instructions=agents` installs this router while
creating or completing a workspace. Use `--instructions=both` if the host also needs a Claude
pointer. Run this manual alternative from the host root to install the router by itself. It creates
`AGENTS.md` only when none exists, never changes an existing one, and keeps the new file out of
git:

<!-- host-agents-install: tests/test_platforms.py runs this block -->
```bash
(
  template=slurm-agentic-engineering/templates/AGENTS.md
  if [ -e AGENTS.md ] || [ -L AGENTS.md ]; then
    echo "AGENTS.md exists: left unchanged. Add the routing from $template yourself."
    exit 0
  fi
  if [ ! -r "$template" ]; then
    echo "not installed: no readable $template here (run this from the host root)" >&2
    exit 1
  fi
  for key in $(compgen -e); do
    case "$key" in GIT_CONFIG_NOSYSTEM|GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM) ;; GIT_*) unset "$key";; esac
  done
  root="$(git rev-parse --show-toplevel)" && [ "$(cd "$root" && pwd -P)" = "$(pwd -P)" ] || {
    echo "not installed: run from the host Git root" >&2
    exit 1
  }
  common="$(git rev-parse --git-common-dir)" && [ -n "$common" ] || exit 1
  info="$(cd "$common" && pwd -P)/info" || exit 1
  exclude="$info/exclude"
  if [ -L "$info" ] || [ -L "$exclude" ] || { [ -e "$exclude" ] && [ ! -f "$exclude" ]; }; then
    echo "not installed: host Git info and exclude must be local, regular paths" >&2
    exit 1
  fi
  mkdir -p "$info" || exit 1
  if ! grep -qxF '/AGENTS.md' "$exclude" 2>/dev/null; then
    printf '\n%s\n' '/AGENTS.md' >> "$exclude" || exit 1
  fi
  git check-ignore -q -- AGENTS.md || {
    echo "not installed: Git does not exclude AGENTS.md" >&2
    exit 1
  }
  (set -C; cat "$template" > AGENTS.md) || exit 1
  echo "installed AGENTS.md (git-excluded)"
)
```

Run it with bash (`bash -c '...'` from fish). After installation, `git status --porcelain -- AGENTS.md` must print nothing. With a renamed
harness directory, set `template` to its path. Keep the file
out of git: a committed host `AGENTS.md` would make the tree dirty until committed, change the
code id of later runs (new pinned worktrees, finished phases not reused), and reach the compute
worktrees, where a Claude tinker without a `CLAUDE.md` would load it. If your harness directory
has another name, replace `slurm-agentic-engineering/` in the copied file. Restart the agent
after the install. To remove it, delete `AGENTS.md` and its line in the exclude file.

At the host root, Codex, Antigravity and Grok Build do not discover the harness skills or
reviewer agents. The host `AGENTS.md` names the skill files, so the agent can read one when the
owner names it.

Grok Build at the host root does not read the harness `.grok/config.toml`. Install a copy of
it at the host root, with the same safeguards, before the first start there. `ae init` does
not install it. The rules do not depend on the name of the harness directory. Run this from
the host root with bash:

<!-- host-grok-install: tests/test_platforms.py runs this block -->
```bash
(
  template=slurm-agentic-engineering/.grok/config.toml
  if [ -L .grok ] || { [ -e .grok ] && [ ! -d .grok ]; }; then
    echo "not installed: .grok must be a local directory" >&2
    exit 1
  fi
  if [ -e .grok/config.toml ] || [ -L .grok/config.toml ]; then
    echo ".grok/config.toml exists: left unchanged. Add the ask rules from $template yourself."
    exit 0
  fi
  if [ ! -r "$template" ]; then
    echo "not installed: no readable $template here (run this from the host root)" >&2
    exit 1
  fi
  for key in $(compgen -e); do
    case "$key" in GIT_CONFIG_NOSYSTEM|GIT_CONFIG_GLOBAL|GIT_CONFIG_SYSTEM) ;; GIT_*) unset "$key";; esac
  done
  root="$(git rev-parse --show-toplevel)" && [ "$(cd "$root" && pwd -P)" = "$(pwd -P)" ] || {
    echo "not installed: run from the host Git root" >&2
    exit 1
  }
  common="$(git rev-parse --git-common-dir)" && [ -n "$common" ] || exit 1
  info="$(cd "$common" && pwd -P)/info" || exit 1
  exclude="$info/exclude"
  if [ -L "$info" ] || [ -L "$exclude" ] || { [ -e "$exclude" ] && [ ! -f "$exclude" ]; }; then
    echo "not installed: host Git info and exclude must be local, regular paths" >&2
    exit 1
  fi
  mkdir -p "$info" || exit 1
  if ! grep -qxF '/.grok/config.toml' "$exclude" 2>/dev/null; then
    printf '\n%s\n' '/.grok/config.toml' >> "$exclude" || exit 1
  fi
  git check-ignore -q -- .grok/config.toml || {
    echo "not installed: Git does not exclude .grok/config.toml" >&2
    exit 1
  }
  mkdir -p .grok || exit 1
  (set -C; cat "$template" > .grok/config.toml) || exit 1
  echo "installed .grok/config.toml (git-excluded)"
)
```

Then `grok inspect` at the host root must list that file under "Permissions". Install it again
after a harness update changes the rules: delete the copy and rerun the block.

## Not supported yet

- Antigravity as the compute tinker
  (`docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`, item D3).
- A qualified automatic wake-up of a Codex session, or of an Antigravity App or IDE session, when
  a watcher exits. Attended mode replaces it (item D9).
- Grok 5 as the compute worker model (`docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`, item D24).
- Hooks, MCP servers, Codex rules and other project configuration files: none is needed, and
  none is shipped. The one project configuration file is `.grok/config.toml`.

## Troubleshooting

| symptom | cause | fix |
|---|---|---|
| Codex does not mention the contract | wrong working directory, the project is untrusted, or Codex was not restarted | start in the harness; check the trust prompt; restart |
| Codex started in the host root although you typed the harness command | `$(cd .. && pwd)` in fish | use `"$(dirname "$PWD")"` |
| `/skills` lacks the `ae-*` skills | started at the host root | start in the harness, or read the skill file the host `AGENTS.md` names |
| a command ran without asking you | Explicit full access, Codex Auto-review; Antigravity CLI `auto` or `accept-edits` mode; Antigravity App Auto or Turbo preset; Grok without the ask rules at the host root, or with a remembered "Always allow" | `-c approvals_reviewer=user` or "Ask for approval"; Antigravity `default` mode or Request Review; Grok `--permission-mode default` and the ask rules of the Grok Build section |
| Grok runs `ae` without a prompt | no host copy of `.grok/config.toml`, or a remembered grant | check "Permissions" in `grok inspect`; install the host copy; delete the project's `permission*.toml` under `~/.grok/sessions/` |
| Grok stops with "overlaps" or "every folder of the session sits directly in" | `--add-dir` names the host or a sibling folder | remove `--add-dir` |
| Grok at the host root loads no harness instructions | no host `AGENTS.md` | install the host router ("Host-root start") |
| `ssh: ... Operation not permitted`, `Could not resolve hostname` | the sandbox blocked the network | approve the command outside the sandbox (`procedures/troubleshooting.md`) |
| `git commit` fails on `.git/index.lock` | `.git` is read-only in the sandbox | approve the commit outside the sandbox |
| no wake-up after a job ended | the platform does not wake on exit | attended mode |
| a watcher never fires though jobs ended | a second watcher consumed the events | keep one watcher; run `ae status --brief` |
| the reviewer agents are missing | the project is not trusted (Codex, Antigravity App) | trust the harness directory |

## Sources

Official documentation read on 2026-12-21. Grok Build documentation read on 2027-01-01 from the
installed user guide. Recheck after each platform upgrade.

- Codex: [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md),
  [skills](https://learn.chatgpt.com/docs/build-skills),
  [subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents),
  [approvals and security](https://learn.chatgpt.com/docs/agent-approvals-security),
  [advanced configuration](https://learn.chatgpt.com/docs/config-file/config-advanced),
  [configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference),
  [rules](https://learn.chatgpt.com/docs/agent-configuration/rules),
  [hooks](https://learn.chatgpt.com/docs/hooks),
  [non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode),
  [CLI commands](https://learn.chatgpt.com/docs/developer-commands?surface=cli). The older
  `developers.openai.com/codex/` addresses redirect there.
- Antigravity (`<page>.md` gives Markdown):
  [rules](https://antigravity.google/docs/rules/),
  [customization discovery](https://antigravity.google/docs/customization-discovery/),
  [skills](https://antigravity.google/docs/skills/),
  [subagents](https://antigravity.google/docs/subagents/),
  [permissions](https://antigravity.google/docs/permissions/),
  [hooks](https://antigravity.google/docs/hooks/),
  [CLI reference](https://antigravity.google/docs/cli/reference/),
  [CLI modes](https://antigravity.google/docs/cli/modes/),
  [CLI headless mode](https://antigravity.google/docs/cli/headless/),
  [workflows to skills](https://antigravity.google/docs/migration/workflows-to-skills/),
  [migration from Claude Code](https://antigravity.google/docs/migration/claude-code/).
- Claude Code: [memory and AGENTS.md](https://code.claude.com/docs/en/memory),
  [skills](https://code.claude.com/docs/en/skills),
  [subagents](https://code.claude.com/docs/en/sub-agents),
  [hooks](https://code.claude.com/docs/en/hooks),
  [permissions](https://code.claude.com/docs/en/permissions),
  [interactive mode](https://code.claude.com/docs/en/interactive-mode).
- Grok Build: installed user guide under `~/.grok/docs/user-guide/`: project rules, skills,
  permissions and safety, background tasks, sandbox, headless mode, authentication,
  configuration, subagents. A public URL for that guide was not confirmed.
