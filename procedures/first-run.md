# First run: create a research workspace

Read this when `ae bootstrap` reports MISSING, NOT-INITIALISED, SPEC-ONLY, FIRST-RUN-INTERRUPTED,
FIRST-RUN-REPORT or RESET, or when the owner asks you to create a workspace or gives you a
research specification. `ae` below means `bin/ae -w <workspace>` (agent.md section 2).

## Which case applies

| bootstrap condition | owner asked to | do |
|---|---|---|
| MISSING, NOT-INITIALISED | create | the steps below, from step 1 |
| MISSING, NOT-INITIALISED | resume | stop: the path is wrong. Report it with the `workspaces in repo` line |
| SPEC-ONLY | create | the steps below; in step 2 run `ae init --no-claude-md --spec <workspace>/project/PROJECT.md` |
| SPEC-ONLY | resume | stop: the owner prepared `project/PROJECT.md`, but the workspace was never created. Ask whether to create it |
| INVALID | anything | stop. Report the path and the `workspaces in repo` line. Never move or delete its files |
| FIRST-RUN-INTERRUPTED | resume or create | redo step 1 (it only reads), then every step that has no "done" line in `logs/IMPLEMENTATION-LOG.md`, in order. The owner's step-3 answers are in `logs/DECISIONS.md` |
| FIRST-RUN-REPORT | resume | give the step-12 report, log its line, then resume |
| RESET | resume | rebuild only the documents that bootstrap names; never rewrite another. PROJECT.md: always step 10 with the owner; the owner may have reset it on purpose (`.reset-backups/` exists), so never restore it from git or a backup on your own. Without `.reset-backups/` you may offer its last committed version as the draft; use it only with the owner's yes. STATE.md, CHECKLIST.md: step 11, from PROJECT.md, FINDINGS, DECISIONS, the ledger and Slurm (`procedures/memory.md`); after an owner reset, FINDINGS and DECISIONS are templates too, so build from the new PROJECT.md, the ledger and Slurm. If the reset removed the `first run complete` line, add it as step 11 does. Log `first run: step 12 done`, then resume |
| any condition of a workspace whose first run is complete (RESUME, RESET, MIGRATED, FIRST-RUN-REPORT, CONFIG-*; bootstrap prints a `create?:` line) | create | stop and ask whether to resume it or to use another name. Never reset or reuse it on your own |

A workspace must be inside the host repository, outside `.git/`, and neither inside nor around
another workspace or the harness. `ae init` adopts a directory without the `.ae-workspace`
marker only while it holds nothing but folders, `.gitkeep` and `.DS_Store`, plus (with `--spec`)
the owner's own `project/PROJECT.md`. It never adopts symlinks or other files, so it never turns
code into a workspace.

## The owner's specification

The owner may supply a research specification: a file path, text in the message, or a
`project/PROJECT.md` prepared in the workspace directory.

1. Preserve the original, byte for byte, in `project/owner/`:
   - a file: `ae init --no-claude-md --spec <file>` (a relative path is relative to the host
     repository root). It copies the file to `project/owner/<name>`; a `PROJECT.md` becomes
     `project/owner/owner-PROJECT.md`. It refuses a symlink, an empty or binary file, and a
     different file that already holds that name. It works on a new or an existing workspace.
   - a prepared `<workspace>/project/PROJECT.md`: the same command with that path. The file stays
     in place, unchanged, and its copy goes to `project/owner/owner-PROJECT.md`.
   - text in a message: after `ae init`, write it unchanged to
     `project/owner/owner-spec-<YYYY-MM-DD>.md`, with one first line: `<!-- verbatim from the
     owner's message of <date> -->`.
2. Never edit a file in `project/owner/`. It is the original source for agent.md section 3.
3. Read the whole specification before step 3. Do not ask a question that it answers. In step
   3, ask only about consequential decisions that it leaves open. For each decision it settles,
   record in `logs/DECISIONS.md` the decision and the section of the specification. If the
   specification contradicts the repository (for example it names a file that does not exist),
   ask about it in step 3; never resolve it by changing the specification's meaning.
4. In step 10, build `project/PROJECT.md` from it (see step 10).

## Steps

