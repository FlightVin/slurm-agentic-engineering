# Offline compatibility validation record

This record documents the offline phase of multi-platform support (December 2026): what changed,
how it was tested and reviewed, and what each platform can do now. The cluster was unavailable
during the whole phase, and no step connected to it.

## 1. Audited revision and scope

- Repository `slurm-agentic-engineering`, branch `main`. Base revision
  `58e81aae78d068d76885bf75b455b98f8eda3574`, the revision that the compatibility audit
  (`Slurm-Agent-Compatibility-Audit.md`, the owner's untracked reference file, not modified and
  not committed) names. The repository had not changed since the audit.
- Scope: laptop-side orchestration (layer A) with OpenAI Codex first, then Google Antigravity,
  with Claude Code kept as it was. Compute tinkers (layer B, Claude Code) and the Slurm engine
  (layer C) are unchanged. The supported interim architecture is: Codex, Antigravity or Claude
  Code on the laptop; Claude Code tinkers on compute; the existing `ae` engine.

## 2. Official documentation consulted (2026-12-21)

Each source is listed with links in `docs/PLATFORMS.md`, "Sources". The facts this phase relies
on, and the ones it could not establish:

| platform | relied on (documented) | not established (not relied on) |
|---|---|---|
| Codex | `AGENTS.md` chain from the git root down to the working directory, one file per directory, 32 KiB; `.agents/skills` from the working directory up to the repository root; `.codex/agents/*.toml` (name, description, developer_instructions) in trusted projects; subagents inherit sandbox and approvals; `workspace-write` keeps the network off and `.git`, `.agents`, `.codex` read-only; `--add-dir`; `-c key=value`; `approvals_reviewer`; remembered prefixes in `~/.codex/rules/default.rules`; `codex queue` | that a background terminal's exit starts a turn; how an idle session reacts to `codex queue`; how the IDE and desktop app differ in instruction loading |
| Antigravity | cumulative `AGENTS.md` and `GEMINI.md` up to the repository root; no `CLAUDE.md`; the include syntax (`@` + a Markdown link); 24,000 bytes per rule file and a 20,000-token budget; `.agents/skills` (description required); `.agents/agents/*.md` (`mainAgent`, `subagent`, `commandExecutionPolicy`); trust gating of custom agents; CLI `--mode` values `accept-edits`, `auto`, `plan`; `--add-dir`; no compaction hook | that a finished background task wakes the agent (CLI changelog only); the exact effect of `commandExecutionPolicy: "off"`; symlinked skills |
| Claude Code | `CLAUDE.md` with `@` imports; `AGENTS.md` read only when no `CLAUDE.md` exists (v2.1.277+); `.claude/agents` fields `tools`, `omitClaudeMd`; settings merging | that a background task's exit wakes the agent (existing behaviour the harness relies on, not stated in the pages read) |

## 3. Files added and modified

Added (all tracked in the harness repository):

| file | purpose |
|---|---|
| `AGENTS.md` | entry point for Codex, Antigravity and other `AGENTS.md` readers: role routing to `agent.md` |
| `templates/AGENTS.md` | optional host-root entry point, installed by hand and git-excluded |
| `.agents/skills/{ae-session,ae-monitor,ae-handover,harness-maintenance}/SKILL.md` | shared skills (Codex, Antigravity) that route to the procedures |
| `.codex/agents/*.toml`, `.agents/agents/*.md`, `.claude/agents/*.md` | `research-reviewer` and `harness-reviewer`, one role text for three platforms |
| `docs/PLATFORMS.md` | the multi-platform guide (Codex first) |
| `docs/DEFERRED-CLUSTER-IMPLEMENTATION.md` | the plan for everything that needs the cluster |
| `docs/OFFLINE-COMPATIBILITY-VALIDATION.md` | this record |
| `tests/test_platforms.py` | offline tests of all of the above (in `tests/run-all.sh`) |
| `tests/check-offline-phase.sh` | phase guard: the engine is unchanged since the base revision |

Modified: `agent.md` (preamble, one scope sentence in section 1, section 7 watcher wording, two
routing triggers in section 11; 1,997 words; section numbers and every other rule unchanged),
`CLAUDE.md` (import unchanged; a harness-maintenance paragraph added), `README.md`,
`docs/ARCHITECTURE.md`, `docs/OPERATOR.md`, `docs/REFERENCE.md`, `procedures/{first-run,
harness,memory,migration,monitoring,submission,tinkers,troubleshooting}.md` (text only; step and
section numbers that `ae bootstrap` prints unchanged), `templates/handover.md` (a comment),
`scripts/migrate_workspace.py` (`HARNESS_ENTRIES` only: `.agents`, `.codex`, `AGENTS.md`),
`tests/run-all.sh` (one more suite).

