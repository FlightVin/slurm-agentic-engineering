#!/usr/bin/env python3
"""One opt-in Babel allocation with a fixed fixture payload and a recoverable intent."""
import fcntl
import json
import os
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


def validate(root, policy, job_id, phase):
    job = exact_job(root, policy, job_id)
    partition, qos, gpus, minutes = ROUTES[policy["route"]]
    deadline = controller_deadline(root, policy)
    expected = {"Account": policy["account"], "Partition": partition, "QOS": qos,
                "NumCPUs": "1", "Requeue": "0", "Restarts": "0",
                "TimeLimit": f"00:{minutes:02d}:00", "Deadline": deadline}
    if phase == "held":
        expected.update(JobState="PENDING", Priority="0", ReqNodeList=policy["node"])
    else:
        expected.update(JobState="RUNNING", NumNodes="1", NodeList=policy["node"], BatchHost=policy["node"])
    mismatched = [key for key, value in expected.items() if job.get(key) != value]
    if phase == "held" and job.get("NumNodes") not in ("1", "1-1"):
        mismatched.append("NumNodes")
    if job.get("Reservation", "(null)") not in ("(null)", "None"):
        mismatched.append("Reservation")
    if not fixture_tres(job.get("ReqTRES", ""), gpus):
        mismatched.append("ReqTRES")
    if phase == "running":
        if not fixture_tres(job.get("AllocTRES", ""), gpus):
            mismatched.append("AllocTRES")
        if os.environ.get("SLURMD_NODENAME") != policy["node"]:
            mismatched.append("SLURMD_NODENAME")
    if mismatched:
        save_new(root / f"mismatch-{phase}.json", json.dumps(job) + "\n")
        raise ValueError("unexpected scheduler fields: " + ", ".join(mismatched))
    preflight(root, policy)


def submit(root, policy):
    preflight(root, policy)
    partition, qos, gpus, minutes = ROUTES[policy["route"]]
    comment = root.name
    if (root / "intent.json").exists():
        raise ValueError("an earlier submission must be reconciled; this probe never retries")
    script = root / "probe.sh"
    batch = [sys.executable, str(root / "babel_probe.py"), "batch"]
    # Login shell startup is unnecessary. Set a known PATH, for NIL jobs and steps.
    save_new(script, "#!/bin/bash\nexport PATH=/usr/local/bin:/usr/bin:/bin\n"
             + "exec " + shlex.join(batch) + '\n')
    save_new(root / "intent.json", json.dumps({"comment": comment, "route": policy["route"]}) + "\n")
    deadline = controller_deadline(root, policy)
    argv = ["--parsable", "--hold", "--no-requeue", "--export=NIL",
            f"--account={policy['account']}", f"--partition={partition}", f"--qos={qos}",
            "--nodes=1", "--ntasks=1", "--cpus-per-task=1", "--mem=1G",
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
        validate(root, policy, job_id, "held")
    except (OSError, ValueError, subprocess.SubprocessError):
        exact_job(root, policy, job_id)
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


def reconcile(root, policy):
    comment = load_intent(root / "intent.json")["comment"]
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
    try:
        job = exact_job(root, policy, job_id)
    except (ValueError, subprocess.SubprocessError):
        owned = root / "owned.id"
        if owned.is_file() and owned.read_text().strip() == job_id and terminal_accounting(job_id, policy["user"]):
            print(f"terminal {job_id} verified by accounting", flush=True)
            return
        raise
    if job.get("JobState") not in TERMINAL or live_job(job_id):
        call("scancel", job_id)
        print(f"cancellation requested for {job_id}; verify terminal state", flush=True)
    else:
        print(f"terminal {job_id} {job['JobState']} {job.get('ExitCode', '?')}", flush=True)


def main():
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    policy = policy_for(root)
    if sys.argv[1:] == ["batch"]:
        batch(root, policy)
        return
    if sys.argv[1:] == ["preflight"]:
        preflight(root, policy)
        return
    if sys.argv[1:] not in (["submit", "--live"], ["reconcile"]):
        raise ValueError("specify preflight, submit --live, or reconcile")
    with (root / "probe.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if sys.argv[1:] == ["reconcile"]:
            reconcile(root, policy)
        else:
            submit(root, policy)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"probe: {error}")
