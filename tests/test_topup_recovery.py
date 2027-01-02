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
        self.env = dict(os.environ, AE_REPO=str(self.host), AE_DEFAULTS_FILE="")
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
        self.queue_snapshot = self.workspace / "logs/queue-snapshot"
        self.env["FAKE_QUEUE_SNAPSHOT"] = str(self.queue_snapshot)
        self.moves = self.workspace / "logs/fake-moves"
        self.env["FAKE_MOVES"] = str(self.moves)
        (fakebin / "ssh").write_text("""#!/bin/sh
case "$*" in
    *"scontrol update "*) printf '%s\\n' "$*" >> "$FAKE_MOVES"; exit "${FAKE_MOVE_STATUS:-0}";;
esac
if [ "${FAKE_QUERY_HANG:-0}" = 1 ]; then
    : > "$FAKE_QUERY_MARKER"
    sleep 30
fi
if [ -f "$FAKE_QUEUE_SNAPSHOT.offline" ]; then exit 1; fi
if [ -f "$FAKE_QUEUE_SNAPSHOT" ]; then cat "$FAKE_QUEUE_SNAPSHOT"; fi
exit 0
""")
        (fakebin / "ssh").chmod(0o700)
        (self.harness / "bin/ae").write_text("""#!/usr/bin/env bash
echo "$4" >> "$FAKE_COUNTER"
case "$FAKE_OUTCOME" in
    interrupted) sleep 30;;
    stop-probe) (sleep 3; printf 'escaped\n' > "$FAKE_QUERY_MARKER") & wait;;
    lost) exit 1;;
    route-refused) [ "$5" = --expect-partition ] && [ "$6" = general ] || exit 98; exit 6;;
    ok) printf '{"expid":"%s","jobid":"99"}\\n' "$4" >> "$FAKE_LEDGER"
        echo "submitted $4 job=99 part=preempt gpus=${FAKE_SUBMIT_GPUS:-1}";;
esac
""")
        self.queue = self.workspace / "artifacts/queue"
        self.queue.write_text("one|main|-\n")
        self.base = [self.harness / "bin/ae-topup", "-w", self.workspace]

    def command(self, *args, outcome="lost", **overrides):
        return subprocess.run([*self.base, *args], env=dict(self.env, FAKE_OUTCOME=outcome, **overrides),
                              capture_output=True, text=True, timeout=8)

    def active(self, outcome, **overrides):
        child = subprocess.Popen([*self.base, "--durable", self.queue, "1"],
                                 env=dict(self.env, FAKE_OUTCOME=outcome, **overrides),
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
        watchdog = self.status()["watchdog_pid"]
        self.assertIsInstance(watchdog, int)
        self.assertGreater(watchdog, 1)
        self.assertNotEqual(watchdog, supervisor.pid)
        os.kill(watchdog, signal.SIGKILL)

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

    def test_nonempty_fleet_pauses_on_outage_and_fills_available_slot(self):
        config = self.workspace / "project/config.sh"
        with config.open("a") as output:
            print("AE_MAX_SUBMIT=1", file=output)
        offline = self.queue_snapshot.with_suffix(".offline")
        offline.touch()
        self.queue_snapshot.write_text("55|preempt|RUNNING|None|active|gpu:1|1|NULL\n")
        log = self.workspace / "logs/topup-test-output"
        with log.open("w") as output, subprocess.Popen([*self.base, "--durable", self.queue, "1"],
                                                        env=dict(self.env, FAKE_OUTCOME="ok"),
                                                        stdout=output, stderr=output) as sender:
            try:
                self.wait_for(lambda: "TOPUP-QUEUE-UNKNOWN" in log.read_text())
                self.assertFalse(self.counter.exists())
                offline.unlink()
                self.wait_for(lambda: "TOPUP-QUEUE-RECOVERED" in log.read_text())
                self.assertFalse(self.counter.exists())
                self.queue_snapshot.unlink()
                self.wait_for(lambda: "TOPUP one job=99" in log.read_text())
                self.assertEqual(self.command("--durable-stop").returncode, 0)
                self.assertEqual(sender.wait(timeout=7), 0)
            finally:
                if sender.poll() is None:
                    sender.terminate()
                    sender.wait(timeout=8)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.assertEqual(log.read_text().count("TOPUP-QUEUE-UNKNOWN"), 1)

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(condition())

    def test_idle_fill_counts_gpu_units_and_skips_unowned_held_and_cpu_jobs(self):
        self.queue.write_text("old|main|-\nheld|main|-\ndep|main|-\ncpu|main|-\nforeign|main|-\none|main|-\n")
        ids = {"old": "80", "held": "82", "dep": "83", "cpu": "84", "one": "89"}
        self.ledger.write_text("\n".join(json.dumps({"expid": exp, "jobid": jid})
                                        for exp, jid in ids.items()) + "\n")
        rows = ("81|preempt|PENDING|Priority|ae-old|gpu:1|1|NULL\n"
                "82|preempt|PENDING|JobHeldUser|ae-held|gpu:1|1|NULL\n"
                "83|preempt|PENDING|Priority|ae-dep|gpu:1|1|afterok:87\n"
                "84|preempt|PENDING|Priority|ae-cpu|(null)|1|NULL\n"
                "85|preempt|PENDING|Priority|ae-foreign|gpu:1|1|NULL\n"
                "89|preempt|PENDING|Resources|ae-one|gpu:1|1|NULL\n"
                "90|general|RUNNING|None|other|gres/gpu:a100:2|2|NULL\n")

        def candidates(quota, cap):
            call = subprocess.run([sys.executable, ROOT / "lib/topup-recovery.py", "idle", "preempt", "general",
                                   str(quota), str(cap), self.queue, self.ledger], input=rows,
                                  capture_output=True, text=True, check=True)
            return call.stdout.strip()

        self.assertEqual(candidates(4, 10), "")
        self.assertEqual(candidates(5, 1), "")
        self.assertEqual(candidates(5, 10), "89|one|4")

    def test_topup_preserves_required_cpu_route(self):
        self.queue.write_text("one|gen|-\n")
        sender = self.active("ok", FAKE_SUBMIT_GPUS="0")
        self.wait_for(lambda: self.status()["pending"] is None)
        self.assertEqual(self.command("--durable-stop").returncode, 0)
        self.assertEqual(sender.wait(timeout=7), 0)
        self.assertFalse(self.moves.exists())

    def test_move_loss_stops_before_next_submission(self):
        self.queue.write_text("one|gen|-\ntwo|gen|-\n")
        result = self.command(self.queue, "1", outcome="ok", FAKE_MOVE_STATUS="255")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("TOPUP-MOVE-UNKNOWN one job=99", result.stdout)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.assertEqual(len(self.moves.read_text().splitlines()), 1)
        self.assertIsNone(self.status()["pending"])

    def test_durable_route_mismatch_is_recorded_without_a_move(self):
        self.queue.write_text("one|gen|-\ntwo|gen|-\n")
        result = self.command("--durable", self.queue, "1", outcome="ok")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("TOPUP-ROUTE-MISMATCH one job=99", result.stdout)
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.assertFalse(self.moves.exists())
        self.assertEqual(self.status()["last_route_mismatch"],
                         {"expid": "one", "job_id": "99", "submitted_partition": "preempt", "wanted_partition": "general"})
        self.assertIsNone(self.status()["pending"])

    def test_durable_preflight_route_refusal_clears_only_the_unsubmitted_intent(self):
        self.queue.write_text("one|gen|-\ntwo|gen|-\n")
        result = self.command("--durable", self.queue, "1", outcome="route-refused")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("TOPUP-ROUTE-REFUSED one", result.stdout)
        self.assertFalse(self.ledger.exists() and self.ledger.read_text())
        self.assertEqual(self.counter.read_text().splitlines(), ["one"])
        self.assertIsNone(self.status()["pending"])

    def test_directed_stop_reaps_the_submit_process_group(self):
        sender = self.active("stop-probe")
        self.wait_for(self.counter.exists)
        self.assertEqual(self.command("--durable-stop").returncode, 0)
        self.assertEqual(sender.wait(timeout=9), 0)
        time.sleep(3.1)
        self.assertFalse(self.query_marker.exists())
        self.assertIsNotNone(self.status()["pending"])

    def test_watchdog_signal_reaps_the_submit_process_group(self):
        sender = self.active("stop-probe")
        self.wait_for(self.counter.exists)
        watchdog = self.status()["watchdog_pid"]
        self.assertIsInstance(watchdog, int)
        self.assertGreater(watchdog, 1)
        self.assertNotEqual(watchdog, sender.pid)
        os.kill(watchdog, signal.SIGTERM)
        self.assertEqual(sender.wait(timeout=9), 130)
        time.sleep(3.1)
        self.assertFalse(self.query_marker.exists())
        self.assertIsNotNone(self.status()["pending"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
