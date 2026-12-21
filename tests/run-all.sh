#!/usr/bin/env bash
# Run every offline test suite. Needs no cluster and no network. Run: bash tests/run-all.sh
# The Babel integration test (tests/test-babel-integration.sh) submits real jobs; run it on its own.
# tests/check-offline-phase.sh is a phase guard, not a suite: run it on its own.
set -uo pipefail
export PYTHONDONTWRITEBYTECODE=1   # no __pycache__ in the harness
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
rc=0
for t in "bash tests/test-preamble.sh" "bash tests/test-cli.sh" "python3 tests/test_reset_project.py" \
         "python3 tests/test_migrate_workspace.py" "bash tests/test-workspace.sh" "bash tests/test-e2e-local.sh" "bash tests/test-context.sh" \
         "python3 tests/test_platforms.py"; do
    if out=$($t 2>&1); then echo "PASS  $t"; else echo "FAIL  $t"; echo "$out" | grep -E 'FAIL|Error|error' | head -20; rc=1; fi
done
exit $rc
