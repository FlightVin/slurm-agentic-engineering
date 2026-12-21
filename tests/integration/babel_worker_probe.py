"""Fixed Codex readiness fixture for a verified short GPU allocation."""
import json
import os
import pwd
import shlex
import subprocess
import sys
import time
from pathlib import Path

from babel_guard import save_new


def codex_environment():
    account = pwd.getpwuid(os.getuid())
    uid_home = Path(account.pw_dir)
    codex = uid_home / ".local/bin/codex"
    if not codex.is_file() or not os.access(codex, os.X_OK):
        raise ValueError("Codex is missing at the login-verified installation path")
    env = {"HOME": str(uid_home), "PATH": f"{codex.parent}:/usr/local/bin:/usr/bin:/bin",
           "USER": account.pw_name, "LANG": "C.UTF-8",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ALLOW_PROTOCOL": "file"}
    return codex, env


def codex_sentinel(root, task):
    codex, env = codex_environment()
    work = root / task
    work.mkdir(mode=0o700)
    with (root / f"{task}.stderr").open("x") as err, (root / f"{task}.jsonl").open("x") as events:
        subprocess.run([codex, "--version"], cwd=work, env=env, stdout=err, stderr=err, check=True, timeout=8)
        auth = subprocess.run([codex, "login", "status"], cwd=work, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=12)
        if auth.returncode:
            raise ValueError("Codex login status failed inside allocation")
        result = subprocess.run([codex, "exec", "-c", 'approval_policy="never"', "--sandbox", "read-only",
                                 "-c", 'shell_environment_policy.inherit="none"',
                                 "--ignore-user-config", "--no-subagents", "--ephemeral",
                                 "--skip-git-repo-check", "--json", "--output-last-message",
                                 str(root / f"{task}.final"), "Use no tools. Reply with exactly AE_CODEX_OK"],
                                cwd=work, env=env, stdout=events, stderr=err, stdin=subprocess.DEVNULL, timeout=65)
        save_new(root / f"{task}.exit", str(result.returncode) + "\n")
        result.check_returncode()
    stream = [json.loads(line) for line in (root / f"{task}.jsonl").read_text().splitlines()]
    items = [event["item"] for event in stream if event["type"] == "item.completed"]
    messages = [item["text"].rstrip("\n") for item in items if item["type"] == "agent_message"]
    if (sum(event["type"] == "turn.completed" for event in stream) != 1 or messages != ["AE_CODEX_OK"]
            or any(item["type"] not in ("reasoning", "agent_message") for item in items)
            or (root / f"{task}.final").read_bytes() not in (b"AE_CODEX_OK", b"AE_CODEX_OK\n")):
        raise ValueError("Codex sentinel did not verify")
    save_new(root / f"{task}.ok", "verified\n")


def codex_worker_edit(root):
    import hashlib

    _, env = codex_environment()
    work = root / "tmux-edit"
    work.mkdir(mode=0o700)
    attempt = root / "edit-attempt"
    attempt.mkdir(mode=0o700)
    subprocess.run(["git", "init", "--template=", "-q", "-b", "fixture"], cwd=work, env=env,
                   check=True, timeout=6)
    (work / "fixture.txt").write_text("41\n")
    subprocess.run(["git", "add", "--", "fixture.txt"], cwd=work, env=env, check=True, timeout=6)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "commit", "-qm", "fixture"], cwd=work, env=env, check=True, timeout=6)
    base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=work, env=env, text=True, timeout=6).strip()
    brief = ("Edit only the tracked file fixture.txt to contain 42 and a newline. "
             f"After editing, use a separate shell tool call to run only: cat {work / 'fixture.txt'}. "
             "Then reply with exactly AE_CODEX_OK.")
    save_new(attempt / "brief.txt", brief)
    identity = {"schema": 1, "workspace": "babel-qualification", "investigation": "sandbox-edit",
                "attempt": attempt.name, "job_id": int(os.environ["SLURM_JOB_ID"]),
                "restart": int(os.environ.get("SLURM_RESTART_COUNT", "0")),
                "node": os.environ["SLURMD_NODENAME"], "branch": "fixture", "base_sha": base,
                "brief_sha256": hashlib.sha256(brief.encode()).hexdigest(), "mode": "fixture-edit",
                "provider": "codex", "timeout_seconds": 75}
    save_new(attempt / "manifest.json", json.dumps(identity))
    for key in ("SLURM_JOB_ID", "SLURM_RESTART_COUNT", "SLURMD_NODENAME"):
        if key in os.environ:
            env[key] = os.environ[key]
    runner = [sys.executable, "-E", "-s", root / "runner.py", "--fixture", work, "--attempt", attempt]
    subprocess.run(runner, cwd=root, env=env, check=True, timeout=90)
    state = json.loads((attempt / "status.json").read_text())
    if (state.get("identity") != identity or state.get("state") != "complete"
            or state.get("verification") != "passed" or (attempt / "final.txt").read_text().strip() != "AE_CODEX_OK"):
        raise ValueError("worker results failed independent check")
    diff = subprocess.check_output(["git", "diff", "--no-ext-diff", "--", "fixture.txt"], cwd=work,
                                   env=env, text=True, timeout=8)
    if "-41\n+42\n" not in diff:
        raise ValueError("expected fixture diff is missing")
    save_new(root / "tmux-edit.diff", diff)
    save_new(root / "tmux-edit.ok", "verified\n")


