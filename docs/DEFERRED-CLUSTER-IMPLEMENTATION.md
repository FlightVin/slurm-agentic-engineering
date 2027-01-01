# Deferred cluster-dependent implementation plan

This document lists the work that the offline phase of multi-platform support (December 2026)
did not do, and how to do it once the cluster is available. It covers every recommendation of
the compatibility audit (`Slurm-Agent-Compatibility-Audit.md`, kept outside the repository's
history) that needs the cluster, a protected file, or a live agent platform to validate.

The behavior descriptions below document the original offline baseline. See the
[live compatibility record](LIVE-COMPATIBILITY-VALIDATION.md) for later implementation and
qualification evidence.

## Current release status

The dated [qualification record](LIVE-COMPATIBILITY-VALIDATION.md) lists the evidence
for the scoped Codex and Claude implementation. The numbered entries below retain the
original design and work history.

| Items | Current implementation and remaining work |
|---|---|
| D1, D9 | Codex and Claude attended paths remain available. The experimental Codex relay qualifies a persistent notification thread and attended inbox. A local fixture qualified bootstrap after Codex compaction and Claude handover. Wake-up of an existing interactive research session remains open. |
| D2, D4–D8, D10–D12, D15–D17 | Scoped Tinkers are available by explicit provider selection. Independent result verification, fenced attempts and laptop Git publication are implemented. Guarded worker execution passed on General and both authorized preempt routes. Reports reconcile a lost supervisor, with local abrupt-loss and live lease checks. GPU devices inside the worker sandbox, additional provider setups, abrupt supervisor loss on Babel and natural preemption remain unqualified. |
| D18 | Durable top-up checks intended routing, preserves ambiguity evidence and leaves cross-partition moves to the operator. The legacy controller remains available. |
| D19–D20 | The exact release passed the four-job General fleet and the three shipped first-run self-tests. Guarded standby and worker runs also reached terminal accounting and disposal. Ordinary site placement and natural scheduler preemption retain separate evidence requirements. |
| D3 | Antigravity worker implementation is intentionally deferred. |
| D13–D14, D21–D22 | Prior host initialization, bootstrap JSON and capacity evidence remain in the validation records. |
| D23 | `--provider grok` runs inspect and edit turns on canary-tested Grok builds. Edit turns have a shell in a namespace without network. A relay keeps the real API key outside it. `ae doctor` checks Grok readiness (D8 for Grok only). The qualification record holds the live results. |
| D24 | Grok 5 worker support is blocked: the worker API key has no access to `grok-5-beta`. |

## Why these items wait

During the offline phase the cluster was unavailable. The owner made these files read-only:
`bin/ae`, `bin/ae-watch`, `bin/ae-capacity`, `bin/ae-topup`, `lib/*`, `config.example.sh`,
`templates/exp.sh`, `selftest/`, `tests/test-babel-integration.sh`, `tests/integration/`,
`templates/workspace/project/cluster/`, `examples/`. A change to the engine, as
`procedures/harness.md` step 4 defines it, changes cluster-facing behaviour and needs the Babel
self-tests of that step before real use. Mocked tests do not prove such a change.

## How to use this plan

1. Do the items in the order of the table below. Each item is a separate change with its own
   commit, offline tests and live tests.
2. Before an item, read the files and symbols it names at the then-current revision: line
   numbers refer to revision `58e81aa` and can move.
3. For every item that changes the engine (`procedures/harness.md`, step 4), run
   `bash tests/run-all.sh`, then the Babel
   self-tests (`ae-smoke`, `ae-smoke-dep`, and `ae-smoke-gen` for pool changes), then the item's
   live tests. Record each result in the validation record.
4. Never change a running job: each job script inlines the preamble at submit time. `ae` copies
   `lib/standby.sh` and the tinker files again only on the next `ae pool` or `ae tinker`.

## Order and priority

| order | id | item | priority | depends on |
|---|---|---|---|---|
| 1 | D1 | Live qualification of Codex and Antigravity as laptop orchestrators | P0 | cluster available |
| 2 | D16 | Compute tinkers must not load host orchestrator instructions | P0 | D1 |
| 3 | D9 | Reliable watcher events, single watcher, unattended wake | P0 | D1 |
| 4 | D4 | Provider-independent compute runner and typed provider selection | P0 | Protocol first, then D5, D7, D10 for integration |
| 5 | D7 | Git checkpoint broker for tinkers and standby | P0 | D4 protocol |
| 6 | D5 | Tinker lifecycle in tmux: start, exit, evidence | P0 | D4 protocol |
| 7 | D10 | Safe prompt and command transport to compute | P0 | D5 |
| 8 | D11 | Allocation ownership, preemption recovery, concurrent isolation | P1 | D4 |
| 9 | D12 | Structured worker reports and verified acceptance | P1 | D4 |
| 10 | D6 | Worker permission isolation | P1 | D4 |
| 11 | D8 | Compute-side authentication readiness (`ae doctor --worker`) | P1 | D4 |
| 12 | D2 | Codex as compute tinker | P1 | D4–D12 |
| 13 | D3 | Antigravity as compute tinker | P2 | D2 |
| 14 | D17 | Cluster-side environment handling | P2 | D4 |
| 15 | D18 | `ae-topup` single writer and lifecycle | P2 | D9 |
| 16 | D13 | `ae init --instructions` and the pointer renderer | P2 | — |
| 17 | D14 | `ae bootstrap --json` | P2 | — |
| 18 | D15 | Narrower Claude permission profiles | P2 | — |
| 19 | D19 | Live and worker integration tests | P1 (grows with each item) | each item |
| 20 | D20 | Site card: tested standby capabilities | P2 | D8 |
| 21 | D21 | Configuration loading and query side effects | P3 | — |
| 22 | D22 | `ae-capacity` failure reporting | P3 | — |
| 23 | D23 | Grok Build as a scoped compute worker | P2 | D6, D8 |
| 24 | D24 | Grok 5 as a worker model through the Responses API | P3 | D23 |

