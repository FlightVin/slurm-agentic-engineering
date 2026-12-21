# Migration, legacy notes and reset

Read this when `ae bootstrap` reports LEGACY or MIGRATED, when it prints a `note:` line, or when
the owner asks you to migrate or reset a workspace. Run the scripts below only with the owner's
approval. No settings file pre-approves them; do not rely on your platform to prompt. Ask the
owner yourself.

## The `note:` lines of `ae bootstrap` and `ae paths`

Each note adds one step; then go on with the condition.
- "the legacy workspace in <dir> was migrated into <workspace>": remind the owner, at most once
  per session, to delete the legacy entries that the note names, once the workspace is committed.
- "<dir> holds a legacy workspace": the owner has a study from before research workspaces. If
  the owner refers to that study (resume it, migrate it), propose the migration below and run
  it only with their approval. Otherwise mention it once.
- "research files in the harness directory": tell the owner which files. Move them into the
  workspace only with their approval.

## Migrate a legacy workspace (condition LEGACY)

Before research workspaces, the state lived at the top of `slurm-agentic-engineering/` (or of
`AE_HOME`): `config.sh`, `PROJECT.md`, `cluster/`, `state/`, `exp/`, `inv/`, `results/`, `log/`.
`ae` no longer reads it there; it names the migration when it finds it. A migration cannot run
in place: the destination is a workspace path that the owner names (it may be empty folders that
the owner made).

1. Let running jobs finish, or keep them: the migrated config keeps its `AE_REMOTE_ROOT`, tinker
   prefix and standby names, so `ae status` and `ae harvest` still find them.
2. Dry run, then copy. The script copies and verifies every file byte for byte, and never
   changes or deletes the source. It refuses, and writes nothing, on any conflict.
   ```bash
   python3 slurm-agentic-engineering/scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name>
   python3 slurm-agentic-engineering/scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name> --apply
   ```
   It writes the workspace marker last. If it was interrupted (bootstrap then reports INVALID for
   the destination), rerun the same `--apply` command: it completes only its own files and
   refuses anything else. Never delete or move the partial copy yourself.
   The full map:

   | legacy | workspace |
   |---|---|
   | `config.sh`, `PROJECT.md`, `cluster/` | `project/config.sh`, `project/PROJECT.md`, `project/cluster/` |
   | `context/` | `project/context/` |
   | `state/` (with `LEDGER.jsonl`), `log/`, `.ae-watch-wm` | `logs/` |
   | `exp/`, `inv/`, `results/` | `artifacts/exp/`, `artifacts/inv/`, `artifacts/results/` |
   | `reports/`, `.reset-backups/` | `reports/`, `.reset-backups/` |

   The script lists every other entry as "not migrated" (copy what you need, for example into
   `artifacts/<name>/`). It also writes `.ae-migrated` (source, date and the copied entries) in
   the workspace, so `ae paths` can tell that the legacy state was migrated. A file name that
   exists in both `state/` and `log/` is refused; rename one of them first. If `AE_HOME` was the
   host repository root, use `--from .`: the destination may lie inside the legacy directory.
   There, an entry is migrated only when it holds ae's own files (`config.sh`, `state/`, recipes
   with `#EXP` lines, harvest markers, tinker briefs, `cluster/CARD.md`, monthly logs, a
   `PROJECT.md` that starts with `# PROJECT`); other entries, tracked or not, are project content
   and stay. Finder `.DS_Store` files are never copied. A `WARNING` line names ledger
   experiments whose recipe stays behind: copy those yourself.
3. Run `ae init --no-claude-md` (it adds missing documents such as `reports/report.md`; it never
   overwrites), then `ae status`. Check that every experiment shows its usual state. After the
   upgrade, runs are keyed by a code id instead of the short sha. A legacy experiment that you
   resubmit at the same commit therefore gets a new worktree and runs its phases once more; its
   earlier results and harvests stay as they are.
4. Commit the workspace: `git -C <host repo> add -- research/<name>` and
   `git -C <host repo> commit -m "research(<name>): migrate" -- research/<name>`. Only then may
   the owner delete the legacy entries that the script listed in its step 4 from the old
   directory (only the entries it copied; `.ae-migrated` records them, and the `ae paths` note
   repeats them). Never delete the harness. Old `FINDINGS.md` lines keep their legacy result
   paths as history.

## After a migration (condition MIGRATED)

The report is absent. Run `ae init --no-claude-md` (it only adds what is missing, for example
`reports/report.md` and the workspace `.gitignore`), then fill `reports/report.md` from FINDINGS
and STATE (`procedures/reporting.md`). A migrated PROJECT.md has no "Active owner requirements"
index: `ae bootstrap` then tells you to read every amendment. Add the index
(`procedures/memory.md`, "Owner amendments") so later sessions read less.

## Reset a workspace

Use this only on the owner's request. To start a new study, create a new workspace instead: it
keeps the old one intact. The reset needs an existing workspace (a typo never creates one) and
writes nothing when a check fails. It restores the documents (`project/PROJECT.md`,
`project/cluster/{CARD,BABEL}.md`, `logs/{STATE,CHECKLIST,FINDINGS,DECISIONS,IMPLEMENTATION-LOG}.md`,
`reports/report.md`) to the templates. It changes nothing else: not code, git,
`logs/LEDGER.jsonl`, monthly logs, `artifacts/`, `handover/`, `project/owner/`, other
workspaces, or an existing `project/config.sh`.
```bash
python3 slurm-agentic-engineering/scripts/reset_project.py --target . --workspace research/<name> --no-claude-md           # dry run
python3 slurm-agentic-engineering/scripts/reset_project.py --target . --workspace research/<name> --no-claude-md --apply   # backs up, then resets
```
Backups go to `<workspace>/.reset-backups/<UTC stamp>/`. A second run does nothing. The reset
also restores `logs/IMPLEMENTATION-LOG.md`, so its "first run complete" line goes. With an empty
ledger, `ae paths` then reports `first run: not recorded` (except in a migrated workspace, which
always reports `complete`), and the first run starts again. With submissions in the ledger it
still reports `complete`, and `ae bootstrap` reports RESET with the documents to rebuild
(`procedures/first-run.md`, case RESET).
The script only reads git. Without `--no-claude-md` it also creates a project-root `CLAUDE.md`
when there is none; that new file makes the tree dirty for `ae submit` until it is committed.
