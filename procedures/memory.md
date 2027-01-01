# Research memory: amendments, compaction, handovers

Read this when an owner instruction arrives, when `ae bootstrap` warns about STATE, CHECKLIST,
the requirements index or the handovers, before you create the CHECKLIST or add or expand a
stage, and at the end of each session. It says how to keep
each workspace document small, current and retrievable, without losing evidence.

## One home for each fact

agent.md section 8 says what each document holds. Each also has things it must NOT hold:

- `project/PROJECT.md`: no results, no plans. Its contract part (everything above
  `## Amendments`) stays under ~150 lines: a resume reads all of it. Put a long specification
  you write in `project/<topic>.md` (in older workspaces also `project/specs/`) and link it.
- `project/owner/`: nothing you wrote. Only `ae init --spec` copies and the owner's text, verbatim.
- `logs/STATE.md`: no job states, node names, queue positions, nothing `ae status` or `sacct`
  answers. Its "Blockers" and "Next actions" name CHECKLIST ids (`S2.3 [!]`); the detail is in
  CHECKLIST.
- `logs/CHECKLIST.md`: not the text of owner requirements (PROJECT.md has it); no finished
  detail (retire it).
- `logs/FINDINGS.md`: no plans. Every result, negative result, failure analysis and `ae ack` line.
- `logs/DECISIONS.md`: the open questions live in its "Open" section; STATE and handovers point to
  them.
- `logs/IMPLEMENTATION-LOG.md`: no results.
- `logs/LEDGER.jsonl`: nothing not written by `ae submit`.
- `handover/`: no copy of STATE, CHECKLIST, FINDINGS or DECISIONS.

When you need a fact, go to its home. When a fact changes, change it in its home and fix the
pointers. Never keep a second copy that someone must remember to update.

## Owner amendments and the active requirements index

An owner instruction is any instruction about the study: in a message, a comment, a file.

1. Append it to `project/PROJECT.md` after the last amendment, under
   `## Amendment A<n> (owner, <YYYY-MM-DD HH:MM> <timezone>) — <short title>`, with `<n>` one more
   than the last. Copy the text verbatim. When you can only summarise, write "Summary:" first and
   keep every requirement, number and condition. Mark it NON-NEGOTIABLE when the owner says so.
   If it supersedes an earlier amendment, name it: "Supersedes A3, item 2." Never edit, reorder
   or delete an earlier amendment, also when it is superseded.
2. Update the "Active owner requirements" section near the top of PROJECT.md: one line per
   requirement in force, `- R<k> [A<n>, NON-NEGOTIABLE if so]: <requirement>`. Keep the numbers,
   conditions and exceptions, or write "see A<n> items 3-7" when they do not fit on a line. Delete
   the line of a requirement that a newer amendment supersedes (the newer amendment records the
   supersession). Every amendment keeps a line for as long as it exists: one that names its id
   inside the first `[...]` (one line may name several: `[A2, A5]`), or `- A<n>: none` (no
   standing requirement), or `- A<n>: superseded by A<m>` (nothing of it stands). An id
   mentioned anywhere else in a line does not count, and neither does a "Supersedes" sentence in
   an amendment: decide what of A<n> still stands, then write its line.
   This index is a pointer: before you act on or audit R<k>, read A<n> itself.
3. Run `ae bootstrap --index-stamp` (read-only). It prints
   `Indexed through amendment: A<n> (stamp <hex>)` (`none (stamp <hex>)` before the first
   amendment): the last amendment and a hash of the index lines, the whole amendments part and
   `project/owner/`. Replace the old line with it. At the next start,
   `ae bootstrap` recomputes both. Any change after the stamp (an edited index line, a new
   amendment, text added to one, a heading in another form, a new owner file) makes the index
   unproven, and the session reads the amendments themselves.
4. Add or update the matching CHECKLIST section 0 item:
   `- [ ] R<k> (A<n>, NON-NEGOTIABLE if so): <status or next check>`. Do not copy the requirement
   text there. For a superseded requirement, mark its item `- [x] R<k> superseded by A<m>`; it may
   be retired with the next stage you retire.
5. Read the edits back. If the instruction changes the plan, update CHECKLIST and STATE now.

