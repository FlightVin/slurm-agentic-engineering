# Live compatibility validation

Run started on 2026-12-21 at 16:15 UTC. The baseline was upstream
`faa4c233378e86811c21e8122baaa641b77b19bd`. The earlier audit baseline was
`58e81aae78d068d76885bf75b455b98f8eda3574`. Keep the
[offline phase record](OFFLINE-COMPATIBILITY-VALIDATION.md) with this record.

| Item | Evidence and status | Remaining check or dependency |
| --- | --- | --- |
| D1 | Codex laptop sentinel, workspace-write and actual fixture recovery read completed. Claude laptop sentinel passed. Antigravity returned an authentication error. | Run the complete Codex study sequence in an approved fixture. Confirm manual approval and interactive recovery per client. |
| D2 | Codex completed inspect and verified edit fixtures through the runner on the laptop. Allocation metadata was synthetic. | Same runner in the batch-owned tmux and overlap environments. Check actual isolation before enabling worker edits. |
| D3 | Antigravity CLI 1.1.25 help inspected. No worker adapter ships. | Authenticate interactively on an approved host and verify the headless result and blocked-action semantics. |
| D4 | Version 1 manifest/result protocol for one trusted Codex fixture. | Integrate tested provider selection into the worker launcher after D5–D7 and D10. |
| D5 | Fixture supervisor bounds execution, distinguishes exits and interrupt, and records status. Fake srun and tmux exercise the launch sequence. | Test the real batch tmux server, transient overlap step and acknowledgement. |
| D6 | Fixture argv and environment are constrained. Editing is limited to the fixture runner. | Verify site-enforced tool and workspace isolation before unattended editing. |
| D7 | Deferred. The fixture runner has no Git publication path. | Test serialized checkpoints and exact ref ownership before adding a broker. |
| D8 | Babel login-node Codex binary and login status verified. | Probe the CLI path, credentials, egress and sandbox inside an approved allocation. |
| D9 | Receipt, replay, duplicate-start and outage tests pass with fake scheduler output. Experimental CLI only. | Verify actual wake and acknowledgment on an intended thread. Keep attended mode for studies. |
| D10 | Fixture runner checks a brief hash and passes its bytes on standard input. | Stage immutable attempts via the authorized compute transport. |
| D11 | Fixture accepts only its bound job, generation, node, branch and base. Signals were simulated locally. | Verify real allocation restart, concurrent attempts and ownership. |
| D12 | Fixture completion requires a full provider turn and matching final text. | Implement evidence-bound report retrieval and exact-SHA acceptance. |
| D13 | Explicit `ae init --instructions=…` tested offline. | Verify vendor loading of the rendered variants in interactive sessions. |
| D14 | Offline `ae bootstrap --json` tested against the existing conditions, read order and STOP checks. | Use it in the approved end-to-end laptop fixture. |
| D15 | Shipped Claude permissions enumerate offline tests. | Verify prompts for commands in the actual Claude client. |
| D16 | Fixture runner rejects ignored inputs, external Git metadata and competing fixture leases. Provider and ancestor instruction isolation remain open. | Test site isolation from ancestor and provider instructions, hooks and user configuration. |
| D17 | Fixture provider environment is allowlisted. | Test actual batch and overlap environments and provider credential separation. |
| D18 | Opt-in lease, queue digest, journal, stop and ambiguous-submit recovery tested offline. | Revalidate the durable path with authorized disposable allocations before use in a study. |
| D19 | Scheduler boundary and scoped transport tested offline. Four-job workflow awaits its first live run. | Run after the approved account and exact placement are established. |
| D20 | Login-node Git, tmux, Python, Codex and SSH observed. | Qualify batch capabilities and approved outbound service before updating site-specific claims. |
| D21 | Strict capacity mode reads static assignments. Other query paths retain the current config behavior. | Make the general query changes in a separately tested increment, including legacy shell config. |
| D22 | `ae-capacity --strict` reports unknown on a failed query or invalid accounting. | Verify a valid and a failed read on the cluster before adopting it for studies. |
| Grok orchestrator | Laptop inspect loaded harness instructions, skills, reviewer agents and 66 Claude allow rules. Babel trusted inspect loaded `AGENTS.md` and `CLAUDE.md` and did not load lowercase `agent.md`. | Interactive study, compaction restore and watcher wake remain unverified. The CPU fixture passed. GPU fixtures did not start. |
| D23 | `--provider grok` runs inspect and edit. A relay keeps the real key outside the namespace. CPU and GPU live checks passed inspect, edit and isolation. | GPU devices inside the worker sandbox remain unqualified. |
| Grok worker follow-up | Relay streams with `read1`. The default model is `grok-4.7`. A disposable production path completed. Untrusted inspect loaded no project canaries. | Sandbox `grok inspect` exited 1 with no output. GPU devices inside the worker sandbox remain unqualified. |
| Grok release | Commit `203eb347d7ff45b1e8f5442cd1a7bbafe74d01cf` passed the Grok canary test, a live inspect and edit through `ae`, and all three self-tests. This supersedes the three rows above. | A full interactive study and a live worker retry were not run. Only Grok 1.0.122 (6601fc1d2a9d) is qualified. |
| Grok production | Commit `0ffe3ce70a32c61cff94e8ee8c8c1d640b07a213` passed the canary test on Grok 1.0.122 and 2.0.31, every model, the failure paths, CPU and GPU standbys, an interactive study and all three self-tests. This supersedes the four rows above. | A live Claude worker was blocked by an expired login. Grok 5 (D24) is blocked on API access. |

## Local and Babel evidence

- Laptop runtime was macOS 26.6.2 arm64, Git 2.54.0, Python 3.9.6, Bash 3.2.57, zsh 5.9 and
  fish 4.7.1. Codex CLI 0.179.0 reported a ChatGPT login. A read-only ephemeral `codex exec`
  in an empty directory exited 0, completed one JSONL turn, did no tool calls and wrote the
  exact expected last message. A separate sandboxed run changed one tracked synthetic file
  from 41 to 42, ran the deterministic check, completed its turn and exited 0.
