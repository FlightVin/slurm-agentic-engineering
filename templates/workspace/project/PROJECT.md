# PROJECT — <project name>

<!-- The research contract. Each session reads it from the top down to "## Amendments"
     (ae bootstrap gives the line range). Keep that part short (aim for 30–80 lines; bootstrap
     warns above 150).
     The owner's original specifications stay verbatim in project/owner/ (ae init --spec); link
     them here. Longer specifications you write go in project/<topic>.md; link them here.
     Owner amendments go at the end, in order: verbatim, dated, never rewritten
     (procedures/memory.md, "Owner amendments"). -->

Original specification: <project/owner/<file>, or "none">

## Objective
<!-- The question this project answers, in two or three sentences. -->
<objective>

## Success criteria
<!-- What must be true for the project to be done. Concrete and checkable. -->
- <criterion>

## Hypotheses
- H1: <hypothesis>

## Constraints
<!-- Compute/time budget, deadlines, what must not change, data-use rules (e.g. which split may
     drive selection decisions). -->
- <constraint>

## Required artifacts
<!-- Final deliverables and where they live. Paths are relative to this workspace. -->
- Primary research report -> reports/report.md
- <artifact> -> <path, e.g. artifacts/figures/...>

## How a run executes
<!-- Entry points, environment, the command an experiment's phases call. -->
- Environment: <how to activate on Babel, e.g. a conda env under /data/user_data/$USER/envs/>
- Training / evaluation entry point: <command>

## Data and paths
<!-- Where datasets and checkpoints live on COMPUTE storage. Anything a later experiment consumes
     goes here, never in $AE_RESULTS. On Babel: /data/user_data/$USER (500 GB, compute nodes
     only); /data/hf_cache and /data/datasets are shared read-mostly caches. -->
- PROJ_DATA: /data/user_data/$USER/<project>

## What a finished experiment must emit
<!-- The small distillate written to $AE_RESULTS (harvested; stays under AE_HARVEST_MAX_KB). -->
- <file>: <contents>

## Writing standard
All prose follows agent.md section 10 (full text: procedures/writing.md); reports follow
procedures/reporting.md.
Owner additions for this project: <none>

## Active owner requirements
<!-- Every owner requirement in force, one line each, with the amendment it comes from. It is a
     derived pointer: the amendments below are the source. After each new amendment, update it
     and replace the line below with the one `ae bootstrap --index-stamp` prints
     (procedures/memory.md). Delete the line of a superseded requirement.
     - R1 [A1, NON-NEGOTIABLE]: <requirement, with its numbers and exceptions> -->
Indexed through amendment: none

## Amendments
<!-- One per owner instruction, appended in order. Never edit, reorder or delete one.
     ## Amendment A1 (owner, <YYYY-MM-DD HH:MM> <timezone>) — <title>
     <text, verbatim; or "Summary:" and every requirement, number and condition>
     Supersedes: <amendment and item, if any> -->
