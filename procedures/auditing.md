# Auditing claims

Read this when an audit is due: after a milestone, on the owner's schedule (for example a deep
self-audit every 12 hours), and always before a final report.

Treat STATE, CHECKLIST, the ledger, the report and your own memory as claims, not evidence. In an
audit:

1. Reread every amendment and every file in `project/owner/` verbatim. Check that each index line
   keeps its amendment's full meaning (numbers, conditions, exceptions), and that every amendment
   is indexed or superseded; record each loss of meaning as a finding and fix the index.
2. Verify each requirement (every owner requirement, from its amendment's text, and every success
   criterion) against ground truth: Slurm, files on disk (on compute storage, through a compute
   node), git, command output. Label each finding verified, claimed or unknown.
3. Recompute a sample of the reported numbers independently of the project code.
4. Check every denominator, label, status, link and ledger row.
5. Fix what is wrong in this order: correctness → critical path → missing evaluations →
   tracking. Re-verify each fix.
6. Write the audit to a dated file, `artifacts/audits/<YYYY-MM-DD>-<topic>.md`. Count audit rows
   with a script, not by hand.

`examples/audits/` shows the format. Record what the audit changed in FINDINGS (CORRECTION
entries), STATE and CHECKLIST.
