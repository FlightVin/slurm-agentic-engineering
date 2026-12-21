"""Local state shared by the watcher and its relay."""
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path


def replace_state(path, state):
    fd, tmp = tempfile.mkstemp(prefix=".state-", dir=path.parent)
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


def state_for(repo, workspace):
    workspace_id = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    git_path = subprocess.check_output(
        ["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-path", f"ae-watch/{workspace_id}"],
        text=True, timeout=5,
    ).rstrip("\n")
    return workspace_id, Path(git_path)


def read_state(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        state = json.load(f)
    if state["schema"] != 1:
        raise ValueError("incompatible watcher state")
    return state
