#!/usr/bin/env python3
"""Local lease and submission journal for an opt-in top-up fixture."""
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


EXP = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")
JOB = re.compile(r"[1-9][0-9]*")
GPU_TRES = re.compile(r"(?:gres[:/])?gpu(?::([A-Za-z0-9_.-]+))?[:=]([0-9]+)", re.I)
ALLOCATING = {"RUNNING", "SUSPENDED", "COMPLETING", "CONFIGURING", "RESIZING", "SIGNALING", "STAGE_OUT"}
MOVABLE = {"None", "Priority", "Resources", "QOSMaxGRESPerUser"}


def replace(path, payload):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def state_dir(repo, workspace):
    key = hashlib.sha256(os.fsencode(workspace.resolve(strict=True))).hexdigest()
    git_path = subprocess.check_output(
        ["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-path", f"ae-topup/{key}"],
        text=True, timeout=5,
    ).rstrip("\n")
    path = Path(git_path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def pending(path):
    try:
        return json.loads((path / "pending.json").read_bytes())
    except FileNotFoundError:
        return None


def ledger_bytes(ledger):
    try:
        return ledger.read_bytes()
    except FileNotFoundError:
        return b""


def begin(path, ledger, expid, receipt_key):
    if not EXP.fullmatch(expid) or ".." in expid or pending(path) is not None:
        raise ValueError("submission has an invalid experiment or an unresolved intent")
    before = ledger_bytes(ledger)
    intent = {"expid": expid, "time": int(time.time()), "ledger_bytes": len(before),
              "ledger_sha256": hashlib.sha256(before).hexdigest(), "receipt_key": receipt_key}
    replace(path / "pending.json", json.dumps(intent).encode())


def new_ledger_jobs(ledger, intent):
    data = ledger_bytes(ledger)
    offset = intent["ledger_bytes"]
    if len(data) < offset or hashlib.sha256(data[:offset]).hexdigest() != intent["ledger_sha256"]:
        raise ValueError("the ledger changed before the unresolved attempt")
    jobs = set()
    for line in data[offset:].splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError("invalid ledger entry after the unresolved attempt") from error
        if row.get("expid") == intent["expid"]:
            jobs.add(row.get("jobid"))
    return jobs


def resolve(path, ledger, job, *route):
    intent = pending(path)
    if intent is None:
        raise ValueError("no pending submission to resolve")
    experiment = intent["expid"]
    jobs = new_ledger_jobs(ledger, intent)
    if job == "confirmed-absent":
        if jobs:
            raise ValueError("the experiment already has a new ledger job")
    else:
        if not JOB.fullmatch(job) or jobs != {job}:
            raise ValueError("the resolved job is not the only new experiment ledger entry")
        if route:
            if len(route) != 2 or any(not EXP.fullmatch(part) for part in route) or route[0] == route[1]:
                raise ValueError("invalid top-up routing evidence")
            routing = {"expid": experiment, "job_id": job, "submitted_partition": route[0], "wanted_partition": route[1]}
            replace(path / "routing-notice.json", json.dumps(routing).encode())
        key = intent.get("receipt_key", "done")
        if not re.fullmatch(r"done(?:-[0-9a-f]{64})?", key):
            raise ValueError("invalid submission receipt key")
        done = path / key
        previous = done.read_bytes() if done.exists() else b""
        if experiment.encode() not in previous.splitlines():
            replace(done, previous + experiment.encode() + b"\n")
    # An interrupted receipt can leave both done and pending. Repeating receipt is safe.
    replace(path / "pending.json", b"null")


def signal_group(proc, signum):
    try:
        os.killpg(proc.pid, signum)
    except ProcessLookupError:
        pass


def stop(proc):
    signal_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=4)
    except subprocess.TimeoutExpired:
        pass
    signal_group(proc, signal.SIGKILL)
    proc.wait(timeout=4)


def start(path, workspace, script, queue, interval, lease, token, generation):
    if pending(path) is not None:
        raise ValueError("a scheduler submission needs reconciliation before restart")
    queue = (workspace / queue).resolve(strict=True)
    if workspace not in queue.parents or not queue.is_file():
        raise ValueError("the durable queue must be a file inside the workspace")
    data = queue.read_bytes()
    if data and not data.endswith(b"\n"):
        raise ValueError("the durable queue needs a trailing newline")
    for line in data.decode().splitlines():
        if not line:
            continue
        exp, dest, after = line.split("|")
        if (not EXP.fullmatch(exp) or ".." in exp or dest not in ("main", "gen")
                or (after != "-" and not all(EXP.fullmatch(d) and ".." not in d for d in after.split(",")))):
            raise ValueError("invalid durable queue entry")
    snapshot = path / "queue"
    if snapshot.exists() and data != snapshot.read_bytes():
        raise ValueError("queue changed since it was enrolled; preserve and reconcile the enrolled queue first")
    if not snapshot.exists():
        replace(snapshot, data)
    stop_request = path / f"stop-{token}"
    if stop_request.exists():
        return 0
    command = ["bash", script, "-w", str(workspace), "--lease-worker", str(snapshot), interval]
    return supervise(command, path, lease, generation, stop_request)


