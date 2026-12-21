#!/usr/bin/env bash
# Offline-phase guard (not part of tests/run-all.sh): prove that the Slurm engine, the files it
# reads, and the existing Claude Code permission settings are byte- and mode-identical to a base
# revision, so that no change since then needs cluster revalidation.
# Run: bash tests/check-offline-phase.sh [<base revision>]
# The default base, 58e81aa, is the revision the offline phase started from. Retire this guard
# once the live checks of docs/DEFERRED-CLUSTER-IMPLEMENTATION.md item D1 pass and an engine
# change has been validated on the cluster; until then pass a newer base only with the owner's yes.
# Exit 0: unchanged. Exit 1: a guarded path changed, gained a file, or hides a change from git.
# Exit 2: the base revision is unknown. Reads git and files only; writes nothing.
set -uo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${1:-58e81aa}"
git -C "$H" cat-file -e "$BASE^{commit}" 2>/dev/null || { echo "check-offline-phase: unknown revision $BASE" >&2; exit 2; }

# The engine of procedures/harness.md step 4, the rest of the owner's read-only list
# (tests/test-babel-integration.sh, tests/integration, examples), the offline mocks, and the
# Claude Code permission settings.
GUARDED=(bin lib config.example.sh templates/exp.sh selftest tests/test-babel-integration.sh
         tests/integration templates/workspace templates/previous templates/inv.md
         templates/CLAUDE.md scripts/reset_project.py examples tests/mock
         .claude/settings.json templates/host-settings.local.json)

cd "$H" || exit 2
problems=""
add() { problems="$problems$1"$'\n'; }

# 1. Each file of the base, by content (raw bytes, no filters) and by mode, in the working tree.
while IFS=$'\t' read -r meta path; do
    mode=${meta%% *}; blob=${meta##* }
    if [ ! -f "$path" ] || [ -L "$path" ]; then add "missing or not a file: $path"; continue; fi
    [ "$(git hash-object --no-filters -- "$path")" = "$blob" ] || add "content: $path"
    want=$([ "$mode" = 100755 ] && echo x || echo -); have=$([ -x "$path" ] && echo x || echo -)
    [ "$want" = "$have" ] || add "mode: $path (base $mode)"
done < <(git ls-tree -r "$BASE" -- "${GUARDED[@]}")

# 2. Files under guarded paths that the base does not have: tracked, untracked or git-ignored.
base_list=$(git ls-tree -r --name-only "$BASE" -- "${GUARDED[@]}")
while IFS= read -r path; do
    [ -n "$path" ] || continue
    grep -qxF -- "$path" <<<"$base_list" || add "new file: $path"
done < <(git ls-files --cached --others -- "${GUARDED[@]}" | sort -u)

# 3. Index flags that hide a change from git (skip-worktree, assume-unchanged).
hidden=$(git ls-files -v -- "${GUARDED[@]}" | grep -v '^H ' || true)
[ -z "$hidden" ] || add "index flags hide changes: $(tr '\n' ' ' <<<"$hidden")"

if [ -z "$problems" ]; then
    echo "check-offline-phase: OK: ${#GUARDED[@]} guarded paths unchanged since $BASE"
    [ ! -e .claude/settings.local.json ] || echo "check-offline-phase: note: .claude/settings.local.json exists (local, git-ignored); it adds to the Claude Code permissions"
    exit 0
fi
echo "check-offline-phase: CHANGED since $BASE (these changes need cluster revalidation):"
printf '%s' "$problems" | sed 's/^/  /'
exit 1
