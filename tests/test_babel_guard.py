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
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("babel_ssh", HERE / "integration/babel_ssh.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
SCHEDULER = r"""
import datetime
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
    print("testgroup" if args == ["-Gn"] else "fixture-user")
elif program == "sinfo":
    print("safe-node|general")
elif program == "sacctmgr":
    if args[2] == "user":
        print("fixture-user|" + policy.get("default", "fixture-account") + "|")
    else:
        print("babel|fixture-user|" + policy.get("default", "fixture-account") + "||normal,other")
elif program == "scontrol":
    if args[-1] == "config":
        print("ClusterName = babel")
    elif args[-1] == "reservation":
        print("No reservations in the system")
    elif args[-1] == "partition":
        print("PartitionName=general State=UP AllowQos=normal Nodes=safe-node AllowGroups=testgroup AllowAccounts=ALL ReqResv=NO")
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
    elif args[:1] == ["release"]:
        (root / ("released-" + args[-1])).touch()
    elif args[-2] == "job":
        index = int(args[-1]) - 80
        intent = json.loads((root / f"intent-{index}.json").read_text())
        state = "RUNNING" if (root / ("released-" + args[-1])).exists() else "PENDING"
        deadline = next(arg.partition("=")[2] for arg in
                        json.loads((root / "invocations").read_text().splitlines()[index])
                        if arg.startswith("--deadline="))
        dep = policy.get("dependency", "afterany:80(unfulfilled)") if index == 1 else "(null)"
        print("JobId=" + args[-1] + " UserId=fixture-user(101) Comment=" + intent["comment"],
              "Account=fixture-account Partition=" + policy.get("partition", "general"),
              "QOS=normal JobState=" + policy.get("state", state),
              "Restarts=0 NodeList=safe-node BatchHost=safe-node NumNodes=1 NumCPUs=1",
              "ReqNodeList=safe-node Priority=0 Requeue=0 TimeLimit=00:05:00",
              f"Deadline={deadline} Dependency={dep}",
              "ReqTRES=cpu=1,mem=1G,node=1,gres/gpu=1 AllocTRES=cpu=1,mem=1G,node=1,gres/gpu=1")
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
        for name in ("id", "sbatch", "sacctmgr", "scontrol", "squeue", "scancel", "sinfo"):
            p = self.bin / name
            p.write_text(f"#!{sys.executable}\n{SCHEDULER}")
            p.chmod(0o700)
        self.guard = self.root / "guard.py"
        self.guard.write_bytes((HERE / "integration/babel_guard.py").read_bytes())
        shutil.copyfile(HERE / "integration/babel_placement.py", self.root / "babel_placement.py")
        self.store("policy.json", dict(user="fixture-user", account="fixture-account",
                                       node="safe-node", expires=int(time.time()) + 90))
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

    def test_wrong_actual_dependency_is_cancelled_before_release(self):
        self.assertEqual(self.run_guard("submit", self.script()).returncode, 0)
        self.store("mock.json", {"dependency": "afterany:800(unfulfilled)"})
        outcome = self.run_guard("submit", self.script("a", "it-dep"), "afterany:80")
        self.assertIn("Dependency", outcome.stderr)
        self.assertFalse((self.root / "released-81").exists())
        self.assertEqual((self.root / "cancellations").read_text(), "81\n")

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

    def test_cleanup_retires_fixture_and_closes_lock_before_removal(self):
        sys.path.insert(0, str(HERE / "integration"))
        try:
            import babel_guard as guard
        finally:
            sys.path.pop(0)
        remove = shutil.rmtree
        def without_open_lock(path):
            self.assertFalse(self.root.exists())
            retired = path / "fixture"
            self.assertTrue((retired / "closing").is_file())
            with (retired / "submit.lock").open() as lease:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            remove(path)

        with patch.object(guard.shutil, "rmtree", side_effect=without_open_lock):
            guard.cleanup(self.root, {})
        self.assertFalse(self.root.exists())
        self.assertFalse(list(self.root.parent.glob("*.dispose.*")))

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
[ "$1" = --live-child ] && IFS= read -r until <&"$2" && [ -n "$until" ] &&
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
        for file in ("test-babel-integration.sh", "lib.sh", "integration/babel_guard.py", "integration/babel_ssh.py", "integration/babel_placement.py"):
            target = local / "tests" / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / file, target)
        git = ["git", "-C", local, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "--", "tests"], check=True)
        subprocess.run(git + ["commit", "-qm", "private fixture files"], check=True)
        fake_ssh = self.bin / "ssh"
        fake_ssh.write_text("""#!/bin/bash
printf '%s|%s\n' "$PWD" "$*" >> "$TRANSPORT_LOG"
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
        with tempfile.TemporaryDirectory(prefix="ae-it-test." + "x" * 110) as sandbox:
            env["IT_LOCAL_TMPDIR"] = sandbox
            result = subprocess.run(["bash", local / "tests/test-babel-integration.sh", "--live"],
                                    cwd=local, env=env, capture_output=True, text=True, timeout=8)
            roots = list(Path(sandbox).glob("ae-it.*"))
            self.assertEqual(len(roots), 1, result.stderr)
            self.assertEqual(roots[0].stat().st_uid, os.getuid())
            self.assertEqual(roots[0].stat().st_mode & 0o077, 0)
            calls = log.read_text()
            for call in calls.splitlines():
                cwd, args = call.split("|", 1)
                self.assertEqual(Path(cwd), roots[0].resolve())
                self.assertIn("-o ControlPath=./m", args)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("effective user differs", result.stderr)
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


PROBE_SCHEDULER = r"""
import datetime
import json
import sys
from pathlib import Path
program = Path(sys.argv[0]).name
root = Path(sys.argv[0]).parent.parent
args = sys.argv[1:]
settings = json.loads((root / "mock.json").read_text())
policy = json.loads((root / "policy.json").read_text())
partition, qos, gpu, minutes = {
    "general-gpu": ("general", "normal", 1, 5),
    "preempt-gpu": ("preempt", "preempt_qos", 1, 5),
    "preempt-cpu": ("preempt", "preempt_cpu_qos", 0, 3),
}[policy["route"]]
if program == "id":
    print("testgroup" if args == ["-Gn"] else ("wrong-user" if settings.get("wrong_identity") else "fixture-user"))
elif program == "sacctmgr":
    row = "babel|fixture-user|fixture-account||normal,preempt_qos,preempt_cpu_qos"
    print(row)
    if settings.get("ambiguous"):
        print(row)
elif program == "sinfo":
    print("safe-node|general\nsafe-node|preempt*")
    if settings.get("mixed_memberships"):
        print("safe-node|hidden")
elif program == "scontrol":
    action = args[-1] if args[-1] in ("config", "partition", "reservation") else args[-2]
    if action == "config":
        print("ClusterName = babel")
    elif action == "partition":
        group = "different" if settings.get("deny") else "testgroup"
        print(f"PartitionName=general Nodes=safe-node State=UP AllowQos=normal AllowGroups={group} AllowAccounts=ALL ReqResv=NO")
        duplicate = " State=DOWN" if settings.get("duplicate_field") else ""
        print(f"PartitionName=preempt Nodes=safe-node State=UP AllowQos=preempt_qos,preempt_cpu_qos AllowGroups={group} AllowAccounts=ALL ReqResv=NO{duplicate}")
        print("PartitionName=MaX-LaB Nodes=other-node QoS=maxlab_qos")
    elif action == "reservation":
        print("ReservationName=reserved Nodes=safe-node" if settings.get("reserved") else "No reservations in the system")
    elif action == "hostnames":
        print("safe-node" if settings.get("excluded") or settings.get("reserved") else "other-node")
    elif action == "node":
        print("NodeName=safe-node Partitions=general,preempt State=IDLE Gres=gpu:L40:8")
    elif action == "job":
        if settings.get("evicted"):
            sys.exit(6)
        request = json.loads((root / "invocations").read_text().splitlines()[-1])
        opts = dict(arg.split("=", 1) for arg in request if arg.startswith("--") and "=" in arg)
        deadline = opts["--deadline"]
        route = "maxlab" if settings.get("rewrite") else partition
        intent = json.loads((root / "intent.json").read_text())
        cpus, mem, span = ("4", "4G", 8) if "sources" in intent else ("1", "1G", minutes)
        tres = f"cpu={cpus},mem={mem},node=1" + (",gres/gpu=1" if gpu else "")
        state = "RUNNING" if settings.get("running") else "COMPLETED" if settings.get("terminal") else "PENDING"
        nodes = "NodeList=safe-node BatchHost=safe-node NumNodes=1" if state != "PENDING" else "NumNodes=1-1"
        allocated = f"AllocTRES={tres}" if state != "PENDING" else ""
        actual_cpus = "1" if settings.get("wrong_cpus") else cpus
        print(f"JobId=80 JobName={root.name} UserId=fixture-user(101) Comment={root.name} Account=fixture-account QOS={qos}",
              f"Partition={route} JobState={state} Priority=0 ReqNodeList=safe-node {nodes} NumCPUs={actual_cpus}",
              f"Requeue=0 Restarts=0 TimeLimit=00:{span:02d}:00 Deadline={deadline} ReqTRES={tres} {allocated}")
    elif action == "release":
        (root / "release").write_text(args[-1])
    else:
        sys.exit(91)
elif program == "sbatch":
    import os
    assert not any(k.startswith(("SBATCH_", "SLURM_")) for k in os.environ)
    with (root / "invocations").open("a") as out:
        out.write(json.dumps(args) + "\n")
    if settings.get("reply_lost"):
        sys.exit(1)
    print("80")
elif program == "scancel":
    (root / "cancellations").write_text(args[-1] + "\n")
elif program == "squeue":
    if settings.get("unknown_reply_job"):
        print("800|another-run")
        print(f"80|{root.name}")
    if settings.get("still_live"):
        print("80")
elif program == "sacct":
    if not settings.get("missing_accounting"):
        print("80|fixture-user|COMPLETED")
elif program == "srun":
    with (root / "step-requests").open("a") as out:
        out.write(json.dumps(args) + "\n")
    print('{"state":"running"}')
else:
    sys.exit(92)
"""


class ShortProbeSafety(unittest.TestCase):
    store = FixtureSafety.store
    run_guard = FixtureSafety.run_guard

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "ae-probe.Fixture"
        self.root.mkdir(mode=0o700)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("babel_guard.py", "babel_probe.py", "babel_placement.py"):
            shutil.copyfile(HERE / "integration" / name, self.root / name)
        self.guard = self.root / "babel_probe.py"
        self.store("policy.json", dict(user="fixture-user", account="fixture-account", node="safe-node",
                                       route="preempt-gpu", expires=int(time.time()) + 60))
        self.store("mock.json", {})
        (self.root / "deadline").write_text(str(int(time.time()) + 60))
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", SBATCH_ACCOUNT="MaxLab",
                        SBATCH_PARTITION="MaXlAb", SLURM_CONF="/another/cluster")
        for tool in ("id", "sacctmgr", "scontrol", "sinfo", "sbatch", "scancel", "squeue", "sacct", "srun"):
            p = self.bin / tool
            p.write_text(f"#!{sys.executable}\n{PROBE_SCHEDULER}")
            p.chmod(0o700)

    def test_short_probe_routes_and_exact_metadata(self):
        for route, partition, qos, gpu in (("general-gpu", "general", "normal", True),
                                             ("preempt-gpu", "preempt", "preempt_qos", True),
                                             ("preempt-cpu", "preempt", "preempt_cpu_qos", False)):
            with self.subTest(route=route):
                self.set_route(route)
                result = self.run_guard("submit", "--live")
                self.assertEqual(result.returncode, 0, result.stderr)
                requests = [json.loads(line) for line in (self.root / "invocations").read_text().splitlines()]
                request = requests[-1]
                for flag in ("--hold", "--account=fixture-account", f"--partition={partition}", f"--qos={qos}",
                             "--nodes=1", "--nodelist=safe-node", "--no-requeue", "--export=NIL"):
                    self.assertIn(flag, request)
                self.assertEqual("--gres=gpu:1" in request, gpu)
                self.assertIn("released 80", result.stdout)
                for name in ("job.id", "intent.json", "probe.sh", "owned.id"):
                    (self.root / name).unlink()

    def set_route(self, route, **changes):
        policy = json.loads((self.root / "policy.json").read_text())
        policy.update(route=route, **changes)
        self.store("policy.json", policy)

    def test_controller_deadline_cannot_outlast_the_policy(self):
        import datetime

        earlier = int(time.time()) + 19
        self.set_route("preempt-gpu", expires=earlier)
        result = self.run_guard("submit", "--live")
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = datetime.datetime.fromtimestamp(earlier).isoformat()
        self.assertIn(f"--deadline={deadline}", json.loads((self.root / "invocations").read_text()))

    def test_short_probe_fails_closed(self):
        for field in ("wrong_identity", "ambiguous", "mixed_memberships", "excluded", "deny", "reserved", "duplicate_field"):
            with self.subTest(field=field):
                self.store("mock.json", {field: True})
                self.assertNotEqual(self.run_guard("submit", "--live").returncode, 0)
                self.assertFalse((self.root / "invocations").exists())
        self.store("mock.json", {})
        self.set_route("preempt-gpu", expires=0)
        self.assertIn("expired", self.run_guard("submit", "--live").stderr)
        self.set_route("preempt-gpu", expires=int(time.time()) + 30)
        self.assertNotEqual(self.run_guard("submit").returncode, 0)
        self.assertFalse((self.root / "invocations").exists())

    def test_wrong_held_route_never_releases(self):
        self.store("mock.json", {"rewrite": True})
        self.assertNotEqual(self.run_guard("submit", "--live").returncode, 0)
        self.assertFalse((self.root / "release").exists())
        self.assertEqual((self.root / "cancellations").read_text(), "80\n")

    def test_evicted_job_requires_previously_verified_ownership_and_queue_absence(self):
        self.assertEqual(self.run_guard("submit", "--live").returncode, 0)
        self.store("mock.json", {"evicted": True, "still_live": True})
        self.assertNotEqual(self.run_guard("reconcile").returncode, 0)
        self.store("mock.json", {"evicted": True})
        self.assertIn("verified by accounting", self.run_guard("reconcile").stdout)
        (self.root / "owned.id").unlink()
        self.assertNotEqual(self.run_guard("reconcile").returncode, 0)

    def test_short_probe_lost_reply_is_reconciled_by_exact_comment(self):
        self.store("mock.json", {"reply_lost": True, "unknown_reply_job": True})
        self.assertNotEqual(self.run_guard("submit", "--live").returncode, 0)
        self.assertNotEqual(self.run_guard("submit", "--live").returncode, 0)
        self.assertEqual(len((self.root / "invocations").read_text().splitlines()), 1)
        result = self.run_guard("reconcile")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "job.id").read_text(), "80\n")
        self.assertEqual((self.root / "cancellations").read_text(), "80\n")

    def stage_standby(self):
        (self.root / "standby.sh").write_text("#!/bin/bash\nexit 0\n")
        sources = self.root / "worker-files"
        sources.mkdir(mode=0o700)
        for name in ("attempt.py", "protocol.py", "provider.py", "relay.py", "runner.py"):
            (sources / name).write_text("# synthetic worker code\n")
        return sources

    def test_guarded_standby_pins_allocation_and_matches_staged_worker_sources(self):
        sources = self.stage_standby()
        submission = self.run_guard("submit", "--standby", "--live")
        self.assertEqual(submission.returncode, 0, submission.stderr)
        request = json.loads((self.root / "invocations").read_text())
        for flag in ("--time=8", "--cpus-per-task=4", "--mem=4G", "--hold", "--no-requeue"):
            self.assertIn(flag, request)
        self.store("mock.json", {"running": True})
        attempt = "1" * 32
        directory = self.root / "workspace" / "worker-v2" / "verify" / attempt
        shutil.copytree(sources, directory)
        (directory / "manifest.json").write_text('{"provider":"codex","provider_bin":""}\n')
        ready = self.root / "workspace" / "standby" / "80.0.ready"
        ready.parent.mkdir()
        ready.write_text("80 0 safe-node\n")
        command = ("step", "80", "verify", attempt, "new")
        result = self.run_guard(*command)
        self.assertEqual(result.returncode, 0, result.stderr)
        step = json.loads((self.root / "step-requests").read_text())
        for flag in ("--jobid=80", "--nodelist=safe-node", "--overlap", "--exact", "--export=NIL", "--gres=gpu:1"):
            self.assertIn(flag, step)
        self.assertEqual(step[-5:], ["in-step", "80", "verify", attempt, "new"])
        self.assertNotEqual(self.run_guard("step", "81", "verify", attempt, "new").returncode, 0)
        (directory / "runner.py").write_text("# unexpected worker code\n")
        refused = self.run_guard(*command)
        self.assertIn("executable bytes differ", refused.stderr)
        self.assertEqual(len((self.root / "step-requests").read_text().splitlines()), 1)

    def test_guarded_standby_does_not_release_wrong_held_resources(self):
        self.stage_standby()
        self.store("mock.json", {"wrong_cpus": True})
        refused = self.run_guard("submit", "--standby", "--live")
        self.assertIn("NumCPUs", refused.stderr)
        self.assertFalse((self.root / "release").exists())
        self.assertEqual((self.root / "cancellations").read_text(), "80\n")
        self.assertFalse((self.root / "owned.id").exists())
        self.assertEqual((self.root / "identified.id").read_text(), "80\n")
        self.store("mock.json", {"evicted": True})
        self.assertIn("verified by accounting", self.run_guard("reconcile").stdout)

    def test_guarded_standby_reconcile_waits_for_terminal_accounting(self):
        self.stage_standby()
        result = self.run_guard("submit", "--standby", "--live")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.store("mock.json", {"terminal": True, "missing_accounting": True})
        self.assertIn("not yet verified by accounting", self.run_guard("reconcile").stderr)
        self.store("mock.json", {"terminal": True})
        self.assertIn("terminal 80 COMPLETED", self.run_guard("reconcile").stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
