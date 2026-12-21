"""Serialize local submissions per workspace and acceptances per checkout."""
import fcntl
import hashlib
import os
import subprocess
import sys
from pathlib import Path


def main(repo, executable, workspace, action, *args):
    if action == "submit":
        scope = hashlib.sha256(os.fsencode(workspace)).hexdigest()
    elif action == "accept":
        scope = "index"
    else:
        raise ValueError("unknown Git or submission operation")
    name = subprocess.check_output(["git", "-C", repo, "rev-parse", "--path-format=absolute",
                                    "--git-path", f"ae-{action}-{scope}.lease"]).rstrip(b"\n")
    with os.fdopen(os.open(Path(os.fsdecode(name)), os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600), "r+b") as lease:
        fcntl.flock(lease.fileno(), fcntl.LOCK_EX)
        fd = lease.fileno()
        env = dict(os.environ, AE_OPERATION_LEASE=str(fd), AE_OPERATION_LOCK=action)
        return subprocess.run([executable, "-w", workspace, action, *args], pass_fds=(fd,), env=env).returncode


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
