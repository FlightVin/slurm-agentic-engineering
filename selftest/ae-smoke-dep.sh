#!/usr/bin/env bash
#EXP gpus=0 cpus=1 time=00:10:00 after=ae-smoke
# HYPOTHESIS: none -- harness self-test (child). Submitted with --after ae-smoke (afterany), it
# re-checks its own precondition -- the parent's marker on the shared path -- because afterany
# does not mean the parent succeeded. Expect artifacts/results/ae-smoke-dep/chain.json with
# "ran_after_parent": true after `ae harvest`.
export SMOKE_DIR="$AE_ROOT/selftest"

# Keyed by this job (results are shared by every job of the same code and recipe); the parent
# marker must come from the job this one was submitted --after (AE_AFTER_JOBS).
phase chain "grep -qs '\"job\": \"$SLURM_JOB_ID\"' $AE_RESULTS/chain.json" '
    p=""; for a in $AE_AFTER_JOBS; do [ -s "$SMOKE_DIR/$a.parent" ] && { p="$a"; break; }; done
    if [ -n "$p" ]; then
        parent=$(cat "$SMOKE_DIR/$p.parent"); now=$(date -u +%s)
        printf "{\"ran_after_parent\": true, \"parent_job\": \"%s\", \"parent_finished_s_ago\": %s, \"sha\": \"%s\", \"job\": \"%s\"}\n" \
            "$p" "$((now - parent))" "$AE_SHA" "$SLURM_JOB_ID" > "$AE_RESULTS/chain.json"
    else
        echo "PRECONDITION FAILED: no marker from a parent job (${AE_AFTER_JOBS:-none: submit with --after ae-smoke})"; exit 1
    fi
'
