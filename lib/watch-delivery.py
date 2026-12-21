#!/usr/bin/env python3
"""Persist and replay scheduler deliveries for one workspace."""
import fcntl
import hashlib
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
from watch_state import read_state, replace_state, state_for


def output(kind, status, **data):
    print(json.dumps({"schema": 1, "type": kind, **data}), flush=True)
    return status


def read_events(path):
    fields = path.read_bytes().decode("utf-8", "surrogateescape").split("\0")
    if fields.pop() or len(fields) % 5:
        raise ValueError("incomplete event records")
    events = []
    for kind, a, b, c, attempt in zip(*(fields[i::5] for i in range(5))):
        if kind == "group":
            events.append({"type": kind, "label": a, "completed": int(b), "target": int(c)})
        elif kind in ("failed", "completed", "preempted", "restarted") and re.fullmatch(r"[0-9]+", a):
            event = {"type": kind, "job_id": a, "name": b, "state": c}
            if attempt and attempt != "0":
                event["restarts"] = int(attempt)
            events.append(event)
        else:
            raise ValueError("invalid event record")
    return events


def kill_group(proc, signum):
    try:
        os.killpg(proc.pid, signum)
    except ProcessLookupError:
        pass


def owner_fds(value):
    return [int(fd) for fd in value.split(",") if fd]


def bounded_query(seconds, owner, *argv):
    owner = owner_fds(owner)
    deadline = time.monotonic() + int(seconds)
    if select.select(owner, [], [], 0)[0]:
        return 124
    proc = subprocess.Popen(argv, start_new_session=True)
    try:
        while proc.poll() is None:
            left = deadline - time.monotonic()
            if left <= 0 or select.select(owner, [], [], min(0.1, left))[0]:
                return 124
        return proc.returncode
    finally:
        if proc.returncode is None:
            kill_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
            kill_group(proc, signal.SIGKILL)
            proc.wait()


def run_watcher(command, env, lease):
    relay_owner = owner_fds(env.get("AE_WATCH_RELAY_OWNER", ""))
    if len(relay_owner) > 1 or any(fd < 3 or not stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in relay_owner):
        raise ValueError("invalid relay owner descriptor")
    owner, liveness = os.pipe()
    env["AE_WATCH_DELIVERY_OWNER"] = str(owner)
    try:
        proc = subprocess.Popen(["bash", *command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                start_new_session=True, env=env, pass_fds=(lease, owner, *relay_owner))
    except BaseException:
        os.close(liveness)
        raise
    finally:
        os.close(owner)
    try:
        raw = proc.communicate()[0]
        return proc.returncode, raw.decode("utf-8", "surrogateescape")
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
        except ProcessLookupError:
            pass
        raise
    finally:
        os.close(liveness)


def watch(command, position, workspace, lease, state_path, state):
    if state["pending"] is not None:
        return output("event", 0, **state["pending"]["delivery"])
    with tempfile.TemporaryDirectory() as tmp:
        files = Path(tmp)
        watermark = files / "watermark"
        watermark.write_bytes(state["watermark"].encode("utf-8", "surrogateescape"))
        worker = list(command)
        if position < 1 or position >= len(worker) or worker[position] != "--event-json":
            raise ValueError("invalid delivery option position")
        worker[position] = "--delivery-worker"
        env = dict(os.environ, AE_WATCH_DELIVERY_DIR=str(files), AE_WATCH_DELIVERY_LEASE=str(lease),
                   AE_WATCH_DELIVERY_WORKSPACE=str(workspace))
        rc, text = run_watcher(worker, env, lease)
        updated = watermark.read_bytes().decode("utf-8", "surrogateescape")
        if rc == 4:
            return output("query_error", 4)
        if rc == 3:
            kind = "idle"
        elif rc == 0 and text.startswith("ae-watch: expired"):
            kind = "expired"
        elif rc == 0 and text.startswith("JOB EVENT:"):
            batch = read_events(files / "events")
            if not batch:
                raise ValueError("watcher reported an empty event")
            workspace_key = hashlib.sha256(os.fsencode(workspace)).hexdigest()
            scope = workspace_key.encode("ascii") + b"\0" + updated.encode("utf-8", "surrogateescape")
            ident = hashlib.sha256(scope).hexdigest()
            delivery = {"id": ident, "workspace_id": workspace_key, "events": batch,
                        "message": text.rstrip("\n")}
            state["pending"] = {"delivery": delivery, "watermark": updated}
            replace_state(state_path, state)
            return output("event", 0, **delivery)
        else:
            return output("error", 2, message="watcher failed to produce a delivery")
        if updated != state["watermark"] or not state_path.exists():
            state["watermark"] = updated
            replace_state(state_path, state)
        return output(kind, rc)


def receipt(identifier, state_path, state):
    pending = state["pending"]
    if pending is not None and pending["delivery"]["id"] == identifier:
        state.update(pending=None, watermark=pending["watermark"], last_receipt=identifier)
        replace_state(state_path, state)
    elif state["last_receipt"] != identifier:
        return output("error", 2, message="receipt does not match a delivered event")
    return output("receipt", 0, id=identifier)


def main(repo, workspace, watermark, operation, *args):
    os.umask(0o077)
    workspace = workspace.resolve(strict=True)
    _, state_dir = state_for(repo, workspace)
    path = state_dir / "delivery.json"
    if operation == "pending":
        try:
            pending = read_state(path)["pending"]
        except FileNotFoundError:
            pending = None
        return output("event", 0, **pending["delivery"]) if pending else output("empty", 0)
    state_dir.mkdir(parents=True, exist_ok=True)
    lease = os.open(state_dir / "lease", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if operation == "text":
                print("ae-watch: another watcher owns this workspace", file=sys.stderr)
                return 2
            return output("busy", 2)
        if operation == "text":
            if os.path.lexists(path):
                print("ae-watch: workspace enrolled in JSON delivery. Use --event-json.", file=sys.stderr)
                return 2
            env = dict(os.environ, AE_WATCH_DELIVERY_LEASE=str(lease),
                       AE_WATCH_DELIVERY_WORKSPACE=str(workspace))
            os.set_inheritable(lease, True)
            os.execvpe("bash", ["bash", args[0], "--text-worker", *args[1:]], env)
        try:
            state = read_state(path)
        except FileNotFoundError:
            known = watermark.read_bytes() if watermark.exists() else b""
            state = {"schema": 1, "pending": None, "watermark": known.decode("utf-8", "surrogateescape"),
                     "last_receipt": None}
        if operation == "receipt":
            return receipt(args[0], path, state)
        return watch(args[1:], int(args[0]) + 1, workspace, lease, path, state)
    finally:
        os.close(lease)


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    try:
        if sys.argv[1] == "--query":
            sys.exit(bounded_query(*sys.argv[2:]))
        if sys.argv[1] == "--alive":
            sys.exit(bool(select.select(owner_fds(sys.argv[2]), [], [], float(sys.argv[3]))[0]))
        sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:]))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(output("error", 2, message=f"watcher delivery unavailable ({type(error).__name__})"))
    except KeyboardInterrupt:
        sys.exit(130)