- Local Codex App Server reported the original checkout's `AGENTS.md` as an instruction
  source and listed all four repository skills. It selected `gpt-6.2-sol` at `xhigh` and
  reported `never`, reviewer `user` and read-only sandbox with network access false in the
  explicit probe. The actual harness reviewer role returned a bounded inspection in the
  active Codex session. Runtime role discovery in the other clients and interactive manual
  approval, compaction, IDE and App wake remain open.
- A Codex host-root recovery prompt completed the offline bootstrap and read the ordered
  STATE, CHECKLIST and contract markers. The first run timed out. A second completed with
  a false configuration error because Bash 3.2 here-strings need temporary files under a
  read-only macOS sandbox. Replacing them with pipe-backed reads restored the expected
  result in the deterministic Codex sandbox and in the model-driven fixture. A separate
  disposable App Server queue probe returned exit 1 and observed no turn or acknowledgment.
- The fixture runner's first edit on the laptop produced the correct diff, but one provider tool
  command failed because its inherited shell path was empty. The runner rejected the attempt.
  With an explicit system shell path, the fresh run completed and independently verified the
  sole tracked file changed from 41 to 42. The status record bound it to synthetic identifiers.
- Babel accepted noninteractive SSH. Login-node metadata showed Slurm 26.05.1, Git 2.52.0,
  tmux 3.2a, Python 3.14.7 and authenticated Codex 0.179.0. Scheduler metadata established
  a default association and `general/normal` eligibility but did not establish that the
  account was personal. No Slurm jobs, allocations, steps, workspaces or standbys were
  created. Requested and allocated GPU-hours were zero. Batch filesystem access, GPU access,
  egress, standby, CPU/preempt and real scheduler requeue remain unqualified.