def supervise(command, path, lease, generation, stop_request):
    env = dict(os.environ, AE_TOPUP_DIR=str(path), AE_TOPUP_LEASE=str(lease))
    read_fd, write_fd = os.pipe()
    command = [sys.executable, __file__, "watchdog", str(read_fd), str(lease), str(generation),
               str(stop_request), *command]
    try:
        proc = subprocess.Popen(command, env=env, pass_fds=(read_fd, lease, generation),
                                stdin=subprocess.DEVNULL)
    except BaseException:
        os.close(write_fd)
        raise
    finally:
        os.close(read_fd)
    try:
        return proc.wait()
    finally:
        os.close(write_fd)
        if proc.poll() is None:
            proc.wait(timeout=10)


def watchdog(liveness, lease, generation, stop_path, *command):
    owner = int(liveness)
    stop_path = Path(stop_path)
    if select.select([owner], [], [], 0)[0] or stop_path.exists():
        return 0
    identity = {"generation": stop_path.name.removeprefix("stop-"), "pid": os.getpid()}
    replace(stop_path.parent / "watchdog.json", json.dumps(identity).encode())
    reader, writer = os.pipe()
    env = dict(os.environ, AE_TOPUP_WATCHDOG=str(reader))
    try:
        proc = subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL, env=env,
                                pass_fds=(int(lease), int(generation), reader))
    except BaseException:
        os.close(writer)
        raise
    finally:
        os.close(reader)
    try:
        while proc.poll() is None:
            if stop_path.exists() or select.select([owner], [], [], 0.2)[0]:
                return 0
        return proc.returncode
    finally:
        os.close(writer)
        # Let run_child observe EOF and reap its own process group before
        # considering a forced stop of the controller group.
        if proc.poll() is None:
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                stop(proc)


def run_child(watchdog, *command, timeout=None):
    owner = int(watchdog)
    if select.select([owner], [], [], 0)[0]:
        return 4
    deadline = None if timeout is None else time.monotonic() + timeout
    proc = subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL)
    try:
        while proc.poll() is None:
            expired = deadline is not None and time.monotonic() >= deadline
            if expired or select.select([owner], [], [], 0.2)[0]:
                stop(proc)
                return 4
        return proc.returncode
    finally:
        if proc.poll() is None:
            stop(proc)


def gpu_count(tres):
    untyped, typed = [], []
    for entry in re.sub(r"\([^()]*\)", "", tres).split(","):
        match = GPU_TRES.fullmatch(entry)
        if match:
            (typed if match[1] else untyped).append(int(match[2]))
        elif re.match(r"(?:gres[:/])?gpu(?:[:=]|$)", entry, re.I):
            raise ValueError("unrecognized GPU request")
    if len(untyped) > 1 or (untyped and typed and untyped[0] != sum(typed)):
        raise ValueError("inconsistent GPU request")
    return untyped[0] if untyped else sum(typed)


def idle_move(main, general, quota, cap, queue, ledger):
    """Find one owned pending GPU job that fits available general capacity."""
    rows = [row.split("|") for row in sys.stdin.read().splitlines() if row]
    gen = [row for row in rows if row[1] == general]
    if int(cap) and len(gen) >= int(cap):
        return
    allocated = sum(gpu_count(r[5]) * int(r[6]) for r in gen if r[2] in ALLOCATING)
    available = int(quota) - allocated
    if available <= 0:
        return

    def eligible(r):
        return r[2] == "PENDING" and r[3] in MOVABLE and r[7] in ("", "NULL", "(null)")

    if any(eligible(row) and 0 < gpu_count(row[5]) * int(row[6]) <= available for row in gen):
        return
    latest = {}
    for line in ledger_bytes(ledger).splitlines():
        record = json.loads(line)
        latest[record["expid"]] = record["jobid"]
    candidates = {row[0]: row for row in rows if row[1] == main and eligible(row)
                  and JOB.fullmatch(row[0]) and 0 < gpu_count(row[5]) * int(row[6]) <= available}
    for line in queue.read_text().splitlines():
        exp = line.split("|", 1)[0]
        job = latest.get(exp)
        if job in candidates and candidates[job][4] == f"ae-{exp}":
            print(f"{job}|{exp}|{allocated}")
            return


