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
   For Grok, follow "Grok workers" below.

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
filesystem and network policy. Claude exposes scoped file tools. The verifier
gets a read-only tree, minimal device mounts and a separate network namespace.
The provider client itself needs its service connection. Site-managed system
policy still applies. The worker and broker share the owner's Unix UID outside
their process namespaces. A process already running under that UID has the
owner's filesystem authority. See the [qualification record](../docs/LIVE-COMPATIBILITY-VALIDATION.md)
for the tested clients, any remaining gates and availability.

## Grok workers

- Set `AE_GROK_WORKER_AUTH_FILE` in the workspace config. It names a private
  absolute file on compute that holds one dedicated xAI API key (`xai-...`).
  Grok never uses `AE_WORKER_AUTH_FILE`. Do not use `~/.grok/auth.json` or a
  session token. A relay reads the key outside the namespace.
- `AE_GROK_WORKER_MODEL` selects `grok-4.7` (default), `grok-4.7-latest` or
  `grok-4.5`. Grok 5 is not supported.
- Put `grok` on the compute `PATH` or in `~/.local/bin`, or set `AE_WORKER_BIN`.
- The worker has file tools only. Put every command or test in the verifier.
- The snapshot also omits `agent.md`, `.cursorrules`, `.envrc`, `.lsp.json`, and
  the `.grok`, `.grok-plugin`, `.claude-plugin` and `.cursor` directories.
- A denied read outside the tree does not fail the attempt. A call to a tool
  that is not allowed, such as a shell, fails it.
- Only Grok builds in `GROK_VERSIONS` (`lib/worker/provider.py`) run. Another
  build stops with "Grok version has not passed the worker canary test". To
  qualify a build, get approval for a live check (`procedures/harness.md`). Run
  `tests/integration/grok_canary.py` in that allocation. Add the build only
  after every check passes.

## Legacy Claude workspaces

An existing explicit `AE_AGENT_CMD` keeps the attended legacy Claude workflow.
It inherits that account's provider settings and its historical Git permissions.
The legacy allowlist matches the FIRST word of shell commands. Keep its tests
within the configured permissions.
Inspect its worktree and verify its head before acceptance. The harness preserves
local edits and local-only commits on relaunch. Reconcile a shifted branch
before launching again. Standby shutdown does not stage, commit or push legacy
worktrees. Move unattended work to the scoped workflow.