Headings that start with `Amendment <id>`, `Owner amendment` or `Owner instruction` (at heading
level 2 or deeper, any letter case) count as amendments. Every other heading inside an amendment,
at its level or deeper (the owner's own `## Change of plan`, `### items 3-5`), belongs to that
amendment, so a new instruction always needs its own amendment heading. A heading above the
amendment's level ends it. Headings above `## Amendments` are contract
text, never amendments. Text under `## Amendments` before the first amendment makes the index
unproven. Headings inside code fences and HTML comments do not count.

Each bootstrap warning about the amendments has a fix that clears it. Change no word of the
owner's text, and record each fix in DECISIONS:

| warning | fix |
|---|---|
| text not under an amendment heading | insert `## Amendment A<n> (owner, <date or "date unknown">) — <title>` directly above it |
| a fence or comment never closes | add the closing line (a fence, or `-->`) where the quoted block ends |
| a line looks like the heading of an unknown amendment | if it is an owner instruction, insert a real amendment heading above it; if it only mentions an id (`Amendment V7-A3 of the previous study`), add the index line `- V7-A3: not an amendment of this study (quoted in A<n>)` |
| no line for an amendment named by its whole heading (a repeated id: bootstrap names the later one `Amendment A2 (owner, 2026-12-20)`, then `... #2` if that repeats too) | never renumber; index it under that name: `- R5 [Amendment A2 (owner, 2026-12-20)]: ...` |
| no line for amendment(s) | add the index line(s) in the "Active owner requirements" section above `## Amendments` (an index section lower in the file does not count) |

Give each amendment an id of letters then a digit (`A7`). With any other heading (`Amendment 1`,
`Owner instruction ...`) the index line must quote the whole heading text: `[Amendment 1 (owner)]`
or `- Amendment 1 (owner): none`.

## Keep STATE compact

Rewrite STATE in place. Keep it at about 60 lines (`ae bootstrap` warns above 70). Before you remove anything, make sure it is
already in its home: results in FINDINGS, decisions and reasons in DECISIONS, reasoning in the
monthly log, machinery in IMPLEMENTATION-LOG. Then replace the detail with a pointer if the
reader still needs it ("H2 rejected: FINDINGS 2026-11-04 F12"). Never remove an unresolved
question, a blocker, a negative result that still constrains the plan, or the reason for a
current decision.

## Keep CHECKLIST active

CHECKLIST is the live execution plan of a precise autonomous agent, not a TODO dump. It must:
- cover the full currently understood path to the success criteria;
- decompose goals into concrete, testable subtasks and show their dependencies;
- mark each item `[x]` done, `[~]` active, `[!]` blocked, `[ ]` pending or `[-]` dropped (with
  the date and a DECISIONS pointer: `[-] S2.4 dropped 2026-12-20: DECISIONS 2026-12-20`). Never
  drop a section-0 requirement: only a newer amendment supersedes it. A dropped control or
  ablation that bears on a claim goes into the report's limitations;
- include validation, controls, ablations, sanity checks, failure analysis and reporting.

Later stages may stay abstract until you reach them; then expand their immediate children into
executable subtasks before you start them. Update it when a task completes, evidence changes the
plan, a blocker appears, a stage becomes active, new work becomes apparent, or a planned step
stops being justified.

Keep CHECKLIST under ~200 lines (`ae bootstrap` warns above that). Give each stage a stable id
(`S3`) and each item an id inside it (`S3.2`). Never reuse an id, also after retirement. To retire
a finished stage:
1. Check that every item is `[x]` or `[-]`, and that each result it produced is in FINDINGS.
2. Append the stage, verbatim, to `logs/YYYY-MM.md` (this month) under
   `## Retired from CHECKLIST <date>: S3 <title>`.
3. Replace it in CHECKLIST with one line: `- [x] S3 <title> — done <date>; retired to logs/YYYY-MM.md`.

Never retire an unfinished item, a blocker, a dependency of open work, or a section-0
requirement still in force. Move such an item to the stage where it still belongs.

## Retrieve history by stable reference

Refer to history by ids that grep finds: an amendment `A7`, a requirement `R4`, a checklist
item `S3.2`, an expid, a Slurm job ID, a commit, a date, or a FINDINGS id. Give a durable
FINDINGS conclusion an id (`F<n>`, the next number) in its first line. To read history, grep for
the id in `logs/` and read only the lines around the match. Never read a whole log to answer one
question.

## Handovers

A handover lets the next session continue without rebuilding the context from logs.

- Write one at the end of each session, before a context reset that you can foresee, and when
  the owner asks. Start from `templates/handover.md`. Name it
  `handover/<YYYY-MM-DD>T<HHMM>Z-<topic>.md` in UTC, so the newest sorts last. If two handovers
  share a minute, `ae bootstrap` lists both: make each self-contained.
- Keep it under ~60 lines, and put in it only what bridges the sessions: the specific open
  questions, the identifiers of the work in flight (expid, job ID, tinker id, watcher label),
  what you were in the middle of, and the immediate next action. Point to STATE, CHECKLIST,
  FINDINGS and the report; never copy them.
- Update FINDINGS (unresolved anomalies included), STATE and CHECKLIST before you write the
  handover, so that the handover is not newer than the facts it points to.
- Never edit an old handover; write a new one. Commit the workspace after you write it.
- A switch to another agent platform (Codex, Claude Code, Antigravity, Grok Build) ends the session. Write
  the handover first. Name the platform you used, and record which `ae-watch` or `ae-topup`
  still runs and where, so the next session runs only one watcher. The new session starts from
  `agent.md` and `ae bootstrap`. Another platform's chat history or memory is never a source.
- A handover is a claim, not evidence. At the next start, `ae bootstrap` warns when it is stale
  (ledger submissions after it, STATE or CHECKLIST changed after it, uncommitted files). Then
  trust Slurm, git, the ledger and the newer documents over it.

Do not write a handover, or invoke yourself, on every polling cycle. The watcher wakes you only
for events.

## At a milestone and at session end

Update the durable documents when the event happens: a submission (CHECKLIST), a validated
finding (FINDINGS, STATE, report), a change of scientific direction (STATE, CHECKLIST,
DECISIONS), accepted code (CHECKLIST, IMPLEMENTATION-LOG if the machinery changed), a new
blocker (STATE, CHECKLIST), an owner instruction (above). Commit the workspace. At session end,
also write the handover.