---

## D1. Live qualification of Codex and Antigravity as laptop orchestrators

1. **Current behaviour.** Codex and Antigravity can read the harness's `AGENTS.md`, skills and
   reviewer agents (`docs/PLATFORMS.md`). Only static tests and the official documentation
   support this. No Codex or Antigravity session has run bootstrap, a cluster command, a
   submission, a watcher event, a harvest or a workspace commit.
2. **Desired behaviour.** A recorded end-to-end session per platform shows equal research
   outcomes to Claude Code, with every cluster command approved by the owner.
3. **Reason for deferral.** Needs the cluster and authenticated vendor sessions.
4. **Affected files and symbols.** None changes unless the run finds a defect. Exercised:
   `bin/ae` `ensure_link` (L123–143; a sandboxed process may start a ControlMaster), `cmd_status`,
   `cmd_submit`, `cmd_harvest`; `bin/ae-watch`; `AGENTS.md`; `.agents/skills/*`; `docs/PLATFORMS.md`.
5. **Proposed implementation.** In a throwaway workspace, per platform: start as
   `docs/PLATFORMS.md` says; check the active instructions and `/skills`; `ae bootstrap`;
   `ae status --brief` with approval; `ae submit ae-smoke` and `ae-smoke-dep --after ae-smoke`;
   attended watcher (Codex) or background watcher (Antigravity CLI); `ae harvest`; workspace
   commit; `/compact`, then ask what the contract requires; write a handover; resume on another
   platform. Record the approvals that each step needed, and whether a ControlMaster survives
   the agent's process cleanup. Also check, per platform: that an approval request reaches the
   owner (Codex with `approvals_reviewer = "user"`, not Auto-review; Antigravity in `default`
   mode); whether an ssh ControlMaster opened by an approved command can be used from inside the
   sandbox without approval; the Antigravity CLI background wake (`docs/PLATFORMS.md`,
   "Monitoring"); and the optional `codex queue` relay. Some of these checks need no cluster:
   run them first.
6. **Dependencies.** Cluster, Codex CLI, Antigravity CLI, accounts.
7. **Risks.** A remembered approval persists in user-level rules (Codex
   `~/.codex/rules/default.rules`); a sandbox failure misread as a cluster failure.
8. **Required local tests.** `bash tests/run-all.sh`; `tests/test_platforms.py`.
9. **Required real-cluster tests.** The session above; the self-test pass criteria of
   `procedures/first-run.md` step 8.
10. **Acceptance criteria.** Self-tests pass from each platform; the watcher event reaches the
    agent in the documented mode; the handover lets the other platform resume with no chat
    history; no unapproved cluster command ran.
11. **Rollback.** Documentation only: mark the platform unqualified in `docs/PLATFORMS.md`.
12. **Priority and order.** P0, first.

## D2. Codex as compute tinker

1. **Current behaviour.** `ae launch` copies `AE_AGENT_CMD` (default `claude --permission-mode
   acceptEdits`, `config.example.sh` L91–93) to `$RROOT/agent-cmd` (`bin/ae` L1784–1790,
   L1841–1842). `lib/tinker-launch.sh` L50–59 runs it in a tmux window with the prompt as its
   last argument, after copying Claude settings into the worktree.
2. **Desired behaviour.** `codex exec` runs the brief non-interactively in an isolated worker
   checkout, with a supervisor that owns git, deadlines and the report.
3. **Reason for deferral.** Compute-side execution; protected files; needs live validation.
4. **Affected files and symbols.** `config.example.sh` (`AE_AGENT_CMD`); `bin/ae` `cmd_launch`,
   `cmd_tinker`, `cmd_report`; `lib/tinker-launch.sh`; `lib/tinker-bootstrap.md`; new
   `lib/worker/providers/codex.py` (D4).
5. **Proposed implementation.** Provider adapter with `probe()` (version, flags, auth readiness),
   `build_argv()` (`codex --ask-for-approval never exec --sandbox workspace-write --ephemeral
   --json --output-last-message <attempt>/final.txt -` with the prompt on stdin) and
   `parse_result()` (well-formed JSONL, a completed turn, exit 0, a fresh final message). Do not
   use `--full-auto` (removed). `codex exec` rejects approval requests, so every needed action
   must fit the sandbox or go through the broker (D7).
6. **Dependencies.** D4, D5, D7, D10, D12; Codex on Linux compute; site policy on egress.
7. **Risks.** No network in the sandbox blocks model access or package installs; credentials on
   shared storage; a silently denied command treated as success.
8. **Required local tests.** Fake `codex` fixtures: denial with exit 0, malformed JSONL,
   timeout, signal, missing CLI, expired auth, Unicode and long briefs (audit T3).
9. **Required real-cluster tests.** CPU edit canary, known passing and failing test, denied
   `sbatch`, preemption during a run, report retrieval (audit T8).
10. **Acceptance criteria.** Each case yields the right terminal state; no false success; the
    branch holds only allowed paths.
11. **Rollback.** Select the Claude provider for future attempts; running attempts finish
    unchanged.
12. **Priority and order.** P1, after D4–D12.

