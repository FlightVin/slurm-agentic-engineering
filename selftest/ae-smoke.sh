#!/usr/bin/env bash
#EXP gpus=0 cpus=1 time=00:10:00
# HYPOTHESIS: none -- harness self-test (parent). Verifies commit pinning (the checked-out HEAD
# equals $AE_SHA), CPU-QOS routing (gpus=0), phase skipping on re-entry, and leaves a marker on
# a PROJECT-style path for ae-smoke-dep. Costs seconds of CPU.
export SMOKE_DIR="$AE_ROOT/selftest"
# Results are keyed by code id and recipe, which neither a research-only commit nor a harness
# change alters: every phase is keyed by this job (a requeue of the same job skips it, a new job
# reruns it), and the marker for ae-smoke-dep names the parent job that wrote it.

phase pin "grep -qs '\"job\": \"$SLURM_JOB_ID\"' $AE_RESULTS/pin.json" '
    head=$(git rev-parse HEAD)
    [ "$head" = "$AE_SHA" ] || { echo "PIN MISMATCH: worktree $head != pinned $AE_SHA"; exit 1; }
    [ -n "$(ls -A | grep -vx .git | head -1)" ] || { echo "EMPTY WORKTREE: no checked-out files at $AE_SHA"; exit 1; }
    printf "{\"sha\": \"%s\", \"pinned\": true, \"qos\": \"%s\", \"partition\": \"%s\", \"job\": \"%s\"}\n" \
        "$head" "${SLURM_JOB_QOS:-?}" "${SLURM_JOB_PARTITION:-?}" "$SLURM_JOB_ID" > "$AE_RESULTS/pin.json"
'
phase skipcheck "grep -qs 'job $SLURM_JOB_ID' $AE_RESULTS/skip.txt" '
    echo "job $SLURM_JOB_ID: phase pin was skippable on re-entry: $(test -s $AE_RESULTS/pin.json && echo yes)" > "$AE_RESULTS/skip.txt"
'
phase marker "test -s $SMOKE_DIR/$SLURM_JOB_ID.parent" '
    mkdir -p "$SMOKE_DIR"
    date -u +%s > "$SMOKE_DIR/$SLURM_JOB_ID.parent"
'
