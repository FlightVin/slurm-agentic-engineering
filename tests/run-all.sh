#!/usr/bin/env bash
# Run every offline test suite. Needs no cluster and no network. Run: bash tests/run-all.sh
# The Babel integration test (tests/test-babel-integration.sh) submits real jobs; run it on its own.
# tests/check-offline-phase.sh is a phase guard, not a suite: run it on its own.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
umask 077
sandbox=$(mktemp -d) || exit 1
trap 'rm -rf -- "$sandbox"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
mkdir "$sandbox/home" "$sandbox/tmp" "$sandbox/bin" || exit 1
cat >"$sandbox/bin/unexpected" <<'EOF'
#!/bin/sh
printf '%s\n' "${0##*/}" >> "$AE_TEST_OFFLINE_ATTEMPTS"
exit 125
EOF
chmod u+x "$sandbox/bin/unexpected" || exit 1
for tool in ssh scp sftp rsync salloc sattach sbatch scancel scontrol sacct squeue sinfo sacctmgr srun \
            sstat sprio sreport codex claude agy grok curl wget; do
    ln -s unexpected "$sandbox/bin/$tool" || exit 1
done
rc=0
for t in "bash tests/test-preamble.sh" "bash tests/test-cli.sh" "python3 tests/test_reset_project.py" \
         "python3 tests/test_migrate_workspace.py" "bash tests/test-workspace.sh" "bash tests/test-e2e-local.sh" "bash tests/test-context.sh" \
         "python3 tests/test_platforms.py" "python3 tests/test_worker_runner.py" "python3 tests/test_worker_provider.py" \
         "python3 tests/test_worker_workflow.py" "python3 tests/test_watch_delivery.py" \
         "python3 tests/test_topup_recovery.py" "python3 tests/test_standby_pool.py" "python3 tests/test_babel_guard.py"; do
    if out=$(env -i PATH="$sandbox/bin:$PATH" HOME="$sandbox/home" TMPDIR="$sandbox/tmp" \
             USER=ae-test LOGNAME=ae-test LANG="${LANG:-C}" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
             GIT_AUTHOR_NAME="AE Test" GIT_AUTHOR_EMAIL=ae-test@example.invalid \
             GIT_COMMITTER_NAME="AE Test" GIT_COMMITTER_EMAIL=ae-test@example.invalid \
             GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file AE_TEST_OFFLINE_ATTEMPTS="$sandbox/attempts" $t 2>&1); then
        echo "PASS  $t"
        printf '%s\n' "$out" | grep -Ei '^test_.* \.\.\. skipped|^OK \(skipped=' || true
    else
        echo "FAIL  $t"
        printf '%s\n' "$out" | grep -E 'FAIL|Error|error' | head -20
        rc=1
    fi
done
if [ -s "$sandbox/attempts" ]; then
    echo "FAIL  offline suites attempted to call an unmocked command" >&2
    sort -u "$sandbox/attempts" >&2
    rc=1
fi
exit "$rc"