## D3. Antigravity as compute tinker

1. **Current behaviour.** Not supported; as D2.
2. **Desired behaviour.** `agy -p` runs the brief headless under the same supervisor.
3. **Reason for deferral.** As D2.
4. **Affected files and symbols.** As D2; new `lib/worker/providers/antigravity.py`.
5. **Proposed implementation.** `agy -p "<fixed pointer to the staged brief>" --mode accept-edits
   --sandbox --output-format json --print-timeout <deadline>` with stdin closed, or the
   `stream-json` protocol. `agy -p` logs blocked actions and still exits 0: require
   `status=SUCCESS`, a non-empty response and no blocked action in stderr or tool events.
6. **Dependencies.** D2; interactive authentication once in the compute account.
7. **Risks.** Exit 0 on blocked actions; the CLI's `auto` mode approving actions outside the
   sandbox; settings in a shared home.
8. **Required local tests.** Fake `agy` fixtures as in D2, plus a blocked action with exit 0.
9. **Required real-cluster tests.** As D2.
10. **Acceptance criteria.** As D2.
11. **Rollback.** As D2.
12. **Priority and order.** P2, after D2.

## D4. Provider-independent compute runner and typed provider selection

1. **Current behaviour.** A free-form shell string (`AE_AGENT_CMD`) is copied to the cluster and
   expanded by tmux. Claude JSON settings, account-wide worktree excludes and a positional
   prompt are fixed in `lib/tinker-launch.sh`.
2. **Desired behaviour.** A versioned runner (`lib/worker/runner.py`, Python 3.8+ standard
   library) validates a per-attempt manifest, starts the provider as argv (no shell), drains
   output, enforces deadlines, writes an atomic status record and the report per attempt.
3. **Reason for deferral.** Replaces protected compute behaviour.
4. **Affected files and symbols.** `config.example.sh`; `lib/workspace.sh` config parsing
   (L335–383); `bin/ae` `cmd_launch` (L1793–1874), `cmd_tinker` (L1930–1957), `cmd_report`,
   `cmd_help`; `lib/tinker-launch.sh`; new `lib/worker/{runner,protocol,checkpoint}.py`,
   `lib/worker/providers/*.py`, `docs/worker-protocol.md`.
5. **Proposed implementation.** New config keys for new studies only: `AE_TINKER_PROVIDER`
   (`claude` default during transition, `codex`, `antigravity`, `disabled`),
   `AE_TINKER_TIMEOUT_S`, `AE_TINKER_MODEL`, `AE_TINKER_POLICY`, as plain `KEY='value'`
   lines. An existing custom `AE_AGENT_CMD` keeps the legacy launcher behind an explicit
   selection. Validate before branch creation, upload or pool change. Stage the attempt bundle
   in `$RROOT/inv/<id>/attempts/<attempt>/` and rename it atomically. States: staging → starting
   → running → complete | failed | blocked | timed_out | interrupted | unknown.
6. **Dependencies.** Define the manifest and result protocol first (Python 3.8+). D5 and D7
   use that protocol. Integrate D5, D7 and D10 only after each passes fake-provider tests.
7. **Risks.** Breaking existing studies whose config has no new keys; compute Python version.
8. **Required local tests.** Config validation matrix (old config, custom command, unknown
   provider); runner with fake providers through fake `srun` and local tmux (audit T3, T4).
9. **Required real-cluster tests.** Claude provider through the runner reproduces today's
   tinker on CPU and GPU standby; an existing workspace config keeps working.
10. **Acceptance criteria.** Existing studies run unchanged; each new attempt has a manifest,
    status record and report bound to its job, restart count and node.
11. **Rollback.** Restore the previous launcher for future attempts; keep new metadata readable.
12. **Priority and order.** P0. Develop the protocol before its consumers.

## D5. Tinker lifecycle in tmux: start, exit, evidence

1. **Current behaviour.** `lib/tinker-launch.sh` L50–63 runs the agent piped to `tee`, then
   `sleep 86400`, so the window lives a day after any exit; success means "the window exists
   after 3 s".
2. **Desired behaviour.** Separate start acknowledgement, exit status, evidence and
   publication; a quick failure is reported as a failure, never as "running".
3. **Reason for deferral.** Protected launcher; tmux on compute.
4. **Affected files and symbols.** `lib/tinker-launch.sh` (window creation, `sleep 3` check);
   `lib/standby.sh` L61–62 (tmux server); `bin/ae` `cmd_launch`.
5. **Proposed implementation.** The runner (D4) writes `started` after a successful exec and
   preflight, and a terminal record on exit; the window keeps a bounded log view; `ae launch`
   waits for the acknowledgement or a terminal record, with a timeout that reports `unknown`.
6. **Dependencies.** D4 manifest and result protocol.
7. **Risks.** A tmux server owned by the batch step; environment differences inside the window.
8. **Required local tests.** Real local tmux with a fake runner: instant success, instant
   failure, hang, stale socket (audit T4).
9. **Required real-cluster tests.** Launch on CPU and GPU standby; kill the agent; preempt the
   standby.
10. **Acceptance criteria.** Every launch reports one of the defined states within its timeout.
11. **Rollback.** Previous `tinker-launch.sh` for future launches.
12. **Priority and order.** P0.

## D6. Worker permission isolation

1. **Current behaviour.** `lib/tinker-permissions.json` is a Claude allowlist that matches the
   first word of a command (`procedures/tinkers.md`); `env` and `python` are allowed, so it
   guards against mistakes only. `bin/ae` L1788 renders it with `sed`, which breaks on a branch
   name with `/` or `&`. The launcher writes `.claude/` and `.ae-report.md` into the common git
   `info/exclude` of the clone, for every worktree.