def child(root, mode):
    from babel_probe import policy_for, validate
    policy = policy_for(root)
    if policy["route"] != "general-gpu":
        raise ValueError("wrong route for worker check")
    validate(root, policy, os.environ.get("SLURM_JOB_ID", ""), "running")
    if mode == "tmux":
        codex_sentinel(root, "tmux-sentinel")
        validate(root, policy, os.environ.get("SLURM_JOB_ID", ""), "running")
        codex_worker_edit(root)
    elif mode == "overlap":
        codex_sentinel(root, "overlap-sentinel")
    else:
        raise ValueError("unknown worker check")


def worker_probe(root, recheck, policy):
    tmux = ["/usr/bin/tmux", "-f", "/dev/null", "-S", str(root / "worker.sock")]
    argv = [sys.executable, str(root / "babel_worker_probe.py")]
    line = shlex.join([*argv, "tmux"])
    subprocess.run([*tmux, "new-session", "-d", "-s", "probe", "-c", str(root),
                    f"{line} >{shlex.quote(str(root / 'tmux.log'))} 2>&1"], check=True, timeout=8)
    try:
        recheck()
        step_env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": pwd.getpwuid(os.getuid()).pw_dir,
            "SLURM_JOB_ID": os.environ["SLURM_JOB_ID"],
        }
        with (root / "overlap.log").open("x") as out:
            step = subprocess.run(["/usr/bin/srun", "--overlap", "--exact", "--export=NIL", f"--jobid={os.environ['SLURM_JOB_ID']}",
                                   "--nodes=1", "--ntasks=1", "--cpus-per-task=1",
                                   f"--nodelist={policy['node']}", "--gres=gpu:1",
                                   *argv, "overlap"], cwd=root, env=step_env, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=90)
        save_new(root / "overlap.exit", str(step.returncode) + "\n")
        until = time.monotonic() + 145
        while time.monotonic() < until:
            active = subprocess.run([*tmux, "has-session", "-t", "probe"], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=5)
            if active.returncode != 0:
                break
            time.sleep(1)
        if step.returncode or not all((root / f"{task}.ok").is_file()
                                      for task in ("overlap-sentinel", "tmux-sentinel", "tmux-edit")):
            raise ValueError("worker readiness checks did not all complete")
    finally:
        subprocess.run([*tmux, "kill-server"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=6)


if __name__ == "__main__":
    child(Path(__file__).resolve().parent, sys.argv[1])