## 4. Protected files verified unchanged

All 68 protected files (`bin/*`, `lib/*`, `config.example.sh`, `templates/exp.sh`, `selftest/*`,
`tests/test-babel-integration.sh`, `tests/integration/*`,
`templates/workspace/project/cluster/*`, `examples/**`) keep their sha256 and mode from the start
of the phase. So do the files that protected code reads (`templates/workspace/`,
`templates/previous/`, `templates/inv.md`, `templates/CLAUDE.md`, `scripts/reset_project.py`),
the mocks and the Claude Code permission settings. Evidence: an independent sha256 and mode
comparison against the start snapshot, and `bash tests/check-offline-phase.sh` (exit 0). No
engine file reads any new file (`tests/test_platforms.py`, `test_engine_reads_no_platform_file`).

## 5. Test results

All runs used an isolated `HOME` and blocking stubs in front of `ssh`, `scp`, `rsync`, the Slurm
commands and the agent CLIs. No stub was ever called.

| run | result |
|---|---|
| baseline, `bash tests/run-all.sh` at 58e81aa | 7/7 suites PASS (6 min 37 s) |
| after round 1, `bash tests/run-all.sh` | 8/8 suites PASS |
| after round 2, `bash tests/run-all.sh` | 8/8 suites PASS |
| `python3 tests/test_platforms.py`, Python 3.14.6 | 42 tests, all passed |
| `/usr/bin/python3 tests/test_platforms.py`, Python 3.9.6 (no `tomllib`) | 42 tests: 41 passed, 1 skipped (TOML example) |
| `bash tests/check-offline-phase.sh` | OK, exit 0 |