def active_generation(path):
    try:
        with (path / "active").open("r", encoding="ascii") as generation:
            try:
                fcntl.flock(generation, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                current = generation.read()
            else:
                return None
    except FileNotFoundError:
        return None
    if not re.fullmatch(r"[0-9a-f]{32}", current):
        raise ValueError("invalid active top-up generation")
    return current


def watchdog_pid(path, current):
    if not current:
        return None
    try:
        record = json.loads((path / "watchdog.json").read_bytes())
    except FileNotFoundError:
        return None
    return record["pid"] if record["generation"] == current else None


def main(repo, workspace, ledger, operation, *args):
    os.umask(0o077)
    workspace = workspace.resolve(strict=True)
    path = state_dir(repo, workspace)
    if operation in ("begin", "after"):
        lease = int(os.environ["AE_TOPUP_LEASE"])
        if os.environ["AE_TOPUP_DIR"] != str(path) or not os.path.samestat(
            os.fstat(lease), (path / "lease").stat()
        ):
            raise ValueError("no active top-up lease")
        if operation == "begin":
            key = os.environ.get("AE_TOPUP_RECEIPTS", "done")
            if not re.fullmatch(r"done(?:-[0-9a-f]{64})?", key):
                raise ValueError("invalid submission receipt key")
            begin(path, ledger, args[0], key)
        else:
            if not (len(args) == 1 and args[0] == "confirmed-absent") and not (args and JOB.fullmatch(args[0])):
                raise ValueError("missing scheduler job ID")
            resolve(path, ledger, *args)
        return 0
    lease = os.open(path / "lease", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        active = False
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            active = True
        if operation == "status":
            current = active_generation(path) if active else None
            queue = path / "queue"
            digest = hashlib.sha256(queue.read_bytes()).hexdigest() if queue.exists() else None
            routing = path / "routing-notice.json"
            print(json.dumps({"schema": 1, "active": active, "pending": pending(path), "queue_sha256": digest,
                              "watchdog_pid": watchdog_pid(path, current),
                              "last_route_mismatch": json.loads(routing.read_bytes()) if routing.is_file() else None}))
        elif operation == "stop":
            if active:
                current = active_generation(path)
                if not current:
                    raise ValueError("top-up lease is starting or finishing; no stop was recorded")
                replace(path / f"stop-{current}", b"requested\n")
        elif active:
            raise ValueError("another durable top-up owns the workspace lease")
        elif operation in ("start", "legacy"):
            if operation == "legacy" and ((path / "queue").exists() or pending(path) is not None):
                raise ValueError("workspace enrolled in durable top-up. Reconcile with durable commands.")
            token = secrets.token_hex(16)
            tmp = path / f"active-{token}"
            with tmp.open("x", encoding="ascii") as generation:
                fcntl.flock(generation, fcntl.LOCK_EX | fcntl.LOCK_NB)
                generation.write(token)
                generation.flush()
                os.replace(tmp, path / "active")
                try:
                    if operation == "legacy":
                        script, *queue_args = args
                        canonical_queue = (workspace / queue_args[0]).resolve(strict=True)
                        key = hashlib.sha256(os.fsencode(canonical_queue)).hexdigest()
                        command = ["bash", script, "-w", str(workspace), "--legacy-worker", f"done-{key}", *queue_args]
                        return supervise(command, path, lease, generation.fileno(), path / f"stop-{token}")
                    return start(path, workspace, *args, lease, token, generation.fileno())
                finally:
                    (path / f"stop-{token}").unlink(missing_ok=True)
        elif operation == "resolve":
            resolve(path, ledger, *args)
        else:
            raise ValueError("unknown durable top-up command")
        return 0
    finally:
        os.close(lease)


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    try:
        if sys.argv[1] == "watchdog":
            sys.exit(watchdog(*sys.argv[2:]))
        if sys.argv[1] == "alive":
            sys.exit(bool(select.select([int(sys.argv[2])], [], [], float(sys.argv[3]))[0]))
        if sys.argv[1] == "child":
            sys.exit(run_child(*sys.argv[2:]))
        if sys.argv[1] == "bounded":
            sys.exit(run_child(*sys.argv[2:], timeout=120))
        if sys.argv[1] == "idle":
            idle_move(*sys.argv[2:6], *(Path(value) for value in sys.argv[6:]))
            sys.exit(0)
        sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:]))
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"durable top-up: {error}")
    except KeyboardInterrupt:
        sys.exit(130)