The owner only clones the harness and starts the agent (Codex, Claude Code, Antigravity or Grok Build:
`docs/PLATFORMS.md`) with the name of a new workspace. You do the rest. Do the steps in order. If
a step fails, stop and report; do not work around it. Ask the owner all questions in ONE message
(step 3), each with a recommended default. From step 2 on, after each step, add a dated line
`- <YYYY-MM-DD> first run: step N done` to `logs/IMPLEMENTATION-LOG.md`, so an interrupted first
run can continue where it stopped. Step 11 adds `- <YYYY-MM-DD> first run complete`; only then
does `ae paths` report `first run: complete`.
Step 1 gets no line.
(A legacy log without first-run step lines counts as complete once the ledger has a submission.)

1. **Inspect the host repository.** It is the parent directory (`ae paths` → `host repo`). Run
   git there with `git -C <host repo>`. Record the current branch,
   `git -C <host repo> remote get-url origin` (it must be a GitHub ssh URL that Babel can reach),
   and `git -C <host repo> status --porcelain` (uncommitted or untracked files). If the origin is
   not such a URL, raise it in step 3. Check that the
   host holds project code outside `research/` and the harness (committed, or untracked and to
   be committed in step 4): runs execute project code, and `ae submit` refuses a commit without
   any. If there is none, tell the owner in step 3. Step 8 and the self-test part of step 9 then
   wait: step 11 closes the first run with `self-tests deferred (no project code)`, and CHECKLIST
   gets the item "run First run step 8 once project code is committed". If `ae paths` lists other
   workspaces, the host is already set up: steps 5–6 then only verify. Step 7 (`ae setup`) always
   runs: it creates this workspace's cluster directory.
2. **Create the workspace.** Make sure the host repository's `.git/info/exclude` holds the line
   `/slurm-agentic-engineering` (no trailing slash, so it also matches a symlinked harness) and
   the line `.DS_Store` (Finder files would otherwise block `ae submit`); append what is missing.
   Ask if the owner needs a VPN and which SSH destination alias includes the jump route.
   For agent-driven init pass `--vpn=ALIAS` after VPN connection or `--no-vpn` for offline creation.
   See README “VPN and SSH jump hosts” for authentication and recovery.

   Do not exclude `research/`: the host repository tracks it. Run `ae init --no-claude-md`, with
   `--spec <file>` when the owner gave a specification file. If it refuses because host ignore
   rules would hide workspace files, show the owner the `!/...` line it prints, and add that line
   only with their approval. `ae init` creates the workspace from `templates/workspace/` and
   writes this workspace's `AE_REMOTE_ROOT`, `AE_INV_PREFIX` and standby names into
   `project/config.sh`. It never overwrites a file. Call `ae` by its relative path, so the
   pre-approved permissions match.

   `ae init` also copies the owner's personal worker defaults into a new workspace
   (`docs/REFERENCE.md`, "Personal defaults"). They sit under the `PERSONAL DEFAULTS` comment in
   `project/config.sh`. If `ae init` refuses that file, show the owner the error. Offer to
   continue with `--no-defaults`. Never edit the owner's defaults file yourself.
