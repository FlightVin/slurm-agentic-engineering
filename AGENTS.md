# Slurm agentic engineering — agent entry point

This file routes Codex, Antigravity and every other agent that reads `AGENTS.md`. Claude Code
reads `CLAUDE.md` instead. Both lead to one operating contract, `agent.md`. Platform setup,
sandbox approvals and known limits: `docs/PLATFORMS.md`.

## 1. Find your role

Decide your role from the request before you act. If the request is unclear, ask the owner.

| role | you have this role when | follow |
|---|---|---|
| compute tinker | your prompt says you are a COMPUTE-SIDE TINKERING AGENT | your brief only; ignore this file |
| delegated reviewer | an orchestrator or the owner delegated a bounded review to you | the delegation brief only: read, report evidence, write nothing, run no `ae` command, delegate nothing |
| research orchestrator | the owner asks you to create, resume or work on a research study | section 2 |
| harness maintainer | the owner asks you to change or review this repository: code, docs, tests | section 3 |

## 2. Research orchestration

1. `agent.md` is the operating contract. If its full text is not in your context now, read all
   of it before your next action. This is always the case at session start, after a compaction
   or a resume, and after a switch from another agent platform.
2. Before an `ae` command that changes state (`init`, `submit`, `cancel`, `pool`, `slurm`,
   `investigate`, `tinker`, `launch`, `accept`, `harvest`, `ack`, `prune`), make sure that
   `agent.md` sections 4 and 11 are in your context. If they are not, read them again.
3. The owner names the research workspace and says whether to create or to resume it. If either
   is missing, ask. Never choose, switch to or create a workspace on your own.
4. Run `bin/ae -w "<workspace>" bootstrap` (read-only, offline). Follow its condition, its STOP
   checks and its read list, as `agent.md` section 6 says.
5. Read each procedure in `procedures/` in full when `agent.md` section 11 says so. A skill never
   replaces a procedure.
6. Run commands that reach the cluster (`docs/PLATFORMS.md`, "Command classes") with the owner's
   approval outside your sandbox. Never try them inside the sandbox first.
7. Keep one `ae-watch` per workspace (`procedures/monitoring.md`). If your platform does not wake
   you when a background command exits, use attended mode. Never poll the queue yourself.

Antigravity inlines the contract here; other platforms read the file: @[agent.md](agent.md)

## 3. Harness maintenance

1. Start no research session. Select, create or bootstrap no workspace.
2. Run no command that reaches the cluster: no `ae` command outside the offline class, no
   `ae-watch`, `ae-capacity` or `ae-topup`, no ssh, scp or rsync. Never run
   `tests/test-babel-integration.sh`: it submits real jobs.
3. Test with `bash tests/run-all.sh`. It is offline and uses the mocks in `tests/mock/`.
4. The owner's request is the approval that `procedures/harness.md` step 0 asks for. Follow its
   other steps. Step 4 (Babel self-tests after a change to `bin/` or `lib/`) needs the cluster:
   report that it is still due.
5. The design and its reasons are in `docs/ARCHITECTURE.md`. Work that waits for the cluster is
   in `docs/DEFERRED-CLUSTER-IMPLEMENTATION.md`.

## 4. Skills and reviewers

Skills in `.agents/skills/` are optional shortcuts: `ae-session` (start, resume, recover),
`ae-monitor` (watcher and events), `ae-handover` (end a session or switch platform) and
`harness-maintenance`. Invoke them by name (`$ae-session` in Codex, `/ae-session` in Antigravity).
Reviewer subagents (`research-reviewer`, `harness-reviewer`) run only when the owner asks for one.
