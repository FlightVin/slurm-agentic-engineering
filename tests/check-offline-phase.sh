#!/usr/bin/env bash
# Offline-phase guard (not part of tests/run-all.sh): prove that the Slurm engine, the files it
# reads, and the existing Claude Code permission settings are byte- and mode-identical to a base
# revision, so that no change since then needs cluster revalidation.
# Run: bash tests/check-offline-phase.sh [<base revision>]   (default 58e81aa, the audited revision)
# Exit 0: unchanged. Exit 1: a guarded path changed, or an untracked file appeared under one.
# Exit 2: the base revision is unknown. Reads git only; writes nothing.
set -uo pipefail
H="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="${1:-58e81aa}"
git -C "$H" cat-file -e "$BASE^{commit}" 2>/dev/null || { echo "check-offline-phase: unknown revision $BASE" >&2; exit 2; }

# The owner's read-only list, plus the files that protected code reads or copies to the cluster
# (templates/workspace, templates/previous, templates/inv.md, templates/CLAUDE.md,
# scripts/reset_project.py), the offline mocks, and the Claude Code permission settings.
GUARDED=(bin lib config.example.sh templates/exp.sh selftest tests/test-babel-integration.sh
         tests/integration templates/workspace templates/previous templates/inv.md
         templates/CLAUDE.md scripts/reset_project.py examples tests/mock
         .claude/settings.json templates/host-settings.local.json)

# Content and mode of tracked files: the working tree (staged or not) against the base.
changed=$(git -C "$H" diff --name-status "$BASE" -- "${GUARDED[@]}")
# Mode changes that the working tree holds but git ignores (core.fileMode=false).
modes=$(cd "$H" && git ls-tree -r "$BASE" -- "${GUARDED[@]}" | while read -r mode _ _ path; do
    want=$([ "$mode" = 100755 ] && echo x || echo -); have=$([ -x "$path" ] && echo x || echo -)
    [ "$want" = "$have" ] || echo "mode $path (base $mode)"; done)
untracked=$(git -C "$H" ls-files --others --exclude-standard -- "${GUARDED[@]}")

if [ -z "$changed$modes$untracked" ]; then
    echo "check-offline-phase: OK: ${#GUARDED[@]} guarded paths unchanged since $BASE"
    exit 0
fi
echo "check-offline-phase: CHANGED since $BASE (these changes need cluster revalidation):"
[ -z "$changed" ] || sed 's/^/  /' <<<"$changed"
[ -z "$modes" ] || sed 's/^/  /' <<<"$modes"
[ -z "$untracked" ] || sed 's/^/  untracked /' <<<"$untracked"
exit 1
