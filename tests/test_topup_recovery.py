#!/usr/bin/env python3
"""Verify opt-in top-up leases and ambiguous-submit recovery without Slurm."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Topup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = Path(self.tmp.name).resolve() / "host"
        self.host.mkdir()
        git = ["git", "-C", str(self.host), "-c", "user.email=test@example.invalid", "-c", "user.name=Fixture"]
        subprocess.run(git + ["init", "-q", "-b", "fixture"], check=True)
        (self.host / "fixture.txt").write_text("synthetic\n")
        subprocess.run(git + ["add", "fixture.txt"], check=True)
        subprocess.run(git + ["commit", "-qm", "fixture"], check=True)
        (self.host / ".git/info/exclude").write_text("/slurm-agentic-engineering/\n")
        self.harness = self.host / "slurm-agentic-engineering"
        self.harness.mkdir()
        for directory in ("bin", "lib"):
            shutil.copytree(ROOT / directory, self.harness / directory)
        self.workspace = self.host / "research" / "ws"
        self.env = dict(os.environ, AE_REPO=str(self.host))
        subprocess.run([ROOT / "bin/ae", "-w", self.workspace, "init", "--no-claude-md"], env=self.env,
                       check=True, capture_output=True)
        self.ledger = self.workspace / "logs/LEDGER.jsonl"
        self.counter = self.workspace / "logs/fake-submit"
        self.env["FAKE_LEDGER"] = str(self.ledger)
        self.env["FAKE_COUNTER"] = str(self.counter)
        fakebin = Path(self.tmp.name).resolve() / "fake"
        fakebin.mkdir()
        self.env["PATH"] = f"{fakebin}:{os.environ['PATH']}"
        self.query_marker = self.workspace / "logs/fake-query"
        self.env["FAKE_QUERY_MARKER"] = str(self.query_marker)
        (fakebin / "ssh").write_text("""#!/bin/sh
if [ "${FAKE_QUERY_HANG:-0}" = 1 ]; then
    : > "$FAKE_QUERY_MARKER"
    sleep 30
fi
exit 0
""")
        (fakebin / "ssh").chmod(0o700)
        (self.harness / "bin/ae").write_text("""#!/usr/bin/env bash
echo "$4" >> "$FAKE_COUNTER"
case "$FAKE_OUTCOME" in
    interrupted) sleep 30;;
    lost) exit 1;;
    ok) printf '{"expid":"%s","jobid":"99"}\\n' "$4" >> "$FAKE_LEDGER"
        echo "submitted $4 job=99 part=preempt";;
