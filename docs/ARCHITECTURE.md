# Architecture

This document explains how the harness is built and why. It covers where each kind of state
lives, how research workspaces are selected and kept apart, how runs survive preemption, how
code is pinned, and how tinkers and standby work.

## Three places, three jobs

```
  LAPTOP                     GIT REMOTE              CLUSTER
  ──────                     ──────                  ─────
  agent = orchestrator   ◄─► code (+ tracked     ◄─►  execution + data
  host repository:            research/)              ~/ae/<ws>/code/    pinned worktrees
    research/<ws>/           <authoritative branch>   ~/ae/<ws>/work/    dev worktrees
      logs/ artifacts/ ...   tinker branches          ~/ae/<ws>/results/ distillates
    slurm-agentic-engineering/  (no orchestration)    $PROJ_DATA         never leaves
      (code only)
```

The laptop agent is Codex, Claude Code, Antigravity or Grok Build (`docs/PLATFORMS.md`); scoped
tinkers on the cluster use Codex, Claude Code or Grok Build. Only **git** carries code (and the tracked research workspaces, which
pinned worktrees leave out) between the places. Only **small distillates** come home. Job status
is never copied anywhere: the harness asks Slurm for it each time.

## Harness and research workspaces

The harness (`slurm-agentic-engineering/`) is reusable: code, templates, documentation, tests.
Each study keeps all of its mutable state in a **research workspace**, a directory in the host
repository such as `research/01-Dec-18-2026/`:

| directory | holds |
|---|---|
| `project/` | `PROJECT.md`, `config.sh`, `cluster/` facts, specifications |
| `logs/` | STATE, CHECKLIST, FINDINGS, DECISIONS, IMPLEMENTATION-LOG, `LEDGER.jsonl`, monthly logs |
| `artifacts/` | `exp/` recipes, `inv/` tinker briefs, `results/` harvested distillates, figures, audits |
| `handover/` | session handovers |
| `reports/` | `report.md`, the primary research report |

`lib/workspace.sh` is the single source of truth. It defines the layout (the `WS_*` lines, which
`scripts/reset_project.py` and `scripts/migrate_workspace.py` also read), how a workspace is
selected, which checks guard it, and the clean-tree check. `templates/workspace/` mirrors the
layout. `templates/previous/` holds the PROJECT, CHECKLIST and STATE templates of the version
before the procedures refactor; `ae bootstrap` uses them only to recognise a document that was
never written. Never edit them. The design follows from five rules:

- **Explicit selection.** Every command takes the workspace (`-w <path>` or `AE_HOME`). A
  relative path resolves against the host repository root, so the working directory never
  matters. `-w` and `AE_HOME` may both be given only if they name the same directory. There is no
  default: with no workspace, every command except `help` and `paths` stops. `ae-topup` passes
  the workspace to the `ae` it runs, so subprocesses use the same one.
- **No research state in the harness, and one place per workspace.** A workspace must lie inside
  the host repository, outside `.git/`, and neither inside nor around the harness or another
  workspace; it cannot be the repository root. The checks compare files (`-ef`, `samefile`), not
  strings, so a symlink or a different letter case on macOS cannot get past them. `ae init`
  adopts a directory without the marker only while it holds no files at any depth other than
  `.gitkeep` and `.DS_Store` (empty folders), because the clean-tree check would otherwise ignore whatever code it holds.
- **Tracked workspaces.** `ae init` refuses, and `ae doctor` warns, when the host repository's
  ignore rules would keep any workspace file out of git (it samples one path per layout entry).
  `AE_REPO`, when set, must be absolute, so the host repository never depends on the working
  directory.
- **Recognisable workspaces.** `ae init` writes a `.ae-workspace` marker. Commands other than
  `init` require it, so a mistyped path fails instead of creating a new, empty workspace. A
  directory in the legacy layout is named as such, with the migration command.
