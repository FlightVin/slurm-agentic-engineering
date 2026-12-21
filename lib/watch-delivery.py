#!/usr/bin/env python3
"""Persist and replay watcher deliveries for an explicitly selected fixture."""
import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def output(kind, status, **data):
    print(json.dumps({"schema": 1, "type": kind, **data}), flush=True)
    return status


def replace_state(path, state):
    fd, tmp = tempfile.mkstemp(prefix=".delivery-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        fd_dir = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd_dir)
        finally:
            os.close(fd_dir)
    finally:
        Path(tmp).unlink(missing_ok=True)


def read_events(path):
    fields = path.read_bytes().decode("utf-8", "surrogateescape").split("\0")
    if fields.pop() or len(fields) % 4:
        raise ValueError("incomplete event records")
    events = []
    for kind, a, b, c in zip(fields[::4], fields[1::4], fields[2::4], fields[3::4]):
        if kind == "group":
            events.append({"type": kind, "label": a, "completed": int(b), "target": int(c)})
        elif kind in ("failed", "completed") and re.fullmatch(r"[0-9]+", a):
            events.append({"type": kind, "job_id": a, "name": b, "state": c})
        else:
            raise ValueError("invalid event record")
    return events


def run_watcher(command, env, lease):
    owner, liveness = os.pipe()
    env["AE_WATCH_DELIVERY_OWNER"] = str(owner)
    try:
        proc = subprocess.Popen(["bash", *command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                start_new_session=True, env=env, pass_fds=(lease, owner))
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
    workspace_id = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    git_path = subprocess.check_output(
        ["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-path", f"ae-watch/{workspace_id}"],
        text=True, timeout=5,
    ).rstrip("\n")
    state_dir = Path(git_path)
    state_dir.mkdir(parents=True, exist_ok=True)
    path = state_dir / "delivery.json"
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
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
                state = json.load(f)
        except FileNotFoundError:
            known = watermark.read_bytes() if watermark.exists() else b""
            state = {"schema": 1, "pending": None, "watermark": known.decode("utf-8", "surrogateescape"),
                     "last_receipt": None}
        if state["schema"] != 1:
            raise ValueError("incompatible watcher state")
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
        sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), *sys.argv[4:]))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(output("error", 2, message=f"watcher delivery unavailable ({type(error).__name__})"))
    except KeyboardInterrupt:
        sys.exit(130)
