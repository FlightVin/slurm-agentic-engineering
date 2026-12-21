#!/usr/bin/env python3
"""Exercise typed watch delivery with offline scheduler responses."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Delivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scratch = Path(self.tmp.name)
        self.host = self.scratch / "host"
        self.host.mkdir()
        subprocess.run(["git", "-C", str(self.host), "init", "-q"], check=True)
        self.data = self.scratch / "data"
        self.data.write_text("")
        self.marker = self.scratch / "query"
        shim = self.scratch / "ssh"
        shim.write_text("""#!/bin/sh
: > "$TEST_WATCH_MARKER"
[ "${TEST_QUERY_WAIT:-0}" = 0 ] || sleep "$TEST_QUERY_WAIT"
[ "${TEST_QUERY_ERROR:-0}" = 0 ] || exit 1
cat "$TEST_WATCH_DATA"
""")
        shim.chmod(0o700)
        self.env = dict(os.environ, AE_REPO=str(self.host), PATH=f"{self.scratch}:{os.environ['PATH']}",
                        TEST_WATCH_DATA=str(self.data), TEST_WATCH_MARKER=str(self.marker))
        self.env.pop("AE_HOME", None)
        self.workspace = self.add_workspace("a")

    def add_workspace(self, name):
        workspace = self.host / "research" / name
        subprocess.run([ROOT / "bin/ae", "-w", workspace, "init", "--no-claude-md"], env=self.env,
                       check=True, capture_output=True)
        (workspace / "project/config.sh").write_text("AE_HOST=mock\nAE_REMOTE_REPO=repo\nAE_BRANCH=work\n")
        return workspace

    def jobs(self, rows, workspace=None):
        ledger = (workspace or self.workspace) / "logs/LEDGER.jsonl"
        ledger.write_text("".join(json.dumps({"expid": name, "jobid": str(job), "extra": ""},
                                            separators=(",", ":")) + "\n" for job, name, _ in rows))
        self.data.write_text("".join(f"{job}|ae-{name}|{state}\n" for job, name, state in rows))

    def command(self, args, workspace=None):
        return [ROOT / "bin/ae-watch", "-w", workspace or self.workspace, *args]

    def watch(self, *args, workspace=None, **env):
        result = subprocess.run(self.command(args, workspace), env=dict(self.env, **env), capture_output=True,
                                text=True, timeout=10)
        return result.returncode, json.loads(result.stdout)

    def test_replay_receipt_and_more_than_25_completions(self):
        jobs = [(i, f"gpu{i}", "COMPLETED") for i in range(1, 31)]
        self.jobs(jobs + [(31, "broken", "FAILED"), (32, "silent", "COMPLETED")])
        options = ("--event-json", "--once", "--suppress-done", "^silent$", "--when-complete", "gpu:30:batch")
        rc, event = self.watch(*options)
        self.assertEqual((rc, event["type"]), (0, "event"))
        self.assertEqual(len(event["events"]), 32)
        self.assertIn("and 5 more completions", event["message"])
        self.assertFalse((self.workspace / "logs/.ae-watch-wm").exists())
        self.marker.unlink()
        self.assertEqual(self.watch(*options, TEST_QUERY_ERROR="1"), (0, event))
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.watch("--receipt", "1" * 64)[0], 2)
        for _ in range(2):
            self.assertEqual(self.watch("--receipt", event["id"])[1]["type"], "receipt")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.watch(*options)[1]["type"], "idle")

    def test_duplicate_canonical_workspace_and_other_workspace(self):
        self.jobs([(1, "slow", "RUNNING")])
        alias_parent = self.scratch / "alias"
        alias_parent.symlink_to(self.host, target_is_directory=True)
        slow = subprocess.Popen(self.command(("--event-json", "--once")),
                                env=dict(self.env, TEST_QUERY_WAIT="3"), stdout=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 2
            while not self.marker.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(self.marker.exists())
            self.assertEqual(self.watch("--event-json", "--once", workspace=alias_parent / "research/a")[1]["type"], "busy")
            other = self.add_workspace("b")
            self.assertEqual(self.watch("--event-json", "--once", workspace=other)[1]["type"], "idle")
            self.assertEqual(json.loads(slow.communicate(timeout=7)[0])["type"], "idle")
        finally:
            if slow.poll() is None:
                slow.terminate()
                slow.wait(timeout=6)

    def test_event_ids_and_receipts_are_scoped_to_the_workspace(self):
        self.jobs([(1, "failure-a", "FAILED")])
        first = self.watch("--event-json", "--once")[1]
        other = self.add_workspace("b")
        self.jobs([(1, "failure-b", "FAILED")], workspace=other)
        second = self.watch("--event-json", "--once", workspace=other)[1]
        self.assertNotEqual(first["workspace_id"], second["workspace_id"])
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.watch("--receipt", first["id"], workspace=other)[0], 2)

    def test_inherited_git_directory_cannot_bypass_pending_delivery(self):
        self.jobs([(3, "fixture", "COMPLETED")])
        first = self.watch("--event-json", "--once")[1]
        other = self.scratch / "other-repo"
        subprocess.run(["git", "init", "-q", other], check=True)
        override = {"GIT_DIR": str(other / ".git"), "GIT_COMMON_DIR": str(other / ".git"),
                    "GIT_WORK_TREE": str(self.host)}
        self.marker.unlink()
        self.assertEqual(self.watch("--event-json", "--once", **override), (0, first))
        self.assertFalse(self.marker.exists())
        self.assertFalse((other / ".git/ae-watch").exists())

    def test_delivery_flag_values_keep_the_selected_workspace(self):
        workspace = self.host / "--event-json"
        subprocess.run([ROOT / "bin/ae", "-w", "--event-json", "init", "--no-claude-md"],
                       env=self.env, check=True, capture_output=True)
        (workspace / "project/config.sh").write_text("AE_HOST=mock\n")
        rows = [(1, "--event-json", "COMPLETED"), (2, "kept", "FAILED")]
        self.jobs(rows, workspace=workspace)
        result = self.watch("--suppress-done", "--event-json", "--event-json", "--once",
                            workspace="--event-json")[1]
        self.assertEqual([(row["job_id"], row["type"]) for row in result["events"]], [("2", "failed")])

    def test_query_failure_empty_and_expiry_are_distinct(self):
        self.jobs([(9, "running", "RUNNING")])
        self.assertEqual(self.watch("--event-json", "--once", TEST_QUERY_ERROR="1"),
                         (4, {"schema": 1, "type": "query_error"}))
        self.assertEqual(self.watch("--event-json", "--once")[1]["type"], "idle")
        self.assertEqual(self.watch("--event-json", "--interval", "1", AE_WATCH_MAX_SECONDS="1")[1]["type"], "expired")

    def test_consumer_without_stdout_can_replay(self):
        self.jobs([(4, "done", "COMPLETED")])
        cmd = self.command(("--event-json", "--once"))
        with subprocess.Popen(cmd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            proc.stdout.close()
            proc.wait(timeout=5)
        self.assertEqual(self.watch("--event-json", "--once")[1]["events"][0]["job_id"], "4")


if __name__ == "__main__":
    unittest.main(verbosity=2)