3. **Ask the owner (one message)**, with these defaults, leaving out what the specification
   already decides:
   - Study branch (`AE_BRANCH`, the authoritative branch): default a new branch
     `<repo-name>-study` from the current branch, pushed to origin. Alternative: the current
     branch. If other workspaces exist, default to their `AE_BRANCH` and `AE_REMOTE_REPO` (one
     checkout serves them all; a new branch would leave theirs checked out nowhere).
   - Uncommitted or untracked files outside the research workspaces (a stray file in
     `research/`, such as `research/notes.md`, counts): list them. Default: "commit tracked
     changes, add untracked personal notes to `.git/info/exclude`". In a host without commits
     every file is untracked: ask which files are project code (default: all except personal
     notes) and commit those. `ae submit` refuses a dirty tree.
   - Babel clone path (`AE_REMOTE_REPO`): default `'$HOME/projects/<repo-name>'`. Workspaces of
     one host repository share this clone.
   - Only without a specification: what the project is for, in a few sentences.
   - If you started at the host repository root (not the harness), ask to install your platform's
     host file. Claude Code: may you install `templates/host-settings.local.json` as
     `<host repo>/.claude/settings.local.json` (it pre-approves `ae` and the harness tests; only
     when that file does not exist) and add `.claude/settings.local.json` to `.git/info/exclude`?
     Codex or Grok Build at the host root, or Antigravity opened on the host folder alone (not the two-folder
     layout of `docs/PLATFORMS.md`): may you install `templates/AGENTS.md` as
     `<host repo>/AGENTS.md` (only when that file does not exist) and add `/AGENTS.md` to
     `.git/info/exclude` (`docs/PLATFORMS.md`, "Host-root start")? Default: yes. Install it only
     with the owner's yes. Under a sandbox, writing `.git/info/exclude` needs approval.
     Grok Build at the host root also needs the host copy of its ask rules from that section.
   - Pool preference: `preempt`, `general`, or "choose the fastest by measurement" (default:
     choose by measurement; show the suggestions in `project/cluster/CARD.md`, "Choosing a pool").
   - Only with a `PERSONAL DEFAULTS` block in `project/config.sh`: the worker settings for this
     study. Show each setting in the block. Default: keep them. Alternatives: change one, or
     remove the block.

   Before you send the message, record the open questions under "Open" in `logs/DECISIONS.md`.
   Configuration answers (branch, clone path, files, settings) go to DECISIONS. An answer that
   constrains the research (a pool preference, a budget, a rule) is an owner instruction: record
   it also as an amendment in PROJECT.md (`procedures/memory.md`).
   Record the answers, dated, under "Decided" before you log step 3, so an interrupted first run
   keeps them. If the specification settles every question, send no message: log step 3 and go
   on. Steps 8, 9 and 10 run side by side; each has its own log line.
4. **Apply the answers** and the decisions the specification settles. Set `AE_REMOTE_REPO` and
   `AE_BRANCH` in `project/config.sh` (keep the single quotes). Change or remove the
   `PERSONAL DEFAULTS` lines there as agreed. Clean the tree as agreed. Create the branch if one was chosen, commit the new
   workspace (agent.md, invariant 5), then push the branch. In a host repository without commits
   (`ae paths` shows `(no commits)`), a branch can only be pushed after a commit: commit the
   project code first (in its own commit, as agreed in step 3), then the workspace.
5. **Check ssh.** For VPN setups run `ae connect` and confirm the shared connection. Use the configured destination alias in place of babel throughout. Run `ssh -o BatchMode=yes babel true`. If it fails, show the owner the
   `~/.ssh/config` block from `README.md` ("Before you start") and stop until they confirm. Edit
   `~/.ssh/config` only with their explicit permission. Then check Babel → GitHub:
   `ssh babel 'ssh -o BatchMode=yes -T git@github.com'` must greet a GitHub user.
6. **Clone on Babel** if the clone is absent:
   `ssh babel 'test -d <path> || { mkdir -p "$(dirname <path>)" && git clone -b <branch> <origin-url> <path>; }'`.
7. **`ae setup`** (it runs `ae doctor`). Require `held:` for all three QOSes, `repo:` present,
   and `remote:` showing the branch. Report the `home:` free space. With a Grok worker
   configured, report the result of the `grok worker` section. If it is not `ready`, tell the
   owner the failed check. Experiments can still run.
8. **Self-tests.** Before submission, record the full harness SHA (`git -C <harness> rev-parse HEAD`)
   and confirm a clean harness tree (`git -C <harness> status --porcelain`). Keep this checkout
   fixed through harvest. Recheck the SHA and cleanliness before each submission and harvest.
   If either changes, leave qualification due and repeat from one clean revision.
   Run `ae submit ae-smoke`, `ae submit ae-smoke-dep --after ae-smoke`, and
   `ae submit ae-smoke-gen`. The first two test the CPU pool, pinning and chaining; the third
   tests the general pool, GPU visibility and the `/data/user_data` mount. Wait with
   `bin/ae-watch -w <workspace> --suppress-done ae-smoke --when-complete 'ae-smoke:3:selftest-<date>'`
   as a background task, or in attended mode (`procedures/monitoring.md`) (a label fires once
   per workspace: use a new one for each run, for example `selftest-$(date -u +%Y%m%dT%H%MZ)`),
   then run `ae harvest`. Pass criteria (each file's `"job"` must be the job you just submitted:
   the self-tests are keyed per job):
   - `artifacts/results/ae-smoke-dep/chain.json` has `"ran_after_parent": true`;
   - `artifacts/results/ae-smoke/pin.json` has `"pinned": true` and `qos` `preempt_cpu_qos`;
   - `artifacts/results/ae-smoke-gen/pool.json` has `"partition": "general"` and
     `"user_data_mounted": "yes"`.

   Record the result with the full harness SHA captured before submission in
   `logs/IMPLEMENTATION-LOG.md` (`procedures/harness.md`, step 6). Do steps 9 and 10 while the
   self-tests queue.
