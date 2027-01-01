# Slurm agentic engineering — agent entry point

This file routes Codex, Antigravity, Grok Build and every other agent that reads `AGENTS.md`.
Claude Code reads `CLAUDE.md` instead. Both lead to one operating contract, `agent.md`.
Platform setup, sandbox approvals and known limits: `docs/PLATFORMS.md`.

Grok Build also loads `CLAUDE.md`, and it may load `agent.md`. Follow this file for the role.
`@agent.md` does not expand. If the full text of `agent.md` is not in your context, read it
(Grok Build only; other platforms follow their role below).

## Find your role

Decide your role from the request before you act. If the request is unclear, ask the owner.

| role | you have this role when | follow |
|---|---|---|
| compute tinker | your prompt says you are a COMPUTE-SIDE TINKERING AGENT | your brief only; ignore this file |
| delegated reviewer | an orchestrator or the owner delegated a bounded review to you | the delegation brief only: read, report evidence, write nothing, run no `ae` command, delegate nothing |
| research orchestrator | the owner asks you to create, resume or work on a research study | "Research orchestration" |
| harness maintainer | outside a study, the owner asks you to change or review this repository: code, docs, tests | "Harness maintenance" |

## Research orchestration

1. `agent.md` is the operating contract. If its full text is not in your context now, read all
   of it before your next action. This is always the case at session start, after a compaction
   or a resume, and after a switch from another agent platform.
2. Before an `ae` command that changes state (`init`, `setup`, `submit`, `cancel`, `pool`,
   `slurm`, `investigate`, `tinker`, `launch`, `checkpoint`, `worker-stop`, `accept`, `harvest`, `ack`, `prune`, and
   `ae-topup`), make sure that `agent.md` sections 4 and 11 are in your context. If they are
   not, read them again.
3. The owner names the research workspace and says whether to create or to resume it. If either
   is missing, ask. Never choose, switch to or create a workspace on your own.
4. Run `bin/ae -w "<workspace>" bootstrap` (read-only, offline). Follow its condition, its STOP
   checks and its read list, as `agent.md` section 6 says.
5. Read each procedure in `procedures/` in full when `agent.md` section 11 says so. A skill never
   replaces a procedure.
6. Follow `docs/PLATFORMS.md` ("Command classes"). In supervised mode get
   the owner's approval for cluster commands outside the sandbox. Never try them inside the sandbox
   first. For Codex CLI only, the owner may opt into "Full access for one study" for the named
   workspace. Apply its scope and limits before deciding whether a command needs approval.
7. Keep one `ae-watch` per workspace (`procedures/monitoring.md`). If your platform does not wake
   you when a background command exits, use attended mode. Never poll the queue yourself.

To change the harness during a study, follow `procedures/harness.md` in full, not "Harness
maintenance".

## Harness maintenance

This section applies only outside a study.

1. Start no research session. Select, create or bootstrap no study workspace.
2. Run no command that reaches the cluster: no `ae` command outside the "offline, read-only"
   class of `docs/PLATFORMS.md`, no
   `ae-watch`, `ae-capacity` or `ae-topup`, no ssh, scp or rsync. Never run
   `tests/test-babel-integration.sh` in ordinary maintenance. For separate live qualification,
   follow `procedures/harness.md`, "Live qualification", within the approved scope.
3. Test as `procedures/harness.md` step 3 says: `bash tests/run-all.sh` (offline, with the
   mocks in `tests/mock/`) and `bash tests/check-offline-phase.sh`.
4. The owner's request is the approval that `procedures/harness.md` step 0 asks for, for the
   change it asks for only. A request to review approves no change: ask before you edit. Follow
   the other steps, with the no-study cases of steps 4 and 6.
5. Before you change an engine file (`procedures/harness.md`, step 4), ask the owner whether a
   study uses this harness checkout now. If one does, work in a separate clone or worktree, and
   bring the change into this checkout only when the owner agrees. Then tell the owner that the
   study must run the check of `procedures/harness.md` step 6 before its next submission.
6. The design and its reasons are in `docs/ARCHITECTURE.md`. Work that waits for the cluster is
   in `docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`.

## Skills and reviewer agents

Skills in `.agents/skills/` are optional shortcuts: `ae-session` (start, resume, recover),
`ae-monitor` (watcher and events), `ae-handover` (end a session or switch platform) and
`harness-maintenance`. Invoke them by name (`$ae-session` in Codex, `/ae-session` in Antigravity
and Grok Build).
Reviewer agents (`research-reviewer`, `harness-reviewer`) run only when the owner asks for one.

## The contract, inlined for Antigravity

Antigravity inlines `agent.md` below; other platforms read the file itself.

@[agent.md](agent.md)
