# Tinkers

Read this before preparing a brief or running `ae tinker`, `ae launch`, `ae report`,
`ae worker-stop`, `ae checkpoint`, or `ae accept`.

A scoped Tinker works on one investigation inside a running workspace standby.
Select Codex or Claude Code, or Grok.
The laptop keeps its Git credentials and publishes the verified changes for
review. The study owner retains approval over research operations and
acceptance.

## Prepare the investigation

1. Run `ae investigate <id> <question>`. It creates the investigation ref from
   `AE_BRANCH` if the ref is absent. An existing ref keeps its head.
2. Write `artifacts/inv/<id>/brief.md` from the template. Specify the objective,
   permitted scope, an explicit **Do NOT** section, observable success criterion
   and report format.
3. Add `artifacts/inv/<id>/worker.json`. For example:

   ```json
   {
     "mode": "edit",
     "read": ["src/model.py", "tests/verify_model.py"],
     "write": ["src/model.py"],
     "verify": "tests/verify_model.py",
     "timeout_seconds": 300
   }
   ```

   `read` specifies files or directory prefixes. Use `.` only if the task needs
   the whole eligible tree. `write` lists exact paths, including new files or
   deletions. Use `"mode": "inspect"` and `"write": []` for an inspection.
   The Git-pinned Python verifier must be in the read scope and outside the
   write scope. It receives the exact provider report on stdin. Assert the
   relevant observations or code behavior and return a nonzero exit on failure.
   Keep verification under one minute. Stage GPUs and large tests as ordinary
   experiments.
4. In the workspace config, set `AE_CODEX_WORKER_AUTH_FILE` or
   `AE_CLAUDE_WORKER_AUTH_FILE` to the private absolute file path on compute.
   `AE_WORKER_AUTH_FILE` is a common fallback. The scoped worker mounts only
   that file into its provider namespace. Use dedicated provider credentials
   when available. Avoid placing credentials in the repository or brief.
   For Claude, see "Claude credentials" below.
   For Grok, follow "Grok workers" below. `ae init` may have set these values already
   (`docs/REFERENCE.md`, "Personal defaults").

## Launch and verify

- Start or reuse a workspace standby as described in [Slurm operations](slurm.md).
  Launch with `ae launch <id> --provider codex --gen`, with `--provider claude`,
  with `--provider grok`, or with `--jobid <J>` to choose an already running
  workspace standby.
  `AE_WORKER_PROVIDER` sets the default. `--topup` explicitly authorizes filling
  the selected standby tier. A workspace with no configured provider requires
  an explicit selection.
- `ae report <id>` shows the attempt ID, allocation, startup and terminal state,
  and bounded evidence. A provider needs to report structured startup before
  launch acknowledges it. A complete attempt also passes the independent verifier.
- If transport fails during launch, read the report first. A second launch cannot
  replace an active attempt. Reporting reconciles a lost supervisor to
  `interrupted`. An unclaimed dispatch has a short startup grace before it can
  be recovered. Use `ae worker-stop <id> --attempt <ID>` for a
  cooperative stop. Use `ae launch <id> --provider <provider> --retry` after
  inspecting a failed or interrupted attempt. Retries take a fresh snapshot of
  the investigation ref. The earlier private attempt directory retains its
  worktree and logs for operator inspection. Source paths are under
  `$AE_REMOTE_ROOT/worker-v2/<id>/<attempt>/`.
  Use the exact attempt for stop commands. Avoid a `pkill -f` pattern shared by
  multiple investigations or the command that stops them.
- For a completed edit, run `ae checkpoint <id> --attempt <ID>`. It checks the
  verified paths and pushes an ordinary fast-forward to the pinned investigation
  destination. A dropped reply can be reconciled by running the same command.
  The local checkpoint ref retains the commit if the remote moved or SSH failed.
  Inspect the exact remote ref before resuming publication. Use a new investigation
  if the base or destination must change.
- Review the verifier output and `git diff --stat <base> <published SHA>` before
  reading the full diff. If a check was skipped, do not assume success.
  Run `ae accept <id> --expected-head <SHA>` to squash-merge that SHA. Record the
  verification and acceptance in CHECKLIST. An inspect attempt publishes no Git
  commit.

## Runtime boundary

Scoped workers require Linux bubblewrap and supported provider CLIs. Each attempt
gets a private snapshot without Git metadata, research workspaces, nested platform
instructions, project hooks or credentials. Codex commands run with a named
filesystem and network policy. Claude exposes scoped file tools. Grok runs in a
namespace without network and reaches its API through a relay. The verifier
gets a read-only tree, minimal device mounts and a separate network namespace.
The Codex and Claude clients need their service connection. Site-managed system
policy still applies to them. The worker and broker share the owner's Unix UID outside
their process namespaces. A process already running under that UID has the
owner's filesystem authority. See the [qualification record](../docs/LIVE-COMPATIBILITY-VALIDATION.md)
for the tested clients, any remaining gates and availability.

## Claude credentials

The worker recognizes three kinds of file in `AE_CLAUDE_WORKER_AUTH_FILE`. The first match applies.

| file | credential |
|---|---|
| name ends in `.json` | normal Claude login, such as `~/.claude/.credentials.json` |
| one token that starts with `sk-ant-oat` | long-lived token from `claude setup-token` (Claude subscription) |
| any other content | Anthropic API key |

Prefer the long-lived token for a subscription. It lasts one year. The worker gets a read-only
copy of a normal login and cannot renew it, so that login stops working after some hours.

To set up a long-lived token, the owner does this once:

1. Run `claude setup-token` and approve access in the browser.
2. Put the token alone on one line in a file on compute, outside every repository.
   Do not end the file name in `.json`. Make the file private (mode 0600).