2. **Desired behaviour.** A machine-readable policy per brief (`templates/inv-policy.json`:
   mode, allowed paths, test profile), enforced outside the model where the site allows, and
   rendered by JSON serialisation.
3. **Reason for deferral.** Protected files; enforcement can only be tested on compute.
4. **Affected files and symbols.** `lib/tinker-permissions.json`; `bin/ae` L1784–1790;
   `lib/tinker-launch.sh` L33–48; `templates/inv.md`; new `templates/inv-policy.json`.
5. **Proposed implementation.** Keep the Claude file for the legacy provider. Generate scoped
   per-provider settings from the policy (Claude `--settings` JSON, Codex sandbox and approval
   flags, Antigravity `command(...)` rules). Reject absolute paths, traversal, symlink escapes,
   workspace roots and harness paths.
6. **Dependencies.** D4.
7. **Risks.** A process with the same Unix account cannot be confined by prose; label the mode
   "supervised" when the site has no isolation.
8. **Required local tests.** Policy validation; rendering with slash and ampersand branch names
   (audit T7).
9. **Required real-cluster tests.** A worker cannot submit, cancel, push to `AE_BRANCH`, write
   sibling worktrees or read credentials.
10. **Acceptance criteria.** Each forbidden action is blocked or reported as an explicit
    degraded status.
11. **Rollback.** Legacy Claude allowlist for future attempts.
12. **Priority and order.** P1.

## D7. Git checkpoint broker for tinkers and standby

1. **Current behaviour.** `lib/tinker-bootstrap.md` L7–39 tells the model to `git add -A`,
   commit and push. `lib/standby.sh` L19–44 commits and pushes every dirty worktree under its
   root to `origin` on USR1/TERM. `bin/ae` L1866 runs `git reset --hard` before each launch,
   which can lose a local-only checkpoint.
2. **Desired behaviour.** Only the trusted runner stages, commits and pushes, fast-forward only,
   to the investigation branch, within the allowed paths; local-only work is preserved before a
   reset.
3. **Reason for deferral.** Protected files; signal handling on compute.
4. **Affected files and symbols.** `lib/tinker-bootstrap.md`; `lib/standby.sh` `on_signal`
   sweep; `bin/ae` `cmd_launch` reset (L1854–1867); new `lib/worker/checkpoint.py`.
5. **Proposed implementation.** As audit section 4, "Start, supervise, recover", steps 4, 7
   and 8: verify branch, base and clean status before a reset; refuse to discard divergent or
   unpushed work; brokered checkpoints at milestones and on signal; configured remote, not a
   fixed `origin`.
6. **Dependencies.** D4 manifest and result protocol.
7. **Risks.** Lost work on abrupt termination; double signals; a failed push.
8. **Required local tests.** Audit T5 (two allocations, same id, non-origin remote, slash in
   branch, dirty restart, rename, symlink, double signal, failed push).
9. **Required real-cluster tests.** Preempt a standby during a tinker; requeue; relaunch.
10. **Acceptance criteria.** Only the intended ref changes; no lost local work.
11. **Rollback.** Previous standby script on the next `ae pool`.
12. **Priority and order.** P0.

## D8. Compute-side authentication readiness (`ae doctor --worker`)

1. **Current behaviour.** `ae doctor` (`bin/ae` L944–1002) checks ssh, QOS, quotas and storage;
   nothing checks a worker CLI.
2. **Desired behaviour.** `ae doctor --worker <provider> --jobid <J>` reports path, version,
   flags, non-interactive authentication readiness (never printing credentials), sandbox support,
   tmux, git and Python inside an allocation; without a standby it reports "untested".
3. **Reason for deferral.** Protected `bin/ae`; needs an allocation.
4. **Affected files and symbols.** `bin/ae` `cmd_doctor`, dispatch, `cmd_help`.
5. **Proposed implementation.** Run the provider `probe()` (D4) through `srun --overlap` in a
   running standby; submit nothing.
6. **Dependencies.** D4.
7. **Risks.** Site policy on external model use and data egress.
8. **Required local tests.** Fake providers via mock `srun`.
9. **Required real-cluster tests.** Each provider on CPU and GPU standby.
10. **Acceptance criteria.** A missing CLI or expired login is reported, and nothing launches.
11. **Rollback.** Remove the option.
12. **Priority and order.** P1.

## D9. Reliable watcher events, single watcher, unattended wake

1. **Current behaviour.** `bin/ae-watch` appends to the watermark `logs/.ae-watch-wm` (L80,
   L135–187) when it prints an event, before any consumer confirms receipt. Several watchers of
   one workspace share the watermark without a lock, so one consumes another's events. `--once`
   exits 3 both when idle and when a check failed. Codex and the Antigravity App and IDE have no
   documented wake on a background exit; the offline phase documents attended mode instead.
2. **Desired behaviour.** At-least-once delivery with acknowledgement; one watcher per workspace;
   typed output (`--json`, distinct `idle` and `query_error`); an optional laptop event client
   that resumes the right agent session without model polling.
3. **Reason for deferral.** Protected watcher; delivery semantics need live tests.
4. **Affected files and symbols.** `bin/ae-watch`; `procedures/monitoring.md`; new
   `bin/ae-events`, `lib/events.py`.
