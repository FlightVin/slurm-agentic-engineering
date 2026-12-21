#!/usr/bin/env python3
"""Offline validation of the fixture's final scheduler request and routing checks."""
import importlib.util
import fcntl
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("babel_ssh", HERE / "integration/babel_ssh.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
SCHEDULER = r"""
import fcntl
import json
import os
import sys
from pathlib import Path

program = Path(sys.argv[0]).name
root = Path(sys.argv[0]).parent.parent
args = sys.argv[1:]
policy = json.loads((root / "mock.json").read_text())
if program == "id":
    print("fixture-user")
elif program == "sacctmgr":
    if args[2] == "user":
        print("fixture-user|" + policy.get("default", "fixture-account") + "|")
    else:
        print("fixture-user|fixture-account||normal,other|")
elif program == "scontrol":
    if args[-2:] == ["partition", "general"]:
        print("PartitionName=general State=UP AllowQos=normal")
    elif args[-1] == "partition":
        print("PartitionName=general State=UP AllowQos=normal Nodes=safe-node")
        print("PartitionName=MaX-LaB QoS=maxlab_qos Nodes=excluded-set")
        if policy.get("opaque_partition"):
            print("PartitionName=special AllowQos=mAx-LaB_QoS Nodes=opaque-set")
    elif args[-2] == "hostnames":
        print("safe-node" if args[-1] == "opaque-set" else policy.get("excluded", "excluded-node"))
    elif args[-2] == "node":
        print("NodeName=safe-node Partitions=general Gres=gpu:a100:4 State=IDLE")
    elif args[:1] == ["requeue"]:
        with (root / "requeue").open("a") as f:
            f.write("called\n")
    elif args[-2] == "job":
        index = int(args[-1]) - 80
        intent = json.loads((root / f"intent-{index}.json").read_text())
        print("JobId=" + args[-1] + " UserId=fixture-user(101) Comment=" + intent["comment"],
              "Account=fixture-account Partition=" + policy.get("partition", "general"),
              "QOS=normal JobState=" + policy.get("state", "RUNNING"),
              "Restarts=0 NodeList=safe-node BatchHost=safe-node NumNodes=1 AllocTRES=gres/gpu=1")
elif program == "sbatch":
    assert not any(k.startswith(("SLURM_", "SBATCH_")) for k in os.environ)
    with (root / "invocations").open("a") as f:
        f.write(json.dumps(args) + "\n")
    index = len(list(root.glob("intent-*.json"))) - 1
    if policy.get("reply_lost"):
        sys.exit(1)
    print(80 + index)
elif program == "scancel":
    with (root / "cancellations").open("a") as f:
        f.write(" ".join(args) + "\n")
elif program == "squeue":
    if "-j" not in args and policy.get("unknown_reply_job"):
        comment = json.loads((root / "intent-0.json").read_text())["comment"]
        print("80|" + comment)
    if "-j" not in args:
        print("800|somebody-else")
else:
    sys.exit(71)
"""


class FixtureSafety(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "ae-it.Fixture"
        self.root.mkdir(mode=0o700)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("id", "sbatch", "sacctmgr", "scontrol", "squeue", "scancel"):
            p = self.bin / name
            p.write_text(f"#!{sys.executable}\n{SCHEDULER}")
            p.chmod(0o700)
        self.guard = self.root / "guard.py"
        self.guard.write_bytes((HERE / "integration/babel_guard.py").read_bytes())
        self.store("policy.json", dict(user="fixture-user", account="fixture-account",
                                       node="safe-node", site_placement_verified=True))
        (self.root / "run-owner").write_text(self.root.name)
        (self.root / "deadline").write_text(str(int(time.time()) + 30))
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", SBATCH_ACCOUNT="MaxLab",
                        SBATCH_PARTITION="MaXlAb", SLURM_CONF="/another/cluster", SLURMD_NODENAME="safe-node")
        self.store("mock.json", {})

    def store(self, name, payload):
        path = self.root / name
        path.write_text(json.dumps(payload))
        path.chmod(0o600)

    def script(self, workspace="a", recipe="it-gpu", *extra):
        jobs = self.root / f"workspace-{workspace}/jobs"
        jobs.mkdir(parents=True, exist_ok=True)
        path = jobs / f"{recipe}-beef123-abcdef.sh"
        opts = [f"-J ae-{recipe}", "-p general", "-q normal", "--gres=gpu:1", "-c 1", "-t 00:05:00",
                "--requeue", "--open-mode=append", "--signal=B:USR1@120",
                f"-o {self.root}/workspace-{workspace}/out/%j_ae-{recipe}.out", *extra]
        path.write_text("#!/bin/bash\n# Generated fixture\n" + "".join(f"#SBATCH {x}\n" for x in opts)
                        + "\necho 'synthetic workload'\n")
        return path

    def run_guard(self, *args):
        return subprocess.run([sys.executable, self.guard, *args], env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_transport_routes_only_exact_test_submissions(self):
        env = {"AE_IT_ROOT": str(self.root)}
        source = self.script()
        argv = transport.command(["-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                                  "babel", f"sbatch --parsable {source}"], env)
        self.assertEqual(shlex.split(argv[1]), ["python3", str(self.guard), "submit", str(source)])
        for command in ("sbatch --test-only /tmp/x", "srun --overlap true", "scancel 800",
                        "scontrol update JobId=800 Partition=MaxLab", "true; sbatch --parsable file",
                        f"sbatch --parsable --dependency=afterany:800:801 {source}",
                        "sbatch --parsable /tmp/old/job.sh"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                transport.command(["babel", command], env)
        with self.assertRaises(ValueError):
            transport.command(["other", "true"], env)

    def test_effective_request_and_wrong_allocation_cancels_exact_owned_id(self):
        submit = self.run_guard("submit", self.script())
        self.assertEqual((submit.returncode, submit.stdout.strip()), (0, "80"), submit.stderr)
        args = json.loads((self.root / "invocations").read_text())
        for flag in ("--account=fixture-account", "--partition=general", "--qos=normal", "--nodes=1",
                     "--nodelist=safe-node", "--gres=gpu:1", "--time=00:05:00", "--no-requeue",
                     "--export=NIL"):
            self.assertIn(flag, args)
        sealed = Path(args[-1]).read_text()
        self.assertLess(sealed.index("verify 0"), sealed.index("synthetic workload"))
        self.assertNotIn("#SBATCH --signal", sealed)
        self.assertNotIn("#SBATCH --requeue", sealed)
        self.assertEqual(self.run_guard("verify", "0", "80").returncode, 0)
        self.store("mock.json", {"partition": "MaxLab"})
        self.assertNotEqual(self.run_guard("verify", "0", "80").returncode, 0)
        self.assertEqual((self.root / "cancellations").read_text(), "80\n")

    def test_uncertain_or_extra_options_never_dispatch(self):
        self.store("mock.json", {"excluded": "safe-node"})
        result = self.run_guard("submit", self.script())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("excluded partition", result.stderr)
        self.store("mock.json", {"opaque_partition": True})
        self.assertIn("excluded partition", self.run_guard("submit", self.script()).stderr)
        self.store("mock.json", {"default": "unknown"})
        self.assertNotEqual(self.run_guard("submit", self.script()).returncode, 0)
        self.store("mock.json", {})
        for extra in ("-p preempt", "--qos=MaxLab_qos", "--constraint=other", "--reservation=unrelated",
                      "--export=ALL", "--nodes=2", "--gpus=2", "--nodelist=unverified"):
            with self.subTest(extra=extra):
                self.assertNotEqual(self.run_guard("submit", self.script("a", "it-gpu", extra)).returncode, 0)
        script = self.script()
        script.write_text(script.read_text().replace("# Generated fixture", "echo before-guard"))
        self.assertNotEqual(self.run_guard("submit", script).returncode, 0)
        (self.root / "deadline").write_text(str(int(time.time()) - 1))
        self.assertIn("deadline", self.run_guard("submit", self.script()).stderr)
        self.assertFalse((self.root / "invocations").exists())

    def test_signal_in_real_preamble_cannot_requeue_fixture(self):
        script = self.script()
        body = ('AE_EXPID=it-gpu\nAE_SHA=synthetic\nAE_ROOT="$PWD"\n'
                'AE_CODE="$PWD"\nAE_RUNDIR="$PWD/run"\nAE_RESULTS="$PWD/results"\n')
        body += (HERE.parent / "lib/preamble.sh").read_text()
        body += '\nkill -USR1 $$\nexit 0\n'
        script.write_text(script.read_text() + body)
        result = self.run_guard("submit", script)
        self.assertEqual(result.returncode, 0, result.stderr)
        ran = subprocess.run(["bash", self.root / "job-0.sh"], cwd=self.root,
                             env=dict(self.env, SLURM_JOB_ID="80"), capture_output=True, text=True, timeout=8)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("USR1", ran.stdout)
        self.assertFalse((self.root / "requeue").exists())

    def test_cleanup_racing_dispatch_leaves_fixture_intact(self):
        with (self.root / "submit.lock").open("a") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.run_guard("cleanup").returncode, 0)
            self.assertTrue(self.root.is_dir())
            self.assertFalse((self.root / "closing").exists())
        self.assertEqual(self.run_guard("cleanup").returncode, 0)
        self.assertFalse(self.root.exists())

    def test_rsync_sender_argv_and_git_scope(self):
        source = f"{self.root}/workspace-a/results/it-gpu/abc1234-acde/"
        # Openrsync arguments captured locally with a recording SSH stub, plus the
        # equivalent GNU rsync bundled server options. This suite starts no transfer.
        for flags in (["-g", "-l", "-o", "-p", "-D", "-r", "-t", "--dirs", "-q"],
                      ["-logDtpre.iLsfxCIvu"]):
            argv = ["babel", "rsync", "--server", "--sender", *flags, ".", source]
            forwarded = transport.command(argv, {"AE_IT_ROOT": str(self.root)})
            self.assertEqual(shlex.split(forwarded[1]), argv[1:])
        for argv in (["babel", "rsync", "--server", ".", source],
                     ["babel", "rsync", "--server", "--sender", ".", "/another/workspace"],
                     ["babel", "git-receive-pack '/another/origin.git'"]):
            with self.assertRaises(ValueError):
                transport.command(argv, {"AE_IT_ROOT": str(self.root)})
        git = transport.command(["-o", "SendEnv=GIT_PROTOCOL", "babel",
                                 f"git-receive-pack '{self.root}/origin.git'"], {"AE_IT_ROOT": str(self.root)})
        self.assertEqual(shlex.split(git[1]), ["git-receive-pack", f"{self.root}/origin.git"])

    def test_bound_shell_clears_inherited_workspace_and_git(self):
        path = self.root / "local-fixture.sh"
        path.write_text("""#!/bin/bash
[ "$1" = --live-child ] && [ -n "$AE_IT_DEADLINE" ] &&
    [ -z "${AE_REPO:-}" ] && [ -z "${AE_HOME:-}" ] && [ -z "${GIT_TEMPLATE_DIR:-}" ]
""".replace(r"$", "$"))
        env = dict(self.env, AE_REPO="/unrelated-checkout", AE_HOME="/unrelated-study",
                   GIT_TEMPLATE_DIR="/unrelated-template")
        ret = subprocess.run([sys.executable, self.guard, "bound-run", path, "5", "--live"],
                             env=env, capture_output=True, text=True, timeout=8)
        self.assertEqual(ret.returncode, 0, ret.stderr)
        shell = (HERE / "test-babel-integration.sh").read_text()
        self.assertLess(shell.index('export AE_REPO="$P"'), shell.index('init --no-claude-md'))

    def test_validated_policy_snapshot_ignores_later_source_replacement(self):
        original = self.root / "policy.json"
        snapshot = self.root / "validated.json"
        result = self.run_guard("snapshot-policy", original, snapshot)
        self.assertEqual(result.returncode, 0, result.stderr)
        original.write_text("unapproved replacement")
        self.assertEqual(result.stdout.strip(), "fixture-user")
        self.assertEqual(json.loads(snapshot.read_text())["node"], "safe-node")
        self.assertNotEqual(self.run_guard("snapshot-policy", original, self.root / "next.json").returncode, 0)
        self.assertFalse((self.root / "next.json").exists())

    def test_remote_git_environment_has_no_object_or_namespace_overrides(self):
        unsafe = dict(GIT_COMMON_DIR="/other/common", GIT_OBJECT_DIRECTORY="/other/objects",
                      GIT_ALTERNATE_OBJECT_DIRECTORIES="/other/alternates", GIT_NAMESPACE="other",
                      GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0="/other/hooks")
        command = transport.clean_remote("env")
        result = subprocess.run(["bash", "-c", command], env=dict(os.environ, **unsafe),
                                capture_output=True, text=True, check=True)
        for key in unsafe:
            self.assertNotIn(key + "=", result.stdout)
        self.assertIn("GIT_ALLOW_PROTOCOL=file", result.stdout)

    def test_wrong_remote_user_cannot_create_fixture_files(self):
        local = self.root / "local-harness"
        for file in ("test-babel-integration.sh", "lib.sh", "integration/babel_guard.py", "integration/babel_ssh.py"):
            target = local / "tests" / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / file, target)
        git = ["git", "-C", local, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "--", "tests"], check=True)
        subprocess.run(git + ["commit", "-qm", "private fixture files"], check=True)
        fake_ssh = self.bin / "ssh"
        fake_ssh.write_text("""#!/bin/bash
printf '%s\n' "$*" >> "$TRANSPORT_LOG"
case " $* " in
    *" -G "*) echo "user fixture-user";;
    *" -N "*|*" -O exit "*) exit 0;;
    *"id -un"*) echo other-unix-user;;
    *) exit 90;;
esac
""".replace(r"\n",r"\n"))
        fake_ssh.chmod(0o700)
        fake_scp = self.bin / "scp"
        fake_scp.write_text('#!/bin/sh\nprintf "transfer\n" >> "$TRANSPORT_LOG"\nexit 91\n')
        fake_scp.chmod(0o700)
        log = self.root / "transport"
        env = dict(self.env, TRANSPORT_LOG=str(log), IT_POLICY_FILE=str(self.root / "policy.json"))
        for key in ("IT_HOST", "IT_PARTITION", "IT_QOS", "IT_WAIT_SECONDS"):
            env.pop(key, None)
        result = subprocess.run(["bash", local / "tests/test-babel-integration.sh", "--live"],
                                cwd=local, env=env, capture_output=True, text=True, timeout=8)
        prefix = "private fixture manifest directory: "
        for line in result.stdout.splitlines():
            if line.startswith(prefix):
                temporary = Path(line[len(prefix):]).resolve()
                if temporary.parent == Path("/tmp").resolve() and temporary.name.startswith("ae-it."):
                    shutil.rmtree(temporary)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("effective user differs", result.stderr)
        calls = log.read_text()
        self.assertIn("id -un", calls)
        self.assertNotIn("mkdir", calls)
        self.assertNotIn("transfer", calls)

    def test_ambiguous_dispatch_preserves_fixture_and_blocks_retry(self):
        self.store("mock.json", {"reply_lost": True})
        self.assertNotEqual(self.run_guard("submit", self.script()).returncode, 0)
        self.assertNotEqual(self.run_guard("submit", self.script()).returncode, 0)
        self.assertEqual(len((self.root / "invocations").read_text().splitlines()), 1)
        self.assertNotEqual(self.run_guard("cleanup").returncode, 0)
        self.assertTrue(self.root.exists())
        self.assertFalse((self.root / "cancellations").exists())
        self.store("mock.json", {"unknown_reply_job": True, "state": "COMPLETED"})
        self.assertEqual(self.run_guard("cleanup").returncode, 0)
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
