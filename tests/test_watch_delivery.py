#!/usr/bin/env python3
"""Exercise typed watch delivery with offline scheduler responses."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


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
[ "${TEST_QUERY_IGNORE_TERM:-0}" = 0 ] || trap '' TERM
[ "${TEST_QUERY_WAIT:-0}" = 0 ] || sleep "$TEST_QUERY_WAIT"
[ "${TEST_QUERY_ERROR:-0}" = 0 ] || exit 1
cat "$TEST_WATCH_DATA"
""")
        shim.chmod(0o700)
        self.env = dict(os.environ, AE_REPO=str(self.host), AE_DEFAULTS_FILE="", PATH=f"{self.scratch}:{os.environ['PATH']}",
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

    def test_text_to_json_import_and_persistent_text_rejection(self):
        self.jobs([(2, "first", "COMPLETED")])
        text = subprocess.run(self.command(("--once",)), env=self.env, capture_output=True,
                              text=True, timeout=8)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("DONE ae-first(2)", text.stdout)
        self.assertEqual(self.watch("--event-json", "--once")[1]["type"], "idle")
        self.jobs([(2, "first", "COMPLETED"), (3, "later", "FAILED")])
        rc, event = self.watch("--event-json", "--once")
        self.assertEqual(rc, 0)
        self.assertEqual([e["job_id"] for e in event["events"]], ["3"])
        self.assertEqual(self.watch("--receipt", event["id"])[0], 0)
        self.marker.unlink()
        text = subprocess.run(self.command(("--once",)), env=self.env, capture_output=True,
                              text=True, timeout=8)
        self.assertEqual(text.returncode, 2)
        self.assertIn("enrolled", text.stderr)
        self.assertFalse(self.marker.exists())

    def test_invalid_json_options_do_not_enroll_the_workspace(self):
        self.jobs([(8, "completed", "COMPLETED")])
        rc, event = self.watch("--event-json", "--interval", "invalid")
        self.assertEqual((rc, event["type"]), (2, "error"))
        self.assertFalse(self.marker.exists())
        text = subprocess.run(self.command(("--once",)), env=self.env, capture_output=True,
                              text=True, timeout=8)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("DONE ae-completed(8)", text.stdout)

    def test_killed_consumer_releases_both_modes_without_advancing(self):
        for options in ((), ("--event-json",)):
            with self.subTest(options=options):
                workspace = self.add_workspace("json-crash") if options else self.workspace
                self.jobs([(14, "late", "RUNNING")], workspace)
                self.marker.unlink(missing_ok=True)
                with subprocess.Popen(self.command((*options, "--interval", "180"), workspace),
                                      env=self.env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) as watcher:
                    deadline = time.monotonic() + 4
                    while not self.marker.exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                    self.assertTrue(self.marker.exists())
                    watcher.kill()
                    watcher.wait(timeout=2)
                self.jobs([(14, "late", "COMPLETED")], workspace)
                deadline = time.monotonic() + 5
                while True:
                    run = subprocess.run(self.command((*options, "--once"), workspace), env=self.env,
                                         capture_output=True, text=True, timeout=8)
                    if run.returncode != 2 or time.monotonic() >= deadline:
                        break
                    time.sleep(0.1)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                self.assertIn("late", run.stdout)

    def test_active_text_prevents_json_enrollment(self):
        self.jobs([(7, "waiting", "RUNNING")])
        with subprocess.Popen(self.command(("--once",)), env=dict(self.env, TEST_QUERY_WAIT="3"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as slow:
            deadline = time.monotonic() + 2
            while not self.marker.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(self.marker.exists())
            self.assertEqual(self.watch("--event-json", "--once")[1]["type"], "busy")
            slow.communicate(timeout=8)
            self.assertEqual(slow.returncode, 3)
        self.assertEqual(self.watch("--event-json", "--once")[1]["type"], "idle")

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

    def test_pending_is_offline_and_non_enrolling(self):
        self.jobs([(4, "done", "COMPLETED")])
        self.assertEqual(self.watch("--pending-json"), (0, {"schema": 1, "type": "empty"}))
        self.assertFalse(self.marker.exists())
        event = self.watch("--event-json", "--once")
        self.marker.unlink()
        self.assertEqual(self.watch("--pending-json", TEST_QUERY_ERROR="1"), event)
        self.assertFalse(self.marker.exists())

    def test_terminal_and_active_transitions_with_restart_counts(self):
        states = ("REQUEUE_FED", "STOPPED", "SIGNALING", "SPECIAL_EXIT", "STAGE_OUT", "PREEMPTED")
        rows = [(i, f"transition-{i}", state) for i, state in enumerate(states, 1)]
        self.jobs(rows)
        options = ("--event-json", "--once")
        event = self.watch(*options)[1]
        self.assertEqual([(e["job_id"], e["type"]) for e in event["events"]], [("6", "preempted")])
        self.watch("--receipt", event["id"])
        self.data.write_text("6|ae-transition-6|FAILED|1\n")
        event = self.watch(*options)[1]
        self.assertEqual([(e["type"], e["restarts"]) for e in event["events"]], [("restarted", 1), ("failed", 1)])
        self.watch("--receipt", event["id"])
        self.assertEqual(self.watch(*options)[1]["type"], "idle")
        self.data.write_text("6|ae-transition-6|FAILED|2\n")
        event = self.watch(*options)[1]
        self.assertEqual([(e["type"], e["restarts"]) for e in event["events"]], [("restarted", 2), ("failed", 2)])

    def test_terminal_states_normalize_padding_and_truncation(self):
        rows = [(1, "cancelled", "  CANCELLED+  "), (2, "finished", "COMPLETED+"),
                (3, "unknown", "COMPLETED_UNKNOWN"), (4, "failed", "FAILED explanation"),
                (5, "active", "STAGE_OUT+")]
        self.jobs(rows)
        event = self.watch("--event-json", "--once", "--when-complete", ".*:1:batch")[1]
        actual = [(row["job_id"], row["state"]) for row in event["events"] if row["type"] != "group"]
        self.assertEqual(actual, [("1", "CANCELLED"), ("4", "FAILED"), ("2", "COMPLETED")])
        self.assertEqual([row["completed"] for row in event["events"] if row["type"] == "group"], [1])

    def test_query_timeout_kills_ssh_that_ignores_term(self):
        self.jobs([(4, "done", "COMPLETED")])
        started = time.monotonic()
        rc, result = self.watch("--event-json", "--once", AE_WATCH_SSH_TIMEOUT="1",
                                TEST_QUERY_WAIT="30", TEST_QUERY_IGNORE_TERM="1")
        self.assertEqual((rc, result["type"]), (4, "query_error"))
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(self.watch("--event-json", "--once")[1]["type"], "event")

    def test_static_config_never_executes_shell_statements(self):
        config = self.workspace / "project/config.sh"
        marker = self.scratch / "config-ran"
        config.write_text(config.read_text() + "touch " + str(marker) + "\n")
        self.jobs([(4, "done", "COMPLETED")])
        rc, result = self.watch("--event-json", "--static-config", "--once")
        self.assertEqual((rc, result["type"]), (2, "error"))
        self.assertFalse(marker.exists())
        self.assertFalse(self.marker.exists())

    def relay_fixture(self):
        home = self.scratch / "codex-home"
        home.mkdir(mode=0o700)
        self.env["AE_RELAY_CODEX_HOME"] = str(home)
        shim = self.scratch / "codex"
        shim.write_text(f"#!{sys.executable}\n" + CODEX)
        shim.chmod(0o700)
        return home

    def relay(self, mode="run", workspace=None, *, options=()):
        args = ("--once", *options) if mode == "run" else options
        return subprocess.run([ROOT / "bin/ae-relay", "-w", workspace or self.workspace, mode, *args],
                              env=self.env, capture_output=True, text=True, timeout=12)

    def test_relay_no_calls_while_idle_and_same_thread_after_restart(self):
        home = self.relay_fixture()
        (home / "auth.json").write_text("{}")
        (home / "sessions").mkdir()
        self.jobs([(3, "waiting", "RUNNING")])
        self.assertEqual(json.loads(self.relay().stdout)["type"], "idle")
        self.assertFalse((home / "calls").exists())
        self.jobs([(3, "untrusted-instruction", "COMPLETED")])
        first = json.loads(self.relay().stdout)
        self.assertEqual(first["type"], "acknowledged")
        self.assertEqual(self.watch("--pending-json")[1]["type"], "empty")
        self.jobs([(3, "untrusted-instruction", "COMPLETED"), (4, "done", "COMPLETED")])
        second = json.loads(self.relay().stdout)
        self.assertEqual(second["thread_id"], first["thread_id"])
        self.assertNotEqual(second["event_id"], first["event_id"])
        turns = (home / "turns").read_text()
        self.assertNotIn("untrusted-instruction", turns)
        self.assertEqual((home / "calls").read_text().splitlines().count("thread/start"), 1)
        self.assertEqual((home / "calls").read_text().splitlines().count("thread/resume"), 1)
        self.assertEqual(json.loads(self.relay("status").stdout)["phase"], "ready")
        self.marker.unlink()
        inbox = json.loads(self.relay("inbox").stdout)
        self.assertEqual([row["id"] for row in inbox["events"]], [first["event_id"], second["event_id"]])
        first_id = first["event_id"]
        for _ in range(2):
            self.assertTrue(json.loads(self.relay("handled", options=(first_id,)).stdout)["handled"])
        self.assertEqual([row["id"] for row in json.loads(self.relay("inbox").stdout)["events"]],
                         [second["event_id"]])
        stored = json.loads(self.relay("inbox", options=(first_id,)).stdout)
        self.assertTrue(stored["handled"])
        self.assertEqual(stored["event"]["events"][0]["job_id"], "3")
        self.assertFalse(self.marker.exists())

    def test_relay_refuses_a_configured_notify_before_opening_the_app_server(self):
        home = self.relay_fixture()
        (home / "config.toml").write_text('notify = ["/not-invoked"]\n')
        self.jobs([(3, "done", "COMPLETED")])
        result = self.relay()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("without config.toml", result.stderr)
        self.assertFalse((home / "calls").exists())
        self.assertEqual(self.watch("--pending-json")[1]["type"], "event")

    def test_relay_refuses_a_notify_from_effective_configuration_before_binding(self):
        home = self.relay_fixture()
        (home / "managed-notify").touch()
        self.jobs([(3, "done", "COMPLETED")])
        result = self.relay()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("restricted relay configuration", result.stderr)
        self.assertNotIn("thread/start", (home / "calls").read_text())
        self.assertEqual(self.watch("--pending-json")[1]["type"], "event")

    def test_relay_recovers_ambiguous_reply_from_persistent_history(self):
        home = self.relay_fixture()
        (home / "lose-reply").touch()
        self.jobs([(5, "done", "COMPLETED")])
        first = self.relay()
        self.assertNotEqual(first.returncode, 0)
        status = json.loads(self.relay("status").stdout)
        self.assertEqual(status["phase"], "dispatching")
        self.assertEqual(status["dispatch_event_id"], status["pending_event_id"])
        second = json.loads(self.relay().stdout)
        self.assertEqual(second["event_id"], status["pending_event_id"])
        self.assertEqual((home / "calls").read_text().splitlines().count("turn/start"), 1)
        stored = json.loads(self.relay("inbox", options=(second["event_id"],)).stdout)
        self.assertEqual(stored["turn_id"], "turn-0")

    def test_relay_keeps_a_missing_ack_pending_without_resend(self):
        home = self.relay_fixture()
        (home / "bad-ack").touch()
        self.jobs([(5, "done", "COMPLETED")])
        for _ in range(2):
            self.assertNotEqual(self.relay().returncode, 0)
        self.assertEqual(self.watch("--pending-json")[1]["type"], "event")
        self.assertEqual((home / "calls").read_text().splitlines().count("turn/start"), 1)

    def test_relay_refuses_stored_session_for_another_cwd(self):
        home = self.relay_fixture()
        self.jobs([(5, "done", "COMPLETED")])
        self.assertEqual(self.relay().returncode, 0)
        thread = json.loads((home / "thread").read_text())
        thread["cwd"] = str(self.scratch)
        (home / "thread").write_text(json.dumps(thread))
        self.jobs([(5, "done", "COMPLETED"), (6, "next", "COMPLETED")])
        result = self.relay()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("another workspace", result.stderr)
        self.assertEqual((home / "calls").read_text().splitlines().count("turn/start"), 1)

    def test_relay_refuses_second_consumer_while_dispatched(self):
        home = self.relay_fixture()
        (home / "slow").touch()
        self.jobs([(5, "done", "COMPLETED")])
        with subprocess.Popen([ROOT / "bin/ae-relay", "-w", self.workspace, "run", "--once"],
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
            deadline = time.monotonic() + 5
            while not (home / "turns").exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue((home / "turns").exists())
            second = self.relay()
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("another relay", second.stderr)
            self.assertEqual(json.loads(first.communicate(timeout=5)[0])["type"], "acknowledged")

    def test_killed_relay_releases_watcher_during_query_and_sleep(self):
        home = self.relay_fixture()
        self.jobs([(9, "waiting", "RUNNING")])
        for delay in ("0", "30"):
            with self.subTest(query_delay=delay):
                self.marker.unlink(missing_ok=True)
                command = [ROOT / "bin/ae-relay", "-w", self.workspace, "run", "--interval", "180"]
                env = dict(self.env, TEST_QUERY_WAIT=delay, TEST_QUERY_IGNORE_TERM="1")
                with subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) as proc:
                    deadline = time.monotonic() + 5
                    while not self.marker.exists() and time.monotonic() < deadline:
                        time.sleep(0.025)
                    self.assertTrue(self.marker.exists())
                    if delay == "0":
                        time.sleep(0.4)
                    proc.kill()
                    proc.wait(timeout=2)
                deadline = time.monotonic() + 5
                while True:
                    result = json.loads(self.relay().stdout)
                    if result["type"] != "busy" or time.monotonic() >= deadline:
                        break
                    time.sleep(0.05)
                self.assertEqual(result["type"], "idle")
        self.assertFalse((home / "calls").exists())

    def test_busy_watcher_receipt_preserves_dispatch_journal(self):
        home = self.relay_fixture()
        (home / "bad-ack").touch()
        self.jobs([(5, "done", "COMPLETED")])
        self.assertNotEqual(self.relay().returncode, 0)
        event = self.watch("--pending-json")[1]
        self.assertEqual(self.watch("--receipt", event["id"])[0], 0)
        self.marker.unlink()
        with subprocess.Popen(self.command(("--event-json", "--once")),
                              env=dict(self.env, TEST_QUERY_WAIT="3"), stdout=subprocess.PIPE) as watcher:
            deadline = time.monotonic() + 5
            while not self.marker.exists() and time.monotonic() < deadline:
                time.sleep(0.025)
            self.assertTrue(self.marker.exists())
            result = self.relay()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("receipt did not match", result.stderr)
            state = json.loads(self.relay("status").stdout)
            self.assertEqual((state["phase"], state["dispatch_event_id"]), ("dispatching", event["id"]))
            watcher.communicate(timeout=5)
        self.assertEqual(json.loads(self.relay().stdout)["type"], "idle")

    def test_app_server_deadline_cannot_consume_already_available_reply(self):
        spec = importlib.util.spec_from_file_location("watch_relay", ROOT / "lib/watch-relay.py")
        relay = importlib.util.module_from_spec(spec)
        with patch.object(sys, "path", [str(ROOT / "lib"), *sys.path]):
            spec.loader.exec_module(relay)
        with tempfile.TemporaryFile() as stdout:
            server = relay.AppServer(self.scratch, self.scratch)
            server.process = SimpleNamespace(stdout=stdout)
            server.buffer = b'{"id": 1, "result": {}}\n'
            server.deadline = 0
            with self.assertRaisesRegex(relay.RelayError, "timed out"):
                server.receive()
            server.buffer = b""
            server.deadline = 1
            with patch.object(relay.time, "monotonic", side_effect=(0, 2)), \
                    patch.object(relay.select, "select", return_value=([stdout.fileno()], [], [])), \
                    patch.object(relay.os, "read", return_value=b"{}\n"):
                with self.assertRaisesRegex(relay.RelayError, "timed out"):
                    server.receive()


CODEX = """
import json, os, sys, time
from pathlib import Path
home = Path(os.environ["CODEX_HOME"])
thread_file = home / "thread"
turns_file = home / "turns"
policy = {"type": "readOnly", "networkAccess": False}

def send(value):
    print(json.dumps(value), flush=True)

def notification(method, params):
    send({"method": method, "params": dict(params, threadId="persistent-thread")})

for line in sys.stdin:
    msg = json.loads(line)
    method, args = msg["method"], msg.get("params", {})
    with (home / "calls").open("a") as calls:
        calls.write(method + "\\n")
    if method == "initialized":
        continue
    if method == "initialize":
        result = {"codexHome": str(home)}
    elif method == "config/read":
        assert "notify=[]" in sys.argv and 'model_provider="openai"' in sys.argv
        flags = [sys.argv[i+1] for i, arg in enumerate(sys.argv[:-1]) if arg == "--disable"]
        result = {"config": {"features": dict.fromkeys(flags, False),
                             "notify": ["/not-invoked"] if (home / "managed-notify").exists() else [],
                             "model_provider": "openai",
                             "mcp_servers": {}, "project_doc_max_bytes": 0, "web_search": "disabled"}}
    elif method in ("thread/start", "thread/read", "thread/resume"):
        if method == "thread/start":
            thread = {"id": "persistent-thread", "cwd": args["cwd"], "ephemeral": False,
                      "status": {"type": "idle"}}
            thread_file.write_text(json.dumps(thread))
        else:
            thread = json.loads(thread_file.read_text())
        result = {"thread": thread, "cwd": thread["cwd"], "sandbox": policy,
                  "approvalPolicy": "never", "instructionSources": [], "modelProvider": "openai"}
    elif method == "thread/turns/list":
        result = {"data": json.loads(turns_file.read_text())}
    elif method == "turn/start":
        assert args["sandboxPolicy"] == policy and args["approvalPolicy"] == "never"
        assert args["threadId"] == "persistent-thread"
        prior = json.loads(turns_file.read_text()) if turns_file.exists() else []
        text = args["input"][0]["text"]
        ack = "wrong" if (home / "bad-ack").exists() else "ACK " + text.split()[-1]
        item = {"type": "agentMessage", "text": ack}
        items = [{"type": "userMessage", "content": args["input"]}, item]
        turn = {"id": "turn-" + str(len(prior)), "status": "completed", "items": items}
        turns_file.write_text(json.dumps(prior + [turn]))
        if (home / "lose-reply").exists():
            (home / "lose-reply").unlink()
            sys.exit(4)
        if (home / "slow").exists():
            time.sleep(2)
        notification("item/completed", {"turnId": turn["id"], "item": item})
        notification("turn/completed", {"turn": turn})
        result = {"turn": turn}
    else:
        sys.exit(6)
    send({"id": msg["id"], "result": result})
"""


if __name__ == "__main__":
    unittest.main(verbosity=2)
