#!/usr/bin/env python3
"""Enforce a separately approved general/normal test fixture at the scheduler boundary."""
import fcntl
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
JOB = re.compile(r"[1-9][0-9]*")
SLOTS = (("a", "it-gpu"), ("a", "it-dep"), ("b", "it-gpu"), ("a", "it-gpu"))
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL",
            "BOOT_FAIL", "DEADLINE", "REVOKED"}
BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL")


def forbidden(token):
    return "maxlab" in re.sub(r"[^a-z0-9]", "", token.lower())


def clean_env():
    return {key: os.environ[key] for key in BASE_ENV if key in os.environ}


def call(program, *args, timeout=15):
    executable = shutil.which(program, path=os.environ.get("PATH", os.defpath))
    if not executable or not os.path.isabs(executable):
        raise ValueError(f"{program} is unavailable")
    result = subprocess.run([executable, *args], capture_output=True, text=True,
                            env=clean_env(), stdin=subprocess.DEVNULL, timeout=timeout)
    if result.returncode:
        raise ValueError(f"{program} returned {result.returncode}")
    return result.stdout.rstrip("\n")


def values(line):
    return dict(re.findall(r"(?:^|\s)([A-Za-z][A-Za-z0-9:]*)=(\S+)", line))


def read_policy(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ValueError("integration policy must be a private regular file")
        content = f.read(4097)
        if len(content) > 4096:
            raise ValueError("integration policy is too large")
    policy = json.loads(content)
    if not isinstance(policy, dict) or policy.keys() != {"user", "account", "node", "site_placement_verified"}:
        raise ValueError("unexpected integration policy fields")
    if policy["site_placement_verified"] is not True:
        raise ValueError("site placement requires independent confirmation")
    for key in ("user", "account", "node"):
        name = policy[key]
        if not isinstance(name, str) or not NAME.fullmatch(name) or forbidden(name):
            raise ValueError(f"invalid integration policy {key}")
    return policy


def policy_for(root):
    policy = read_policy(root / "policy.json")
    if call("id", "-un") != policy["user"]:
        raise ValueError("unexpected effective Unix user")
    if (root / "run-owner").read_text().strip() != root.name:
        raise ValueError("missing fixture ownership marker")
    return policy


def preflight(policy):
    user, account, node = (policy[key] for key in ("user", "account", "node"))
    default = call("sacctmgr", "-nP", "show", "user", "where", f"name={user}", "format=User,DefaultAccount")
    if [row.rstrip("|") for row in default.splitlines()] != [f"{user}|{account}"]:
        raise ValueError("approved account is not the scheduler default")
    associations = call("sacctmgr", "-nP", "show", "assoc", "where", f"user={user}", f"account={account}",
                        "format=User,Account,Partition,QOS")
    rows = [row.split("|")[:4] for row in associations.splitlines()]
    eligible = [row for row in rows
                if len(row) == 4 and row[:2] == [user, account] and row[2] in ("", "general")
                and "normal" in row[3].split(",")]
    if len(eligible) != 1:
        raise ValueError("approved general/normal association is ambiguous")
    partition = values(call("scontrol", "-o", "show", "partition", "general"))
    if partition.get("PartitionName") != "general" or partition.get("State") != "UP":
        raise ValueError("general is unavailable")
    if "normal" not in partition.get("AllowQos", "").split(","):
        raise ValueError("general/normal is not visible")
    all_parts = call("scontrol", "-o", "show", "partition")
    for part in map(values, all_parts.splitlines()):
        if any(forbidden(part.get(key, "")) for key in ("PartitionName", "QoS", "AllowQos")):
            expression = part.get("Nodes")
            if not expression:
                raise ValueError("excluded partition membership is unavailable")
            if node in call("scontrol", "show", "hostnames", expression).splitlines():
                raise ValueError("approved node belongs to an excluded partition")
    node_lines = call("scontrol", "-o", "show", "node", node).splitlines()
    if len(node_lines) != 1 or forbidden(node_lines[0]):
        raise ValueError("ambiguous or excluded node metadata")
    data = values(node_lines[0])
    if (data.get("NodeName") != node or "general" not in data.get("Partitions", "").split(",")
            or not data.get("Gres", "").startswith("gpu:")
            or re.search(r"DOWN|DRAIN|FAIL|MAINT|RESERVED|INVALID|NO_RESPOND", data.get("State", "INVALID"))):
        raise ValueError("approved general GPU node cannot accept this test")


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def remaining(root):
    cutoff = int((root / "deadline").read_text())
    seconds = cutoff - time.time()
    if not 0 < seconds <= 900:
        raise ValueError("fixture deadline is invalid or has elapsed")
    return seconds


def live_job(job):
    out = call("squeue", "-h", "-j", job, "-t", "PD,R,S,CG,CF,PR,RQ,RH,RF,RD,SE,ST,RS,SI,SO", "-o", "%i")
    if any(line != job for line in out.splitlines()):
        raise ValueError("unexpected live-job query result")
    return bool(out)


def save_new(path, payload):
    with path.open("x", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    sync_directory(path.parent)


def load_intent(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def guard_script(root, source, slot, index):
    workspace, recipe = slot
    expected_dir = root / f"workspace-{workspace}/jobs"
    if source.is_symlink() or source.resolve().parent != expected_dir:
        raise ValueError("job script is outside the selected fixture workspace")
    if not re.fullmatch(rf"{recipe}-[0-9a-f]{{7}}-[0-9a-f]+\.sh", source.name):
        raise ValueError("job script has an unexpected name")
    lines = source.read_text(encoding="utf-8").splitlines(keepends=True)
    if len(lines) < 11 or lines[0] != "#!/bin/bash\n":
        raise ValueError("expected a generated Bash job script")
    end = next((i for i, line in enumerate(lines) if not line.strip()), None)
    expected = {f"-J ae-{recipe}", "-p general", "-q normal", "--gres=gpu:1", "-c 1", "-t 00:05:00",
                "--requeue", "--open-mode=append", "--signal=B:USR1@120",
                f"-o {root}/workspace-{workspace}/out/%j_ae-{recipe}.out"}
    directives = [line[len("#SBATCH "):].strip() for line in lines if line.lstrip().startswith("#SBATCH")]
    if (end is None or any(not line.startswith("#") for line in lines[:end])
            or any("#SBATCH" in line for line in lines[end:]) or len(directives) != len(expected)
            or set(directives) != expected):
        raise ValueError("effective batch directives differ from the approved fixture")
    # Construct the batch header from validated directives. Disable both scheduler signals
    # and mutations made by the engine's shell signal handler in this fixture.
    clean = expected - {"--signal=B:USR1@120", "--requeue"}
    header = "#!/bin/bash\n" + "".join(f"#SBATCH {arg}\n" for arg in sorted(clean))
    check = " ".join(map(shlex.quote, (sys.executable, str(root / "guard.py"), "verify", str(index))))
    guard = f'{check} "${{SLURM_JOB_ID:-}}" || exit 99\n'
    guard += 'scontrol() { [ "$1" = show ] && command scontrol "$@"; }\nreadonly -f scontrol\n'
    sealed = root / f"job-{index}.sh"
    save_new(sealed, header + "\n" + guard + "".join(lines[end:]))
    return sealed

def query_job(job_id):
    output = call("scontrol", "-o", "show", "job", job_id)
    if len(output.splitlines()) != 1:
        raise ValueError("unexpected allocation metadata")
    return values(output)


def belongs(job, policy, job_id, comment):
    return (job.get("JobId") == job_id and job.get("Comment") == comment
            and job.get("UserId", "").split("(")[0] == policy["user"])


def verify(root, policy, number, job_id):
    if not JOB.fullmatch(job_id):
        raise ValueError("missing actual job ID")
    intent = load_intent(root / f"intent-{number}.json")
    job = query_job(job_id)
    if not belongs(job, policy, job_id, intent["comment"]):
        raise ValueError("allocation does not match this test job")
    verified = (job.get("Account") == policy["account"] and job.get("Partition") == "general"
                and job.get("QOS") == "normal" and job.get("JobState") == "RUNNING"
                and job.get("Restarts") == "0" and job.get("NodeList") == policy["node"]
                and job.get("BatchHost") == policy["node"] and job.get("NumNodes") == "1"
                and job.get("Reservation", "(null)") in ("(null)", "None")
                and "gres/gpu=1" in job.get("AllocTRES", "").split(",")
                and os.environ.get("SLURMD_NODENAME") == policy["node"])
    if not verified:
        # The comment and owner prove this ID belongs to this run even if its routing was wrong.
        call("scancel", job_id)
        raise ValueError("unexpected allocation; cancelled this fixture job")
    try:
        remaining(root)
        preflight(policy)
        remaining(root)
    except (OSError, ValueError, subprocess.SubprocessError):
        call("scancel", job_id)
        raise
    save_new(root / f"allocation-{number}.txt", job_id + "\n")


def submit(root, policy, source, dependency=None):
    with (root / "submit.lock").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (root / "closing").exists():
            raise ValueError("fixture is closed to submissions")
        remaining(root)
        intents = list(root.glob("intent-*.json"))
        index = len(intents)
        if index >= len(SLOTS):
            raise ValueError("test submission budget exhausted")
        if any(not (root / f"job-{i}.id").is_file() for i in range(index)):
            raise ValueError("an earlier scheduler outcome is unknown")
        prior = [(root / f"job-{i}.id").read_text().strip() for i in range(index)]
        if index == 1 and dependency != f"afterany:{prior[0]}" or index != 1 and dependency:
            raise ValueError("dependency does not match this run's exact parent")
        if index >= 2:
            for number, job in enumerate(prior):
                comment = load_intent(root / f"intent-{number}.json")["comment"]
                record = query_job(job)
                if not belongs(record, policy, job, comment) or record.get("JobState") not in TERMINAL or live_job(job):
                    raise ValueError("earlier owned fixture jobs have not reached terminal state")
        preflight(policy)
        script = guard_script(root, source, SLOTS[index], index)
        comment = f"{root.name}-{index}"
        remaining(root)
        save_new(root / f"intent-{index}.json", json.dumps({"comment": comment, "time": int(time.time())}))
        argv = ["--parsable", f"--account={policy['account']}", "--partition=general", "--qos=normal",
                "--nodes=1", "--ntasks=1", "--gres=gpu:1", "--time=00:05:00", f"--nodelist={policy['node']}",
                "--no-requeue", "--export=NIL", f"--comment={comment}"]
        if dependency:
            argv += [f"--dependency={dependency}", "--kill-on-invalid-dep=yes"]
        job = call("sbatch", *argv, str(script), timeout=min(15, remaining(root)))
        if not JOB.fullmatch(job):
            raise ValueError("scheduler did not return a single unqualified job ID")
        save_new(root / f"job-{index}.id", job + "\n")
        print(job)


def cleanup(root, policy):
    with (root / "submit.lock").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not (root / "closing").exists():
            save_new(root / "closing", "closed to submissions\n")
        return cleanup_closed(root, policy)


def cleanup_closed(root, policy):
    errors = []
    count = len(list(root.glob("intent-*.json")))
    for number in range(count):
        comment = load_intent(root / f"intent-{number}.json")["comment"]
        try:
            id_file = root / f"job-{number}.id"
            if id_file.exists():
                job = id_file.read_text().strip()
                if not JOB.fullmatch(job):
                    raise ValueError("invalid recorded job ID")
            else:
                jobs = call("squeue", "-h", "-u", policy["user"], "-o", "%i|%k")
                matches = [row.split("|")[0] for row in jobs.splitlines() if row.endswith(f"|{comment}")]
                if len(matches) != 1 or not JOB.fullmatch(matches[0]):
                    raise ValueError("submission outcome is unresolved")
                job = matches[0]
            print(f"fixture job {number}: {job}", flush=True)
            metadata = query_job(job)
            if not belongs(metadata, policy, job, comment):
                raise ValueError("cannot establish exact job ownership")
            if metadata.get("JobState") not in TERMINAL or live_job(job):
                call("scancel", job)
                for _ in range(8):
                    time.sleep(1)
                    metadata = query_job(job)
                    if belongs(metadata, policy, job, comment) and metadata.get("JobState") in TERMINAL and not live_job(job):
                        break
                else:
                    raise ValueError("cancellation is unconfirmed")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            errors.append(f"fixture job {number}: {error}")
    if errors:
        raise ValueError("; ".join(errors))
    print(f"Verified cleanup of {count} fixture jobs", flush=True)
    shutil.rmtree(root)


def run_bounded(script, seconds, token):
    import signal

    limit = int(seconds)
    if not 1 <= limit <= 900 or token != "--live":
        raise ValueError("invalid fixture deadline")
    deadline = int(time.time()) + limit

    def stop_requested(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_requested)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("AE_", "GIT_")) and key not in ("BASH_ENV", "ENV")}
    env["AE_IT_DEADLINE"] = str(deadline)
    proc = subprocess.Popen(["bash", script, "--live-child"], start_new_session=True, env=env)
    try:
        sys.exit(proc.wait(timeout=limit))
    except (KeyboardInterrupt, subprocess.TimeoutExpired):
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=4)
            print("fixture cleanup timed out; reconcile the printed private manifest", file=sys.stderr)
        sys.exit(124)


def main(operation, *args):
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    if operation == "bound-run" and len(args) == 3:
        run_bounded(*args)
        return
    if operation == "snapshot-policy" and len(args) == 2:
        policy = read_policy(Path(args[0]))
        save_new(Path(args[1]), json.dumps(policy, sort_keys=True) + "\n")
        print(policy["user"])
        return
    if not re.fullmatch(r"ae-it\.[A-Za-z0-9]+", root.name) or root.stat().st_mode & 0o077:
        raise ValueError("guard requires a private per-run directory")
    policy = policy_for(root)
    if operation == "preflight" and not args:
        preflight(policy)
    elif operation == "submit" and len(args) in (1, 2):
        submit(root, policy, Path(args[0]), *args[1:])
    elif operation == "verify" and len(args) == 2 and args[0] in tuple(map(str, range(len(SLOTS)))):
        verify(root, policy, *args)
    elif operation == "cleanup" and not args:
        cleanup(root, policy)
    else:
        raise ValueError("unrecognized fixture operation")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"fixture guard: {error}")
