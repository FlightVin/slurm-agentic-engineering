#!/usr/bin/env python3
"""Route only the integration fixture's generated submissions through its remote guard."""
import os
import re
import shlex
import sys

SUBMIT_ENV = r"""for key in $(env | sed -n 's/^\(SBATCH_[A-Za-z0-9_]*\|SLURM_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$key"; done; """


def clean_remote(remote):
    # Unset even object-store, namespace and indexed Git config overrides from the login shell.
    return (r"""for key in $(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$key"; done; """
            "export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ALLOW_PROTOCOL=file; " + remote)


def command(argv, env):
    # The harness passes one remote command as a single argv element.
    # Git, file transfer and direct fixture setup use separate non-submitting transports.
    if argv[:5] == ["-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20"]:
        argv = argv[5:]
    if argv[:2] in (["-O", "check"], ["-O", "exit"]) and argv[2:] == ["babel"]:
        return argv
    if argv == ["-o", "BatchMode=yes", "-o", "ConnectTimeout=30", "babel", "true"]:
        return ["babel", "true"]
    if argv[:1] == ["--"]:
        argv = argv[1:]
    root = env["AE_IT_ROOT"]
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+/ae-it\.[A-Za-z0-9]+", root):
        raise ValueError("unexpected private fixture root")
    if argv[:4] == ["babel", "rsync", "--server", "--sender"]:
        options, sep, source = argv[4:-2], argv[-2], argv[-1]
        path = re.escape(root) + r"/workspace-[ab]/results/it-(?:gpu|dep)/[a-f0-9]+-[a-f0-9]+/(?:\.)?"
        if (sep != "." or not re.fullmatch(path, source)
                or any(opt != "--dirs" and not re.fullmatch(r"-[A-Za-z.]+", opt) for opt in options)):
            raise ValueError("unexpected rsync sender path or arguments")
        return ["babel", " ".join(map(shlex.quote, argv[1:]))]
    if argv[:2] == ["-o", "SendEnv=GIT_PROTOCOL"]:
        argv = argv[2:]
    if len(argv) == 2 and argv[0] == "babel":
        words = shlex.split(argv[1])
        if words[:1] in (["git-upload-pack"], ["git-receive-pack"]):
            if words[1:] != [f"{root}/origin.git"]:
                raise ValueError("Git access outside the private fixture")
            return ["babel", " ".join(map(shlex.quote, words))]
    if len(argv) != 2 or argv[0] != "babel":
        raise ValueError("unexpected harness SSH argv")
    remote = argv[1]
    if remote.startswith(SUBMIT_ENV):
        remote = remote[len(SUBMIT_ENV):]
        if not remote.startswith("sbatch "):
            raise ValueError("submission environment prelude requires an exact submission")
    if remote.startswith("sbatch "):
        words = shlex.split(remote)
        if len(words) not in (3, 4) or words[:2] != ["sbatch", "--parsable"]:
            raise ValueError("unexpected sbatch argv")
        script = words[-1]
        dependency = words[2] if len(words) == 4 else ""
        if dependency and not re.fullmatch(r"--dependency=afterany:[1-9][0-9]*", dependency):
            raise ValueError("unexpected fixture dependency")
        if not re.fullmatch(re.escape(root) + r"/workspace-[ab]/jobs/it-(?:gpu|dep)-[a-f0-9-]+\.sh", script):
            raise ValueError("sbatch script is outside this fixture")
        guarded = ["python3", root + "/guard.py", "submit", script]
        if dependency:
            guarded.append(dependency.split("=", 1)[1])
        return ["babel", " ".join(map(shlex.quote, guarded))]
    if re.search(r"\b(?:sbatch|scancel|salloc|srun)\b|\bscontrol\s+(?!show\b)", remote):
        raise ValueError("scheduler mutation outside the fixture submission path")
    return ["babel", remote]


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "clean-remote":
        print(clean_remote(sys.argv[2]))
        return
    env = os.environ
    argv = command(sys.argv[1:], env)
    ssh = env["AE_IT_REAL_SSH"]
    socket_dir = env["AE_IT_SOCKET_DIR"]
    if not os.path.isabs(ssh) or not os.path.isabs(socket_dir):
        raise ValueError("fixture transport requires absolute paths")
    options = [
        "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "UpdateHostKeys=no", "-o", "PermitLocalCommand=no", "-o", "ForwardAgent=no",
        "-o", "ClearAllForwardings=yes", "-o", "ControlMaster=no", "-o", "ControlPath=./m",
        "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=8", "-o", "ServerAliveCountMax=2",
    ]
    if not argv[-1].startswith(("rsync --server --sender ", "git-upload-pack ", "git-receive-pack ")):
        options.insert(0, "-n")
    if len(argv) == 2:
        argv[1] = clean_remote(argv[1])
    os.chdir(socket_dir)
    os.execv(ssh, [ssh, *options, *argv])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        sys.exit(f"fixture transport refused: {error}")
