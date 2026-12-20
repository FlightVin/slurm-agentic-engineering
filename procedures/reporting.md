# Research reports

Read this before you write or update `reports/report.md`, and before you report results to the
owner. The writing standard applies (agent.md section 10).

`reports/report.md` is the primary research report of the workspace. `ae init` creates it from
`templates/workspace/reports/report.md`. Keep it current: update it when a durable finding
enters `logs/FINDINGS.md`, at each milestone, and before you report to the owner. Audit it before
you call it final (`procedures/auditing.md`).

Write it as an authoritative briefing for an ML researcher who wants to understand, evaluate and
build on the work. Aim for a 5–10 minute read (about 1,500–2,500 words, plus figures). The rules
apply to literature investigations and to original experimental research alike.

1. **Establish the research landscape.** State the problem and why it matters, the prior
   approaches and their limits, and the insight that motivates the work.
2. **Read the primary sources in full.** For published work, read the complete paper, with the
   relevant appendices. Examine the official implementation, the project page, technical reports
   and every other primary source that materially bears on the claims.
3. **Explain the central contribution precisely.** Give enough detail that the reader can
   rebuild the reasoning and understand the implementation. Use mathematics, implementation
   details and concrete examples where they help.
4. **Show the evidence.** Embed informative figures, diagrams and results from the original
   sources or from `artifacts/`. Under each one, say what it shows and what the reader must
   notice.
5. **Quantify against meaningful baselines.** Give numbers with units, denominators and
   uncertainty. Name the experiments and ablations that support each claim.
6. **Separate evidence from opinion.** Mark each claim as evidence (measured or published, with
   its source), hypothesis (not yet tested) or interpretation (your own reading of the evidence).
7. **Examine the weak points:** assumptions, limitations, failure modes, the implementation
   choices that affect generalization, and every dropped control or ablation that bears on a claim.
8. **Conclude** with the essential findings, the intuitions that transfer, and promising research
   directions. Give each direction a rationale and a concrete experiment.
9. **Cite inline.** Cite primary sources where you use them. Cite an original experiment by its
   expid, Slurm job ID, commit and `artifacts/results/<expid>/` path.

Put explanatory depth, independent judgement and scientific accuracy before exhaustive
coverage. Keep supporting material out of the main report, and link it: figures in
`artifacts/figures/`, long derivations, tables and investigation notes in `artifacts/<topic>/`,
secondary reports in `reports/`.
