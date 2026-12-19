# Agent operating manual

Read and follow @agent.md — it is the canonical operating manual for this harness.

The owner names the research workspace, for example `research/01-Dec-18-2026/` in the host
repository. Pass it to every command (`bin/ae -w <workspace> ...`). If the owner has not named
one, ask; never choose one yourself. The owner also says whether to create (initialise) or
resume it. Start every session with the "Session bootstrap" in agent.md:
`bin/ae -w <workspace> paths` shows whether that request fits the directory.
