# Agent platforms: Codex, Antigravity and Claude Code

This guide explains how to run the laptop-side research orchestrator with OpenAI Codex, Google
Antigravity or Claude Code. It covers setup, the working directory, approvals, monitoring,
recovery, switching platforms, and what each platform cannot do yet.

Validation status (2026-12-21): every statement about Codex and Antigravity comes from their
official documentation and from offline static tests. No Codex or Antigravity session has run a
study yet, and no part of this phase was tested on the cluster. Treat both as **unqualified**
until the live checks in `docs/DEFERRED-CLUSTER-IMPLEMENTATION.md` (item D1) pass. The full
record is in [`OFFLINE-COMPATIBILITY-VALIDATION.md`](OFFLINE-COMPATIBILITY-VALIDATION.md).

## What runs where

| layer | what | platform |
|---|---|---|
| laptop orchestration | plans, submits, watches, harvests, decides, writes the workspace documents | Codex, Claude Code or Antigravity |
| compute tinker | edits code on its own branch on a standby node (`ae tinker`) | Claude Code only, unchanged |
| Slurm engine | `bin/`, `lib/`, job scripts, ledger, harvest | no agent platform; unchanged |

All platforms follow one contract, [`agent.md`](../agent.md), and its procedures. Only the entry
file differs:

| platform | reads at start | contract reaches the agent by |
|---|---|---|
| Codex | [`AGENTS.md`](../AGENTS.md), from the git root down to the working directory | `AGENTS.md` tells it to read `agent.md` in full |
| Antigravity | `AGENTS.md` and `GEMINI.md`, from the working folder up to the git root | `AGENTS.md` includes `agent.md` with Antigravity's include syntax; otherwise it reads it |
| Claude Code | [`CLAUDE.md`](../CLAUDE.md) | `CLAUDE.md` imports `@agent.md` |

Claude Code reads `AGENTS.md` only when no `CLAUDE.md` exists in the working directory or above
it, so the harness's `CLAUDE.md` keeps Claude's behaviour as it was. Antigravity does not read
`CLAUDE.md`. The harness ships no `GEMINI.md` and no `AGENTS.override.md`, so no platform loads
the routing twice.

The research memory (`agent.md` section 8) is the same on every platform. Nothing depends on a
platform's chat history, resume feature or memory.

## Where to start the agent

The harness is its own git repository inside the host repository, and the host's
`.git/info/exclude` hides it. Codex and Antigravity therefore treat the harness directory as a
separate project. Two working directories are supported:

| start in | instructions | skills and reviewers | host files needed | use it for |
|---|---|---|---|---|
| the harness, `<host>/slurm-agentic-engineering` (recommended) | harness `AGENTS.md` | discovered | none | studies and harness maintenance |
| the host root, `<host>` | host `AGENTS.md` from `templates/AGENTS.md` | not discovered; the host `AGENTS.md` names their files | `AGENTS.md`, kept out of git | studies only |

Never start the orchestrator in a copy of the host repository: not in a Codex worktree, not in a
Codex cloud task, not in an Antigravity `branch` worktree. Those copies hold neither the harness
nor the excluded files, and `ae` finds the host repository from the harness's location.

## Command classes

The Codex `workspace-write` sandbox blocks the network and makes the host's `.git` read-only.
The Antigravity sandbox, when it is on, blocks the network and `~/.ssh`; the Antigravity CLI
turns it on in `auto` mode. Get the owner's approval for each command of the last three classes,
and run it outside the sandbox. Never try such a command inside the sandbox first: a failure
there says nothing about the cluster (`procedures/troubleshooting.md`). `tests/test_platforms.py` checks this table against `bin/ae`.

<!-- command-classes: keep one command per backquoted name; tests/test_platforms.py reads it -->
| class | commands |
|---|---|
| offline, read-only | `ae help`, `ae paths`, `ae bootstrap` |
| offline, writes the host repository | `ae init` |
| pushes to the git remote | `ae investigate` |
| reaches the cluster over ssh | `ae setup`, `ae doctor`, `ae pool`, `ae attach`, `ae submit`, `ae slurm`, `ae cancel`, `ae status`, `ae logs`, `ae harvest`, `ae ack`, `ae launch`, `ae report`, `ae accept`, `ae wait`, `ae tinker`, `ae prune`, `ae-watch`, `ae-capacity`, `ae-topup` |
| writes the host's `.git` | `git -C <host> add` and `commit` of the workspace, edits to `.git/info/exclude`; `git push` also needs the network |

