#!/usr/bin/env python3
"""Offline provider protocol and supervisor tests. No real client is executed."""
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib" / "worker"))
import provider


CODEX = [
    {"type": "thread.started", "thread_id": "placeholder"},
    {"type": "turn.started"},
    {"type": "item.completed", "item": {"type": "agent_message", "text": "Verified locally."}},
    {"type": "turn.completed"},
]
CLAUDE = [
    {"type": "system", "subtype": "init", "session_id": "placeholder", "tools": ["Read"], "mcp_servers": []},
    {"type": "result", "subtype": "success", "session_id": "placeholder", "is_error": False, "result": "Verified locally."},
]
GROK = [
    {"type": "available_commands", "tools": ["read_file"], "commands": []},
    {"type": "text", "data": "Verified locally."},
    {"type": "end", "stopReason": "end_turn", "sessionId": "placeholder"},
]


def stream(rows):
    return "\n".join(map(json.dumps, rows)) + "\n"


def code_for(rows, extra=""):
    return f"import sys, time; sys.stdout.write({stream(rows)!r}); sys.stdout.flush(); {extra}"


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = []

    def run_provider(self, code, name="codex", verifier=None, timeout=5, cancelled=lambda: False):
        @contextmanager
        def shim(_attempt, _tree, _manifest):
            tools = {"read_file"} if name == "grok" else {"Read"}
            yield [sys.executable], ["-c", code], [], (), tools

        def verify(report):
            self.calls.append(report)
            if verifier:
                return verifier(report)
            return {"criterion": "passed"}

        manifest = {"provider": name, "mode": "inspect", "timeout_seconds": timeout}
        with patch.object(provider, "runtime", shim):
            value = provider.run(self.root, self.root, manifest, b"assignment\n", verify, cancelled)
        return value, json.loads((self.root / "status.json").read_text())

    def test_codex_reports_only_with_bound_evidence(self):
        rc, outcome = self.run_provider(code_for(CODEX, 'assert sys.stdin.buffer.read() == b"assignment\\n"'))
        report = (self.root / "report.txt").read_bytes()
        self.assertEqual(report, b"Verified locally.\n")
        self.assertEqual((rc, outcome["state"], self.calls), (0, "complete", [report]))
        self.assertEqual(outcome["report_sha256"], hashlib.sha256(report).hexdigest())
        self.assertEqual(outcome["verification"], {"criterion": "passed"})

    def test_claude_result_obeys_same_completion_standard(self):
        rc, outcome = self.run_provider(code_for(CLAUDE), name="claude")
        self.assertEqual((rc, outcome["state"], self.calls), (0, "complete", [b"Verified locally.\n"]))

    def test_grok_result_obeys_same_completion_standard(self):
        rc, outcome = self.run_provider(code_for(GROK), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (0, "complete", [b"Verified locally.\n"]))

    def test_grok_malformed_event_fails_closed(self):
        rc, outcome = self.run_provider("import sys; sys.stdout.write('not-json\\n')", name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("invalid provider event JSON", outcome["reason"])

    def test_grok_unknown_event_fails_closed(self):
        rc, outcome = self.run_provider(code_for([{"type": "mystery"}]), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("unrecognized event", outcome["reason"])

    def test_grok_nonzero_exit_fails_closed(self):
        rc, outcome = self.run_provider(code_for(GROK, "raise SystemExit(7)"), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertEqual(outcome["returncode"], 7)
        self.assertIn("nonzero", outcome["reason"])

    def test_grok_timeout_fails_closed(self):
        rc, outcome = self.run_provider(code_for(GROK[:1], "time.sleep(30)"), name="grok", timeout=1)
        self.assertEqual((rc, outcome["state"], self.calls), (1, "timed_out", []))

    def test_grok_available_commands_reject_unexpected_tools(self):
        events = [{"type": "available_commands", "tools": ["read_file", "run_terminal_cmd"], "commands": []},
                  *GROK[1:]]
        rc, outcome = self.run_provider(code_for(events), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("tool or MCP scope", outcome["reason"])

    def test_grok_repeated_available_commands_are_accepted(self):
        events = [GROK[0], GROK[0], *GROK[1:]]
        rc, outcome = self.run_provider(code_for(events), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (0, "complete", [b"Verified locally.\n"]))

    def test_grok_repeated_available_commands_still_reject_extra_tools(self):
        events = [GROK[0],
                  {"type": "available_commands", "tools": ["read_file", "run_terminal_cmd"], "commands": []},
                  *GROK[1:]]
        rc, outcome = self.run_provider(code_for(events), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("tool or MCP scope", outcome["reason"])

    def test_grok_max_turns_fails_closed(self):
        events = [GROK[0], {"type": "max_turns_reached"}]
        rc, outcome = self.run_provider(code_for(events), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("failed turn", outcome["reason"])

    def test_claude_events_are_not_parsed_as_grok(self):
        rc, outcome = self.run_provider(code_for(CLAUDE), name="grok")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))

    def test_verifier_never_receives_unbounded_report(self):
        large_report = "x" * provider.REPORT_LIMIT
        events = [*CODEX[:2], {"type": "item.completed", "item": {"type": "agent_message", "text": large_report}}, CODEX[3]]
        rc, outcome = self.run_provider(code_for(events))
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("report", outcome["reason"])
        self.assertFalse((self.root / "report.txt").exists())

    def test_claude_unexpected_tool_rejects_session(self):
        events = [dict(CLAUDE[0], tools=["Read", "Bash"]), CLAUDE[1]]
        rc, outcome = self.run_provider(code_for(events), name="claude")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("tool or MCP scope", outcome["reason"])

    def test_zero_exit_is_not_a_complete_turn(self):
        rc, outcome = self.run_provider(code_for(CODEX[:2]))
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("complete turn", outcome["reason"])
        self.assertFalse((self.root / "report.txt").exists())

    def test_completed_provider_can_fail_independent_verification(self):
        def fail(report):
            self.assertEqual(report, b"Verified locally.\n")
            raise ValueError("outputs differed")

        rc, outcome = self.run_provider(code_for(CODEX), verifier=fail)
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", [b"Verified locally.\n"]))
        self.assertIn("independent verification", outcome["reason"])
        self.assertIn("outputs differed", outcome["verification_error"])
        self.assertFalse((self.root / "report.txt").exists())

    def test_stop_during_verification_is_interrupted(self):
        stop = []

        def interrupt(_report):
            stop.append(True)
            raise ValueError("verification subprocess was stopped")

        rc, outcome = self.run_provider(code_for(CODEX), verifier=interrupt, cancelled=lambda: bool(stop))
        self.assertEqual((rc, outcome["state"]), (1, "interrupted"))
        self.assertNotIn("verification", outcome)
        self.assertFalse((self.root / "report.txt").exists())

    def test_process_is_not_acknowledged_until_protocol_start(self):
        states = []
        status = provider.set_status

        def track(path, manifest, state, **details):
            states.append((state, details.get("phase")))
            return status(path, manifest, state, **details)

        with patch.object(provider, "set_status", track):
            rc, outcome = self.run_provider(code_for(CODEX[:1], "time.sleep(30)"), timeout=1)
        self.assertEqual((rc, outcome["state"], self.calls), (1, "timed_out", []))
        self.assertEqual(states, [("starting", None), ("timed_out", None)])

    def test_interrupt_after_acknowledgment_terminates_group(self):
        marker = self.root / "child-marker"
        grandchild = f"import time; time.sleep(0.9); open({str(marker)!r}, 'w').close()"
        code = code_for(CODEX[:2], f"import subprocess; subprocess.Popen([sys.executable, '-c', {grandchild!r}]); time.sleep(30)")
        began = time.monotonic()
        rc, outcome = self.run_provider(code, cancelled=lambda: time.monotonic() - began > 0.35)
        self.assertEqual((rc, outcome["state"], self.calls), (1, "interrupted", []))
        time.sleep(0.95)
        self.assertFalse(marker.exists())

    def test_output_cap_counts_fast_writer(self):
        with patch.object(provider, "OUTPUT_LIMIT", 4096):
            rc, outcome = self.run_provider("import sys; sys.stderr.buffer.write(b'x' * 1_000_000); sys.stderr.flush()")
        self.assertEqual((rc, outcome["state"], self.calls), (1, "failed", []))
        self.assertIn("log size", outcome["reason"])
        self.assertEqual((self.root / "stderr.log").stat().st_size, 4096)

    def test_readiness_failure_never_invokes_a_turn(self):
        @contextmanager
        def unavailable(_attempt, _tree, _manifest):
            probes = [("authentication failed", ["-c", "raise SystemExit(1)"])]
            yield [sys.executable], ["-c", code_for(CODEX)], probes, (), set()

        manifest = {"provider": "codex", "mode": "inspect", "timeout_seconds": 5}
        with patch.object(provider, "runtime", unavailable):
            rc = provider.run(self.root, self.root, manifest, b"assignment", self.fail, lambda: False)
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads((self.root / "status.json").read_text())["reason"], "authentication failed")
        self.assertFalse((self.root / "events.jsonl").exists())


class ScopeTest(unittest.TestCase):
    def test_credential_source_refuses_symlink_and_shared_file(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            secret = root / "auth.json"
            secret.write_text("placeholder")
            secret.chmod(0o644)
            with self.assertRaises(provider.ProviderError):
                provider.credential(str(secret))
            secret.chmod(0o600)
            alias = root / "alias"
            alias.symlink_to(secret)
            with self.assertRaises(provider.ProviderError):
                provider.credential(str(alias))
            with provider.credential(str(secret)) as handle:
                self.assertEqual(handle.read(), b"placeholder")

    def test_provider_runtime_has_private_mount_and_typed_configuration(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "auth.json"
            auth.write_text("a mock scope token")
            auth.chmod(0o600)
            tree = root / "tree"
            tree.mkdir()
            settings = {"provider": "codex", "mode": "inspect", "provider_bin": sys.executable, "auth_file": str(auth)}
            with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable):
                with provider.runtime(root, tree, settings) as (prefix, args, probes, fds, tools):
                    self.assertNotIn(str(auth), prefix)
                    self.assertNotIn("a mock scope token", prefix)
                    self.assertIn("--unshare-pid", prefix)
                    self.assertIn("--clearenv", prefix)
                    self.assertEqual(prefix[prefix.index(str(tree)) - 1], "--ro-bind")
                    self.assertEqual(prefix[prefix.index(str(Path(sys.executable).resolve())) - 1], "--ro-bind")
                    self.assertNotIn("--sandbox", args)
                    self.assertIn("--no-subagents", args)
                    self.assertEqual(len(probes), 2)
                    self.assertEqual(len(fds), 2)
                    self.assertEqual(tools, frozenset())
                    config = os.read(fds[1], 16_384).decode()
                    self.assertIn('"/workspace" = "read"', config)
                    self.assertIn('":root" = "deny"', config)
                    self.assertIn('"/home/worker/.codex/auth.json" = "deny"', config)
                    self.assertIn('"/home/worker/.codex/tmp/arg0-linux" = "read"', config)
                    self.assertIn('"/ae/codex" = "read"', config)
                    self.assertIn("notify = []", config)
                    self.assertIn('network]\nenabled = false', config)

    def test_no_provider_invoked_when_isolation_unavailable(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "auth.json"
            auth.write_text("placeholder")
            auth.chmod(0o600)
            manifest = {"provider": "codex", "mode": "edit", "provider_bin": sys.executable,
                        "auth_file": str(auth), "timeout_seconds": 30}
            with patch.object(provider, "BWRAP", "/missing/ae-bwrap"), patch.object(provider, "execute") as execution:
                rc = provider.run(root, root, manifest, b"test", lambda _report: {}, lambda: False)
            self.assertEqual(rc, 1)
            execution.assert_not_called()
            self.assertIn("bubblewrap", json.loads((root / "status.json").read_text())["reason"])

    def test_claude_edit_scope_has_no_shell_or_mcp_and_mounts_only_one_credential(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "native.json"
            auth.write_text("placeholder")
            auth.chmod(0o600)
            tree = root / "tree"
            tree.mkdir()
            manifest = {"provider": "claude", "mode": "edit", "provider_bin": sys.executable, "auth_file": str(auth)}
            with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable):
                with provider.runtime(root, tree, manifest) as (prefix, args, probes, fds, tools):
                    self.assertIn(provider.CLAUDE_AUTH, prefix)
                    self.assertNotIn(str(auth), prefix)
                    self.assertNotIn("--bare", args)
                    self.assertIn("--safe-mode", args)
                    self.assertIn("--restricted", args)
                    self.assertIn("--strict-mcp-config", args)
                    self.assertIn("mcp__*", args)
                    self.assertEqual(tools, {"Read", "Glob", "Grep", "Edit", "Write"})
                    self.assertEqual(len(fds), 1)
                    self.assertEqual(probes[0][1][-2:], ["auth", "status"])

    def test_grok_runtime_checks_credentials_then_requires_linux_bubblewrap(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            missing = root / "missing.json"
            with self.assertRaises(provider.ProviderError) as missing_error:
                with provider.runtime(root, root, {"provider": "grok", "mode": "inspect",
                                                   "auth_file": str(missing)}):
                    pass
            self.assertIn("credential", str(missing_error.exception))
            secret = root / "auth.json"
            secret.write_text("placeholder")
            secret.chmod(0o644)
            with self.assertRaises(provider.ProviderError) as unsafe_error:
                with provider.runtime(root, root, {"provider": "grok", "mode": "edit",
                                                   "auth_file": str(secret)}):
                    pass
            self.assertIn("private regular file", str(unsafe_error.exception))
            secret.chmod(0o600)
            with patch.object(provider, "execute") as execution:
                with self.assertRaises(provider.ProviderError) as isolation:
                    with provider.runtime(root, root, {"provider": "grok", "mode": "inspect",
                                                       "provider_bin": sys.executable,
                                                       "auth_file": str(secret)}):
                        pass
            self.assertIn("bubblewrap", str(isolation.exception))
            execution.assert_not_called()

    def test_help_lists_grok_without_changing_the_default_tinker(self):
        help_text = Path(__file__).resolve().parents[1].joinpath("bin/ae").read_text()
        self.assertIn("--provider codex|claude|grok", help_text)
        self.assertNotIn("Grok worker isolation is not qualified", help_text)
        self.assertNotIn("AE_WORKER_PROVIDER=grok", Path(__file__).resolve().parents[1].joinpath("config.example.sh").read_text())

    def test_codex_and_claude_runtime_still_require_linux_bubblewrap(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "auth.json"
            auth.write_text("placeholder")
            auth.chmod(0o600)
            for provider_name in ("codex", "claude"):
                with self.subTest(provider=provider_name), self.assertRaises(provider.ProviderError) as error:
                    with provider.runtime(root, root, {"provider": provider_name, "mode": "inspect",
                                                       "provider_bin": sys.executable, "auth_file": str(auth)}):
                        pass
                self.assertIn("bubblewrap", str(error.exception))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import test_grok_worker
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromModule(sys.modules[__name__]))
    suite.addTests(loader.loadTestsFromModule(test_grok_worker))
    import test_grok_isolation
    suite.addTests(loader.loadTestsFromModule(test_grok_isolation))
    import test_personal_defaults
    suite.addTests(loader.loadTestsFromModule(test_personal_defaults))
    import test_claude_token
    suite.addTests(loader.loadTestsFromModule(test_claude_token))
    import test_ae_codex
    suite.addTests(loader.loadTestsFromModule(test_ae_codex))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
