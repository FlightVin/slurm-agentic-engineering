#!/usr/bin/env python3
"""Serialize standby submissions at the shared workspace root."""

import argparse
import fcntl
import json
import os
import pwd
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
JOB_ID = re.compile(r"[1-9][0-9]*")
SUBMISSION = re.compile(r"([1-9][0-9]*)(?:;[A-Za-z0-9_.-]+)?")
COMMENT = re.compile(r"ae-standby-[0-9a-f]{32}")
TERMINAL = {"CANCELLED", "COMPLETED", "DEADLINE", "FAILED", "OUT_OF_MEMORY", "REVOKED", "TIMEOUT"}
LEGACY = {"name", "partition", "qos", "comment", "created"}
INTENT = LEGACY | {"account", "node", "cpus", "gpus", "job_id", "phase"}


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_file(path, data, mode=0o600):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            os.fchmod(output.fileno(), mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def private_directory(path):
    path.mkdir(exist_ok=True, mode=0o700)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError(f"{path} must be an owned private directory")


def scheduler(*args):
    # Configuration fields and the controller select the route. Inherited
    # Slurm client options could select another account, node or cluster.
    env = {key: value for key, value in os.environ.items()
           if key not in {"AE_ROOT", "BASH_ENV", "ENV", "SSH_AUTH_SOCK"}
           and not key.startswith(("SLURM_", "SBATCH_", "SQUEUE_", "GIT_", "AE_STANDBY_"))}
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=45, env=env)


def snapshot(names, states):
    try:
        reply = scheduler("squeue", "--local", "--me", "-h", "-n", ",".join(names),
                          "-t", states, "-o", "%i|%j|%P|%q|%k")
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError("squeue failed; standby count is unknown") from error
    jobs = [row.split("|", 4) for row in reply.stdout.splitlines()]
    if any(len(row) != 5 or not JOB_ID.fullmatch(row[0]) or not NAME.fullmatch(row[1])
           or not NAME.fullmatch(row[2]) for row in jobs):
        raise ValueError("invalid squeue rows; standby count is unknown")
    if len({row[0] for row in jobs}) != len(jobs):
        raise ValueError("duplicate squeue rows; standby count is unknown")
    return jobs


def read_intent(path):
    try:
        with path.open("r", encoding="utf-8") as source:
            intent = json.load(source)
    except FileNotFoundError:
        return None
    if (not isinstance(intent, dict) or set(intent) not in (LEGACY, INTENT)
            or not all(NAME.fullmatch(intent[key]) for key in ("name", "partition", "qos"))
            or not COMMENT.fullmatch(intent["comment"]) or type(intent["created"]) is not int):
        raise ValueError("invalid standby submission journal")
    if set(intent) == INTENT and (
        any(value and not NAME.fullmatch(value) for value in (intent["account"], intent["node"]))
        or type(intent["cpus"]) is not int or intent["cpus"] < 1
        or type(intent["gpus"]) is not int or intent["gpus"] < 0
        or intent["phase"] not in ("submit", "release")
        or (intent["job_id"] is not None and not JOB_ID.fullmatch(intent["job_id"]))
        or (intent["phase"] == "release" and intent["job_id"] is None)
    ):
        raise ValueError("invalid standby request or release intent")
    return intent


def write_intent(state, intent):
    write_file(state / "pending.json", (json.dumps(intent) + "\n").encode())


def record_receipt(state, intent, job_id):
    receipt = dict(intent, job_id=job_id)
    write_file(state / f"{intent['comment']}.json", (json.dumps(receipt) + "\n").encode())
    (state / "pending.json").unlink()
    sync_directory(state)


def job_record(job_id, intent):
    reply = scheduler("scontrol", "-o", "show", "job", job_id)
    lines = reply.stdout.splitlines()
    if len(lines) != 1:
        raise ValueError("scheduler did not return one exact standby record")
    entries = re.findall(r"(?:^|\s)([A-Za-z][A-Za-z0-9_./:-]*)=(\S*)", lines[0])
    job = dict(entries)
    uid = os.geteuid()
    owner = pwd.getpwuid(uid).pw_name
    expected = {"JobId": job_id, "JobName": intent["name"], "Partition": intent["partition"],
                "QOS": intent["qos"], "Comment": intent["comment"], "UserId": f"{owner}({uid})"}
    if len(job) != len(entries) or any(job.get(key) != value for key, value in expected.items()):
        raise ValueError(f"standby {job_id} does not match the exact journaled identity and route")
    return job