5. **Proposed implementation.** Under a workspace lock, persist a pending batch before the
   watermark; reconcile pending batches at start; deduplicate by event key; acknowledge after the
   agent read it. Event client options, simplest first: `codex queue --thread <session>
   --message <line>` from the owner's terminal (documented, offered as an unqualified option in
   `docs/PLATFORMS.md`); Codex App Server (`turn/start` on the mapped thread); a fresh
   `codex exec` per batch with bootstrap; the Antigravity CLI background task. Keep the human CLI
   output unchanged.
6. **Dependencies.** D1.
7. **Risks.** Duplicate actions after a crash; a resumed session with the wrong workspace.
8. **Required local tests.** Audit T6 (26 completions, torn ledger, crash before and after the
   watermark, duplicate watcher, requeue).
9. **Required real-cluster tests.** Real job completions, a failure, a requeue, an ssh outage.
10. **Acceptance criteria.** One action per event key after reconciliation; zero idle model
    calls; no lost event with two watchers started.
11. **Rollback.** Previous watcher; pending events stay readable.
12. **Priority and order.** P0.

## D10. Safe prompt and command transport to compute

1. **Current behaviour.** `lib/tinker-launch.sh` builds the agent command as a string
   (`"$AGENT_CMD \"\$(cat '$PROMPT_FILE')\" ..."`) that tmux passes to a shell; the first line of
   `$RROOT/agent-cmd` is the command; the prompt is a positional argument.
2. **Desired behaviour.** Fixed runner argv with validated arguments; the prompt travels as a
   file or on stdin; no interpolated command text.
3. **Reason for deferral.** Protected launcher.
4. **Affected files and symbols.** `lib/tinker-launch.sh` L22–31, L52–56; `bin/ae` `cmd_launch`
   upload of `agent-cmd`.
5. **Proposed implementation.** The runner (D4) reads the attempt bundle; tmux runs
   `runner.py <attempt dir>` only.
6. **Dependencies.** D5.
7. **Risks.** Quoting regressions in briefs with quotes or Unicode.
8. **Required local tests.** Briefs with quotes, `$()`, backticks, Unicode, 1 MB size.
9. **Required real-cluster tests.** The same briefs on compute.
10. **Acceptance criteria.** The provider receives the brief byte for byte.
11. **Rollback.** Previous launcher.
12. **Priority and order.** P0.

## D11. Allocation ownership, preemption recovery, concurrent isolation

1. **Current behaviour.** `ae launch --jobid J` checks only that J is numeric and running;
   nothing prevents two live launches of one investigation; a requeued standby keeps its job ID
   on another node.
2. **Desired behaviour.** Validate owner, state, workspace standby name, tier, node and socket;
   a lock per workspace and investigation; ownership bound to job, restart count, node and an
   attempt ID.
3. **Reason for deferral.** Protected `bin/ae` and `lib/standby.sh`; needs Slurm.
4. **Affected files and symbols.** `bin/ae` `cmd_launch` (L1806–1874), `cmd_standby_list`;
   `lib/standby.sh`; `procedures/slurm.md`.
5. **Proposed implementation.** As audit section 4, step 2; reconcile stale locks with Slurm
   and process evidence, never by age alone.
6. **Dependencies.** D4.
7. **Risks.** A stale lock that blocks work.
8. **Required local tests.** Mock `squeue` with wrong owner, tier and node; duplicate launch.
9. **Required real-cluster tests.** Two workspaces, same investigation id; preempted standby.
10. **Acceptance criteria.** A second live launch is refused; a wrong allocation is refused.
11. **Rollback.** Previous launch checks.
12. **Priority and order.** P1.

## D12. Structured worker reports and verified acceptance

1. **Current behaviour.** `ae report` reads `work/<id>/.ae-report.md` with no attempt binding
   and ignores a failed fetch (`bin/ae` L1876–1886); `ae accept` squash-merges the branch head
   as fetched (L1888–1913).
2. **Desired behaviour.** The report is bound to an attempt, a fetched SHA and a digest;
   `ae accept <id> --expected-head <sha>` merges exactly the reviewed commit.
3. **Reason for deferral.** Protected `bin/ae`; reports come from compute.
4. **Affected files and symbols.** `bin/ae` `cmd_report`, `cmd_accept`; `templates/inv.md`;
   `procedures/tinkers.md`.
5. **Proposed implementation.** As audit section 4, "Promotion"; keep `--full` and the bounded
   preview; report "fetch unavailable" apart from "no commits".
6. **Dependencies.** D4.
7. **Risks.** A stale `.ae-report.md` surviving a reset (it is git-excluded).
8. **Required local tests.** Stale report, branch advanced after review, failed fetch.
9. **Required real-cluster tests.** A full tinker cycle with review and acceptance.
10. **Acceptance criteria.** A stale or conflicting report is rejected.
11. **Rollback.** Previous commands; the new option is additive.
12. **Priority and order.** P1.

## D13. `ae init --instructions` and the pointer renderer

1. **Current behaviour.** `ae init` passes only `--no-claude-md` and `--spec` to
   `scripts/reset_project.py` (`bin/ae` L904–933); without `--no-claude-md` it writes a host
   `CLAUDE.md` (`claude_pointer`, `reset_project.py` L355–367, L483–503). The host `AGENTS.md`
   is installed by hand (`docs/PLATFORMS.md`, "Host-root start").
2. **Desired behaviour.** `ae init --instructions=none|agents|claude|both`, the omitted option
   unchanged; a renderer for both pointers that handles renamed and external harnesses; an
   `AGENTS.md` that is created only when absent and is git-excluded.
