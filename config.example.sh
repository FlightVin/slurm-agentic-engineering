# ==========================================================================
# SITE CONFIG -- tuned for CMU Babel. The ONLY file with cluster-specific values.
#
# `ae -w <workspace> init` writes this to <workspace>/project/config.sh and fills in the
# WORKSPACE placeholders of "THIS WORKSPACE" below. Never copy it by hand: `ae` refuses a
# config that still holds a placeholder. Fill in the two PER-PROJECT values; `ae` refuses to run while
# any required value is empty. Everything else is Babel's measured configuration
# (project/cluster/BABEL.md, project/cluster/CARD.md) and works as-is.
# Re-check the quota numbers with `ae doctor` if Babel changes them.
# Porting to another cluster means editing this file (and the cluster card) only.
# ==========================================================================

# --- PER-PROJECT (required) -----------------------------------------------
AE_REMOTE_REPO=''                    # compute-side clone of THIS project, single-quoted so
                                     # $HOME expands REMOTELY, e.g. '$HOME/projects/myproject'
AE_BRANCH=""                         # the laptop's authoritative branch (what ae submit pins)

# --- THIS WORKSPACE (written by ae init; unique per research workspace) ---
# Several workspaces can share one host repository and one cluster account. These values
# keep their remote files, tinker branches and standby jobs apart. Change them only before
# the first submission: live jobs and harvests use them.
AE_REMOTE_ROOT='$HOME/ae/{{WORKSPACE_ID}}' # single-quoted: expanded REMOTELY, not locally.
                                     # Under /home (100 GB quota): never write checkpoints here.
AE_INV_PREFIX="inv-{{WORKSPACE_NAME}}"  # tinker branches <prefix>/<id>
AE_DBG_CPU_NAME="ae-dbg-cpu-{{WORKSPACE_ID}}"   # standby job names (see "standby" below)
AE_DBG_NAME="ae-dbg-{{WORKSPACE_ID}}"
AE_DBG_GEN_NAME="ae-dbg-gen-{{WORKSPACE_ID}}"

# --- connection -----------------------------------------------------------
AE_HOST="babel"                      # ssh alias for login.babel.cs.cmu.edu; MUST use
                                     # ControlMaster (README "Before you start"): unmultiplexed auth 5-31 s

# --- remote layout --------------------------------------------------------
AE_REMOTE="origin"                   # git remote shared by laptop and cluster

# --- pool 1: preempt (default) --------------------------------------------
#   Recorded limits (verify on first run): 24 GPUs/user, 31-day wall, preemptible.
AE_PARTITION="preempt"
AE_QOS_GPU="preempt_qos"             # MinTRES=gres/gpu=1 -> a 0-GPU job pends forever here
AE_QOS_CPU="preempt_cpu_qos"         # 0 GPUs, SEPARATE quota: 32 cpu/job, 64 cpu total;
                                     # ae routes every gpus=0 job here automatically
AE_DEFAULT_TIME="08:00:00"           # partition default is 30 min; never rely on it
AE_DEFAULT_CPUS=4
AE_SIGNAL="B:USR1@120"               # Babel GraceTime is 2 min; preamble.sh tells
                                     # preemption from walltime by the time left

# --- pool 2: general (NOT preemptible) ------------------------------------
#   Recorded limits (verify on first run): 8 GPUs/user, 2-day wall, not preemptible.
#   `normal` ALSO carries MinTRES=gres/gpu=1: CPU-only work can never run here.
#   #EXP part=general -> here;  part=auto -> whichever pool estimates the earlier start.
AE_PARTITION_GEN="general"
AE_QOS_GEN="normal"
AE_GEN_MAX_GPUS=8                    # MaxTRESPU gres/gpu=8
AE_GEN_MAX_RUNNING=10                # MaxJobsPU
AE_GEN_MAX_SUBMIT=50                 # MaxSubmitPU
AE_GEN_MAX_SECONDS=172800            # partition MaxTime 2-00:00:00; ae refuses longer jobs

# --- standby (debug/tinkering) capacity -----------------------------------
# Standby job names are set in "THIS WORKSPACE" above.
# CPU standby on preempt_cpu_qos: 0 GPUs, separate quota. Hosts tinkers that need no GPU.
AE_DBG_CPU_CPUS=4
AE_DBG_CPU_TIME="12:00:00"
AE_DBG_CPU_POOL=2
# GPU standby on preempt: 1 of the preempt GPU quota each.
AE_DBG_GPUS=1                        # MinTRES forces >= 1
AE_DBG_CPUS=4
AE_DBG_TIME="24:00:00"
AE_DBG_POOL=2
# GPU standby on general: not preemptible; 1 of the general GPU quota each.
# Set any *_POOL to 0 to hold no standby in that tier (pool choice: project/cluster/CARD.md).
AE_DBG_GEN_GPUS=1
AE_DBG_GEN_CPUS=4
AE_DBG_GEN_TIME="2-00:00:00"         # general MaxTime: a standby is worth the full wall
AE_DBG_GEN_POOL=2
# Nodes no standby may use (comma list), e.g. a node with a known GPU driver fault.
# AE_DBG_EXCLUDE="babel-p9-28"
# Optional literal placement pins for standby submissions.
# AE_DBG_ACCOUNT="approved-account"
# AE_DBG_NODE="approved-node"

# --- quota guards (sacctmgr show qos preempt_qos) -------------------------
AE_MAX_GPUS_PER_USER=24              # MaxTRESPU gres/gpu on preempt_qos
AE_MAX_SUBMIT=100                    # MaxSubmitPU on preempt_qos (refused beyond it)

# --- harvest --------------------------------------------------------------
AE_HARVEST_MAX_KB=20480              # per-experiment cap on what comes back to the laptop.
                                     # If a job wants more, fix the job to emit a summary.

# --- sharing a git remote or cluster account with another agent ----------
# "THIS WORKSPACE" above already gives each workspace its own remote root, tinker branch
# prefix and standby names. Also give expids a project prefix, and give each project its
# own AE_REMOTE_REPO clone.

# --- tinkering agent ------------------------------------------------------
# Scoped mode requires artifacts/inv/<id>/worker.json. See procedures/tinkers.md.
# ae init can copy these settings from ~/.config/ae/defaults.sh (docs/REFERENCE.md).
# AE_WORKER_PROVIDER=codex           # or claude or grok, also selectable with --provider
# AE_CODEX_WORKER_AUTH_FILE=/absolute/remote/path/to/codex-auth.json
# AE_CLAUDE_WORKER_AUTH_FILE=/absolute/remote/path/to/claude-credentials.json
# Or a file that holds one long-lived token from `claude setup-token` (procedures/tinkers.md).
# AE_GROK_WORKER_AUTH_FILE=/absolute/remote/path/to/grok-worker-api-key
# The file holds one dedicated xAI API key. Do not use ~/.grok/auth.json.
# AE_GROK_WORKER_MODEL=grok-4.7      # or grok-4.7-latest or grok-4.5
# AE_GROK_WORKER_EFFORT=high         # low, medium, high or xhigh
# AE_GROK_WORKER_BIN=/absolute/remote/path/to/pinned/grok   # falls back to AE_WORKER_BIN
# AE_GROK_WORKER_BIN=auto uses a saved copy of a qualified build. ae setup saves the copy.
# Select the Grok worker with --provider grok. `ae doctor` checks these settings.
# AE_WORKER_BIN=/absolute/remote/path/to/provider
# Existing workspaces with AE_AGENT_CMD retain the attended legacy Claude launcher.