9. **Verify the limits and explore the queues.** Do not trust the numbers in
   `project/config.sh` or `project/cluster/CARD.md`; measure them. Fill the card's "Verified on
   this account" table with the value, the command and the date for each item:
   - GPU, CPU, running and submitted limits per pool:
     `sacctmgr -n -P show qos preempt_qos,preempt_cpu_qos,normal format=Name,MaxTRESPU,MaxTRESPerJob,MaxJobsPU,MaxSubmitPU,MinTRES,MaxWall`.
   - Wall-time limits: `scontrol show partition preempt` and `general` (`MaxTime`, `DefaultTime`).
   - Queue state: pending and running job counts per partition and for `preempt_cpu_qos`.
   - Start estimates: `sbatch --test-only` for 1 GPU / 1 h on each pool (an estimate only).
   - Measured start: each self-test's submit time (ledger) against its `sacct` `Start`.
   - Your recent history: `bin/ae-capacity -w <workspace>` (median and p90 wait, preemptions).

   If a measured limit differs from `project/config.sh`, correct it, record the change in
   `logs/IMPLEMENTATION-LOG.md`, and tell the owner. Report the measurements to the owner with
   the pool choice they imply. Record the owner's preference (if any) as an amendment in
   `project/PROJECT.md`.
10. **Write `project/PROJECT.md` with the owner.** First read the project's README and entry
    points. Then draft from the template: objective, success criteria, hypotheses, constraints,
    required artifacts, how a run executes on Babel (environment under `/data/user_data/$USER`,
    never `/home`; the real train and evaluation commands), `PROJ_DATA`, and what each
    experiment must emit. Its "Writing standard" section points to agent.md section 10; add the
    owner's project-specific rules there, if any. Fill the "Active owner requirements" index and
    its stamp line: the line `ae bootstrap --index-stamp` prints (`none (stamp <hex>)` until the
    first amendment; the stamp also covers `project/owner/`).
    - With a specification: take the objective, criteria, hypotheses, constraints and
      requirements from it verbatim, or quote the section that states them. Never change their
      meaning, scope or strength. Write each part you add yourself (for example the run
      commands) under the heading it belongs to, marked `(added by the orchestrator, <date>)`.
      Link `project/owner/<file>` at the top as the original. When the owner prepared
      `project/PROJECT.md` themselves, keep their text as written: add only the missing
      sections and the index, each marked as added.
    - Show the owner the draft, or (with a specification) only the parts you added and the
      decisions still open. Apply their corrections. A correction that changes a requirement of
      the specification (its meaning, scope or strength) is an owner instruction: record it also
      as an amendment (`procedures/memory.md`), so the amendment, not the draft, carries it.
11. **Initialise the working documents** from `project/PROJECT.md` (CHECKLIST and STATE rules:
    `procedures/memory.md`): `logs/STATE.md`, `logs/CHECKLIST.md`, and the "Summary" and "Research landscape" of `reports/report.md`. Add
    the line `- <YYYY-MM-DD> first run complete (<workspace>, <branch>, self-tests <result or "deferred (no project code)">)`
    to `logs/IMPLEMENTATION-LOG.md`. Commit the workspace.
12. **Report** in one short message: what is set up, the self-test result, the verified limits,
    the queue measurements, and the proposed first research step. (If a session ends between
    steps 11 and 12, give this report at the start of the next one.) Add the line
    `- <YYYY-MM-DD> first run: step 12 done`. Then continue with the research loop.
