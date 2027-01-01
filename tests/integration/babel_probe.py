#!/usr/bin/env python3
"""One opt-in Babel allocation with a fixed fixture payload and a recoverable intent."""
import fcntl
import hashlib
import json
import os
import pwd
import re
import shlex
import stat
import subprocess
import sys
import time
from pathlib import Path

from babel_guard import (JOB, NAME, TERMINAL, belongs, call, controller_deadline, forbidden, live_job, load_intent,
                         query_job, remaining, save_new, terminal_accounting, unique_object, values)
from babel_placement import fixture_tres, placement


ROUTES = {"general-gpu": ("general", "normal", 1, 5),
          "preempt-gpu": ("preempt", "preempt_qos", 1, 5),
          "preempt-cpu": ("preempt", "preempt_cpu_qos", 0, 3)}
STANDBY_CPUS, STANDBY_MEMORY, STANDBY_MINUTES = 4, "4G", 8
WORKER_FILES = ("attempt.py", "protocol.py", "provider.py", "relay.py", "runner.py")
ATTEMPT = re.compile(r"[0-9a-f]{32}")
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"


def policy_for(root):
    st = root.stat()
    if (not re.fullmatch(r"ae-probe\.[A-Za-z0-9]+", root.name)
            or st.st_uid != os.getuid() or st.st_mode & 0o077):
        raise ValueError("probe needs an owned private root")
    fd = os.open(root / "policy.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("probe policy must be an owned private file")
        content = stream.read(4097)
    if len(content) > 4096:
        raise ValueError("probe policy exceeds 4096 bytes")
    policy = json.loads(content, object_pairs_hook=unique_object)
    if not isinstance(policy, dict) or policy.keys() != {"route", "user", "account", "node", "expires"}:
        raise ValueError("unexpected probe policy fields")
    for key in ("route", "user", "account", "node"):
        value = policy[key]
        if not isinstance(value, str) or not NAME.fullmatch(value) or forbidden(value):
            raise ValueError(f"invalid probe policy {key}")
    if policy["route"] not in ROUTES or type(policy["expires"]) is not int:
        raise ValueError("invalid route or expiration")
    if call("id", "-un") != policy["user"]:
        raise ValueError("wrong Unix identity")
    return policy


def preflight(root, policy):
    if not 0 < policy["expires"] - time.time() <= 900:
        raise ValueError("probe placement evidence expired")
    remaining(root)
    partition, qos, gpus, _ = ROUTES[policy["route"]]
    placement(call, values, forbidden, policy, partition, qos, gpus)
    remaining(root)


def exact_job(root, policy, job_id):
    if not JOB.fullmatch(job_id):
        raise ValueError("invalid exact job ID")
    intent = load_intent(root / "intent.json")
    job = query_job(job_id)
    if not belongs(job, policy, job_id, intent["comment"]):
        raise ValueError("job identity does not match the probe")
    return job


def validate(root, policy, job_id, phase, standby=False, inside=True):
    job = exact_job(root, policy, job_id)
    partition, qos, gpus, minutes = ROUTES[policy["route"]]
    cpus, memory = 1, "1G"
    if standby:
        cpus, memory, minutes = STANDBY_CPUS, STANDBY_MEMORY, STANDBY_MINUTES
    deadline = controller_deadline(root, policy)
    expected = {"Account": policy["account"], "Partition": partition, "QOS": qos,
                "NumCPUs": str(cpus), "Requeue": "0", "Restarts": "0",
                "TimeLimit": f"00:{minutes:02d}:00", "Deadline": deadline}
    if standby:
        expected["JobName"] = root.name
    if phase == "held":
        expected.update(JobState="PENDING", Priority="0", ReqNodeList=policy["node"])
    else:
        expected.update(JobState="RUNNING", NumNodes="1", NodeList=policy["node"], BatchHost=policy["node"])
    mismatched = [key for key, value in expected.items() if job.get(key) != value]
    if phase == "held" and job.get("NumNodes") not in ("1", "1-1"):
        mismatched.append("NumNodes")
    if job.get("Reservation", "(null)") not in ("(null)", "None"):
        mismatched.append("Reservation")
    if not fixture_tres(job.get("ReqTRES", ""), gpus, cpus=cpus, memory=memory) or forbidden(job["ReqTRES"]):
        mismatched.append("ReqTRES")
    if phase == "running":
        if (not fixture_tres(job.get("AllocTRES", ""), gpus, cpus=cpus, memory=memory)
                or forbidden(job["AllocTRES"])):
            mismatched.append("AllocTRES")
        if inside and os.environ.get("SLURMD_NODENAME") != policy["node"]:
            mismatched.append("SLURMD_NODENAME")
        if standby and inside and (os.environ.get("SLURM_JOB_ID") != job_id or
                                   os.environ.get("SLURM_RESTART_COUNT", "0") != "0"):
            mismatched.append("Slurm step generation")
    if mismatched:
        save_new(root / f"mismatch-{phase}.json", json.dumps(job) + "\n")
        raise ValueError("unexpected scheduler fields: " + ", ".join(mismatched))
    preflight(root, policy)


def staged_bytes(path, limit=262_144):
    if path.resolve(strict=True) != path:
        raise ValueError("staged path must be physical")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("staged file must be owned and protected from other writers")
        data = source.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("staged file is empty or oversized")
    return data


def standby_sources(root):
    paths = ("standby.sh", *(f"worker-files/{name}" for name in WORKER_FILES))
    return {name: hashlib.sha256(staged_bytes(root / name)).hexdigest() for name in paths}


def submit(root, policy, standby=False):
    preflight(root, policy)
    partition, qos, gpus, minutes = ROUTES[policy["route"]]
    cpus, memory = 1, "1G"
    comment = root.name
    if (root / "intent.json").exists():
        raise ValueError("an earlier submission must be reconciled; this probe never retries")
    intent = {"comment": comment, "route": policy["route"]}
    if standby:
        cpus, memory, minutes = STANDBY_CPUS, STANDBY_MEMORY, STANDBY_MINUTES
        intent["sources"] = standby_sources(root)
    script = root / "probe.sh"
    batch = [sys.executable, "-E", "-s", "-B", str(root / "babel_probe.py"), "standby" if standby else "batch"]
    # Login shell startup is unnecessary. Set a known PATH, for NIL jobs and steps.
    save_new(script, f"#!/bin/bash\nexport PATH={SYSTEM_PATH}\n"
             + "exec " + shlex.join(batch) + '\n')
    save_new(root / "intent.json", json.dumps(intent) + "\n")
    deadline = controller_deadline(root, policy)
    argv = ["--parsable", "--hold", "--no-requeue", "--export=NIL",
            f"--account={policy['account']}", f"--partition={partition}", f"--qos={qos}",
            "--nodes=1", "--ntasks=1", f"--cpus-per-task={cpus}", f"--mem={memory}",
            f"--nodelist={policy['node']}", f"--time={minutes}", f"--deadline={deadline}",
            f"--chdir={root}", f"--output={root}/slurm-%j.log", f"--comment={comment}",
            f"--job-name={comment}"]
    if gpus:
        argv.append("--gres=gpu:1")
    print(json.dumps({"request": argv}), flush=True)
    job_id = call("sbatch", *argv, str(script), timeout=min(12, remaining(root)))
    if not JOB.fullmatch(job_id):
        raise ValueError("scheduler reply did not contain a single job ID")
    save_new(root / "job.id", job_id + "\n")
    print(f"accepted {job_id}", flush=True)
    try:
        validate(root, policy, job_id, "held", standby=standby)
    except (OSError, ValueError, subprocess.SubprocessError):
        exact_job(root, policy, job_id)
        save_new(root / "identified.id", job_id + "\n")
        call("scancel", job_id)
        raise
    save_new(root / "owned.id", job_id + "\n")
    print(f"verified held request {job_id}", flush=True)
    call("scontrol", "release", job_id)
    print(f"released {job_id}", flush=True)


def batch(root, policy):
    job_id = os.environ.get("SLURM_JOB_ID", "")
    try:
        validate(root, policy, job_id, "running")
    except (OSError, ValueError, subprocess.SubprocessError):
        exact_job(root, policy, job_id)
        call("scancel", job_id)
        raise
    save_new(root / "allocation.ok", job_id + "\n")
    if ROUTES[policy["route"]][2]:
        with (root / "gpu.json").open("x") as out:
            subprocess.run([sys.executable, root / "gpu_saxpy.py"], stdout=out, check=True, timeout=25)
    else:
        save_new(root / "cpu.ok", str(sum(range(10))) + "\n")
    if policy["route"] == "general-gpu":
        from babel_worker_probe import worker_probe
        worker_probe(root, lambda: validate(root, policy, job_id, "running"), policy)


def check_standby(root, policy, job_id, *, inside):
    intent = load_intent(root / "intent.json")
    if intent.get("route") != policy["route"] or intent.get("sources") != standby_sources(root):
        raise ValueError("standby sources or route differ from the held request")
    if staged_bytes(root / "owned.id", 100).decode("ascii").strip() != job_id:
        raise ValueError("standby job has no verified held request")
    validate(root, policy, job_id, "running", standby=True, inside=inside)
    return intent["sources"]


def standby(root, policy):
    job_id = os.environ.get("SLURM_JOB_ID", "")
    check_standby(root, policy, job_id, inside=True)
    save_new(root / "allocation.ok", job_id + "\n")
    workspace = root / "workspace"
    workspace.mkdir(mode=0o700, exist_ok=True)
    if workspace.resolve(strict=True) != workspace:
        raise ValueError("standby workspace must be a physical path")
    owner = pwd.getpwuid(os.getuid())
    env = {key: os.environ[key] for key in ("SLURM_JOB_ID", "SLURM_RESTART_COUNT", "SLURMD_NODENAME",
                                           "CUDA_VISIBLE_DEVICES", "SLURM_JOB_GPUS", "SLURM_CPUS_PER_TASK")
           if key in os.environ}
    env.update(AE_ROOT=str(workspace), PATH=SYSTEM_PATH, HOME=owner.pw_dir, USER=owner.pw_name)
    os.execve("/bin/bash", ["/bin/bash", str(root / "standby.sh")], env)


def step(root, policy, job_id, investigation, attempt, option, *, inside):
    if not (JOB.fullmatch(job_id) and NAME.fullmatch(investigation) and ".." not in investigation
            and ATTEMPT.fullmatch(attempt) and option in ("new", "retry")):
        raise ValueError("invalid guarded worker step arguments")
    digests = check_standby(root, policy, job_id, inside=inside)
    workspace = root / "workspace"
    if staged_bytes(workspace / "standby" / f"{job_id}.0.ready", 512).decode("ascii").split() != [
        job_id, "0", policy["node"]
    ]:
        raise ValueError("standby generation is not ready")
    directory = workspace / "worker-v2" / investigation / attempt
    for name in WORKER_FILES:
        if hashlib.sha256(staged_bytes(directory / name)).hexdigest() != digests[f"worker-files/{name}"]:
            raise ValueError("worker executable bytes differ from the staged qualification sources")
    manifest = json.loads(staged_bytes(directory / "manifest.json"), object_pairs_hook=unique_object)
    if manifest.get("provider") not in ("codex", "claude") or manifest.get("provider_bin") != "":
        raise ValueError("qualification requires a known installed worker provider")
    if inside:
        os.execv(sys.executable, [sys.executable, "-E", "-s", "-B", str(directory / "attempt.py"),
                                  str(workspace), investigation, "dispatch", attempt, option])
    gpus = ROUTES[policy["route"]][2]
    resources = [f"--gres=gpu:{gpus}"] if gpus else []
    print(call("srun", "--overlap", "--exact", "--export=NIL", f"--jobid={job_id}", "--nodes=1", "--ntasks=1",
               "--cpus-per-task=1", f"--nodelist={policy['node']}", *resources, sys.executable, "-E", "-s", "-B",
               str(root / "babel_probe.py"), "in-step", job_id, investigation, attempt, option,
               timeout=min(65, remaining(root))), flush=True)


def reconcile(root, policy):
    intent = load_intent(root / "intent.json")
    comment = intent["comment"]
    record = root / "job.id"
    if record.exists():
        job_id = record.read_text().strip()
    else:
        rows = call("squeue", "-h", "-u", policy["user"], "-o", "%i|%k").splitlines()
        matches = [row.split("|")[0] for row in rows if row.endswith(f"|{comment}")]
        if len(matches) != 1:
            raise ValueError("submission outcome unresolved")
        job_id = matches[0]
        exact_job(root, policy, job_id)
        save_new(record, job_id + "\n")
        if "sources" in intent and not (root / "owned.id").exists():
            save_new(root / "identified.id", job_id + "\n")
    try:
        job = exact_job(root, policy, job_id)
    except (ValueError, subprocess.SubprocessError):
        evidence = [root / "owned.id", root / "identified.id"]
        if (any(path.is_file() and path.read_text().strip() == job_id for path in evidence)
                and terminal_accounting(job_id, policy["user"])):
            print(f"terminal {job_id} verified by accounting", flush=True)
            return
        raise
    if job.get("JobState") not in TERMINAL or live_job(job_id):
        call("scancel", job_id)
        print(f"cancellation requested for {job_id}; verify terminal state", flush=True)
    else:
        if "sources" in intent and not terminal_accounting(job_id, policy["user"]):
            raise ValueError("terminal standby is not yet verified by accounting")
        print(f"terminal {job_id} {job['JobState']} {job.get('ExitCode', '?')}", flush=True)


def main():
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    policy = policy_for(root)
    args = sys.argv[1:]
    if args and args[0] in ("batch", "standby", "in-step"):
        os.environ["PATH"] = SYSTEM_PATH
    if args == ["batch"]:
        batch(root, policy)
        return
    if args == ["standby"]:
        standby(root, policy)
        return
    if len(args) == 5 and args[0] in ("step", "in-step"):
        step(root, policy, *args[1:], inside=args[0] == "in-step")
        return
    if args == ["preflight"]:
        preflight(root, policy)
        return
    if args not in (["submit", "--live"], ["submit", "--standby", "--live"], ["reconcile"]):
        raise ValueError("specify preflight, submit [--standby] --live, step, or reconcile")
    with (root / "probe.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args == ["reconcile"]:
            reconcile(root, policy)
        else:
            submit(root, policy, standby="--standby" in args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"probe: {error}")