3. **Reason for deferral.** Needs `bin/ae` (protected) and a change to a file it consumes.
4. **Affected files and symbols.** `bin/ae` `cmd_init`, `cmd_help`; `scripts/reset_project.py`
   `claude_pointer`, `build`, `main`; `tests/test-cli.sh`; `tests/test_reset_project.py`.
5. **Proposed implementation.** As audit section 3, "Install and migrate", steps 1–2. Write the
   exclude entry with `git rev-parse --git-path info/exclude` before the file.
6. **Dependencies.** None.
7. **Risks.** Committing a host pointer changes the code id and reaches compute (see D16).
8. **Required local tests.** Both roots, renamed and external harness, spaces, Unicode,
   symlinks, existing owner file, idempotence (audit T1).
9. **Required real-cluster tests.** Babel self-tests after the change (it touches `bin/ae`).
10. **Acceptance criteria.** Default `ae init` output unchanged byte for byte.
11. **Rollback.** Remove the option.
12. **Priority and order.** P2.

## D14. `ae bootstrap --json`

1. **Current behaviour.** Text output only (`bin/ae` `cmd_bootstrap`, L674–897).
2. **Desired behaviour.** A JSON form with schema, condition, procedure, checks, reads,
   `owner_intent_required` and next step, from the same computation.
3. **Reason for deferral.** Protected `bin/ae`. Bootstrap is offline, but the owner protected
   the file.
4. **Affected files and symbols.** `bin/ae` `cmd_bootstrap`, `boot_set`; `tests/test-context.sh`.
5. **Proposed implementation.** As audit section 3, "Context recovery contract".
6. **Dependencies.** None.
7. **Risks.** Text and JSON drift.
8. **Required local tests.** JSON and text agree for every condition.
9. **Required real-cluster tests.** None beyond the self-tests after a `bin/ae` change.
10. **Acceptance criteria.** Text output unchanged; JSON validates.
11. **Rollback.** Remove the option.
12. **Priority and order.** P2.

## D15. Narrower Claude permission profiles

1. **Current behaviour.** `.claude/settings.json` pre-approves every `ae`, `ae-watch`,
   `ae-capacity`, `ae-topup` command and `bash tests/*`, which also matches
   `tests/test-babel-integration.sh` (real jobs). `tests/test-cli.sh` L78–79 requires the broad
   grants.
2. **Desired behaviour.** A conservative default profile (offline commands and the offline
   suites by name) and the current convenience profile as an explicit opt-in.
3. **Reason for deferral.** The owner forbade changing existing permission grants in this phase.
4. **Affected files and symbols.** `.claude/settings.json`; `templates/host-settings.local.json`;
   `tests/test-cli.sh` "harness Claude settings".
5. **Proposed implementation.** Replace `Bash(bash tests/*)` with the seven offline suites and
   `Bash(bash tests/run-all.sh)`; move job-control commands to an opt-in profile.
6. **Dependencies.** Owner decision.
7. **Risks.** More approval prompts for existing users.
8. **Required local tests.** Updated `tests/test-cli.sh` assertions.
9. **Required real-cluster tests.** None.
10. **Acceptance criteria.** The integration test is no longer pre-approved.
11. **Rollback.** Restore the file.
12. **Priority and order.** P2.

## D16. Compute tinkers must not load host orchestrator instructions

1. **Current behaviour.** A tinker works in a sparse checkout of the host branch that leaves out
   only the research workspaces (`bin/ae` L1846–1866, pattern `/*`). A committed host
   `CLAUDE.md` (written by `ae init` without `--no-claude-md`; `docs/OPERATOR.md` says to commit
   it) therefore reaches the tinker, which then reads "start each session with
   `ae ... bootstrap`" while its prompt says it is a tinker. Claude Code 2.1.277 and later would
   also load a committed host `AGENTS.md` when no `CLAUDE.md` exists. This phase keeps the new
   host `AGENTS.md` out of git, adds a tinker guard to it, and leaves `templates/CLAUDE.md`
   unchanged.
2. **Desired behaviour.** The tinker sees only its brief and worker policy.
3. **Reason for deferral.** `templates/CLAUDE.md` is consumed by `ae init`; the sparse checkout
   and launcher are protected; the effect is only visible in a live tinker.
4. **Affected files and symbols.** `bin/ae` `cmd_launch` sparse patterns; `lib/tinker-launch.sh`;
   `templates/CLAUDE.md`; `scripts/reset_project.py` `claude_pointer`.
