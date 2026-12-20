# Harvesting results

Read this when jobs have finished and before you run `ae harvest`, when `ae harvest` exits 1,
and before you record a never-started job or acknowledge a failure.

## What `ae harvest [expid]` does

For each experiment whose latest job Slurm reports as finished and that is not harvested yet:
- copies `$AE_RESULTS` into `artifacts/results/<expid>/` and appends one line to
  `logs/FINDINGS.md` (date, expid, Slurm state, commit, job id, result path);
- saves a bounded log tail (`tail.log`: 40 lines, each cut at 1000 bytes, 16 KB in all, with a
  marker when cut) and the generated job script (`job.sh`), so the folder fully describes what produced it;
- writes the marker `.harvested` (code id, recipe hash, job id). A resubmission with the same
  code and recipe is harvested again; the previous harvest moves to
  `artifacts/results/<expid>/.prev-<oldjob>-<time>/`.

It marks nothing it could not read or copy. It copies into a staging folder first and touches the
previous harvest only after the copy is verified. It exits 1 when a finished job could not be
harvested, or when Slurm accounting cannot be read. The harvest is capped at `AE_HARVEST_MAX_KB`
per experiment (default 20 MB). Checkpoints and datasets never come home.

A resubmission with the same code and recipe writes to the same `$AE_RESULTS` directory on the
cluster, so phases whose done-check already passes are skipped. To recompute them, change the
recipe (a new `expsha`) or remove the old outputs first.

## When it exits 1

Read what it says; do not just rerun it.
- A network or Slurm failure ("cannot read ...", "copy ... failed"): run it again.
- "Slurm accounting does not list job N" right after a job ends: wait a minute and retry. If it
  persists, check `ae slurm sacct -j N`.
- The size cap: rerunning does not help. Fix the job to emit a smaller summary. Raise
  `AE_HARVEST_MAX_KB` only on the owner's instruction.
- "no usable jobid": `procedures/troubleshooting.md`, "BADLEDGER".
- "did not run its script here": the job preamble records each job that runs in `.ae-jobs` in
  its results directory. This message means the latest job of the experiment is not in that
  record, or has no results directory. Harvest copies nothing for it, because the shared results
  directory (same code and recipe) holds only other jobs' results. Find out why
  (`ae slurm sacct -j <job>`, `ae logs <expid>`): cancelled while pending, a boot failure, a full
  `/home`. Then decide: resubmit, or record it with `ae harvest <expid> --never-ran` (nothing is
  copied; `artifacts/results/<expid>/` keeps what it holds; FINDINGS gets a `never-ran` line; the
  marker gains `nostart=<job>`).
- "could not move the previous harvest aside": fix the permissions it names, then run it again.

## Failures need a decision, not only a harvest

A failed job's evidence comes home like a success's. Harvesting it does not resolve it:
`ae status --brief` keeps listing it under "failures needing attention" until you decide.
1. Read its evidence (`ae logs <expid>`, the harvested `tail.log`, `ae slurm sacct -j <job>`).
2. Find the cause (`procedures/troubleshooting.md`) and record it in FINDINGS: a failed
   experiment is evidence too.
3. Then either resubmit (a new job, which status tracks), or acknowledge it:
   `ae ack <expid>... -m "<why no further action is needed>"`. It refuses a job that is not
   harvested or not failed. It appends an `acknowledged failure` line with your reason to
   FINDINGS and `ack=<job>` to the marker. `--never-ran` also counts as a decision.

   One reason covers failures of one kind only: `ae ack` refuses jobs that ended in different
   states. Cite the FINDINGS entry with the cause in the reason.

A deliberate `ae cancel` also leaves a CANCELLED job to acknowledge: acknowledge it with the reason.

After a successful harvest, evaluate the results: `procedures/evaluation.md`.
