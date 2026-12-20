# Scientific evaluation of results

Read this when results arrive, before you accept a claim, before you update FINDINGS, STATE or
the report with a conclusion, and before you mark a research task complete.

## Validate before you interpret

1. Check that the run is the run you meant: the expid, job ID, commit and recipe hash in the
   ledger and in `artifacts/results/<expid>/job.sh`; the configuration it actually used; the
   data split.
2. Check that the run is complete: every expected artifact exists, the counts are right, no
   phase was silently skipped, and the job's final state is COMPLETED.
3. Check the numbers for sanity: ranges, units, denominators, seeds, and a sample recomputed
   independently of the project code when a claim depends on it.
4. Compare against the baseline and the controls planned with the experiment. A result without
   its comparison is not evidence for a claim.

## Interpret with discipline

Apply agent.md section 5 to every result. In addition:
- Investigate surprises; never average them away or rerun until the plot looks cleaner.
- Give uncertainty (seeds, standard error) with every comparison.
- A negative result, a failed experiment and an invalidated run are evidence. Record them in
  FINDINGS with their analysis; never delete or hide them.
- An anomalous run is resolved (explained, with evidence) or recorded as unresolved, with what
  would resolve it.

## Record

- FINDINGS: one dated entry per durable conclusion, with an id (`F<n>`), the evidence (result
  paths, numbers, uncertainty) and how it was verified. Correct an entry only by appending a
  dated CORRECTION.
- STATE: the new scientific understanding, in its compact form.
- CHECKLIST: completed items marked, new work added, the next open question concrete.
- The report: `procedures/reporting.md`.

## Completion

A research task is complete only when every item of agent.md section 9 holds. Before a final
report, audit the claims (`procedures/auditing.md`).