3. Set `AE_CLAUDE_WORKER_AUTH_FILE` to its absolute path, in the workspace config or in the
   personal defaults.

Do not export `CLAUDE_CODE_OAUTH_TOKEN` in a shell startup file. The worker ignores it there
and sets it only inside its own namespace.

A failed attempt shows a fixed reason in `ae report`:

| reason mentions | action |
|---|---|
| rejected the Claude worker token | ask the owner to replace the token; it expired, was revoked or is wrong |
| must hold one token | ask the owner to remove other text and line breaks from the file |
| did not accept the worker token | check the Claude Code version and any site policy on compute |
| output held the worker token | stop using Claude workers and tell the owner, who should revoke the token |

## Grok workers

### Set up

1. Put one dedicated xAI API key (`xai-...`) in a file on compute, outside every repository.
   Make the file private (mode 0600). Set `AE_GROK_WORKER_AUTH_FILE` in the workspace config
   to its absolute path. Grok never uses `AE_WORKER_AUTH_FILE`. Do not use `~/.grok/auth.json`
   or a session token.
2. Set `AE_GROK_WORKER_BIN=auto`. `ae setup` then saves a copy of a qualified Grok build on the
   cluster, and every Grok worker uses that copy. The copy keeps working when the installed
   Grok updates itself. To pin your own copy, set its absolute path instead. Without either,
   the worker uses `AE_WORKER_BIN`, then `grok` on the compute `PATH` or in `~/.local/bin`.
3. Optionally set `AE_GROK_WORKER_MODEL` and `AE_GROK_WORKER_EFFORT`. `docs/REFERENCE.md`
   lists the accepted values and explains saved builds. Grok 5 is not supported (D24).
4. Start a standby and run `ae doctor`. Its `grok worker` section must end with `ready`.
   Without a standby the check runs on the login node, which can differ from compute.

The manifest of each attempt records the model and the effort. The relay applies that effort
to every API call. With `auto`, the manifest also records the path of the saved build.

### Write the brief

- Inspect mode mounts the tree read-only and gives read and search tools only. A denied read
  outside the tree does not fail the attempt. A call to another tool, such as a shell, fails it.
- Edit mode adds file writes and a shell. Name the exact test command in the brief. To run
  commands without changing code, use edit mode with one unused write path. An attempt that
  changes nothing cannot be checkpointed.
- Commands see the snapshot and the system tools in `/usr`. They have no network, Slurm,
  conda environment, data mount or GPU, also on a GPU standby. Run GPU work as an experiment.
- Any change outside the write scope fails the attempt, including test output and caches.
  Tell the worker to put scratch files in `/tmp`. The harness turns off Python bytecode and
  the pytest cache.
- Ask for the final report in the last reply. Remove the template's request to write
  `.ae-report.md`, which only the legacy launcher uses. The harness also tells an edit turn to
  write no report file. The report holds all text of the turn. When that exceeds 24 KiB, the
  harness drops the earliest text and marks the gap. A shortened `ae report` keeps the end of
  the report and the verifier output.
- The snapshot also omits `agent.md`, `.cursorrules`, `.envrc`, `.lsp.json`, and
  the `.grok`, `.grok-plugin`, `.claude-plugin` and `.cursor` directories.

### Read the result

`ae report` shows the model, the effort, the number of API calls, whether the API accepted
that effort, and the size of the event stream. A failed, stopped or timed-out attempt shows a
fixed reason. The harness never shows raw API error text.

| reason mentions | action |
|---|---|
| rejected the Grok worker API key | ask the owner to replace the key |
| no credits left | ask the owner to check the xAI team's credits and spending limit |
| no access to this model | choose another accepted model |
| rate limit, server error, could not reach | retry later, after the `Retry-After` seconds if shown |
| context window | narrow the read scope or split the task |
| API budget, stream, tree, memory or process limit | split the task or fix the command that used it |
| time limit | raise `timeout_seconds` or split the task |
| relay stopped | check the standby, then retry |
| outside its write scope | add the path to `write` or correct the brief |

If `ae launch` stops with "no saved Grok build", ask the owner for a qualified build.

`events.jsonl` in the attempt directory is a digest of at most 2 MiB: the start and the end of
the turn, tool calls with clipped input and output, and totals. Treat it as the worker's own
account. Only the verifier result is independent.

### Qualify a build

Only Grok builds in `GROK_VERSIONS` (`lib/worker/provider.py`) run. Another
build stops with "Grok version has not passed the worker canary test".

1. Get approval for a live check (`procedures/harness.md`, "Live qualification").
2. Copy `lib/worker/` and `tests/integration/grok_canary.py` to the cluster, in the same layout.
3. In a CPU allocation with at least 4 GB of memory, run
   `python3 -E -s -B tests/integration/grok_canary.py --grok /absolute/path/to/grok`.
   It needs no key and takes a few minutes.
4. When every check passes, the last line is the entry for `GROK_VERSIONS`. A person adds it
   as a harness change. Never add an entry for a build that failed a check.
   Add a new model or effort to `DEFAULT_CHOICES` in `scripts/reset_project.py` as well.

## Legacy Claude workspaces

An existing explicit `AE_AGENT_CMD` keeps the attended legacy Claude workflow.
It inherits that account's provider settings and its historical Git permissions.
The legacy allowlist matches the FIRST word of shell commands. Keep its tests
within the configured permissions.
Inspect its worktree and verify its head before acceptance. The harness preserves
local edits and local-only commits on relaunch. Reconcile a shifted branch
before launching again. Standby shutdown does not stage, commit or push legacy
worktrees. Move unattended work to the scoped workflow.
