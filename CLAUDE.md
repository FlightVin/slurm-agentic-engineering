# Agent operating contract

Read and follow @agent.md — the operating contract for this harness. It routes you to the
procedures in `procedures/`; read those only when its section 11 says so.

The owner names the research workspace, for example `research/01-Dec-18-2026/` in the host
repository, and says whether to create or resume it. If they have not, ask; never choose one
yourself. Start every session with `bin/ae -w <workspace> bootstrap` (read-only).

If the owner asks you to change or review the harness itself outside a study, start no research
session: follow "Harness maintenance" in `AGENTS.md`. During a study, follow
`procedures/harness.md`. A delegated reviewer or a compute-side tinker follows its brief only.
At the start of a study session, check for engine changes that still need the Babel self-tests
(`procedures/harness.md`, step 6).
