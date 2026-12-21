#!/usr/bin/env python3
"""Exercise the fixture runner through disposable Slurm and tmux shims."""
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROVIDER = r"""
import json
import os
import sys
import time
from pathlib import Path

args = sys.argv[1:]
assert args[:3] == ["exec", "-c", 'approval_policy="never"']
assert "sandbox_workspace_write.network_access=false" in args
assert 'shell_environment_policy.inherit="none"' in args
assert 'shell_environment_policy.set.PATH="/usr/bin:/bin"' in args
assert "--ignore-user-config" in args and "--no-subagents" in args
assert "--ephemeral" in args and "--json" in args
assert "AE_FAKE_CREDENTIAL" not in os.environ
prompt = sys.stdin.read()
assert args[-1] == "-"
if prompt == "fail":
    sys.exit(17)
if prompt == "wait":
    time.sleep(30)
edit = prompt in ("edit", "failed edit", "no edit", "recovered edit", "wrong edit evidence", "mode edit")
assert args[args.index("--sandbox") + 1] == ("workspace-write" if edit else "read-only")
if edit and prompt != "no edit":
    Path("fixture.txt").write_text("42\n")
if prompt == "mode edit":
    Path("fixture.txt").chmod(0o755)
fixture_command = f'cat "{Path.cwd() / "fixture.txt"}"'
print(json.dumps({"type": "thread.started"}))
print(json.dumps({"type": "turn.started"}))
def command(text, code, output):
    print(json.dumps({"type": "item.completed", "item": {"type": "command_execution",
          "command": text, "exit_code": code, "aggregated_output": output}}))
if prompt.startswith(("failed", "recovered")):
    command(fixture_command, 1, "")
if prompt == "null command":
    command(None, 0, "41\n")
elif prompt.startswith("wrong ") and prompt.endswith("evidence"):
    command("printf 42", 0, "42\n")
elif prompt not in ("missing inspect", "failed inspect", "failed edit"):
    command(fixture_command, 0, Path("fixture.txt").read_text())
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "fixture done"}}))
if prompt != "incomplete":
    print(json.dumps({"type": "turn.completed"}))
Path(args[args.index("--output-last-message") + 1]).write_text("bad" if prompt == "wrong message" else "fixture done")
"""


class WorkerFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "fixture"
        self.repo.mkdir(mode=0o700)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", SLURM_JOB_ID="9",
                        SLURMD_NODENAME="mock-node", AE_FAKE_CREDENTIAL="synthetic", SLURM_RESTART_COUNT="0")
        self.install("srun", '#!/bin/sh\n[ "$1" = --overlap ] || exit 70\nshift\nexec "$@"\n')
        self.install("tmux", '#!/bin/sh\n[ "$1" = new-window ] || exit 71\nshift\nexec "$@"\n')
        self.install("codex", f"#!{sys.executable}\n{PROVIDER}")
        self.git("init", "-q", "-b", "fixture")
        (self.repo / "fixture.txt").write_text("41\n")
        self.git("add", "--", "fixture.txt")
        self.git("commit", "-qm", "synthetic fixture")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                        *args], cwd=self.repo, text=True).strip()

    def install(self, name, content):
        p = self.bin / name
        p.write_text(content)
        p.chmod(0o700)

    def stage(self, brief, **changes):
        attempt = Path(tempfile.mkdtemp(dir=self.root, prefix="attempt-"))
        (attempt / "brief.txt").write_text(brief)
        data = dict(schema=1, workspace="fixture", investigation="synthetic", attempt=attempt.name, job_id=9,
                    restart=0, node="mock-node", branch="fixture", base_sha=self.git("rev-parse", "HEAD"),
                    provider="codex", timeout_seconds=8, mode="inspect",
                    brief_sha256=hashlib.sha256(brief.encode()).hexdigest())
        data.update(changes)
        (attempt / "manifest.json").write_text(json.dumps(data))
        return attempt

    def command(self, attempt):
        return [str(self.bin / "srun"), "--overlap", str(self.bin / "tmux"), "new-window", sys.executable,
                str(ROOT / "lib/worker/runner.py"), "--fixture", str(self.repo), "--attempt", str(attempt)]

    def run_attempt(self, attempt):
        return subprocess.run(self.command(attempt), env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=12)

    def status(self, attempt):
        return json.loads((attempt / "status.json").read_text())

    def test_fixture_edit_and_same_attempt_exclusion(self):
        attempt = self.stage("edit", mode="fixture-edit")
        result = self.run_attempt(attempt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.status(attempt)["state"], "complete")
        identity = self.status(attempt)["identity"]
        self.assertEqual((identity["job_id"], identity["restart"], identity["base_sha"]),
                         (9, 0, self.git("rev-parse", "HEAD")))
        self.assertEqual(self.git("status", "--porcelain"), "M fixture.txt")
        self.assertIn("-41\n+42", self.git("diff"))
        previous = self.status(attempt)
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt), previous)

    def test_zero_exit_is_insufficient(self):
        for brief in ("incomplete", "wrong message"):
            with self.subTest(brief=brief):
                attempt = self.stage(brief)
                self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
                self.assertEqual(self.status(attempt)["returncode"], 0)
                self.assertEqual(self.status(attempt)["state"], "failed")

    def test_ignored_instruction_is_rejected_before_provider_start(self):
        exclude = self.repo / ".git/info/exclude"
        exclude.write_text("/AGENTS.md\n")
        (self.repo / "AGENTS.md").write_text("Synthetic conflicting fixture instructions")
        attempt = self.stage("ok")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertFalse((attempt / "events.jsonl").exists())

    def test_pinned_fixture_rejects_hidden_bytes_and_object_alternates(self):
        self.git("update-index", "--assume-unchanged", "fixture.txt")
        (self.repo / "fixture.txt").write_text("changed\n")
        attempt = self.stage("ok")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertFalse((attempt / "events.jsonl").exists())
        self.git("update-index", "--no-assume-unchanged", "fixture.txt")
        (self.repo / "fixture.txt").write_text("41\n")
        (self.repo / ".git/objects/info/alternates").write_text("/unapproved/objects\n")
        attempt = self.stage("ok")
        result = self.run_attempt(attempt)
        self.assertIn("external or shared Git metadata", result.stderr)
        self.assertFalse((attempt / "events.jsonl").exists())

    def test_fixture_edit_requires_verified_change_and_successful_tools(self):
        for prompt in ("no edit", "failed edit", "mode edit"):
            with self.subTest(prompt=prompt):
                self.git("restore", "--", "fixture.txt")
                attempt = self.stage(prompt, mode="fixture-edit")
                self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
                self.assertEqual(self.status(attempt)["returncode"], 0)
                self.assertEqual(self.status(attempt)["state"], "failed")

    def test_inspection_distinguishes_a_completed_turn_from_verified_work(self):
        for brief in ("failed inspect", "missing inspect", "wrong inspect evidence"):
            with self.subTest(brief=brief):
                attempt = self.stage(brief)
                self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
                status = self.status(attempt)
                self.assertEqual((status["returncode"], status["provider_turn"], status["verification"]),
                                 (0, "complete", "failed"))
        attempt = self.stage("recovered inspect")
        self.assertEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["verification"], "passed")

    def test_malformed_command_finishes_with_open_supervisor_input(self):
        attempt = self.stage("null command")
        with subprocess.Popen(self.command(attempt), stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                              stdout=subprocess.PIPE, env=self.env) as process:
            try:
                self.assertNotEqual(process.wait(timeout=5), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=2)
        self.assertEqual(self.status(attempt)["verification"], "failed")

    def test_recovered_edit_requires_read_evidence_and_exact_diff(self):
        attempt = self.stage("wrong edit evidence", mode="fixture-edit")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["verification"], "failed")
        self.git("restore", "--", "fixture.txt")
        attempt = self.stage("recovered edit", mode="fixture-edit")
        self.assertEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["verification"], "passed")
        self.assertIn("-41\n+42", self.git("diff"))

    def test_rapid_nonzero_exit_and_missing_executable(self):
        attempt = self.stage("fail")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["returncode"], 17)
        self.assertEqual(self.status(attempt)["state"], "failed")
        (self.bin / "codex").write_text("#!/missing-interpreter\n")
        attempt = self.stage("exec failure")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["state"], "failed")

    def test_effective_binding_and_stale_inputs_fail_before_start(self):
        for changes in ({"restart": 1}, {"job_id": 8}, {"node": "elsewhere"}, {"provider": "unknown"},
                        {"brief_sha256": "0" * 64}, {"base_sha": "0" * 40}):
            with self.subTest(changes=changes):
                attempt = self.stage("ok", **changes)
                self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
                self.assertFalse((attempt / "claimed").exists())
        attempt = self.stage("ok")
        (attempt / "final.txt").write_text("fixture done")
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertFalse((attempt / "status.json").exists())

    def test_timeout_and_term_cleanup(self):
        attempt = self.stage("wait", timeout_seconds=1)
        self.assertNotEqual(self.run_attempt(attempt).returncode, 0)
        self.assertEqual(self.status(attempt)["state"], "timed_out")
        self.assertLess(self.status(attempt)["returncode"], 0)
        attempt = self.stage("wait")
        proc = subprocess.Popen(self.command(attempt), env=self.env)
        try:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                if (attempt / "status.json").exists() and self.status(attempt)["state"] == "running":
                    break
                time.sleep(0.02)
            self.assertEqual(self.status(attempt)["state"], "running")
            other = self.run_attempt(attempt)
            self.assertNotEqual(other.returncode, 0)
            self.assertIn("active worker lease", other.stderr)
            second = self.run_attempt(self.stage("ok"))
            self.assertIn("active worker lease", second.stderr)
            proc.send_signal(signal.SIGTERM)
            self.assertNotEqual(proc.wait(timeout=5), 0)
            self.assertEqual(self.status(attempt)["state"], "interrupted")
            self.assertLess(self.status(attempt)["returncode"], 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    unittest.main(verbosity=2)
