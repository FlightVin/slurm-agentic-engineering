# Slurm agentic engineering — agent entry point (host repository)

<!-- Optional. Install at the host repository root only when you start Codex or Grok Build
     there, or open Antigravity on the host folder alone, and keep it out of git
     (slurm-agentic-engineering/docs/PLATFORMS.md, "Host-root start"). Claude Code ignores this
     file while a CLAUDE.md exists. Grok Build at the host root loads this file when it exists. -->

This project uses the Slurm agentic-engineering harness in `slurm-agentic-engineering/`. This
file routes Codex, Antigravity, Grok Build and every other agent that reads `AGENTS.md`. All of
them follow one operating contract, `slurm-agentic-engineering/agent.md`. Platform setup,
sandbox approvals and known limits: `slurm-agentic-engineering/docs/PLATFORMS.md`.

Grok Build also loads a host `CLAUDE.md` when that file exists. Follow this file for the role.
Grok Build only: if `.grok/config.toml` is missing here, tell the owner before any `ae` command
that reaches the cluster. Grok then lacks the ask rules of "Host-root start" in that guide.
Grok Build only, as research orchestrator: if the full text of `agent.md` is not in your
context, read it.

## Find your role

Decide your role from the request before you act. If the request is unclear, ask the owner.

| role | you have this role when | follow |
|---|---|---|
| compute tinker | your prompt says you are a COMPUTE-SIDE TINKERING AGENT | your brief only; ignore this file |
| delegated reviewer | an orchestrator or the owner delegated a bounded review to you | the delegation brief only: read, report evidence, write nothing, run no `ae` command, delegate nothing |
| research orchestrator | the owner asks you to create, resume or work on a research study | "Research orchestration" |
| project developer | the owner asks for ordinary work on this project's code that no study depends on | "Ordinary project work" |

## Research orchestration

1. `slurm-agentic-engineering/agent.md` is the operating contract. If its full text is not in
   your context now, read all of it before your next action. This is always the case at session
   start, after a compaction or a resume, and after a switch from another agent platform.
2. Before an `ae` command that changes state (`init`, `setup`, `submit`, `cancel`, `pool`,
   `slurm`, `investigate`, `tinker`, `launch`, `checkpoint`, `worker-stop`, `accept`, `harvest`, `ack`, `prune`, and
   `ae-topup`), make sure that `agent.md` sections 4 and 11 are in your context. If they are
   not, read them again.
3. The owner names the research workspace and says whether to create or to resume it. If either
   is missing, ask. Never choose, switch to or create a workspace on your own.
4. Run `./slurm-agentic-engineering/bin/ae -w "<workspace>" bootstrap` (read-only, offline).
   Follow its condition, its STOP checks and its read list, as `agent.md` section 6 says.
5. Read each procedure in `slurm-agentic-engineering/procedures/` in full when `agent.md`
   section 11 says so. A skill never replaces a procedure.
6. Follow `slurm-agentic-engineering/docs/PLATFORMS.md` ("Command classes"). In supervised mode get
   the owner's approval for cluster commands outside the sandbox. Never try them inside the sandbox
   first. For Codex CLI only, the owner may opt into "Full access for one study" for the named
   workspace. Apply its scope and limits before deciding whether a command needs approval.
7. Keep one `ae-watch` per workspace (`slurm-agentic-engineering/procedures/monitoring.md`). If
   your platform does not wake you when a background command exits, use attended mode. Never
   poll the queue yourself.

## Ordinary project work

1. Start no research session. Select, create or bootstrap no workspace.
2. Run no `ae` command and no `slurm-agentic-engineering/` script. Never edit a research
   workspace (`research/<name>/`) or the harness for this kind of work.
3. A change to code that a study runs is study work: use "Research orchestration", unless the
   owner says otherwise. Otherwise commit only where the owner says, never to a study's
   authoritative branch without asking, and tell the owner that the next `ae submit` pins the
   new code.
4. To change the harness itself, start a session in `slurm-agentic-engineering/` and follow its
   `AGENTS.md`.

## Skills and reviewer agents

From this directory your platform does not discover the harness skills and reviewer agents.
When the owner names a skill, read its file and follow it:
`slurm-agentic-engineering/.agents/skills/<name>/SKILL.md` (`ae-session`, `ae-monitor`,
`ae-handover`). Reviewer agents run only from a session in `slurm-agentic-engineering/`.

## The contract, inlined for Antigravity

Antigravity inlines `agent.md` below; other platforms read the file itself.

@[slurm-agentic-engineering/agent.md](slurm-agentic-engineering/agent.md)