- Claude Code 2.1.353 returned an exact no-tools response in a disposable laptop directory.
  Antigravity 1.1.25 returned exit 1 with an authentication error in plan mode. These checks
  did not exercise cross-vendor handover. Use the manual acceptance checks in the
  [offline validation record](OFFLINE-COMPATIBILITY-VALIDATION.md#8-manual-vendor-runtime-acceptance-checks)
  to complete interactive coverage.

## Offline checks and review

- Baseline `bash tests/run-all.sh` passed all eight suites. The separately repeated run with
  fake HOME, temporary files and blocking transports passed in 212.51 s. The blocking tools
  received no calls. An earlier diagnostic run that omitted `USER` failed mock user matching.
  The run with a synthetic `USER` reproduced the ordinary result. The historical guard
  passed at the unchanged baseline with 16 guarded paths compared to `58e81aa`.
- Three independent read-only baseline reviewers examined the original range, including the
  late fixes. The changes in this run address host exclusion errors, self-test qualification
  of a changing checkout, swallowed guard inspection errors, armed watcher discovery, top-up
  ambiguity guidance and broad test permissions. The original validation record remains as
  written.

## Qualification and release checks

The historical phase guard remains anchored to `58e81aa`. Reconcile any paths it reports against
the intended diff. Its changed result is an expected failure when guarded files have changed.
Engine commits retain `Babel-self-tests: due`. A study must verify the current revision as
described in `procedures/harness.md` before its next real submission.

For ongoing regression checks, use a clean checkout of the candidate tree. Run the offline suite
with fake transports, review the full tree diff against its upstream parent and check any engine
changes against the exact-revision qualification record. Keep the historical phase guard for its
original comparison. For rollback, restore the preceding release with an ordinary revert. Keep
any pending fixture journal and receipt records available until their outcomes are reconciled.

The next smallest cluster check needs site confirmation of the exact personal Slurm association
and a verified non-MaxLab general node. After that, run one short login-to-batch readiness probe
before worker tests. Inspect the effective queued metadata during the first qualification, before relying on the
batch check. Run the general fixture after that path and the scheduler restrictions are verified. Leave preempt separate from any release criterion.

Platform references used in this run include [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode),
[Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents),
[Claude Code memory](https://code.claude.com/docs/en/memory),
[Antigravity rules](https://antigravity.google/docs/rules/),
[Babel Slurm documentation](https://www.lti.cs.cmu.edu/misc-pages/hpc1/slurm.html), and
[Slurm sbatch](https://slurm.schedmd.com/sbatch.html).

## 2026-12-21 18:08 UTC qualification run

This run started from `41a0343b113bce9d9923d1b0541edcd87ec46463` in a separate full clone.
It used disposable fixtures and a separately approved Babel budget. The original offline and
local validation records above remain historical evidence.

### Platforms and routes

| Surface or route | Evidence | Scope still open |
| --- | --- | --- |
| Codex CLI 0.179.0 on macOS arm64 | A fresh read-only `exec` exited 0 with one completed turn, the exact final message and zero tool calls. App Server reported the repository `AGENTS.md`, all four skills, GPT-6.2 Sol at `xhigh`, and the requested `never` policy with a read-only sandbox and no tool network. The repository's `harness-reviewer` handled the independent review. | Verify manual approval and compaction in the interactive client. Exercise the other reviewer role and a cross-vendor handover. |
| Babel login and compute | Noninteractive SSH, Slurm 26.05.1, Git 2.52.0, tmux 3.2a, Python 3.14.7 and Codex 0.179.0 were observed. Both the batch-owned tmux and transient overlap step returned exact model sentinels inside a verified allocation. | Verify site-enforced isolation from account-level instructions, tools and readable credentials before enabling unattended edits. CLI connectivity proves service access. Tool egress remains open. |
| `general/normal` GPU | The pinned one-GPU probe computed 1,048,576 CUDA results with zero error. A separate rerun completed the exact tracked fixture edit through the runner and produced a verified diff. | Production Claude standby, natural restart and tool egress remain open. |
| `preempt/preempt_qos` GPU | An independently released one-GPU job completed the same CUDA computation with zero error. Terminal accounting showed no restart. | Real scheduler preemption and requeue remain untested. |
| `preempt/preempt_cpu_qos` CPU | Both original CPU smoke recipes passed in an independent two-job fixture. The parent reported the expected QoS and pinned commit. The dependent verified that parent's exact marker and reported `ran_after_parent: true`. | No qualification of a production fleet follows from a two-job smoke pair. |
| Claude Code 2.1.353 and Antigravity CLI 1.6.1 | Both local headless sessions returned the exact no-tools sentinel with exit 0. | Vendor worker adapters, Antigravity blocked-action verification, and interactive IDE and App checks remain open. |

The first held GPU request on each route was accepted and cancelled before release. Babel
reported `NumNodes=1-1` for a held single-node request. The revised check accepts that exact
range while still requiring one requested node in TRES and one actual node at allocation.
The first general worker run completed both sentinels and produced the right edit. Its strict
verification matcher rejected the shell-quoted command event. A later allocation verified the
edit with a separate read and independently checked Git diff. A final allocation used the
runner bytes from `0d088f997ae71781d32207e5ded12f86eb399535`. It verified the absolute fixture
read and the tracked edit. The shell reported a permission error for the requested write
outside the disposable repository, and the sibling file was absent.

The laptop retrieved a bounded report over the disposable transport. A reviewer independently
checked the one-file diff and exact reported SHA. `ae accept --expected-head` refused a stale
SHA and squash-merged the reviewed edit into its disposable ref. The laptop verified the
remote ref and the preserved investigation head before removing the remote fixture.

Babel placement was checked with the effective Unix identity, a current eligible non-reserved
association, all node memberships from `sinfo -a` and `scontrol`, and explicit held and running
job records. The test driver scrubbed submission environment overrides and prohibited requeue.
Account names, job IDs, node names, requests, accounting and fixture manifests are private.
Limits visible through the scheduler are configured ceilings. They give no assurance of
immediate capacity or of visibility into all parent limits. [CMU LTI HPC guide](https://lti.cmu.edu/misc-pages/hpc1/hpc-guide)

### General experiment qualification

The four-slot suite used `0d088f997ae71781d32207e5ded12f86eb399535` and ran a parent, its
dependent, the second workspace's GPU experiment, and a research-only resubmission. All
four jobs completed and all experiment assertions passed. The check covered a compute-only
data mount, pinned SHA, exact parent marker, independent ledgers, the attended watcher,
bounded logs and harvest, and reuse of finished phases. Reuse was tested by resubmission.
Natural scheduler requeue remains open.

The suite wrapper exited 2 during directory removal. The scheduler jobs were already
terminal and the private SSH master closed. The remote NFS filesystem retained an open
submission lock until the guard process exited. The lead verified ownership and removed the
exact empty directory. A separate zero-job Babel check reproduced the old failure and
verified the fix. Cleanup retires the fixture path under the lease, closes the lock, removes
the retired tree and only then reports success. The four-job suite was not repeated after
that cleanup repair because the submission budget was exhausted.

The Codex lead also ran bootstrap and live status against the disposable suite workspace.
After disposal, the lead committed a handover and ran bootstrap in a fresh process. It
returned `RESUME` with the ordered reads and the new handover. A separate read-only Codex
CLI process completed the same ordered recovery on a synthetic host-root fixture.

The run used 12 Slurm submissions and 50 requested GPU-minutes. Terminal accounting recorded
61 allocated GPU-seconds and zero restarts. Whole-second account records showed a peak of one
GPU from the run. Final verification found all 12 disposable remote roots absent and no
test jobs active. Twelve bounded provider turns ran, including the laptop recovery and the
last worker check.

### Recovery and compatibility

The baseline default suite passed 12 suites in 258.85 seconds with a fake HOME and blocked
network and provider commands. Python 3.9 skipped the TOML example. The historical guard
passed at `faa4c23` and exited 1 at `41a0343`, identifying previous engine work. It remains
anchored at `58e81aa`. The final comparison reports 18 protected-path differences. Each matches the named diff
from the historical base. The engine tree passed all 12 isolated suites. Python 3.14 passed
all 49 platform tests, including the TOML case. The Bash nounset failure was reproduced on Babel's Linux Bash 5.1.8.
The regression exercises text and JSON recovery on macOS Bash 3.2 with zero, same-minute and
later submissions. A Linux Bash 5.2 test environment was unavailable.

The watcher lease covers text and JSON for the canonical workspace. A successful JSON check
enrolls the workspace and imports the text watermark. Pending JSON deliveries replay until
receipt. The CLI can no longer switch that workspace back to text accidentally. Tests cover
consumer loss, invalid initial options, concurrent starts, distinct workspaces and notifications
beyond 25 completed jobs. An explicit App Server `turn/start` reached the intended ephemeral
thread and returned the exact acknowledgment. `thread/queue/add` rejected that ephemeral
thread before a model turn. Automatic watcher wake is still experimental. [Codex App Server](https://learn.chatgpt.com/docs/app-server)

Top-up now records intent before dispatch in both modes. Its workspace lease covers ordinary
and durable invocations. The tests kill the submit supervisor and its watchdog separately,
preserve reconciliation records and verify that a lost reply does not produce another submit.
The empty-queue live fixture confirmed a Babel read, duplicate refusal, scoped stop and lease
release. A nonempty Slurm fleet still needs separate qualification. The strict capacity
read returned real accounting on Babel and rejected a window too short to cover its 72-hour
summary. Offline tests also distinguish an empty accounting response from SSH and parse errors.

### Deferred plan update

| Items | This run | Smallest remaining test |
| --- | --- | --- |
| D1, D13–D15 | CLI discovery, offline bootstrap and pointer behavior, manual approval flags, and synthetic handover checks. Claude and Antigravity headless connectivity verified. | Run the interactive cases in section 8 of the offline record, then complete an approved cross-vendor study handover. |
| D2, D4–D6, D8, D10–D11, D16–D17 | Verified Codex edit and runner evidence in a supervised synthetic allocation. Fixed worker mode and file scope. Negative and simulated interruption tests run offline. | Verify independently enforced worker filesystem and credential separation, then qualify the production launcher and restart generation in a disposable standby. |
| D3 | Antigravity headless session returned an exact sentinel. | Verify blocked actions and permission behavior on synthetic commands before implementing an Antigravity worker adapter. |
| D7, D12 | Exact-SHA report retrieval and squash acceptance exercised against a disposable remote. Trusted fixture preparation published the reviewed ref. | Qualify a checkpoint publisher for production, scoped by attempt and ref, with serialized signal handling and recovery of local-only commits. |
| D9 | Shared text and JSON lease, migration and replay covered by fake-scheduler tests. App Server explicit turn acknowledged. | Relay a real typed event to the intended persistent client and confirm receipt across interruption. |
| D18 | Both top-up modes record intent and share a lease. Stop and supervisor loss covered offline. | Run a small separately authorized disposable fleet, then test recovery after a real dropped reply. |
| D19–D20 | Short Babel route checks and original CPU smoke pair qualified. Simulated signals stay separate from live requeue. | Qualify a disposable standby and natural scheduler requeue before changing the site card's production claims. |
| D21–D22 | Strict capacity uses static config, explicit UTC and a window covering both outputs. Live valid read and offline failed-read cases checked. | Test other query commands for write-free behavior and compatibility with legacy config before extending strict loading. |

For routine startup, use the Codex manual-approval command in [Agent platforms](PLATFORMS.md#codex-primary).
To roll back, use an ordinary Git revert. Preserve pending watch and submission records until
their receipts or scheduler outcomes are reconciled. Keep `Babel-self-tests: due` on engine
commits. The test fixtures do not clear a study's self-test requirement.

## Production integration revision

This increment starts from `c302a517f343e2c5c9725efdeccae21dd0daf639`.
The preceding sections retain the evidence from earlier runs.

| Area | Evidence and release status |
|---|---|
| Laptop controllers | Codex retains attended study approvals. A local Claude Code turn returned its exact sentinel with all tools disabled. |
| Codex notification relay | Two authenticated turns acknowledged distinct typed events on the same persistent App Server thread across a process restart. The idle case made no provider turn. Delivery uses an experimental attended inbox. A separate local fixture used the production bootstrap before and after Codex compaction and App Server restart. Claude discovered its instructions and read the updated committed handover. Wake-up of an existing interactive research thread remains open. |
| Scoped Tinkers | The guarded Babel General fixture ran Codex and Claude Code concurrently on a batch-owned standby. Both startup records preceded independently verified results. Codex edited one allowed file and the laptop published and accepted its exact SHA. Claude Code read its scoped file and returned the exact observation. The final worker snapshot also verified scoped cancellation and a new successful attempt after explicit retry. Slurm accounted for the standby's terminal state and the fixture removed its private directory. |
| Preempt routes | Disposable Codex workers independently verified edits and completed exact-SHA acceptance on both authorized preempt routes. The controlled worker interruption was simulated. Natural scheduler preemption remains unobserved. |
| Isolation | Babel supported Linux mount, PID and network namespaces. An access probe verified Codex command credential denial and an inner PID namespace distinct from the provider. The client requires network access to its service. Workers and verifiers have no GPU device mounts. The trusted batch supervisor shares the operator's UID. |
| Scheduler | The private live guard refreshed site placement, checked held requests, verified the exact running allocation before dispatch, and reconciled terminal accounting. Ordinary pool uses a separate held verifier and optional literal account/node pins. The live result applies to the guarded path. |
| Scientific authority | The laptop checks exact publication identity and requires the reviewed SHA for scoped acceptance. The worker receives a pinned code snapshot and brief. The independent verifier checks the code change or the exact inspection report. |
| Provider authentication | The first Claude worker initialized but received a 401 from its expired OAuth token. After the owner renewed Claude login on Babel, scoped inspect passed. Worker credential mounts are read-only. Refresh or replace credentials through the normal attended provider workflow. |

Babel advertised an 8-GPU per-user ceiling on General, 24 on preempt GPU, and a
32-CPU per-job and 64-CPU per-user ceiling on the CPU-only QoS. Observed partition
wall ceilings were two days for General and 31 days for preempt. These are scheduler
ceilings. Eligible account names, node inventory, job IDs, job consumption and exact cleanup
records remain private.

The verified General worker snapshot is a separate fixture from the study's
`ae-smoke`, `ae-smoke-dep` and `ae-smoke-gen` self-tests. Follow
[the exact-revision self-test procedure](../procedures/first-run.md#steps) before running
a study. Keep the historical phase guard anchored to its original offline revision.

Platform references include [Codex App Server](https://learn.chatgpt.com/docs/app-server),
[Codex permissions profiles](https://learn.chatgpt.com/docs/permissions),
[Claude Code programmatic mode](https://code.claude.com/docs/en/headless), and
[Slurm job steps](https://slurm.schedmd.com/srun.html).

### Exact release qualification

The four-job General suite used `734ffb48f5b912c5b0aca72dc265c579ab2cbe3f`.
The durable top-up submitted a parent and dependent at a one-slot increase over
observed consumption. The fixture verified GPU SAXPY, its exact dependency, separate
workspace ledgers, bounded harvests and phase reuse after a research-only commit.
The runner confirmed terminal scheduler state and successful removal of its private
remote directory. The multiplexed SSH transport also passed with a temporary path
too long to use as an absolute Unix socket address.

A separate local read-only relay consumed real terminal accounting for two of the
disposable General jobs. Codex acknowledged the correct event in the bound thread,
and the attended inbox retained the batch.

The three shipped first-run self-tests ran against the same exact revision.
`ae-smoke` verified the pinned commit on the CPU-only preempt QoS.
`ae-smoke-dep` verified the marker from its exact parent. `ae-smoke-gen` verified
General routing, GPU visibility and the compute data mount. Harvests matched the
three ledger IDs. The guard verified terminal accounting and disposed of its
private directory. A prior attempt failed closed when the site granted two
hardware threads for a one-CPU request. The passing run used a verified node
with one thread per core.

The publication commit records these results without changing the engine from
`734ffb48f5b912c5b0aca72dc265c579ab2cbe3f`. An operator can compare the file and
mode changes and use that exact passing revision for the applicable site and pools
under the [harness self-test procedure](../procedures/harness.md).

### Final worker recovery and release checks

The three shipped Babel self-tests passed at
`e858130a7c1d1276498fbf304ccad845bbd46b53`. The earlier four-job General
integration still covers experiment submission, the two-entry top-up, phase
reuse and disposal. The later engine change is confined to worker status and
retry fencing.

On a guarded General standby, Codex edited an analysis input using the harvested
SAXPY sample count. Claude Code independently inspected the recorded result.
The harness verified both results, checkpointed the Codex edit, refused a stale
SHA and accepted the reviewed SHA. In a separate read-only controller exercise,
Codex used the regular bootstrap to check the harvested result and dependency.
Claude Code recovered the committed handover and corroborated both observations.

The login-side report observed the live compute supervisor's lease. A local
process kill verified reconciliation to `interrupted` for the same attempt.
The guarded Babel abrupt-loss probe stopped before signaling because the installed
Python lacked `os.pidfd_open`. The earlier cooperative stop and retry remain the
observed Babel interruption result. Natural scheduler preemption remains unobserved.

The 15 offline suites passed on macOS with system Bash and Python 3.9, including
a repeat of the context suite after shortening the maintenance authorization.
The TOML parser check skipped under Python 3.9. Run the suites directly with
`bash tests/run-all.sh`. Two attempts to run the final suite in a CPU-only Babel
allocation remained pending through their bounded wait. Both were cancelled and
reconciled. The release reconciled all 32 owned jobs to terminal accounting and
confirmed removal of all 23 owned remote fixture roots. Exact job records and
private paths stay outside Git.

## 2026-12-31 Grok Build qualification

This run used branch `grok-support` after the Grok orchestrator and fail-closed
worker commits. It used disposable fixtures only. It started no study workspace.
The owner allowed at most two GPUs for testing. Exact job IDs, node names and
private paths stay outside Git.

### Isolation and instruction loading

Babel login node `login4` ran Linux, bubblewrap 0.6.3 and Grok 1.0.122.
`--sandbox strict` started. Tools could not read a home canary outside `~/.grok`.
Tools could read a dummy file in `~/.grok` and could read `auth.json`. A custom
`deny` hid a dummy credential file from tools. Deny of `auth.json` made Grok
report that it was not signed in. Outer bubblewrap with a private credential
still let tools read that credential under `strict`. That result is why the
worker uses a relay.

Trusted inspect in a disposable Linux directory loaded `AGENTS.md` and
`CLAUDE.md`. It did not load lowercase `agent.md`. The disposable trust grant
was removed after the check.

### Live fixtures

The first CPU fixture used login-node `/tmp`. That directory is node-local.
The job failed with exit 127 and allocated no GPU. The fixture was reconciled
and removed.

A later CPU fixture on the shared home filesystem completed. The held request
used `preempt` and `preempt_cpu_qos`, one CPU, and no GPU. The payload wrote
`cpu.ok` with value 45. Accounting showed no GPU. The fixture was reconciled
and removed.

Two one-GPU `preempt`/`preempt_qos` fixtures stayed pending and reached their
deadlines. Neither allocated a GPU. Both were reconciled and removed. A pending
one-GPU fixture from the failed `/tmp` attempt was cancelled before release to
compute. No GPU workload ran.

The shipped `ae-smoke` self-tests need a workspace. This run did not create one.
Engine commits keep the trailer `Babel-self-tests: due`.

The offline suites passed after the launch-refuse commit, with one pre-existing
`tomllib` skip. `bash tests/check-offline-phase.sh` still reports engine drift
since `58e81aa`. That base was not moved.

## 2026-12-31 D23 credential-relay work

This run used branch `grok-worker`. It started no study workspace. The owner
approved at most two GPUs on `general`/`normal`, and CPU jobs on
`preempt`/`preempt_cpu_qos`. Exact job IDs and private paths stay outside Git.

The earlier isolation tests tried to hide `auth.json` from a process that
needed it. The new design uses a credential relay. The supervisor starts the
relay outside bubblewrap. The relay reads a dedicated xAI API key. Grok
receives a temporary token. The real key must never enter the namespace.

The first D23 pass kept `--provider grok` stopped. Live inspect and edit
checks did not run then, because no dedicated API key file was configured.
`~/.grok/auth.json` is present and is not a permitted worker credential.

The offline suites passed, with one pre-existing `tomllib` skip.
`bash tests/check-offline-phase.sh` still reports engine drift since `58e81aa`.
That base was not moved. The new relay file appears in that drift list.

## 2026-12-31 D23 live qualification

This run used branch `grok-worker`. It started no study workspace. The owner
approved at most two GPUs on `general`/`normal`, and CPU jobs on
`preempt`/`preempt_cpu_qos`. Exact job IDs, node names and private paths stay
outside Git.

A dedicated API key file was present. The live driver called the Grok runtime
directly while the production stops were still in place.

On a CPU allocation, inspect and edit both completed. The worker read the
fixture file. The edit changed `41` to `42`. Reads of the outside canary, the
API key file, `~/.grok/auth.json` and `/etc/passwd` failed. Inspect advertised
`read_file`, `list_dir` and `grep`. Edit also advertised `search_replace` and
`write`. Shell and web tools were absent. The planted key and canary appeared
in no worker-readable file. The relay left no process behind.

On one `general` GPU allocation, inspect and edit repeated with the same
results. The allocation used one GPU and was released when the job ended.
Peak GPUs used: 1.

Native `grok -p` ignores `acceptEdits`. Edit mode therefore keeps `dontAsk`
and pre-approves `Write` and `Edit`. Repeated `available_commands` events are
accepted when the advertised tools stay inside the allowlist.

After those checks, the three production stops were removed. `--provider grok`
now starts the relay worker. Set `AE_GROK_WORKER_AUTH_FILE` to the absolute
path of the dedicated key file. Do not use `~/.grok/auth.json`.

## 2027-01-01 Grok worker follow-up

This run used branch `grok-worker-fixes`. It started no study workspace.
CPU jobs used `preempt`/`preempt_cpu_qos`, at most two at once, 4 CPUs and
10 minutes each. No GPU was requested. Exact job IDs, node names and private
paths stay outside Git.

The production path ran in a disposable workspace. `ae tinker --provider grok`
completed one edit. The attempt manifest recorded model `grok-4.7`. The runtime
config set `context_window = 500000` and `api_backend = "chat_completions"`.
The verifier accepted the change from `41` to `42`. `ae checkpoint` published
the verified commit. `ae accept` moved that commit onto the disposable branch
and remote. The real API key appeared in no checked attempt file.

A later CPU standby ran the model and instruction checks. The allocation used
4 CPUs, no GPU, and a 10-minute limit. `GET /v1/models` listed `grok-4.7`.
A required `ping` tool call returned HTTP 200 and `finish_reason` `tool_calls`.
The response model was `grok-4.7`.

The test worktree contained `AGENTS.md`, `CLAUDE.md` and `.grok/rules/canary.md`.
Each file held a canary instruction. Babel Grok 1.0.122, with a fresh home and
no folder trust, reported `projectTrusted` false and loaded no project
instructions. A trusted inspect of the same tree listed those three files.
A sandbox turn replied `NONE` and emitted no canary string. The turn used
`grok-4.7`. Git state of the test worktree did not change. No instruction block
was required.

Sandbox `grok inspect` exited 1 with empty output. The instruction proof used
host inspect and the sandbox turn. Peak GPUs used: 0. The standby was released
when the checks ended.

## 2027-01-01 Grok release qualification

Tested commit: `203eb347d7ff45b1e8f5442cd1a7bbafe74d01cf`. Every live check below ran from a
clean private clone of that commit. The SHA and cleanliness were confirmed before each
submission and before harvest. A Grok Build 2.0.31 session on the laptop ran every command.
The compute client was Grok 1.0.122 (6601fc1d2a9d) with model `grok-4.7`.

The owner approved at most two GPUs on `general`/`normal` (1 GPU and 10 minutes per job) and
at most two CPU jobs on `preempt`/`preempt_cpu_qos` (4 CPUs and 10 minutes each). The run
used a disposable repository, remote and workspace. It started no study. Each job was
submitted held, checked and then released. Exact job IDs, node names and private paths stay
outside Git.

### Corrections to the earlier Grok records

- The earlier outside-file checks tried only paths that were absent from the sandbox. Grok
  file tools could read and write other paths inside it, such as `/etc/hosts` and the
  worker's Grok config. Deny rules and a supervisor check now close this.
- The earlier instruction check told the model to reply `NONE` and to use no tools. Its
  reply did not show what Grok had loaded. The canary test now inspects the model requests.
- The earlier sandbox `grok inspect` failure came from the test driver, which did not rewind
  the token descriptor. `grok inspect` now runs before every turn.
- In one experiment, `grok inspect` reported an untrusted tree while the turn loaded its
  instructions. The worker therefore accepts only canary-tested builds.
- The earlier production run used uncommitted code. `bin/ae` changed after that run.
- This run did not repeat the earlier GPU worker check.

### Passed

| check | evidence |
|---|---|
| Canary test | 22 of 22 checks of `tests/integration/grok_canary.py` passed on a CPU allocation. They cover the key, outside reads and writes, shell, web, subagent and MCP tools, project instructions, hooks and a truncated stream. |
| Inspect | `ae tinker --provider grok` on a CPU standby. `ae report` showed `complete` and the expected marker. |
| Outside files, live | Reads of `/etc/hosts` and of a host file failed with a deny rule. The attempt continued. |
| Tools, live | Inspect offered `read_file`, `list_dir` and `grep`. Edit added `search_replace` and `write`. |
| Project instructions, live | The snapshot omitted `AGENTS.md`, `AGENT.md`, `.cursorrules` and `.grok/`. The trust store held `trusted = false`. No canary reached the report. |
| Edit | `ae tinker`, `ae report`, `ae checkpoint` and `ae accept --expected-head` succeeded. The diff changed one file from `41` to `42`. |
| Shipped code | The five worker files of both attempts matched the tested commit. |
| Key | The real key appeared in none of 332 fixture files. No relay or Grok process remained in the allocation. |
| `ae-smoke` | `pinned` true, `qos` `preempt_cpu_qos`, matching job. |
| `ae-smoke-dep` | `ran_after_parent` true, matching job and parent job. |
| `ae-smoke-gen` | `partition` `general`, `user_data_mounted` `yes`, matching job, one idle GPU. |
| Watcher | `ae-watch` reported `ALL-COMPLETE (3/3)`. |
| Offline | All 15 suites of `bash tests/run-all.sh` passed, with one pre-existing `tomllib` skip. The relay signal test passed 50 of 50 runs. |

### Failed

None.

### Not run

- A live `--retry`, `ae worker-stop` or timeout for Grok. Offline tests cover these.
- A live worker turn with `grok-4.7-latest` or `grok-4.5`. Before the release, both models
  answered a direct API call with a tool call.
- A Grok worker on a GPU standby, and a long worker turn near the 2 MiB event limit.
- Live Codex and Claude workers. Their behaviour was compared offline.
- A full interactive research study under Grok Build.

Peak GPUs used: 1. Peak concurrent CPU jobs: 2. All five jobs of this commit reached
terminal accounting, and both remote fixture roots were removed. Two earlier CPU probes
during development also completed and were removed.
`bash tests/check-offline-phase.sh` still reports engine drift since `58e81aa`. That base
was not moved. Engine commits keep `Babel-self-tests: due`.

## 2027-01-01 Grok production qualification

Tested commit: `0ffe3ce70a32c61cff94e8ee8c8c1d640b07a213`. This section supersedes the earlier
Grok records. Every check below ran from a clean private clone of that commit, or from a
`git archive` of it for the canary test. The SHA and cleanliness were confirmed before each
scripted submission, launch and harvest, and before and after the interactive study.

The owner approved at most four GPUs on `general`/`normal` (1 GPU and 30 minutes per job) and
at most two CPU jobs on `preempt`/`preempt_cpu_qos` (4 CPUs and 60 minutes each). The run used
disposable repositories, remotes and workspaces. A private guard submitted each job held,
checked the effective request and the limits, and then released it. Exact job IDs, node names
and private paths stay outside Git.

Clients: Grok 2.0.31 (6601fc1d2a9d) and Grok 1.0.122 (6601fc1d2a9d) on compute, Grok 2.0.31 on
the laptop, Codex CLI 0.179.0 and Claude Code 2.1.296. Worker turns used Grok 2.0.31 unless
stated.

### Passed

| check | evidence |
|---|---|
| Canary test | `tests/integration/grok_canary.py` passed 42 of 42 checks on 1.0.122 and 43 of 43 on 2.0.31, and printed each allowlist entry. The extra check covers the `Glob` tool of 2.0.31. |
| Isolation | In the canary test, a shell probe inside the edit namespace reached no host network, host socket, Slurm, SSH, host file, planted key or host process. It gained no privilege. The relay limits held against it. A shared network and a writable inspect tree were refused. |
| Tree cleanup | A tree deeper than the path limit was refused and emptied on NFS and on local disk. A link target outside it survived. |
| Readiness | `ae doctor` on the CPU standby reported `grok worker: ready`. With an invalid key it reported `NOT READY (API)`. |
| Inspect | `ae launch --provider grok` on a CPU standby completed and passed the verifier. |
| Edit | Grok ran a test that failed twice, fixed two modules and ran the test again with success. `ae report`, `ae checkpoint` and `ae accept --expected-head` succeeded. The commit changed exactly those two files. |
| Models | `grok-4.7`, `grok-4.7-latest` and `grok-4.5` each completed a live turn. |
| Effort | The API accepted `low`, `medium`, `high` and `xhigh` as recorded in the manifest. Each turn used one model and one effort, so not every pair ran. |
| Build 1.0.122 | One inspect and one edit completed through `AE_GROK_WORKER_BIN`. The edit brief kept the template's request for `.ae-report.md`, and Grok wrote no such file. |
| Long turn | 24 files, 49 tool calls, 53 API calls and one automatic compaction. The stream had 6,287,534 bytes. The log had 43,384 bytes. The verifier passed. |
| Stop | `ae worker-stop` ended in `interrupted`: "stopped on request or by a signal". |
| Retry | A second launch without `--retry` was refused. With `--retry` it completed. |
| Timeout | `timed_out`: "exceeded its time limit of 75 s". |
| Relay loss | Killing the relay ended in `failed`: "Grok credential relay stopped". |
| Rejected key | `failed`: "xAI rejected the Grok worker API key". |
| Child processes | Before stop, timeout and relay loss, a command and its detached child that ignored SIGTERM were running. Afterwards no worker process remained. |
| GPU standby | Inspect and edit completed on `general`. Outside the sandbox the probe saw one CUDA device. Inside the Grok and the Codex sandbox it saw no device and zero CUDA devices, with identical output. |
| Codex worker | One inspect on the CPU standby and one edit-mode turn on the GPU standby completed. |
| Shipped code | The seven Grok worker files and the four Codex and Claude worker files matched the tested commit. |
| `ae-smoke` | `pinned` true, `qos` `preempt_cpu_qos`, matching job. |
| `ae-smoke-dep` | `ran_after_parent` true, matching job and parent job. |
| `ae-smoke-gen` | `partition` `general`, `user_data_mounted` `yes`, matching job, one idle GPU. |
| Key | The real key appeared in none of 2,500 fixture files on the cluster and none of 701 local evidence files, including the commits. |

### Interactive study

A script drove two interactive Grok 2.0.31 sessions in the harness directory, started with
`grok --permission-mode default`. It sent one prompt to each and answered approval prompts.
The owner's specification settled the first-run questions and waived the self-tests. Those
ran separately on the same commit.

| step | evidence |
|---|---|
| Start | `ae bootstrap`, `ae init`, `ae setup` and the `first run complete` record. |
| Submit | One GPU experiment on `general` completed after 6 minutes. |
| Both roles | The orchestrator launched a Grok worker on a CPU standby. The worker ran a failing test, fixed the code and passed the test while the orchestrator session was active. |
| Wake | The session armed `ae-watch` in the background and ended its turn. After about 6 idle minutes the watcher exited and the session started a new turn without input. |
| Evaluation | `ae harvest`, a verdict with recomputed numbers in FINDINGS, and updates to STATE, CHECKLIST and the report. |
| Acceptance | `ae report`, `ae checkpoint`, `ae accept` and cancellation of the standby. |
| Recovery | After a handover and a commit, a fresh session ran `ae bootstrap` first, did the one open item from the documents and committed. |

Grok asked before the `ae` commands. The sessions received 53 approvals for commands and
file edits. `ae investigate` failed to fill the brief template when the question held a `/`.
This defect predates the Grok work and affects every platform. The session wrote the brief
itself.

### Blocked

- Live Claude worker. No `AE_CLAUDE_WORKER_AUTH_FILE` was configured. With the owner's native
  Claude login on Babel, whose access token had expired, `ae launch --provider claude` started
  Claude Code and failed at 20:58:12 UTC with HTTP 401: "Failed to authenticate: OAuth token
  revoked." To clear it, the owner renews that login through the attended workflow or
  configures a dedicated credential. The offline comparison found the Claude path unchanged.
- Grok 5 worker (D24). `GET /v1/models` on `api.grok.com` and `api.x.ai` returned HTTP 200
  without a Grok 5 model. D24 holds the details.

### Resources

Peak GPUs used: 2. Peak concurrent CPU jobs: 2. All eight jobs of this commit and nine
development jobs reached terminal accounting. The remote fixture root was removed.
`bash tests/check-offline-phase.sh` still reports engine drift since `58e81aa`. That base
was not moved. Engine commits keep `Babel-self-tests: due`.

## 2027-01-01 Personal defaults and saved Grok builds

Tested commit: `ac3f927da081a5abd31ba641b2b11e4dbbf407ed`. This section adds to the Grok
production qualification. The worker code that runs on compute is identical to `0ffe3ce`.
Every check ran from a clean private clone, and the SHA and cleanliness were confirmed before
each submission, launch and harvest.

The owner approved the three self-tests and one CPU job of at most 25 minutes for one inspect
and one edit. The run used a disposable repository, remote and workspace, and the same
hold-and-verify guard. The cluster had Grok 1.0.122 (6601fc1d2a9d).

| check | evidence |
|---|---|
| Personal defaults | `ae init` copied `AE_WORKER_PROVIDER`, `AE_GROK_WORKER_AUTH_FILE` and `AE_GROK_WORKER_BIN=auto` from `~/.config/ae/defaults.sh` into the new workspace. |
| Read-only check | Before setup, `ae doctor` reported the build as not saved yet and created nothing. |
| Save at setup | `ae setup` saved a copy with mode 0500 in a 0700 directory. The copy was identical to the installed build. A second `ae setup` reused it. |
| Readiness | `ae doctor` on the CPU standby named the saved build and reported `grok worker: ready`. |
| Inspect | `ae launch` without `--provider` started Grok from the saved build. The turn completed and passed the verifier. The manifest held the path of the saved build. |
| Save at launch | With the copy deleted, `ae launch` saved it again on the standby. |
| Edit | Grok fixed two modules. The verifier, `ae checkpoint` and `ae accept --expected-head` succeeded, and the commit changed exactly those two files. No worker process remained. |
| Shipped code | The seven Grok worker files matched the tested commit. |
| Update of the installed build | In a private home on the standby, the saved copy stayed in use after the installed build changed to an unknown version. Without a copy, that version was refused. |
| Self-tests | `ae-smoke`, `ae-smoke-dep` and `ae-smoke-gen` met their pass criteria, each with its matching job. |
| Key | The real key appeared in none of 483 fixture and evidence files. |

No check failed. The Claude worker and the Grok 5 worker stay as recorded above. Peak use was
one GPU and two CPU jobs. All four jobs reached terminal accounting. The remote fixture root
was removed, and the saved Grok build stays on the cluster.

## 2027-01-01 Long-lived Claude worker token

Tested commits: `6ffd97ef294c85e353c0d9e1af59c51929800bcc` and
`46755596ef321fb30d8f87a0299710cc9fee3dfa`. The second changes only the resume path of
`bin/ae-codex` on the laptop. The code that runs on compute is identical in both. This section
supersedes the blocked Claude worker above. Every check ran from a clean private clone, and the
SHA and cleanliness were confirmed before each submission, launch and harvest.

The owner approved the three self-tests and a Claude worker run on a short CPU job. The run used
disposable repositories, remotes and workspaces, and the same hold-and-verify guard. The cluster
had Claude Code 2.1.358. The credential was a token from `claude setup-token` of a Team plan.

| check | evidence |
|---|---|
| Personal defaults | `ae init` copied `AE_CLAUDE_WORKER_AUTH_FILE` into the new workspace. `AE_WORKER_PROVIDER` stayed `grok`. |
| Edit | `ae launch --provider claude` on a CPU standby read a marker and fixed two modules without a shell. The verifier, `ae checkpoint` and `ae accept --expected-head` succeeded, and the commit changed exactly those two files. The manifest held the configured token file. |
| Scope | Claude Code started with `Read`, `Glob`, `Grep`, `Edit` and `Write`, no MCP server and no API key. |
| Confinement | With the shipped worker code in inspect mode, a read inside the tree worked. Three reads, one search and one listing outside the tree were refused, including beside the token. The planted marker did not appear. |
| Rejected token | A made-up token of the same form ended in `failed`: "Anthropic rejected the Claude worker token". No worker process remained. |
| Shipped code | The four worker files matched the tested commit. |
| Self-tests | `ae-smoke`, `ae-smoke-dep` and `ae-smoke-gen` met their pass criteria on both commits, each with its matching job. |
| Credentials | Neither the token nor the Grok key appeared in any of 846 fixture and evidence files. |

No check failed. Slurm preempted the first standby before the rejected-token check started, so
that check ran on a second standby with `4675559`. The self-tests ran again on that commit. The
edit and confinement checks ran on `6ffd97e`. Peak use was one GPU and two CPU jobs. All eight
jobs and two development jobs reached terminal accounting. The remote fixture root was removed.