esac
""")
        self.queue = self.workspace / "artifacts/queue"
        self.queue.write_text("one|main|-\n")
        self.base = [self.harness / "bin/ae-topup", "-w", self.workspace]

    def command(self, *args, outcome="lost"):
        return subprocess.run([*self.base, *args], env=dict(self.env, FAKE_OUTCOME=outcome),
                              capture_output=True, text=True, timeout=8)

    def active(self, outcome):
        child = subprocess.Popen([*self.base, "--durable", self.queue, "1"],
                                 env=dict(self.env, FAKE_OUTCOME=outcome),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def cleanup():
            if child.poll() is None:
                child.send_signal(signal.SIGTERM)
                child.wait(timeout=7)

        self.addCleanup(cleanup)
        limit = time.monotonic() + 5
        while not self.counter.exists() and time.monotonic() < limit:
            time.sleep(0.05)
        self.assertTrue(self.counter.exists())
        return child

    def status(self):
        ret = self.command("--durable-status")
        self.assertEqual(ret.returncode, 0, ret.stderr)
        return json.loads(ret.stdout)

    def test_interrupted_bookkeeping_blocks_restart_without_second_submit(self):
        sender = self.active("interrupted")
        self.assertTrue(self.status()["active"])
        self.assertNotEqual(self.command("--durable", self.queue, "1").returncode, 0)
        self.assertEqual(self.command("--durable-stop").returncode, 0)
        self.assertEqual(sender.wait(timeout=7), 0)
        state = self.status()
        self.assertFalse(state["active"])
        self.assertEqual(state["pending"]["expid"], "one")
        self.assertNotEqual(self.command("--durable", self.queue, "1").returncode, 0)
        self.assertNotEqual(self.command("--durable-resolve", "99").returncode, 0)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.ledger.write_text('{"expid":"one","jobid":"99"}\n')
        self.assertNotEqual(self.command("--durable-resolve", "confirmed-absent").returncode, 0)
        self.assertEqual(self.command("--durable-resolve", "99").returncode, 0)
        self.assertIsNone(self.status()["pending"])

    def test_supervisor_kill_cleans_submitter_and_preserves_intent(self):
        sender = self.active("interrupted")
        sender.kill()
        self.assertEqual(sender.wait(timeout=5), -signal.SIGKILL)
        deadline = time.monotonic() + 6
        while self.status()["active"] and time.monotonic() < deadline:
            time.sleep(0.05)
        state = self.status()
        self.assertFalse(state["active"], state)
        self.assertEqual(state["pending"]["expid"], "one")
        legacy = self.command(self.queue, "1")
        self.assertNotEqual(legacy.returncode, 0)
        self.assertIn("enrolled in durable", legacy.stderr)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])

    def test_legacy_lost_reply_exits_before_a_retry_or_move(self):
        result = self.command(self.queue, "1")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("submission outcome unknown", result.stdout)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])

    def kill_watchdog(self, supervisor):
        processes = subprocess.check_output(["ps", "-axo", "pid=,ppid=,args="], text=True)
        children = [line.split(None, 2) for line in processes.splitlines()]
        watchdogs = [row[0] for row in children if len(row) == 3 and int(row[1]) == supervisor.pid
                     and "topup-recovery.py watchdog" in row[2]]
        self.assertEqual(len(watchdogs), 1)
        os.kill(int(watchdogs[0]), signal.SIGKILL)

    def test_watchdog_loss_interrupts_the_queue_query(self):
        with subprocess.Popen([*self.base, "--durable", self.queue, "1"],
                              env=dict(self.env, FAKE_QUERY_HANG="1", FAKE_OUTCOME="lost"),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as supervisor:
            try:
                deadline = time.monotonic() + 5
                while not self.query_marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(self.query_marker.exists())
                self.kill_watchdog(supervisor)
                self.assertNotEqual(supervisor.wait(timeout=5), 0)
                deadline = time.monotonic() + 6
                while self.status()["active"] and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(self.status()["active"])
                self.assertIsNone(self.status()["pending"])
                self.assertFalse(self.counter.exists())
            finally:
                if supervisor.poll() is None:
                    supervisor.terminate()
                    supervisor.wait(timeout=10)

    def test_watchdog_only_kill_stops_dispatch_and_preserves_intent(self):
        supervisor = self.active("interrupted")
        self.kill_watchdog(supervisor)
        self.assertNotEqual(supervisor.wait(timeout=7), 0)
        deadline = time.monotonic() + 6
        while self.status()["active"] and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(self.status()["active"])
        self.assertEqual(self.status()["pending"]["expid"], "one")
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])

    def test_interrupted_legacy_submit_requires_reconciliation_on_restart(self):
        result = self.command(self.queue, "1")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertEqual(self.status()["pending"]["expid"], "one")
        self.assertNotEqual(self.command(self.queue, "1").returncode, 0)
        self.ledger.write_text('{"expid":"one","jobid":"99"}\n')
        self.assertEqual(self.command("--durable-resolve", "99").returncode, 0)
        state = self.status()
        self.assertIsNone(state["pending"])
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])

    def test_missing_submit_reply_never_retries(self):
        reply = self.command("--durable", self.queue, "1")
        self.assertEqual(reply.returncode, 4, reply.stderr)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.assertEqual(self.status()["pending"]["expid"], "one")

    def test_inherited_git_directory_cannot_bypass_ambiguous_attempt(self):
        result = self.command("--durable", self.queue, "1")
        self.assertEqual(result.returncode, 4, result.stderr)
        other = self.host.parent / "other-repo"
        subprocess.run(["git", "init", "-q", other], check=True)
        self.env.update(GIT_DIR=str(other / ".git"), GIT_COMMON_DIR=str(other / ".git"),
                        GIT_WORK_TREE=str(self.host))
        self.assertEqual(self.status()["pending"]["expid"], "one")
        self.assertNotEqual(self.command("--durable", self.queue, "1").returncode, 0)
        self.assertFalse((other / ".git/ae-topup").exists())
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])

    def test_stop_never_acknowledges_a_stale_startup_token(self):
        key = hashlib.sha256(os.fsencode(self.workspace.resolve())).hexdigest()
        state = self.host / ".git/ae-topup" / key
        state.mkdir(parents=True)
        (state / "active").write_text("0" * 32)
        with (state / "lease").open("w") as lease:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(self.command("--durable-stop").returncode, 0)
            self.assertFalse(list(state.glob("stop-*")))

    def test_unterminated_queue_is_rejected(self):
        self.queue.write_text("one|main|-")
        reply = self.command("--durable", self.queue, "1")
        self.assertIn("trailing newline", reply.stderr)
        self.assertFalse(self.counter.exists())

    def test_success_receipts_and_frozen_queue(self):
        sender = self.active("ok")
        deadline = time.monotonic() + 5
        while self.status()["pending"] is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertIsNone(self.status()["pending"])
        self.assertEqual(self.command("--durable-stop").returncode, 0)
        self.assertEqual(sender.wait(timeout=7), 0)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.queue.write_text("two|main|-\n")
        outcome = self.command("--durable", self.queue, "1")
        self.assertIn("queue changed since it was enrolled", outcome.stderr)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