def requested_resources(job, intent):
    pairs = [item.partition("=") for item in job.get("ReqTRES", "").split(",")]
    tres = {key: value for key, sep, value in pairs if sep}
    expected_gpus = str(intent["gpus"])
    typed = [value for key, value in tres.items() if key.startswith("gres/gpu:")]
    if (len(tres) != len(pairs) or tres.get("cpu") != str(intent["cpus"]) or tres.get("node") != "1"
            or tres.get("gres/gpu", "0") != expected_gpus
            or any(key.startswith("gres/") and key != "gres/gpu" and not key.startswith("gres/gpu:") for key in tres)
            or any(not value.isdecimal() for value in typed)
            or (typed and sum(map(int, typed)) != intent["gpus"])):
        return False
    return (job.get("NumCPUs") == str(intent["cpus"]) and job.get("NumNodes") in ("1", "1-1")
            and job.get("NumTasks", "1") == "1")


def release(state, intent, job):
    job_id = intent["job_id"]
    empty = {None, "", "None", "(null)"}
    if (job.get("JobState") != "PENDING" or job.get("Priority") != "0"
            or job.get("Reason") != "JobHeldUser"
            or not NAME.fullmatch(job.get("Account", ""))
            or (intent["account"] and job["Account"] != intent["account"])
            or (intent["node"] and job.get("ReqNodeList") != intent["node"])
            or (not intent["node"] and job.get("ReqNodeList") not in empty)
            or job.get("Reservation") not in empty or job.get("Requeue") != "1"
            or not requested_resources(job, intent)):
        raise ValueError(f"standby {job_id} failed held placement or resource verification; inspect the pending intent")
    intent = dict(intent, phase="release")
    write_intent(state, intent)
    try:
        scheduler("scontrol", "release", job_id)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"standby {job_id} release outcome unknown; run ae pool to reconcile before any new submission") from error
    record_receipt(state, intent, job_id)


def reconcile(state, intent, jobs, confirmation):
    if intent is None:
        if confirmation:
            raise ValueError("no pending standby intent to resolve")
        return
    if confirmation and confirmation != intent["comment"]:
        raise ValueError("standby confirmation does not match the pending comment")
    found = [row for row in jobs if row[4] == intent["comment"]]
    expected = [intent[key] for key in ("name", "partition", "qos")]
    job_id = intent.get("job_id")
    if found and (len(found) != 1 or found[0][1:4] != expected or (job_id and found[0][0] != job_id)):
        raise ValueError(f"standby submission {intent['comment']} does not match the journaled route or ID")
    if found:
        job_id = found[0][0]
    if not job_id and not confirmation:
        raise ValueError(f"standby submission {intent['comment']} ({intent['name']}) needs reconciliation. "
                         "Check this exact comment in Slurm and accounting before trying again. "
                         "If confirmed absent, run ae pool --confirm-absent with that comment.")
    job = None
    if job_id:
        try:
            job = job_record(job_id, intent)
        except (OSError, subprocess.SubprocessError) as error:
            if not confirmation or found:
                raise ValueError(f"standby {job_id} needs reconciliation; scheduler record unavailable") from error
    if confirmation:
        if found or (job and job.get("JobState") not in TERMINAL):
            raise ValueError("standby confirmation conflicts with a visible live job")
        record_receipt(state, intent, None)
        print(f"  recorded confirmed absence for {confirmation}", flush=True)
        return
    if "phase" not in intent or job.get("JobState") in TERMINAL:
        record_receipt(state, intent, job_id)
    elif intent["phase"] == "release":
        released = job.get("JobState") == "RUNNING" or (job.get("JobState") == "PENDING" and
                    job.get("Priority", "0").isdigit() and int(job.get("Priority", "0")) > 0
                    and job.get("Reason") not in ("JobHeldUser", "JobHeldAdmin"))
        if not released and not (state / f"{intent['comment']}.json").is_file():
            raise ValueError(f"standby {job_id} release remains unconfirmed; inspect the exact job before taking action")
        record_receipt(state, intent, job_id)
    else:
        intent = dict(intent, job_id=job_id)
        write_intent(state, intent)
        release(state, intent, job)
    print(f"  reconciled standby {job_id} ({intent['comment']})", flush=True)
    if job.get("JobState") not in TERMINAL:
        return [job_id, *expected, intent["comment"]]