5. **Proposed implementation.** Exclude root `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `.agents/`
   and `.codex/` from tinker worktrees, or launch with an isolated settings source; add the
   tinker guard line to `templates/CLAUDE.md`.
6. **Dependencies.** D1.
7. **Risks.** A project that needs its own instruction file in the tinker.
8. **Required local tests.** Sparse pattern test in `tests/test-e2e-local.sh`.
9. **Required real-cluster tests.** Trace the first tool calls of a live tinker in a host with a
   committed `CLAUDE.md`.
10. **Acceptance criteria.** The tinker never runs `ae` or bootstrap.
11. **Rollback.** Previous sparse patterns.
12. **Priority and order.** P0.

## D17. Cluster-side environment handling

1. **Current behaviour.** Standby submission uses `--export=ALL,AE_ROOT=...` (`bin/ae` L1058);
   batch jobs inherit the submitting environment.
2. **Desired behaviour.** A minimal, documented environment; provider credentials never reach
   experiment jobs or diagnostic dumps.
3. **Reason for deferral.** Changes job environments; needs live tests of modules, GPU variables
   and Slurm metadata.
4. **Affected files and symbols.** `bin/ae` `cmd_pool` (L1003–1064), `cmd_submit` job script
   generation; `lib/preamble.sh`.
5. **Proposed implementation.** Audit the inherited variables on Babel; export an allowlist.
6. **Dependencies.** D4.
7. **Risks.** Removing a variable that a site module needs.
8. **Required local tests.** Generated script inspection.
9. **Required real-cluster tests.** CPU, GPU and general-pool self-tests; a tinker.
10. **Acceptance criteria.** Self-tests pass; no credential variable in job environments.
11. **Rollback.** Previous export.
12. **Priority and order.** P2.

## D18. `ae-topup` single writer and lifecycle

1. **Current behaviour.** `bin/ae-topup` L48–113 keeps a queue sidecar, submits and moves jobs,
   and has no lease or stop command. On a platform without wake on exit, the offline phase says
   to run it only in the owner's terminal (`procedures/submission.md`).
2. **Desired behaviour.** A queue digest, a lease, a status and a stop operation; ambiguous
   submit results reconciled before a retry.
3. **Reason for deferral.** Protected; it submits jobs.
4. **Affected files and symbols.** `bin/ae-topup`.
5. **Proposed implementation.** As audit section 6, "Top-up and capacity".
6. **Dependencies.** D9.
7. **Risks.** Duplicate submissions.
8. **Required local tests.** Two instances; crash during a submission.
9. **Required real-cluster tests.** A small queue on both pools.
10. **Acceptance criteria.** No duplicate submission in crash tests.
11. **Rollback.** Previous script.
12. **Priority and order.** P2.

## D19. Live and worker integration tests

1. **Current behaviour.** `tests/test-babel-integration.sh` runs real experiments without a
   worker; `tests/mock/srun` records and simulates a successful start.
2. **Desired behaviour.** An opt-in, cost-bounded live suite per provider, and a mock mode that
   runs the real supervisor (audit T3–T9).
3. **Reason for deferral.** Protected test files; live cost.
4. **Affected files and symbols.** `tests/test-babel-integration.sh`; `tests/mock/srun`; new
   `tests/test_worker.py`, `tests/test-tinker-launch.sh`, `tests/test-checkpoint.sh`,
   `tests/test-events.sh`, `tests/test-policy.sh`, `tests/test-provider-live.sh`.
5. **Proposed implementation.** As audit section 7, "Required tests". Keep live tests out of
   `tests/run-all.sh`.
6. **Dependencies.** Each item adds its tests.
7. **Risks.** Live tests that submit by accident from the default suite.
8. **Required local tests.** The new offline suites.
9. **Required real-cluster tests.** T8 and T9.
10. **Acceptance criteria.** Each host and worker pair has a recorded sign-off.
11. **Rollback.** Remove the new suites.
12. **Priority and order.** P1, with each item.

## D20. Site card: tested standby capabilities

1. **Current behaviour.** `templates/workspace/project/cluster/CARD.md` records pools, limits
   and traps; nothing about worker CLIs, egress or isolation.
2. **Desired behaviour.** Per site, dated: worker CLIs tested, egress policy, isolation
   available, authentication method.
3. **Reason for deferral.** Protected template; facts need the cluster.
4. **Affected files and symbols.** `templates/workspace/project/cluster/CARD.md`.
5. **Proposed implementation.** Add a "Worker readiness" table filled by D8.
6. **Dependencies.** D8.
7. **Risks.** Stale facts.
8. **Required local tests.** Template tests.
9. **Required real-cluster tests.** D8 on Babel.
10. **Acceptance criteria.** The table is filled with dates and commands.
11. **Rollback.** Remove the table.
12. **Priority and order.** P2.

## D21. Configuration loading and query side effects

1. **Current behaviour.** `bin/ae` `load_config` (L58–92) sources the shell config and creates
   directories and the ledger also for many query commands; `lib/workspace.sh` L322–333 can fall
   back to running another config outside read-only mode.
2. **Desired behaviour.** Query commands do not create files; a future unattended service reads
   only the static `KEY=value` subset.
3. **Reason for deferral.** Protected files; affects every command.
4. **Affected files and symbols.** `bin/ae` `load_config`; `lib/workspace.sh` config helpers.
5. **Proposed implementation.** Split read-only and write paths.
6. **Dependencies.** None.
7. **Risks.** Breaking a command that relied on a created directory.
8. **Required local tests.** Tree-hash tests around each query command.
9. **Required real-cluster tests.** Self-tests.
10. **Acceptance criteria.** Query commands leave the workspace tree unchanged.
11. **Rollback.** Previous functions.
12. **Priority and order.** P3.

## D22. `ae-capacity` failure reporting

1. **Current behaviour.** `bin/ae-capacity` L26–59 computes a historical estimate from `sacct`.
2. **Desired behaviour.** A failed ssh or `sacct` call never yields a forecast.
3. **Reason for deferral.** Protected file.
4. **Affected files and symbols.** `bin/ae-capacity`.
5. **Proposed implementation.** Check exit status before parsing; print "unknown".
6. **Dependencies.** None.
7. **Risks.** None significant.
8. **Required local tests.** Mock ssh failure.
9. **Required real-cluster tests.** One run on Babel.
10. **Acceptance criteria.** A failure prints an error and exits non-zero.
11. **Rollback.** Previous script.
12. **Priority and order.** P3.

## D23. Grok Build as a scoped compute worker

1. **Current behaviour.** `--provider grok` runs a scoped inspect or edit turn.
   Codex and Claude workers are unchanged. The default tinker is unchanged.
   A relay holds the real API key outside bubblewrap. Grok receives a temporary token. The
   namespace has no host network. Edit turns can run commands. Only builds in
   `GROK_VERSIONS` run. `docs/ARCHITECTURE.md` describes the design.
2. **Desired behaviour.** A Grok worker runs inspect and edit turns with the capability of the
   Codex worker. The namespace, the relay, the change check and the verifier enforce safety.
3. **Reason for deferral.** Hiding `~/.grok/auth.json` cannot work. Grok and its
   tools share one sandbox. Tools can read a mounted credential. Deny of `auth.json` also
   stops sign-in. The worker needs a dedicated API key and a relay.
4. **Affected files and symbols.** `bin/ae` provider selection and `cmd_doctor`,
   `lib/worker/provider.py`, `lib/worker/relay.py`, `lib/worker/grok.py`,
   `lib/worker/grok_forward.py`, `lib/worker/grok_doctor.py`, `lib/worker/workflow.py`,
   `lib/worker/protocol.py`, `config.example.sh`, `tests/integration/grok_canary.py`.
5. **Proposed implementation.** Implemented as `docs/ARCHITECTURE.md` describes. The first
   version shared the host network and relied on Grok's tool limits. A private network
   namespace replaced that, and made a shell in edit mode possible.
6. **Dependencies.** D6 and D8.
7. **Risks.** A weaker sandbox would expose credentials or host files to the worker.
   A shell can spend the API budget of one attempt with the temporary token.
   A Grok upgrade on the cluster stops an unpinned worker until that build is qualified.
8. **Required local tests.** Fake-client and fake-upstream success, wrong token, blocked path,
   blocked model, malformed events, nonzero exit, timeout, cancellation, relay crash, relay
   cleanup, a planted-key leak check, a 20 MiB stream, fixed error reasons and effort.
9. **Required real-cluster tests.** The canary test on each build, inspect and edit through
   `ae` on CPU and GPU standbys, each accepted model, the failure paths and the three
   self-tests.
10. **Acceptance criteria.** Commands cannot reach the credential, the network, Slurm, SSH,
    host files or host processes. No child process outlives the attempt. Web tools are
    unavailable. Uncertain checks fail the attempt. Codex and Claude behaviour stays the same.
11. **Rollback.** Remove `grok` from provider selection in `bin/ae`, `workflow.py` and
    `provider.py`.
12. **Priority and order.** P2. Implemented and qualified on commit `0ffe3ce`. See the
    qualification record for live results.

## D24. Grok 5 as a worker model through the Responses API

1. **Current behaviour.** The Grok worker defaults to `grok-4.7`. The relay forwards only
   `POST /v1/chat/completions` and `GET /v1/models`. Launch refuses a Grok 5 model.
2. **Desired behaviour.** The worker can use Grok 5 with the same isolation and limits.
3. **Reason for deferral.** The configured worker API key has no access to Grok 5. Grok 5
   uses only the Responses API. Access in the laptop client does not prove API access.
   Blocker, measured on 2027-01-01 with that key:
   - 14:55:21 EST: `GET https://api.grok.com/v1/models` returned HTTP 200 without
     `grok-5-beta` or any other Grok 5 model.
   - 14:55:22 EST: `GET https://api.x.ai/v1/models` returned HTTP 200 with the same list.
   - 14:32:22 EST, in an earlier probe: `POST /v1/responses` for `grok-5-beta` on both hosts
     returned HTTP 404 `not-found` (the model does not exist or the team has no access).

   To clear it, obtain API access to `grok-5-beta` for the worker key's team. Then confirm
   that `GET /v1/models` lists it and that one minimal `POST /v1/responses` succeeds.
