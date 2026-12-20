# Agent operating contract

This project is run by the Slurm agentic-engineering harness. Your instructions are in
@slurm-agentic-engineering/agent.md — read and follow them; they override default behaviour.
The owner names the research workspace (for example `research/<name>/`) and says whether to
create or resume it. If they have not, ask. Start each session with
`./slurm-agentic-engineering/bin/ae -w <workspace> bootstrap` (read-only).