`ae submit` and `ae accept` also push to the git remote. `ae` here means
`bin/ae -w <workspace>` (from the host root: `./slurm-agentic-engineering/bin/ae -w <workspace>`).

## Codex (primary)

Install the Codex CLI as its documentation says (<https://learn.chatgpt.com/docs/codex/cli>).
Nothing in this harness installs or changes Codex configuration, and nothing trusts a project for
you.

### Start

```bash
cd "/path/to/host/slurm-agentic-engineering"
codex --sandbox workspace-write --ask-for-approval on-request --add-dir "$(cd .. && pwd)"
```

- `--add-dir` gives write access to the host repository, where the research workspace lives.
  For a resume you may grant only the workspace: `--add-dir "$(cd .. && pwd)/research/<name>"`.
  A first run needs the host root (`ae init`, the host's `.gitignore` checks).
- `workspace-write` keeps the network off and makes every `.git`, `.agents` and `.codex`
  directory under a writable root read-only. Every command of the last three classes above
  therefore asks for approval. This is expected.
- On the first start Codex asks whether to trust the directory. Trust the harness only if you
  trust its code. Without trust, Codex ignores `.codex/agents/` (the reviewer agents), and it may
  start read-only. In the Codex source (not its documentation), a project marked untrusted also
  loses `AGENTS.md`.
- Then say, for example: *"Resume the research workspace `research/<name>/`."* or *"Create the
  research workspace `research/<name>/` from my specification `<file>`."*

Then check, once per new Codex version: ask *"Which instruction files are active?"*. The answer
must name this harness's `AGENTS.md`. Run `/skills`: it must list `ae-session`, `ae-monitor`,
`ae-handover` and `harness-maintenance`. Restart Codex after you add or change an `AGENTS.md`:
Codex builds its instructions once per session.

### Approvals

- Approve commands that reach the cluster one at a time. Codex can remember an approved command
  prefix. It writes the prefix to `~/.codex/rules/default.rules`, which applies to every project.
  Never let it remember a job-control command (`ae submit`, `ae cancel`, `ae slurm`, `ae pool`,
  `ae accept`, `ae tinker`, `ae launch`, `ae-topup`).
- Do not use `--dangerously-bypass-approvals-and-sandbox` or `danger-full-access` for a study.
  The harness's guards do not depend on them, and the owner's approvals do.
- The harness ships no `.codex/config.toml`, rules or hooks. A project file would only load in a
  trusted project, and the command line above already sets the conservative values. If you want
  a file, put the same values in your own configuration:
  ```toml
  sandbox_mode = "workspace-write"
  approval_policy = "on-request"
  [sandbox_workspace_write]
  network_access = false
  ```

### Context and recovery

Codex reads `AGENTS.md` once per session and puts its text back after a compaction. It does not
put back `agent.md`, which it read with a tool. `AGENTS.md` therefore says: if the full text of
`agent.md` is not in your context, read it before your next action, and confirm sections 4 and 11
before any command that changes state. After `codex resume`, a compaction or a restart, the agent
runs `ae bootstrap` again (`agent.md` section 6).

### Skills and reviewers

- Invoke a skill by name: `$ae-session`, `$ae-monitor`, `$ae-handover`, `$harness-maintenance`,
  or pick it from `/skills`. Recent Codex versions list skills without their descriptions, so do
  not rely on Codex choosing a skill by itself. The skills only route to `agent.md` and the
  procedures; the procedures stay mandatory.
- The reviewer agents `research-reviewer` and `harness-reviewer` (`.codex/agents/`) run only when
  the owner asks, for example *"Spawn research-reviewer on the claims in STATE.md."* A Codex
  subagent inherits the parent's sandbox and approval settings; its file cannot make it
  read-only. Its instructions forbid writes and commands, and every write or escalation still
  needs the owner's approval.

### Surfaces

The Codex CLI and the IDE extension read the same configuration. The ChatGPT desktop app reads
skills too. Use any of them in local mode on the real checkout. Use a worktree or cloud mode only
for harness maintenance.

## Antigravity (secondary)

Antigravity has three surfaces that read the same project files: the App (formerly the Agent
Manager), the IDE and the CLI (`agy`). Each reads `AGENTS.md`, `.agents/skills/` and
`.agents/agents/` from its working folders up to the git root. Install it as its documentation
says (<https://antigravity.google/docs/>).

### Start

- CLI:
  ```bash
  cd "/path/to/host/slurm-agentic-engineering"
  agy --mode default --add-dir "$(cd .. && pwd)"
  ```
  The CLI starts in `auto` mode where that mode is available. `auto` runs commands that it
  judges safe without asking, and turns the terminal sandbox on. Choose `default` (or `plan`)
  for a study, so that the agent asks you before it runs a command. Check the flag names with
  `agy --help` on your version.
- App or IDE: open a project with two folders, the harness folder and the host folder. Keep the
  default review preset (Request Review), not Turbo.
- In this layout do not install the host `AGENTS.md`. Antigravity combines the rules of every
  folder, so a second router would only repeat the first.
- Trust: rules and skills load without trust. Workspace custom agents (the reviewers) load only
  after you trust every folder of the project.

### Context, skills and reviewers

- Antigravity rereads rules and skills before each turn and compacts long conversations on its
  own. The `AGENTS.md` include keeps `agent.md` in the rules after a compaction. The include
  expands to about 17 KB, under the 24,000-byte limit per rule file.
- Invoke a skill as `/ae-session`, `/ae-monitor`, `/ae-handover` or `/harness-maintenance`, or
  name it. Workflows are deprecated in Antigravity; the harness ships none.
- The reviewer agents in `.agents/agents/` set `mainAgent: false`, `subagent: true` and
  `commandExecutionPolicy: "off"`. They list no `tools`: a misspelled tool name can hang a
  subagent. A subagent inherits the parent's command prefixes, folder scopes and sandbox, so the
  read-only rule is written in its instructions, not enforced by Antigravity.
- The harness ships no Antigravity hooks, MCP servers or permission files.

## Claude Code (unchanged)

Claude Code works as before: `cd <host>/slurm-agentic-engineering && claude`, the harness's
`.claude/settings.json` pre-approves the `ae` commands and the tests, and
`templates/host-settings.local.json` serves a host-root start (`README.md`, "Permissions"). The
compute tinkers are Claude Code, as before (`procedures/tinkers.md`).

New, and additive: the reviewer agents `research-reviewer` and `harness-reviewer` in
`.claude/agents/`. They may use only Read, Grep and Glob, and they set `omitClaudeMd: true` so
that they do not load the orchestrator contract. A Claude Code version that does not know
`omitClaudeMd` ignores it; the tools stay read-only. Claude Code does not read `.agents/skills/`;
the always-loaded contract already routes every activity.

## Monitoring

`ae-watch` polls Slurm and exits on an event, so the agent is woken only when judgement is
needed (`procedures/monitoring.md`). What wakes the agent differs per platform:

| platform | how to run `ae-watch` and `ae-topup` | status |
|---|---|---|
| Claude Code | background task; its exit wakes the agent | existing behaviour |
| Codex | attended mode: the owner runs the command in a terminal and relays its line | Codex background terminals exist, but no documentation says their exit wakes the agent |
| Antigravity CLI | background task, after the check below | the CLI changelog (v1.5.10) says a finished background task wakes the agent; not verified here |
| Antigravity App, IDE | attended mode | wake on exit not documented |

Check the Antigravity CLI once, offline, before you rely on it: ask the agent to run
`sleep 20; echo done` as a background command and to wait. If it reports `done` without a new
prompt from you, background mode works on your version.

Attended mode, step by step:
1. The agent prints the exact command, for example
   `bin/ae-watch -w "<workspace>" --suppress-done ae-smoke`.
2. The owner runs it in a terminal on the laptop.
3. When it exits, the owner pastes its line into the agent session.
4. The agent runs `ae status --brief` and handles the event (`procedures/monitoring.md`).

Run one watcher per workspace on any platform: all watchers of a workspace share one watermark.
Never let the agent poll instead (a loop of `ae status` or `ae-watch --once` calls).

## Switching platforms during a study

1. In the old session: invoke `ae-handover` (Codex, Antigravity) or say *"Write a handover"*
   (Claude Code). The agent updates FINDINGS, STATE and CHECKLIST, records which watcher still
   runs, writes the handover and commits the workspace (`procedures/memory.md`).
2. Stop the old session. Stop its background watcher, or keep exactly one watcher and say where
   it runs.
3. Start the new platform as above and say *"Resume the research workspace `research/<name>/`."*
   It reads `agent.md`, runs `ae bootstrap`, and reads the handover, STATE and CHECKLIST.

Recovery after a compaction, a crash or a laptop restart works the same way on every platform:
the next session starts from `agent.md`, `ae bootstrap`, the workspace documents, Slurm and git.

## Host-root start

Only for Codex or Antigravity started at the host root. Run this once from the host root. It
creates `AGENTS.md` only when none exists, never changes an existing one, and keeps the new file
out of git:

<!-- host-agents-install: tests/test_platforms.py runs this block -->
```bash
if [ -e AGENTS.md ] || [ -L AGENTS.md ]; then
  echo "AGENTS.md exists: left unchanged. Add the routing from slurm-agentic-engineering/templates/AGENTS.md yourself."
else
  exclude="$(git rev-parse --git-path info/exclude)"
  mkdir -p "$(dirname "$exclude")"
  grep -qxF '/AGENTS.md' "$exclude" 2>/dev/null || printf '%s\n' '/AGENTS.md' >> "$exclude"
  cp slurm-agentic-engineering/templates/AGENTS.md AGENTS.md
  echo "installed AGENTS.md (git-excluded)"
fi
git status --porcelain -- AGENTS.md
```

The last line must print nothing. Keep the file out of git: a committed host `AGENTS.md` would
make the tree dirty until committed, change the code id of later runs (new pinned worktrees,
finished phases not reused), and reach the compute worktrees, where a Claude tinker without a
`CLAUDE.md` would load it. If your harness directory has another name, replace
`slurm-agentic-engineering/` in the copied file. Restart the agent after the install. To remove
it, delete `AGENTS.md` and its line in the exclude file.

At the host root, Codex and Antigravity do not discover the harness skills or reviewer agents.
The host `AGENTS.md` names the skill files, so the agent can read one when the owner names it.

## Not supported yet

- Codex or Antigravity as the compute tinker. `ae tinker` starts Claude Code
  (`docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`, items D2 and D3).
- Waking a Codex session, or an Antigravity App or IDE session, when a watcher exits. Attended
  mode replaces it (item D9).
- An `ae init` option that writes `AGENTS.md`: `ae init` writes only the Claude `CLAUDE.md`
  (without `--no-claude-md`). Install the host `AGENTS.md` by hand as above (item D13).
- Hooks, MCP servers, Codex rules and project configuration files: none is needed, and none is
  shipped.

## Troubleshooting

| symptom | cause | fix |
|---|---|---|
| Codex does not mention the contract | wrong working directory, the project is untrusted, or Codex was not restarted | start in the harness; check the trust prompt; restart |
| `/skills` lacks the `ae-*` skills | started at the host root | start in the harness, or read the skill file the host `AGENTS.md` names |
| `ssh: ... Operation not permitted`, `Could not resolve hostname` | the sandbox blocked the network | approve the command outside the sandbox (`procedures/troubleshooting.md`) |
| `git commit` fails on `.git/index.lock` | `.git` is read-only in the sandbox | approve the commit outside the sandbox |
| no wake-up after a job ended | the platform does not wake on exit | attended mode |
| a watcher never fires though jobs ended | a second watcher consumed the events | keep one watcher; run `ae status --brief` |
| the reviewer agents are missing | the project is not trusted (Codex, Antigravity App) | trust the harness directory |

## Sources

Official documentation read on 2026-12-21. Recheck after each platform upgrade.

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
  [CLI headless mode](https://antigravity.google/docs/cli/headless/),
  [workflows to skills](https://antigravity.google/docs/migration/workflows-to-skills/),
  [migration from Claude Code](https://antigravity.google/docs/migration/claude-code/).
- Claude Code: [memory and AGENTS.md](https://code.claude.com/docs/en/memory),
  [skills](https://code.claude.com/docs/en/skills),
  [subagents](https://code.claude.com/docs/en/sub-agents),
  [hooks](https://code.claude.com/docs/en/hooks),
  [permissions](https://code.claude.com/docs/en/permissions),
  [interactive mode](https://code.claude.com/docs/en/interactive-mode).