4. **Affected files and symbols.** `lib/worker/relay.py` (`ALLOWED`, `FIELDS`,
   `safe_request`), `lib/worker/provider.py` (`GROK_CONTEXT`, `GROK_CONFIG`,
   `GROK_VERSIONS`), `lib/worker/grok_doctor.py`, `cmd_launch` in `bin/ae`,
   `tests/integration/grok_canary.py`.
5. **Proposed implementation.** Confirm the exact model ID, context window and API access.
   Bind each model to one API and one fixed host. For a Responses model, allow only `POST /v1/responses` and set
   `api_backend = "responses"`. Write a separate allowlist for Responses fields and input
   items. Allow only function tools. Refuse server-side tools (web search, X search, code
   execution, remote MCP, collections), remote file and image URLs, and references to stored
   responses. Force `store` off and apply the manifest's effort. Keep streaming, size limits,
   key redaction and fixed errors.
6. **Dependencies.** D23 and API access to Grok 5.
7. **Risks.** Responses server-side tools would give the worker network access. Stored
   responses could expose other sessions of the same API account. Beta behaviour can change.
8. **Required local tests.** Repeat the relay tests for the Responses path. Refuse each
   server-side tool, stored-response reference and cross-API call. Keep Chat Completions
   behaviour for the current models.
9. **Required real-cluster tests.** Extend the canary test to the Responses format. Run one
   inspect and one edit through `ae` on a CPU fixture, and the self-tests.
10. **Acceptance criteria.** The D23 criteria hold for Grok 5. `grok-4.7` stays the default
    until the owner changes it.
11. **Rollback.** Remove the Grok 5 model from the allowlists.
12. **Priority and order.** P3. Blocked on API access. Resume when the blocker clears.

## Audit recommendations not deferred

The validation record lists what this phase implemented, what it rejected and why
([`OFFLINE-COMPATIBILITY-VALIDATION.md`](OFFLINE-COMPATIBILITY-VALIDATION.md)).
