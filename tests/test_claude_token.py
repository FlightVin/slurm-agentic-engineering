#!/usr/bin/env python3
"""Offline tests of the long-lived Claude worker token. No real client is executed."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib" / "worker"))
import provider

TOKEN = "sk-ant-oat01-" + "planted-fake-token-do-not-leak-" * 3
READY = {"loggedIn": True, "authMethod": "oauth_token", "apiProvider": "firstParty"}
INIT = {"type": "system", "subtype": "init", "session_id": "s1", "tools": ["Read"], "mcp_servers": []}
DONE = {"type": "result", "subtype": "success", "session_id": "s1", "is_error": False, "result": "Verified."}
DENIED = {"type": "assistant", "error": "authentication_failed", "message": {"content": []}}
FAILED = dict(DONE, is_error=True, result="Failed to authenticate.", api_error_status=401)


def stream(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tree = self.root / "tree"
        self.tree.mkdir()
        (self.tree / "a.txt").write_text("a\n")
        self.attempt = self.root / "attempt"
        self.attempt.mkdir()
        self.verified = []

    def auth(self, content=TOKEN + "\n", name="claude-worker-token"):
        path = self.root / name
        path.write_text(content)
        path.chmod(0o600)
        return str(path)

    def manifest(self, auth, mode="inspect", name="claude"):
        return {"provider": name, "mode": mode, "provider_bin": sys.executable, "auth_file": auth,
                "timeout_seconds": 20}

    def runtime(self, auth, mode="inspect", name="claude"):
        with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable):
            with provider.runtime(self.attempt, self.tree, self.manifest(auth, mode, name)) as value:
                prefix, args, probes, fds, tools = value
                return prefix, args, probes, [os.read(fd, 65_536) for fd in fds], tools


class RuntimeTest(Fixture):
    def test_token_is_exported_only_inside_the_namespace(self):
        auth = self.auth("  " + TOKEN + "\r\n\n")
        prefix, args, probes, mounted, tools = self.runtime(auth)
        self.assertEqual(mounted, [TOKEN.encode() + b"\n"])
        self.assertEqual(prefix[prefix.index("--ro-bind-data") + 2], provider.CLAUDE_TOKEN)
        self.assertEqual(prefix[prefix.index("--"):],
                         ["--", "/bin/sh", "-ec", provider.CLAUDE_TOKEN_EXPORT, "ae-claude",
                          provider.CLAUDE_TOKEN, "/ae/claude"])
        self.assertIn("export CLAUDE_CODE_OAUTH_TOKEN", provider.CLAUDE_TOKEN_EXPORT)
        self.assertIn("--clearenv", prefix)
        text = json.dumps([prefix, args, probes])
        for hidden in (TOKEN, auth, "ANTHROPIC_API_KEY", provider.CLAUDE_AUTH, provider.CLAUDE_KEY):
            self.assertNotIn(hidden, text)
        self.assertIsInstance(tools, provider.ClaudeTokenScope)

    def test_token_keeps_the_scope_of_a_native_login(self):
        for mode in ("inspect", "edit"):
            with self.subTest(mode=mode):
                native = self.runtime(self.auth("{}", "native.json"), mode)
                token = self.runtime(self.auth(), mode)
                self.assertNotIn("--bare", token[1])
                self.assertEqual(token[1], native[1])
                self.assertEqual(list(token[2][0][1]), native[2][0][1])
                self.assertEqual(set(token[4]), set(native[4]))
                cut = native[0].index("--")
                self.assertEqual(token[0][cut - 9:cut], native[0][cut - 9:cut])

    def test_other_credentials_are_unchanged(self):
        prefix, args, probes, mounted, tools = self.runtime(self.auth("sk-ant-api03-" + "k" * 60 + "\n", "key"))
        self.assertIn(provider.CLAUDE_KEY, prefix)
        self.assertIn("--bare", args)
        self.assertEqual(mounted, [b"sk-ant-api03-" + b"k" * 60 + b"\n"])
        self.assertIs(type(tools), frozenset)
        self.assertIs(type(probes[0][1]), list)
        login = json.dumps({"claudeAiOauth": {"accessToken": TOKEN}})
        prefix, args, probes, mounted, tools = self.runtime(self.auth(login, "login.json"))
        self.assertIn(provider.CLAUDE_AUTH, prefix)
        self.assertEqual(mounted, [login.encode()])
        self.assertIs(type(tools), frozenset)
        prefix, _args, _probes, mounted, tools = self.runtime(self.auth(), name="codex")
        self.assertIn(provider.CODEX_AUTH, prefix)
        self.assertNotIn(provider.CLAUDE_TOKEN, prefix)
        self.assertIs(type(tools), frozenset)

    def test_malformed_token_file_is_refused_without_its_content(self):
        for content in (f"export CLAUDE_CODE_OAUTH_TOKEN={TOKEN}\n", f'"{TOKEN}"\n',
                        TOKEN[:50] + "\n" + TOKEN[50:] + "\n", f"{TOKEN}\n{TOKEN}\n", "sk-ant-oat01-short\n",
                        json.dumps({"claudeAiOauth": {"accessToken": TOKEN}})):
            with self.subTest(content=content[:24]), self.assertRaises(provider.ProviderError) as error:
                self.runtime(self.auth(content))
            self.assertIn("claude setup-token", str(error.exception))
            self.assertNotIn("planted", str(error.exception))

    def test_shared_token_file_is_refused(self):
        auth = self.auth()
        os.chmod(auth, 0o644)
        with self.assertRaises(provider.ProviderError) as error:
            self.runtime(auth)
        self.assertIn("private regular file", str(error.exception))

    def test_status_check_requires_the_token_method(self):
        provider.check_claude_token(json.dumps(READY).encode())
        for output in (b"", b"[]", b"not json", json.dumps(dict(READY, loggedIn=False)).encode(),
                       json.dumps(dict(READY, authMethod="api_key")).encode(), b'{"loggedIn": true}'):
            with self.subTest(output=output), self.assertRaises(provider.ProviderError):
                provider.check_claude_token(output)


class SupervisedTest(Fixture):
    def supervise(self, events=None, status=READY, tail="", auth=None, cancelled=lambda: False):
        box = self.root / "bwrap"
        box.write_text(
            f"#!{sys.executable}\nimport os, sys, time\n"
            "args = sys.argv[1:]\n"
            "fd = int(args[args.index('--ro-bind-data') + 1])\n"
            "token = os.read(fd, 4096).decode().strip()\n"
            "assert token, 'credential was not rewound'\n"
            f"if args[-2:] == ['auth', 'status']: print({json.dumps(status)!r})\n"
            "else:\n"
            "    assert sys.stdin.read() == 'brief\\n'\n"
            f"    tree = {str(self.tree)!r}\n"
            f"    sys.stdout.write({(stream(INIT, DONE) if events is None else events)!r}); sys.stdout.flush()\n"
            f"    {tail or 'pass'}\n")
        box.chmod(0o700)

        def verify(report):
            self.verified.append(report)
            return {"ok": True}

        with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", str(box)):
            provider.run(self.attempt, self.tree, self.manifest(auth or self.auth()), b"brief\n", verify, cancelled)
        for path in self.root.rglob("*"):
            if path.is_file() and (self.attempt in path.parents or self.tree in path.parents):
                self.assertNotIn(b"planted-fake", path.read_bytes(), path.name)
        return json.loads((self.attempt / "status.json").read_text())

    def test_turn_completes(self):
        status = self.supervise()
        self.assertEqual((status["state"], status.get("reason")), ("complete", None))
        self.assertEqual(self.verified, [b"Verified.\n"])

    def test_wrong_method_never_starts_a_turn(self):
        status = self.supervise(status=dict(READY, authMethod="claude.ai"))
        self.assertEqual(status["state"], "failed")
        self.assertIn("did not accept the worker token", status["reason"])
        self.assertFalse((self.attempt / "events.jsonl").exists())

    def test_rejected_token_names_the_remedy(self):
        for events, tail in ((stream(INIT, DENIED, FAILED), ""),
                             (stream(INIT, FAILED), ""),
                             (stream(INIT, DENIED, dict(FAILED, api_error_status=None)), ""),
                             (stream(INIT, DENIED), "sys.exit(1)")):
            with self.subTest(events=events[-60:], tail=tail):
                for path in self.attempt.iterdir():
                    path.unlink()
                status = self.supervise(events, tail=tail)
                self.assertEqual((status["state"], status["reason"]), ("failed", provider.CLAUDE_TOKEN_REJECTED))
        self.assertEqual(self.verified, [])

    def test_other_failures_keep_their_reason(self):
        recovered = {"type": "assistant", "message": {"content": []}}
        status = self.supervise(stream(INIT, DENIED, recovered, dict(FAILED, api_error_status=529)))
        self.assertEqual(status["reason"], "Claude Code reported an invalid or failed turn")

    def test_rejection_of_a_native_login_keeps_its_reason(self):
        status = self.supervise(stream(INIT, DENIED, FAILED), auth=self.auth("{}", "login.json"))
        self.assertEqual(status["reason"], "Claude Code reported an invalid or failed turn")

    def test_token_in_output_or_tree_fails_the_turn(self):
        cases = ((stream(INIT), "print(token)"),
                 (stream(INIT), "sys.stderr.write(token)"),
                 (stream(INIT), "sys.stdout.write(token[:30]); sys.stdout.flush(); time.sleep(0.3); "
                                "sys.stdout.write(token[30:])"),
                 (stream(INIT, DONE), "open(tree + '/b.txt', 'w').write('x' + token)"),
                 (stream(INIT), "open(tree + '/b.txt', 'w').write(token); print('junk')"))
        for events, tail in cases:
            with self.subTest(tail=tail):
                for path in self.attempt.iterdir():
                    path.unlink()
                status = self.supervise(events, tail=tail)
                self.assertEqual((status["state"], status["reason"]), ("failed", provider.CLAUDE_TOKEN_LEAKED))
                self.assertEqual((self.attempt / "events.jsonl").read_bytes(), b"")
                self.assertEqual([path.name for path in self.tree.iterdir()], ["a.txt"])
        self.assertEqual(self.verified, [])


    def test_leak_is_reported_after_a_stop(self):
        leak = self.tree / "b.txt"
        status = self.supervise(stream(INIT), tail="open(tree + '/b.txt', 'w').write(token); time.sleep(10)",
                                cancelled=lambda: leak.exists() and leak.stat().st_size > 0)
        self.assertEqual((status["state"], status.get("reason")), ("failed", provider.CLAUDE_TOKEN_LEAKED))


class GuardTest(Fixture):
    def test_log_finds_a_token_split_across_writes(self):
        mark = provider.ClaudeTokenScope(["Read"], TOKEN.encode()).mark
        self.assertEqual(len(mark), 32)
        out = io.BytesIO()
        log = provider.GuardedLog(out, mark)
        log.write(b"before " + mark[:10])
        self.assertEqual(log.tell(), 17)
        with self.assertRaises(provider.ProviderError):
            log.write(mark[10:])
        self.assertEqual(out.getvalue(), b"")

    def test_tree_scan_crosses_chunks_and_follows_no_link(self):
        mark = provider.ClaudeTokenScope(["Read"], TOKEN.encode()).mark
        outside = self.root / "outside"
        outside.write_bytes(mark)
        (self.tree / "link").symlink_to(outside)
        self.assertFalse(provider.remove_claude_token(self.tree, mark))
        (self.tree / "big").write_bytes(b"x" * ((1 << 20) - 5) + mark)
        self.assertTrue(provider.remove_claude_token(self.tree, mark))
        self.assertFalse((self.tree / "big").exists())
        self.assertTrue(outside.exists())
        (self.tree / mark.decode() / "inner").mkdir(parents=True)
        self.assertTrue(provider.remove_claude_token(self.tree, mark))
        self.assertEqual(sorted(path.name for path in self.tree.iterdir()), ["a.txt", "link"])


if __name__ == "__main__":
    unittest.main()