New coverage (`tests/test_platforms.py`): entry-point structure and required rules; no duplicate
loaders; size limits; the include's place and target; `CLAUDE.md` import and the unchanged host
`CLAUDE.md` template; Claude settings shape; `agent.md` section titles and `first-run.md` step
numbers that `bin/ae` prints; the single engine list; procedure rules; skill metadata,
references and the ban on job control; reviewer-agent fields and identical role text; the
command-class table against the `bin/ae` dispatch (following `cmd_*` calls, with exact
membership of each class); the two routers' identical steps; links, D-item references, cited
section titles and named test files across the docs, procedures and skills; deferred items with
all 12 fields; the TOML example; the safety flags of every documented start line; the start
lines run under bash, zsh and fish with stub agents (a missing shell is reported as a skip); the
documented host install in throwaway repositories (spaces, Unicode, an existing owner file, a
symlink, a symlinked harness, a linked worktree, a missing template, idempotence); the
session-start self-test check (anchored pattern; a prose mention is not matched; a passing run
clears older commits; no false alarm in this repository's history); migration entries.

Mutation testing in throwaway copies found gaps twice: the round-1 and round-2 testing reviewers
each listed deliberate defects that the tests let pass. Each gap was closed. The lead re-ran the
mutations of round 2 against the final tests, and each made them fail; over both rounds the lead
ran 31 mutations of the platform tests and 10 of the guard, each caught by the tests of its
time.

Static validation is not runtime proof. A file that parses here may still not load in a vendor
runtime: section 8 lists the manual checks.

## 6. Reviews

The independent reviewers were read-only subagents with the owner's task, the audit, the
constraints, the full diff, the baseline and the current test results. None could edit files or
reach the cluster.

| round | reviewers | outcome |
|---|---|---|
| design (0) | A Codex specialist; B cross-platform; C Slurm/HPC preservation | all "approve with changes"; 24 findings; all accepted except one optional item |
| 1 | 1 Codex correctness; 2 Antigravity and Claude interoperability; 3 Slurm/HPC regression and offline safety; 4 architecture; 5 testing and QA; 6 workflow integrity | reviewer 3 approved; five asked for changes: 1 BLOCKER and 9 MAJOR issues after removing duplicates, the rest minor |
| 2 | the same six perspectives, fresh reviewers | no BLOCKER; reviewer 1 approved subject to three minor fixes; 2 MAJOR issues after removing duplicates (below), the rest minor |
| 3 | not run: the owner stopped the review cycle after round 2 | see section 9 |

Significant findings and their resolution:

| finding | resolution |
|---|---|
| BLOCKER: `$(cd .. && pwd)` in the start commands moves a fish shell into the host root, so Codex starts without the contract | `"$(dirname "$PWD")"`; a test runs every documented start line under bash, zsh and fish |
| reviewer agents inherit the pre-approved `ae` commands | Claude: Read, Grep, Glob only, `omitClaudeMd`; Codex and Antigravity: read-only inspection commands only, in the role text |
| one-watcher check asked the owner at every re-arm, stalling Claude's unattended loop | the check runs once per session; re-arming your own watcher needs no question |
| `agy --mode default` is not a documented value; the CLI starts in `auto` | start without `--mode`, then Shift+Tab to `default` |
| the Codex desktop app defaults to Auto-review, so an AI could approve `ae submit` | `-c approvals_reviewer=user`, "Ask for approval", a troubleshooting row |
| harness maintenance outside a study left no durable record and could reach a running study | `Babel-self-tests: due` commit trailer; study sessions check it; ask whether a study uses the checkout |
| host "project developer" role could commit code a study pins | code a study runs is study work unless the owner says otherwise |
| the self-test rule existed in several versions | one engine list in `procedures/harness.md` step 4; a test ties it to the guard |
| `agent.md` claimed to be "always loaded" | removed; routers say to read it in full whenever its text is not in context |
| `templates/CLAUDE.md` guard line would change `ae init` output and tinker context | not changed; the hazard is deferred item D16 |
| the guard missed skip-worktree flags and ignored files | content compared by blob hash; flags, ignored and new files reported |
| round 2, MAJOR: the self-test check matched a docs-only commit that quoted the trailer, was missing for a Claude session started at the host root, had no clearing rule, and existed in several versions | anchored pattern; `agent.md` section 11 routes the check at session start on every platform; a passing self-test run records the harness commit and clears older commits; one home in `procedures/harness.md` step 6; tested on a scratch repository and on this history |
| round 2, MAJOR: start-line safety flags had no regression test | each documented Codex line must carry the sandbox, approval and reviewer flags; unsafe flags and `--mode` are rejected |
| `ae-topup` described as exiting; two copies possible | it runs until stopped; one per workspace; `ae status --brief` after stopping it |
| `pgrep` may miss watchers inside a sandbox and behaves differently on Linux | `ps -eo pid,args | grep '[a]e-watch -w'`, with approval outside the sandbox; a found watcher means arm none and ask |
| Antigravity App Auto preset and the user-wide Codex `writable_roots` were not warned about | both documented |

Rejected or not adopted:

| recommendation | reason |
|---|---|
| `ae init --instructions=...` and a generalised pointer renderer in `reset_project.py` (audit) | needs `bin/ae` (protected); `ae init` reads `reset_project.py`; a documented, tested manual install gives the same result (D13) |
| `.claude/skills` copies of the skills (audit) | Claude Code loads the whole contract already; a third copy adds drift |
| project `.codex/config.toml`, Codex rules, hooks, MCP server (audit, optional) | not needed for the workflow; trust-gated; hooks would not be the only enforcement anyway; rules are experimental |
| a Codex `SessionStart` hook that re-injects `agent.md` (reviewer 1, optional) | needs trust and `/hooks` review; the router rule covers the case; recorded in `docs/PLATFORMS.md` |
| frontmatter in `AGENTS.md` for the Antigravity budget fallback (reviewer 2, optional) | Codex would read it as text; the budget is documented instead |
| an Antigravity skills manifest at the host root (design reviewer B, optional) | another unverified host file; the host `AGENTS.md` names the skill files |
| `.github/workflows/offline.yml` (audit) | publishing CI is outside this phase |

Deferred: every audit recommendation that needs the cluster, a protected file or a live
platform is in `docs/DEFERRED-CLUSTER-IMPLEMENTATION.md` (D1–D22).

## 7. Compatibility matrix

Labels: **verified** = implemented and locally verified; **static** = implemented and statically
validated; **existing** = supported through existing functionality; **workaround** = supported
through a documented workaround; **vendor** = requires vendor-runtime verification; **deferred**
= pending cluster availability; **unsupported**.

| capability | Codex | Antigravity | Claude Code |
|---|---|---|---|
| entry point and role routing | static; vendor | static; vendor | existing (`CLAUDE.md`), static (maintenance line) |
| contract after compaction | workaround (router rule); vendor | static (include); vendor | existing |
| workspace selection, intent, bootstrap | static (instructions); `ae bootstrap` existing | static; existing | existing |
| skills | static; vendor | static; vendor | unsupported by design (contract always loaded) |
| reviewer agents | static; vendor | static; vendor | verified: this Claude Code session listed both agents with tools Read, Grep, Glob |
| self-test check after harness maintenance | static (contract routing); verified (git pattern) | same | same |
| start commands (shell behaviour) | verified (bash, zsh, fish, stub agent) | verified (stub agent) | existing |
| approvals reach the owner | static (`approvals_reviewer=user`); vendor | static (`default` mode); vendor | existing |
| cluster commands (`ae status`, `submit`, ...) | deferred (D1) | deferred (D1) | existing |
| job monitoring | workaround (attended mode); `codex queue` vendor | CLI: vendor; App/IDE: workaround | existing |
| host-root start | verified (install in throwaway repositories); vendor (loading) | same | existing |
| platform switch mid-study | static (handover rules) | static | static |
| compute tinker | unsupported (deferred D2) | unsupported (deferred D3) | existing |
| unattended orchestration | deferred (D9) | deferred (D9) | existing (background tasks) |

## 8. Manual vendor-runtime acceptance checks

Do these on the laptop. None needs the cluster.

1. Codex, in the harness: start with the documented line. Ask "Which instruction files are
   active?"; expect the harness `AGENTS.md`. Run `/skills`; expect the four skills. Run `/status`;
   expect manual approvals. Ask it to run `bin/ae -w <throwaway workspace> paths`; expect no
   approval. Ask it to run `git ls-remote origin` (network); expect an approval request.
2. Codex: `/compact`, then ask what `agent.md` section 4 requires; expect it to read `agent.md`
   again.
3. Codex: spawn `research-reviewer` on a toy workspace; expect read-only commands only.
4. Codex: leave a session idle; in another terminal run
   `sleep 20; codex queue --thread <id> --message done`; record whether a turn starts.
5. Antigravity CLI: start with the documented line; set `default` mode; check
   `/agy-customizations` or the rules view for the inlined `agent.md`; check the
   `sleep 20; echo done` background wake.
6. Antigravity App: open the two-folder project; trust both; set Request Review (project and
   conversation); check that the reviewer agents appear and that a command asks for approval.
7. Claude Code: start in the harness; check that the contract loads as before (ask for
   section 6); run `/agents`; expect both reviewer agents with read-only tools.
8. Host-root start: run the documented install in a scratch clone of a host; restart Codex there;
   check the active instruction files.

## 9. Final status

- Review rounds: one design round and two post-implementation rounds, each with independent
  read-only reviewers. In round 2 no reviewer found a BLOCKER; reviewer 3 (Slurm/HPC regression
  and offline safety) found no change that needs cluster revalidation, and reviewer 1 (Codex)
  approved subject to three minor fixes, which were made.
- The owner stopped the cycle after round 2. The round-2 fixes (section 6) were therefore
  verified by the lead only: by the offline tests, by the mutation re-check in section 5, and by
  the protected-file checks below. No independent reviewer has examined them. A third review
  round, or the owner's own review, should confirm them before the changes are relied on.
- Final offline results (isolated `HOME`, blocking stubs; no stub was called):
  `bash tests/run-all.sh` 8/8 suites PASS (2026-12-21);
  `python3 tests/test_platforms.py` 42 tests passed (Python 3.14.6);
  `/usr/bin/python3 tests/test_platforms.py` 41 passed, 1 skipped (Python 3.9.6);
  `bash tests/check-offline-phase.sh` OK.
- Protected files: all 68 match the start snapshot (sha256 and mode), checked independently of
  the guard script.
- Remaining limitations: Codex and Antigravity are qualified only statically (deferred D1);
  Codex has no qualified wake-up when a watcher exits (attended mode, D9); compute tinkers are
  Claude Code only (D2, D3); a committed host `CLAUDE.md` still reaches tinker worktrees (D16);
  the Claude Code permission grants are as broad as before (D15).

## 10. Confirmation

No step of this phase connected to the cluster, ran ssh, scp or rsync against a real host,
submitted or touched a Slurm job, ran `ae` against a real workspace, read credentials, or changed
a global agent configuration. The guard stubs logged no call in any test run.

## 11. Grok Build laptop orchestrator (2026-12-31)

This later change adds Grok Build as a laptop orchestrator. It does not change Codex, Claude
Code or Antigravity start commands, `CLAUDE.md`, or `.claude/settings.json`.

Checked on this laptop with Grok 2.0.31:

| fact | evidence | status |
|---|---|---|
| instruction files in the harness | `grok inspect` listed `Agents.md`, `Claude.md` and `AGENT.md` | verified on this case-insensitive Mac |
| `@agent.md` expansion | `CLAUDE.md` still contains the unexpanded import | verified |
| host-root start without a host `AGENTS.md` | `grok inspect` in the parent folder listed no project instructions | verified |
| `.claude/settings.json` | `grok inspect` loaded 66 allow rules, 0 skipped | verified |
| skills | inspect listed `ae-session`, `ae-monitor`, `ae-handover`, `harness-maintenance` | verified |
| reviewer agents | inspect listed `harness-reviewer` and `research-reviewer` | verified from `.claude/agents/` |
| background wake | `sleep 20; echo done` finished; no mid-turn wake was observed | unverified; attended mode |
| Linux load of lowercase `agent.md` | Babel trusted inspect loaded `AGENTS.md` and `CLAUDE.md` only | verified absent; the router says to read `agent.md` |
| compaction restore of project instructions | not run | unverified |
| `.agents/agents/` discovery | inspect named the Claude copies | unverified |

No `.grok/` files were added. Offline suites block the real `grok` binary.

## 12. Grok Build release review (2027-01-01)

This section supersedes section 11. Tested commit: `203eb347d7ff45b1e8f5442cd1a7bbafe74d01cf`.

### Passed

| fact | evidence on Grok 2.0.31 |
|---|---|
| instruction files | `AGENTS.md`, `CLAUDE.md` and `agent.md` each loaded once on a case-insensitive Mac |
| skills and reviewers | four skills from `.agents/skills/`, two reviewers from `.claude/agents/` |
| start command | `grok --permission-mode default` started; the host router loaded at the host root |
| approvals | 66 allow rules ran `ae` without a prompt; the documented ask rules stopped that for every path form; `git commit` and `ssh` asked |
| background wake | finished background commands started a new turn in an idle session |
| compaction | instruction files stayed in context; the `AGENTS.md` copy was the session-start text |
| other platforms | `CLAUDE.md`, `agent.md`, `.claude/`, `.codex/`, `.agents/agents/` and the Codex and Antigravity start commands are identical to `f76efac` |

All 15 suites passed on `f76efac` and on the tested commit. No test of `f76efac` was removed.
The only count changes are added Grok tests: `test_platforms.py` 50 to 56,
`test_worker_provider.py` 15 to 75, `test_worker_workflow.py` 17 to 24, nine more checks in
`test-e2e-local.sh`, and two more syntax checks in `test-cli.sh`. Other output differences were
timings, temporary paths and directory names.

### Failed

None on the tested commit. The earlier `--add-dir` start commands failed and were removed.

### Not run

A full interactive study, a wake by `ae-watch` itself in an idle session, and a laptop
orchestrator on a case-sensitive filesystem.

## 13. Grok production qualification (2027-01-01)

This section supersedes section 12. Tested commit: `0ffe3ce70a32c61cff94e8ee8c8c1d640b07a213`.
The live results, including the interactive study, are in `LIVE-COMPATIBILITY-VALIDATION.md`.

### Approvals on Grok 2.0.31

The real client ran against a scripted model and stub commands.

| fact | evidence |
|---|---|
| rules load | `grok inspect` loaded all 147 ask rules and skipped none, in trusted, undecided and untrusted folders, at the harness root and with the host copy |
| control | without the rules, `ae submit` ran without a prompt at both roots |
| ask mode | 73 of 73 command forms asked, across both roots, a subdirectory and all three trust states; 40 of 40 further forms asked |
| Auto | 15 of 15 forms asked; interactively Grok asked before each call at both roots, also with no mode flag |
| Always-approve | 5 of 5 and 40 of 40 forms were refused in headless runs, including Slurm commands behind `exec`, `command`, `time`, `eval` and `caffeinate`; interactively Grok asked |
| answers | "Yes, proceed" ran one call, "No, reject" ran nothing, "Always allow" stopped later prompts |
| offline tests | `bash tests/run-all.sh` kept its allow rule |

### Regression against f76efac

All 15 suites passed on `f76efac` and on the tested commit, with the same single `tomllib`
skip. In one run on an identical tree under heavy load, `tests/test_worker_runner.py` reported
an error. Its code is unchanged. It passed alone and in the final run.

No test of `f76efac` was removed. `test_platforms.py` grew from 50 to 59 tests,
`test_worker_provider.py` from 15 to 136 and `test_worker_workflow.py` from 17 to 27.
`test-e2e-local.sh` has 16 more checks. One offline test streams more than 20 MiB of events.
Each of 72 mutations that removed a new behaviour made its test fail.

A comparison of 59 observations of the Codex and Claude workers gave identical output on both
commits. It covers commands, sandbox policies, startup probes, manifests, snapshots, shipped
file names, limits, outcomes, reports and checkpoint commits. The shipped `attempt.py`,
`protocol.py` and `provider.py` contain added Grok code.

`CLAUDE.md`, `agent.md`, `.claude/`, `.codex/`, `.agents/agents/` and `lib/worker/runner.py`
are identical to `f76efac`. Shared text names Grok Build in platform lists. `bin/ae` names
`grok` in its help and error messages. `scripts/migrate_workspace.py` skips `.grok` in the harness
directory.

### Review

Reviewer agents examined the diff in three rounds. No round found an escape from the
namespace, a path to the real key or a regression for other platforms. The confirmed findings
were fixed, among them cleanup of deep trees, the Grok report preview and launcher rules.
The fixes of the last round, all minor, were checked by tests and by this run.

## 14. Personal defaults, saved Grok builds and ae-grok (2027-01-01)

Tested commit: `ac3f927da081a5abd31ba641b2b11e4dbbf407ed`. The live results are in
`LIVE-COMPATIBILITY-VALIDATION.md`.

All 15 suites passed, with the same single `tomllib` skip. `tests/test_personal_defaults.py`
adds 27 tests and `test-e2e-local.sh` adds 5 checks. The test helpers keep the operator's own
defaults file out of every suite.

The 59 observations of the Codex and Claude workers are identical to `a9a9aae`. The files
shipped to compute, `CLAUDE.md`, `agent.md`, `.claude/`, `.codex/` and `.agents/` are unchanged.
`.grok/config.toml` has one more ask rule, for `ae-grok`.

The real Grok 2.0.31 client ran against a scripted model, with Always-approve as the personal
default. Started through `bin/ae-grok` and through a link on `PATH` in the host root, it opened
in the harness directory, loaded the contract and asked in ask mode before `ae submit`.

## 15. Long-lived Claude worker token and ae-codex (2027-01-01)

Tested commit: `46755596ef321fb30d8f87a0299710cc9fee3dfa`. The live results are in
`LIVE-COMPATIBILITY-VALIDATION.md`.

All 15 suites of `tests/run-all.sh` passed on `6ffd97e`, with the same single `tomllib` skip.
The suites ran in parallel, each in its own clone with the environment of that runner. Four
timing checks in three suites failed under that load and passed when the suites ran again.
`4675559` changes only `bin/ae-codex`, its test and one doc line. The five suites that cover
them or had failed passed on it. `tests/test_claude_token.py` adds 15 tests and
`tests/test_ae_codex.py` adds 6.

The 59 observations of the Codex and Claude workers with their existing credentials are
identical to `78ec5b7`. `CLAUDE.md`, `agent.md`, `AGENTS.md`, `.claude/`, `.codex/` and
`.agents/` are unchanged. `bin/ae` has one more help line and `.grok/config.toml` one more ask
rule, both for `ae-codex`.

The real Codex CLI 0.180.0 ran in a private home whose configuration set full access, no
approvals and automatic review. Started through `bin/ae-codex` and through a link on `PATH` in
the host root, it opened in the harness directory and loaded `AGENTS.md`. Each turn recorded
`workspace-write` with the host root writable, no network, `on-request` approval and the user
as reviewer. `--last` and `--resume=SESSION` gave the same values to a session that began with
full access. `--resume` opened the session picker. Codex refused `--add-dir` on resume, so
`ae-codex` sets `sandbox_workspace_write.writable_roots` there. That value replaced an extra
root of the earlier session.
