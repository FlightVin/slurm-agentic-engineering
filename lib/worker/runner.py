#!/usr/bin/env python3
"""Run one Codex attempt for a trusted disposable fixture."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict


FIELDS = {
    "schema", "workspace", "investigation", "attempt", "job_id", "restart", "node",
    "branch", "base_sha", "brief_sha256", "mode", "provider", "timeout_seconds",
}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", re.ASCII)
TERMINATE_GRACE = 2
HEARTBEAT_SECONDS = 5
OUTPUT_LIMIT = 2 * 1024 * 1024


def read_input(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError(f"{path.name} must be a regular file")
        value = f.read(limit + 1)
    if len(value) > limit:
        raise ValueError(f"{path.name} exceeds its size limit")
    return value


def strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def manifest_for(attempt_dir, brief):
    data = json.loads(read_input(attempt_dir / "manifest.json", 16_384), object_pairs_hook=strict_object)
    if not isinstance(data, dict) or data.keys() != FIELDS or type(data["schema"]) is not int or data["schema"] != 1:
        raise ValueError("invalid worker manifest schema")
    for key in ("workspace", "investigation", "attempt", "node"):
        if not isinstance(data[key], str) or not NAME.fullmatch(data[key]):
            raise ValueError(f"invalid manifest {key}")
    if data["attempt"] != attempt_dir.name:
        raise ValueError("attempt does not match its directory")
    for key, minimum, maximum in (("job_id", 1, 2 ** 63 - 1), ("restart", 0, 2 ** 31 - 1),
                                   ("timeout_seconds", 1, 600)):
        if type(data[key]) is not int or not minimum <= data[key] <= maximum:
            raise ValueError(f"invalid manifest {key}")
    for key, length in (("base_sha", 40), ("brief_sha256", 64)):
        if not isinstance(data[key], str) or not re.fullmatch(rf"[0-9a-f]{{{length}}}", data[key]):
            raise ValueError(f"invalid manifest {key}")
    if data["brief_sha256"] != hashlib.sha256(brief).hexdigest():
        raise ValueError("brief hash does not match")
    if data["provider"] != "codex" or data["mode"] not in ("inspect", "fixture-edit"):
        raise ValueError("this runner supports only Codex inspect or fixture-edit")
    branch = data["branch"]
    if not isinstance(branch, str) or subprocess.run(
        ["git", "check-ref-format", f"refs/heads/{branch}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode:
        raise ValueError("invalid manifest branch")
    return data


def check_binding(data, repo, attempt_dir):
    if (data["job_id"], data["restart"], data["node"]) != (
        int(os.environ.get("SLURM_JOB_ID", "0")),
        int(os.environ.get("SLURM_RESTART_COUNT", "0")),
        os.environ.get("SLURMD_NODENAME"),
    ):
        raise ValueError("worker allocation or restart does not match the manifest")
    if repo == attempt_dir or repo in attempt_dir.parents or attempt_dir in repo.parents:
        raise ValueError("worker repository and attempt directory must be separate")

    git_dir = repo / ".git"
    if {entry.name for entry in repo.iterdir()} != {".git", "fixture.txt"} or not git_dir.is_dir() or git_dir.is_symlink():
        raise ValueError("fixture requires only fixture.txt and a standalone .git directory")
    for directory, dirs, files in os.walk(git_dir):
        if any((Path(directory) / name).is_symlink() for name in dirs + files):
            raise ValueError("worker fixture contains symlinked Git metadata")
    external = ("commondir", "gitdir", "config.worktree", "shallow", "info/grafts",
                "objects/info/alternates", "objects/info/http-alternates")
    if any((git_dir / name).exists() for name in external):
        raise ValueError("worker fixture cannot use external or shared Git metadata")
    hooks = git_dir / "hooks"
    if hooks.is_symlink() or (hooks.exists() and any(not p.name.endswith(".sample") for p in hooks.iterdir())):
        raise ValueError("worker fixture cannot carry Git hooks")
    config = git_in(repo, "config", "--local", "--no-includes", "--name-only", "--list").splitlines()
    if set(config) - {"core.repositoryformatversion", "core.filemode", "core.bare", "core.logallrefupdates",
                      "core.ignorecase", "core.precomposeunicode", "core.symlinks"}:
        raise ValueError("worker fixture Git config has unsupported keys")
    if Path(git_in(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("worker workdir must be the fixture Git root")
    if git_in(repo, "symbolic-ref", "--quiet", "--short", "HEAD") != data["branch"] or git_in(repo, "rev-parse", "HEAD") != data["base_sha"]:
        raise ValueError("fixture branch or base has changed")
    if git_in(repo, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("worker fixture tree must be clean")
    entries = git_in(repo, "ls-files", "--stage")
    blob = git_in(repo, "rev-parse", "HEAD:fixture.txt")
    if entries != f"100644 {blob} 0\tfixture.txt" or git_in(repo, "ls-files", "-v") != "H fixture.txt":
        raise ValueError("runner requires a normal tracked fixture.txt as its sole fixture")
    if git_in(repo, "hash-object", "--no-filters", "--", "fixture.txt") != blob:
        raise ValueError("worktree bytes do not match the pinned fixture")
    refs = git_in(repo, "for-each-ref", "--format=%(refname)")
    parents = git_in(repo, "rev-list", "--parents", "-n", "1", "HEAD").split()
    counts = git_in(repo, "count-objects", "-v").splitlines()
    if refs != f"refs/heads/{data['branch']}" or len(parents) != 1 or "count: 3" not in counts or "packs: 0" not in counts:
        raise ValueError("worker requires a fresh fixture with one root commit and one branch")
    fixture = read_input(repo / "fixture.txt", 1024)
    if data["mode"] == "fixture-edit" and fixture != b"41\n":
        raise ValueError("fixture-edit requires the original synthetic value 41")


def git_in(repo, *args):
    return subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        env=dict(child_env(), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0"),
        stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, timeout=5,
    ).rstrip("\n")


def verify_fixture(repo, manifest):
    fixture_mode = (repo / "fixture.txt").lstat().st_mode
    if not stat.S_ISREG(fixture_mode) or fixture_mode & 0o111:
        raise ValueError("the provider changed the tracked fixture mode")
    if (git_in(repo, "rev-parse", "HEAD") != manifest["base_sha"]
            or git_in(repo, "symbolic-ref", "--quiet", "--short", "HEAD") != manifest["branch"]):
        raise ValueError("the provider changed the fixture revision")
    status = git_in(repo, "status", "--porcelain=v1", "--untracked-files=all", "--ignored")
    if manifest["mode"] == "inspect":
        if (status or git_in(repo, "ls-files", "-v") != "H fixture.txt"
                or git_in(repo, "hash-object", "--no-filters", "--", "fixture.txt")
                != git_in(repo, "rev-parse", "HEAD:fixture.txt")):
            raise ValueError("the inspect fixture changed")
    elif status != " M fixture.txt" or read_input(repo / "fixture.txt", 1024) != b"42\n":
        raise ValueError("the expected synthetic fixture edit did not verify")


def child_env() -> Dict[str, str]:
    allowed = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TMPDIR")
    return {k: os.environ[k] for k in allowed if k in os.environ}


def codex_argv(attempt_dir, mode):
    sandbox = "workspace-write" if mode == "fixture-edit" else "read-only"
    executable = shutil.which("codex", path=os.environ.get("PATH", os.defpath))
    if not executable or not os.path.isabs(executable):
        raise ValueError("Codex must resolve to an absolute executable in the fixture PATH")
    return [
        executable, "exec", "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=false",
        "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true", "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
        "-c", 'shell_environment_policy.inherit="none"',
        "-c", 'shell_environment_policy.set.PATH="/usr/bin:/bin"', "--ignore-user-config", "--no-subagents", "--sandbox", sandbox, "--ephemeral", "--json",
        "--output-last-message", str(attempt_dir / "final.txt"), "-",
    ]


def set_status(attempt_dir, manifest, state, **details):
    record = {"schema": 1, "identity": manifest, "state": state, "updated_ns": time.time_ns(), **details}
    fd, name = tempfile.mkstemp(prefix=".status-", dir=attempt_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(record, output)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, attempt_dir / "status.json")
    finally:
        Path(name).unlink(missing_ok=True)


def signal_group(pid, signum):
    try:
        os.killpg(pid, signum)
    except ProcessLookupError:
        pass


def stop_group(proc):
    signal_group(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=TERMINATE_GRACE)
    except subprocess.TimeoutExpired:
        pass
    signal_group(proc.pid, signal.SIGKILL)
    proc.wait(timeout=TERMINATE_GRACE)


def reads_fixture(item, fixture):
    if item["type"] != "command_execution":
        return False
    command = item.get("command")
    if not isinstance(command, str) or not command:
        return False
    try:
        argv = shlex.split(command)
        if len(argv) == 3 and Path(argv[0]).name in ("bash", "sh", "zsh") and argv[1] in ("-c", "-lc"):
            argv = shlex.split(argv[2])
    except ValueError:
        return False
    return argv == ["cat", str(fixture)]


def completion(attempt_dir, fixture):
    started = completed = False
    final_message = None
    inspection = None
    with (attempt_dir / "events.jsonl").open("rb") as events:
        for line in events:
            record = json.loads(line)
            kind = record["type"]
            if kind in ("error", "turn.failed") or completed:
                raise ValueError("provider reported an error or wrote events after turn completion")
            if kind == "turn.started":
                if started:
                    raise ValueError("provider started multiple turns")
                started = True
            if kind == "turn.completed":
                if not started:
                    raise ValueError("provider completed a turn before it started")
                completed = True
            if kind == "item.completed":
                if not started:
                    raise ValueError("provider emitted a completed item before turn start")
                item = record["item"]
                if item["type"] == "agent_message":
                    final_message = item["text"].rstrip("\n")
                elif reads_fixture(item, fixture):
                    inspection = item.get("aggregated_output") if item.get("exit_code") == 0 else None
    if not started or not completed or not final_message:
        raise ValueError("provider did not produce evidence of a complete turn")
    if read_input(attempt_dir / "final.txt", 256_000).decode("utf-8").rstrip("\n") != final_message:
        raise ValueError("provider final message did not match its event stream")
    return inspection


def supervise(attempt_dir, repo, manifest, brief, signals, lock):
    deadline = time.monotonic() + manifest["timeout_seconds"]
    proc = None
    details = {}
    state = "failed"
    try:
        set_status(attempt_dir, manifest, "starting")
        with tempfile.TemporaryFile() as prompt, (attempt_dir / "events.jsonl").open("xb") as events, \
                (attempt_dir / "stderr.log").open("xb") as errors:
            prompt.write(brief)
            prompt.seek(0)
            proc = subprocess.Popen(codex_argv(attempt_dir, manifest["mode"]), cwd=repo,
                                    env=child_env(), stdin=prompt, stdout=events, stderr=errors,
                                    start_new_session=True, pass_fds=(lock,))
            heartbeat = 0
            while proc.poll() is None and not signals:
                now = time.monotonic()
                if now >= deadline:
                    state = "timed_out"
                    break
                if max(os.fstat(f.fileno()).st_size for f in (events, errors)) > OUTPUT_LIMIT:
                    details["reason"] = "provider exceeded the output limit"
                    break
                if now >= heartbeat:
                    set_status(attempt_dir, manifest, "running")
                    heartbeat = now + HEARTBEAT_SECONDS
                time.sleep(min(0.2, deadline - now))
            stop_group(proc)
            details["returncode"] = proc.returncode
            if signals:
                state = "interrupted"
                details["reason"] = f"signal {signals[0]}"
            elif max(os.fstat(f.fileno()).st_size for f in (events, errors)) > OUTPUT_LIMIT:
                details["reason"] = "provider exceeded the output limit"
            elif state != "timed_out" and "reason" not in details:
                if proc.returncode == 0:
                    observation = completion(attempt_dir, repo / "fixture.txt")
                    details.update(provider_turn="complete", verification="failed")
                    verify_fixture(repo, manifest)
                    expected = read_input(repo / "fixture.txt", 1024).decode("utf-8").rstrip("\n")
                    if not isinstance(observation, str) or observation.rstrip("\n") != expected:
                        details["reason"] = "missing successful fixture read in provider events"
                    else:
                        details["verification"] = "passed"
                        state = "complete"
                else:
                    details["reason"] = "provider exited nonzero"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        details["reason"] = type(error).__name__
    finally:
        if proc is not None and proc.returncode is None:
            stop_group(proc)
    set_status(attempt_dir, manifest, state, **details)
    return 0 if state == "complete" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--attempt", required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        attempt_dir = args.attempt.resolve(strict=True)
        repo = args.fixture.resolve(strict=True)
        for directory in (attempt_dir, repo):
            st = directory.stat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise ValueError("worker input directories must be private and owned by this user")
        brief = read_input(attempt_dir / "brief.txt", 32_768)
        brief.decode("utf-8")
        manifest = manifest_for(attempt_dir, brief)
        git_dir = repo / ".git"
        if not git_dir.is_dir() or git_dir.is_symlink():
            raise ValueError("fixture requires a private standalone Git directory")
        lock = os.open(git_dir / "ae-worker-fixture.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("fixture already has an active worker lease") from error
            check_binding(manifest, repo, attempt_dir)
            if (attempt_dir / "final.txt").exists() or (attempt_dir / "final.txt").is_symlink():
                raise ValueError("attempt already has a final message")
            with (attempt_dir / "claimed").open("x", encoding="ascii") as claim:
                claim.write(str(os.getpid()) + "\n")
                claim.flush()
                os.fsync(claim.fileno())
            signals = []

            def on_signal(signum, _frame):
                if not signals:
                    signals.append(signum)

            signal.signal(signal.SIGTERM, on_signal)
            signal.signal(signal.SIGINT, on_signal)
            return supervise(attempt_dir, repo, manifest, brief, signals, lock)
        finally:
            os.close(lock)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"worker fixture rejected: {error}")


if __name__ == "__main__":
    sys.exit(main())
