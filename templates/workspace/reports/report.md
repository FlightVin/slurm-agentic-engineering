# <Title: the research question, in plain words>

<!-- The primary research report of this workspace. Rules: agent.md "Research reports" and
     "Writing standard".
     Reader: an ML researcher who wants to understand, evaluate and build on the work.
     Length: a 5–10 minute read (about 1,500–2,500 words, plus figures).
     - Put the main point first. Make each section build on the previous one.
     - Mark each claim as one of:
         [evidence]        a measured or published result, with its source;
         [hypothesis]      a claim that no experiment has tested yet;
         [interpretation]  our own reading of the evidence.
     - Cite primary sources inline: (Author et al., Year, Sec./Fig./Table) with a link.
       Cite our own runs by expid, Slurm job ID, commit and artifacts/results/<expid>/ path.
     - Under each figure, say what it shows and what the reader must notice.
     - Put long derivations, full tables, audits and logs in artifacts/, and link them.
     Delete these comments when you fill in a section. -->

**Status:** <draft | in progress | final> · **Updated:** <YYYY-MM-DD> · **Workspace:** <research/<name>/>

## Summary
<!-- Four to six sentences: the question, the current answer, the strongest evidence,
     and the most important caveat. -->

## Research landscape
<!-- The problem and why it matters. The prior approaches and their limits.
     The insight that motivates this work. -->

## Central contribution
<!-- The idea or method, precise enough that the reader can rebuild the reasoning and the
     implementation: notation, the key equations, the algorithm, and a small worked example.
     Link the official implementation, or our commit. -->

## Evidence
<!-- One subsection per claim. Give the baseline, the size of the effect with units,
     denominators and uncertainty (seeds, standard error), and the experiments and ablations
     that support the claim. -->

### Claim 1: <claim>
- Result: <number vs. baseline, with uncertainty> [evidence] (<source or run>)
- Supporting experiments and ablations: <which ones, and what each rules out>

![<short caption>](<relative path, e.g. ../artifacts/figures/x.png, or URL>)
*What it shows:* <…> *What to notice:* <…>

## Assumptions, limitations and failure modes
<!-- The assumptions the results depend on, where they can fail, and the implementation
     choices that affect generalization. -->

## Conclusions
<!-- The essential findings and the intuitions that transfer to other problems. -->

## Research directions
<!-- Each direction: what it is, why it is promising, and a concrete first experiment
     with the result that would support or refute it. -->
1. **<direction>.** Rationale: <…> First experiment: <…>

## Sources
<!-- Primary sources read in full (paper with appendices, official code, project page,
     technical report), and our runs and artifacts. -->
- <source>