def submit(root, state, tier, args):
    name, _, partition, qos, gpus, cpus, limit = tier
    comment = "ae-standby-" + secrets.token_hex(16)
    intent = {"name": name, "partition": partition, "qos": qos, "account": args.account, "node": args.node,
              "cpus": int(cpus), "gpus": int(gpus), "job_id": None, "phase": "submit",
              "comment": comment, "created": int(time.time())}
    options = []
    if int(gpus):
        options.append(f"--gres=gpu:{int(gpus)}")
    if args.exclude:
        options.append(f"--exclude={args.exclude}")
    for key, value in (("account", args.account), ("nodelist", args.node)):
        if value:
            options.append(f"--{key}={value}")
    write_intent(state, intent)
    exports = (f"ALL,AE_ROOT={root},AE_STANDBY_PARTITION={partition},AE_STANDBY_QOS={qos},"
               f"AE_STANDBY_ACCOUNT={args.account},AE_STANDBY_NODE={args.node}")
    try:
        reply = scheduler("sbatch", "--parsable", "--hold", "--nodes=1", "--ntasks=1", "-p", partition, "-q", qos, *options,
                          "-c", str(int(cpus)), "-t", limit, "-J", name, "--requeue",
                          f"--signal={args.signal}", "--open-mode=append", f"--comment={comment}",
                          f"--export={exports}", "-o", str(root / "out" / f"%j_{name}.out"),
                          str(root / "standby.sh"))
        match = SUBMISSION.fullmatch(reply.stdout.strip())
        if not match:
            raise ValueError("no scheduler job ID in reply")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(f"standby submission outcome unknown for {comment}; no subsequent standby was submitted. "
                         "Run ae pool again to reconcile the exact Slurm comment.") from error
    job_id = match[1]
    intent = dict(intent, job_id=job_id)
    write_intent(state, intent)
    try:
        job = job_record(job_id, intent)
    except (OSError, subprocess.SubprocessError) as error:
        raise ValueError(f"standby {job_id} needs reconciliation; scheduler record unavailable") from error
    release(state, intent, job)
    print(f"  submitted {job_id} ({comment})", flush=True)


def run(args):
    root = args.root.resolve(strict=True)
    if args.root != root or not root.is_absolute() or "," in str(root) or "\n" in str(root):
        raise ValueError("standby root must be an absolute physical path without comma or newline")
    state = root / ".standby-pool"
    private_directory(state)
    lock = os.open(state / "lease", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another pool command owns the workspace standby lease") from error
        intent = read_intent(state / "pending.json")
        names = {row[0] for row in args.tier}
        if intent:
            names.add(intent["name"])
        if not names:
            if args.confirm_absent:
                raise ValueError("no pending standby intent to resolve")
            return
        jobs = snapshot(sorted(names), args.states)
        recovered = reconcile(state, intent, jobs, args.confirm_absent)
        if recovered and not any(row[0] == recovered[0] for row in jobs):
            jobs.append(recovered)
        if args.confirm_absent:
            return
        if any(int(row[1]) for row in args.tier):
            write_file(root / "standby.sh", args.script.read_bytes(), mode=0o700)
            (root / "out").mkdir(exist_ok=True)
        for tier in args.tier:
            name, want, partition, qos, _, _, _ = tier
            rows = [row for row in jobs if row[1:4] == [name, partition, qos]]
            if args.account or args.node:
                for row in rows:
                    job = job_record(row[0], dict(zip(("name", "partition", "qos", "comment"), row[1:])))
                    if ((args.account and job.get("Account") != args.account)
                            or (args.node and (job.get("ReqNodeList") != args.node or
                                                job.get("JobState") == "RUNNING" and job.get("BatchHost") != args.node))):
                        raise ValueError(f"standby {row[0]} does not match configured pins; reconcile before provisioning this tier")
            alive = len(rows)
            print(f"  standby[{name}]: {alive} alive, want {want}", flush=True)
            for _ in range(alive, int(want)):
                submit(root, state, tier, args)
    finally:
        os.close(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--states", required=True)
    parser.add_argument("--exclude", default="")
    parser.add_argument("--account", default="")
    parser.add_argument("--node", default="")
    parser.add_argument("--signal", required=True)
    parser.add_argument("--confirm-absent")
    parser.add_argument("--tier", action="append", nargs=7, default=[])
    args = parser.parse_args()
    try:
        if args.confirm_absent and not COMMENT.fullmatch(args.confirm_absent):
            raise ValueError("invalid standby comment")
        if any(value and not NAME.fullmatch(value) for value in (args.account, args.node)):
            raise ValueError("standby account and node must be single literal names")
        if len({tier[0] for tier in args.tier}) != len(args.tier):
            raise ValueError("standby tiers must have unique job names")
        for name, want, partition, qos, gpus, cpus, limit in args.tier:
            if (not all(NAME.fullmatch(value) for value in (name, partition, qos))
                    or not all(re.fullmatch(r"[0-9]+", value) for value in (want, gpus, cpus))
                    or int(cpus) < 1 or not re.fullmatch(r"[0-9]+(?:[-:][0-9]+)*", limit)):
                raise ValueError("invalid standby tier configuration")
        run(args)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"ae pool: {error}")


if __name__ == "__main__":
    main()