- **Isolation.** `ae init` writes this workspace's `AE_REMOTE_ROOT` (`$HOME/ae/<repo>-<name>-<hash>`),
  tinker branch prefix (`inv-<name>`) and standby names into `project/config.sh`, and refuses a
  value that another workspace already uses. `<name>` is the workspace path without `research/`;
  `<hash>` comes from its absolute path, so two host repositories with the same name differ too. Remote
  results, worktrees, job scripts and logs therefore never mix, even for the same expid, commit
  and recipe. `ae submit --replace`, `ae cancel` and `ae-topup` find live jobs by this workspace's
  ledger job ids, never by job name. `ae slurm` job control accepts any job of the owner's Slurm
  user (the owner's rule) and refuses other users' jobs. `ae prune` removes only worktrees that this workspace's ledger names, so an
  `AE_REMOTE_ROOT` shared across host repositories (two migrated legacy configs; within one
  repository `ae` refuses duplicates) is safe.
- **Slurm failures never read as "no job".** Every decision that depends on which jobs are live
  (submit, replace, cancel, wait, harvest, prune, standby counts) asks squeue through one helper
  that stops on any squeue or ssh failure. Harvest also requires a final Slurm state.
- **Tracked, but never in the way.** The host repository tracks `research/`. The clean-tree check
  that guards `ae submit` leaves out every directory with a marker (git pathspec exclusions), and
  so does the `--allow-dirty` autocommit. A harvest therefore never blocks the next submission,
  and research state never enters a code commit. Files in `research/` outside a workspace still
  count as dirty. The agent commits workspace changes in separate commits.

## Instructions and memory: what the agent loads

The agent's context is a budget. Three rules keep it small without losing a requirement:

- **Progressive disclosure.** `agent.md` holds only the rules that apply at every moment: role,
  workspace isolation, owner authority and the sources of truth, invariants, scientific
  integrity, session start, the loop, the memory model, completion, the short writing standard,
  and a routing table. Each procedure (`procedures/*.md`) holds the steps of one activity and is
  read when the routing table says so. Nothing imports a procedure.
- **One contract, thin entry points.** Each platform reads its own entry point, and each entry
  point leads to `agent.md`. `CLAUDE.md` (Claude Code) imports only `agent.md`. `AGENTS.md`
  (Codex, Antigravity, Grok Build) routes by role: research orchestrator, harness maintainer,
  delegated reviewer, compute tinker. It tells the agent to read `agent.md` in full whenever its
  full text is not in context; Antigravity also inlines it with an include. Claude Code ignores
  `AGENTS.md` while a `CLAUDE.md` exists. Grok Build loads `AGENTS.md`, `CLAUDE.md` and, on a
  case-insensitive filesystem, `agent.md`. The skills in
  `.agents/skills/` only route to the contract and the procedures, and the reviewer agents
  (`.codex/agents/`, `.agents/agents/`, `.claude/agents/`) only read and report; no engine code
  reads either.
  The host `AGENTS.md` (`templates/AGENTS.md`) is optional, installed by hand and kept out of
  git, so it never changes the clean-tree check, the code id or a tinker's worktree.
  Grok Build reads Claude Code's allow rules. Its own ask rules in `.grok/config.toml` override
  them, so `.claude/settings.json` stays as Claude Code needs it.
- **One home per fact.** Each workspace document has one responsibility (`agent.md` section 8).
  The owner's words stay verbatim (`project/owner/`, the PROJECT.md amendments); the active
  requirements index is derived from them. Its line `Indexed through amendment: A<n> (stamp <hex>)`
  names the last amendment and a hash of the index lines, the whole amendments part and
  `project/owner/`;
  `ae bootstrap` recomputes both and, on any difference (an edited index line, a new or edited
  amendment, owner text under another heading, a new owner file), sends the session to the amendments themselves. An
  index line is a pointer: the agent reads the amendment before it acts on the requirement.
- **Bounded routine reads.** `ae bootstrap` decides from the workspace alone what a session must
  read; `ae status --brief` lists only what needs attention and counts the history; `ae logs`,
  `ae report` and the harvested `tail.log` are bounded by lines and bytes and mark every cut.
  Long histories retire into the monthly log behind stable ids, retrieved with grep.

## Why there is no daemon

An earlier design put a monitor and an agent-host job on the cluster, so that they could survive
preemption. They could not. Nothing that runs on `preempt` is durable, so the monitor died exactly
when monitoring mattered.

This harness removes that layer. The laptop is persistent and is the supervisor, so there is
nothing to self-heal. **No handler jobs, no monitor, no self-resubmitting chains.** This also
uses fewer submit slots against the per-user submit cap, because there are no handler jobs.

## The durability split

Each part of the system needs a different strategy against preemption:

| Concern | Strategy | Because |
|---|---|---|
| Experiments | **resilience** — `--requeue` + phase skipping | they are long and restartable |
| Standby/dev | **redundancy** — keep N warm, replace the dead one | a session cannot be checkpointed |
| Orchestration | **statelessness** — nothing to lose | the laptop holds it |

When a part uses the wrong strategy, preemption causes failures in that part.

## What is written vs derived

The harness writes down only what it cannot derive:
- `artifacts/exp/*.sh`, `artifacts/inv/*/brief.md` — intent.
- `logs/LEDGER.jsonl` — expid → jobid → **sha** (project code) → **expsha** (the experiment
  recipe). Slurm does not keep the job `Comment` field, so the ledger stores the commit and recipe
  hash; neither value can be recovered from Slurm. `expsha` exists because the clean-tree check
  leaves the workspace out. An edit to an `artifacts/exp/*.sh` does not block a submission, so
  without `expsha` it would silently change what runs at the "same" sha.
- `logs/FINDINGS.md`, `logs/DECISIONS.md`, `logs/STATE.md`, `reports/report.md` — conclusions.
- `artifacts/results/<expid>/` — distillates.

The harness never stores what it can derive: job state, exit codes, restart counts, node, queue
position, elapsed/remaining time, and which code is on compute (`git describe`).

Everything written is either in git or **append-only**. So concurrent writers cannot conflict.
Two workspaces never write the same file.

## Code identity

`ae submit` refuses a dirty tree, pushes, resolves HEAD to a sha, and creates a **detached
worktree** `$AE_REMOTE_ROOT/code/<expid>-<code id>`. The code id is a 7-character hash of the
commit's tree without the research workspaces. Two commits that differ only in research state
(the workspaces are tracked) share it: the existing worktree only moves its HEAD to the new
commit, and the run and results directories, keyed `<code id>-<expsha>`, keep their finished
phases. The worktree is a sparse checkout without the workspaces, so research state never fills
the cluster's `/home`. The ledger records the commit sha and the code id; rows written before
code ids existed fall back to the short sha. The generated job script `cd`s there on every attempt.

Two identities are pinned:
- the **project sha**, through the detached worktree;
- the **recipe sha** (`expsha`, a hash of the `artifacts/exp/*.sh`).

The cluster archives the generated job script per `(code id, expsha)`. `ae harvest` copies it into
`artifacts/results/<expid>/job.sh`, so a result folder fully describes what produced it.

Two consequences follow. First, you cannot launch an experiment against unpushed code, because the
worktree cannot be created. The rule is enforced by the mechanism, not by discipline. Second, a
requeue 20 hours later runs byte-identical code.

## The tinkering loop

The laptop fetches the exact investigation ref. It builds a scoped snapshot and an
attempt manifest with the expected allocation, generation, brief digest and Git base.
A batch-owned tmux server starts the selected provider with private filesystem and
process namespaces. The provider emits a startup record before launch acknowledges it.
A pinned verifier checks the result on compute.

The laptop retrieves the evidence and builds the verified commit through a temporary Git
index. The configured investigation ref receives a fast-forward. The authoritative ref
changes through explicit exact-SHA acceptance. Each attempt keeps its private worktree
for recovery. A standby signal reaches only supervisors of its own batch generation.

A Claude credential file that holds one `sk-ant-oat` token, and whose name does not end in
`.json`, selects the long-lived token of `claude setup-token`. The supervisor exports it as
`CLAUDE_CODE_OAUTH_TOKEN` only inside the namespace and keeps the tool scope of a normal login.
Bare mode is off, because it ignores that token. The startup check confirms only that Claude
Code uses the token, so a revoked token fails during the turn with a fixed reason. The token
is inside the namespace, as a normal login is. Claude's restricted file tools keep it out of
reach, and the Claude worker has no shell. As a backstop, the supervisor fails the attempt and
erases its logs and the affected files when the token appears in a log or in the tree.

Grok and its tools share one namespace, so a mounted credential would be within reach. The
supervisor therefore starts a loopback relay (`lib/worker/relay.py`) outside the namespace.
The relay holds a dedicated xAI key. Grok gets a random token for one attempt. The relay
forwards only Chat Completions for one model to `https://api.x.ai`, and only allowlisted
fields. It sets the effort from the manifest, bounds the calls and bytes of the attempt, and
maps each upstream error to a fixed code. It exits with the attempt.

The Grok namespace has its own network, process, user and IPC namespaces, no capabilities and
a system call filter for the kernel keyring and unusual socket families. Its only way out is a
Unix socket that the supervisor bridges to the relay (`lib/worker/grok.py`). A forwarder inside
the namespace (`lib/worker/grok_forward.py`) checks the namespace and serves that socket on
loopback. The forwarder is no boundary.

In edit mode a shell can read the token and forge events. Safety therefore rests on the
namespace, the relay limits, the change check and the verifier. Client permission prompts are
off there, because they would only cancel ordinary commands. The supervisor adopts orphaned
processes and ends every descendant before verification. The brief arrives through a pipe, so
the tree is the only host storage that a shell can write. The supervisor polls its size. In inspect mode the tree is
read-only, deny rules confine the file tools, and a completed call outside the tree fails the
turn.

The supervisor validates each Grok event on arrival and keeps a bounded digest, because long
turns exceed the 2 MiB log of the other providers. `grok inspect` can disagree with a real
turn about folder trust, so only canary-tested builds run. Only Grok attempts ship the Grok
modules, and `provider.py` imports them only on the Grok path.

Grok updates itself, which would break a worker that accepts only qualified builds. With
`AE_GROK_WORKER_BIN=auto`, `lib/worker/grok_build.py` keeps a copy of a qualified build in one
per-user store on the cluster. The laptop resolves that copy on the standby before launch and
writes its path into the manifest. The shipped worker code is therefore unchanged and checks
the build again. Copies are named by build and never replaced, so harness versions with
different allowlists can share the store. `ae doctor` stays read-only.

Personal defaults reach a workspace only through `ae init`, which copies them into
`project/config.sh`. No later command reads the defaults file. A workspace therefore behaves
the same in every session, and a change to the file cannot alter a running study.
`scripts/reset_project.py` parses the file without running it and accepts worker settings
only, so the file cannot weaken a guard or share one workspace's names with another.

## Standby capacity — the tradeoff, stated

Warm standby removes queue latency but consumes quota. The time each tier takes to start is not
fixed. The agent measures it on the first run and records it in `project/cluster/CARD.md`
("Verified on this account").

CPU standby uses a separate quota (0 GPUs). GPU standby counts against a pool's GPU quota. Which
tiers to hold, and in which pool, is a per-project choice: the owner's preference, or the fastest
option by the agent's measurements (`project/cluster/CARD.md`, "Choosing a pool"). Tinkering defaults to
CPU, because most code and data work needs no GPU; `ae tinker <id> --gpu` opts in.

**How standby recovers:**
- A preempted standby heals itself. Because of `--requeue`, it returns to PENDING under the same
  JobID and comes back on a new node.
- `ae pool` replaces a standby only when it ends for good, normally at its wall-time limit (12 h
  CPU, 24 h preempt GPU, 2 days general GPU).
- `ae launch` never submits a standby on its own, because a standby uses the project's GPU budget.
  With no standby running, it stops. `--topup` fills the requested tier only, up to its pool size.
- `AE_DBG_EXCLUDE` (config.sh) keeps standbys off known-bad nodes.
- Standby names and readiness records belong to the workspace. A worker verifies its job,
  node and restart generation before running.
