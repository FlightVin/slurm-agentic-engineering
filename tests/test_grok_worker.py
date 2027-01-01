#!/usr/bin/env python3
"""Offline Grok relay and fake-client worker tests. No real client or xAI call."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib" / "worker"))
import provider
import relay


PLANTED = "xai-planted-fake-key-do-not-leak"
TOKEN = "attempt-token-value"
MODEL = "grok-4.5"


class FakeUpstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, _format, *_args):
        return

    def do_GET(self):
        self.server.calls.append(("GET", self.path, self.headers.get("Authorization")))
        payload = json.dumps({"object": "list", "data": [{"id": MODEL}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        self.server.calls.append(("POST", self.path, self.headers.get("Authorization"), body))
        payload = b'data: {"ok":true}\n\n'
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def start_upstream():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
    server.calls = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def start_relay(key_file, token=TOKEN, model=MODEL, upstream=None):
    server = relay.Relay(PLANTED if key_file is None else relay.read_key(str(key_file)),
                         token, model, upstream)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def request(port, method, path, token=TOKEN, body=None):
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    response = conn.getresponse()
    payload = response.read()
    status = response.status
    conn.close()
    return status, payload


def scan_for_secret(root, secret):
    hits = []
    for path in Path(root).rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if secret.encode() in data:
            hits.append(str(path))
    return hits


class RelayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = self.root / "grok-api-key"
        self.key.write_text(PLANTED + "\n")
        self.key.chmod(0o600)
        self.upstream = start_upstream()
        self.addCleanup(self.upstream.shutdown)
        self.addCleanup(self.upstream.server_close)
        host, port = self.upstream.server_address
        self.relay = start_relay(self.key, upstream=f"http://{host}:{port}")
        self.addCleanup(self.relay.shutdown)
        self.addCleanup(self.relay.server_close)
        self.port = self.relay.server_address[1]

    def test_success_forwards_only_allowed_calls_and_hides_the_key_from_the_client(self):
        status, payload = request(self.port, "GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertIn(MODEL.encode(), payload)
        status, payload = request(self.port, "POST", "/v1/chat/completions",
                                  body={"model": MODEL, "stream": True, "messages": []})
        self.assertEqual(status, 200)
        self.assertIn(b"data:", payload)
        self.assertEqual(self.upstream.calls[0][2], "Bearer " + PLANTED)
        self.assertEqual(self.relay.server_address[0], "127.0.0.1")
        self.assertNotIn(PLANTED.encode(), payload)

    def test_wrong_token_is_rejected_before_upstream(self):
        status, _ = request(self.port, "GET", "/v1/models", token="wrong-token")
        self.assertEqual(status, 401)
        self.assertEqual(self.upstream.calls, [])

    def test_blocked_path_and_method_are_rejected(self):
        status, _ = request(self.port, "POST", "/v1/responses", body={"model": MODEL})
        self.assertEqual(status, 404)
        status, _ = request(self.port, "GET", "/v1/chat/completions")
        self.assertEqual(status, 404)
        self.assertEqual(self.upstream.calls, [])

    def test_blocked_model_is_rejected(self):
        status, _ = request(self.port, "POST", "/v1/chat/completions",
                            body={"model": "other-model", "messages": []})
        self.assertEqual(status, 403)
        self.assertEqual(self.upstream.calls, [])

    def test_oversized_request_is_rejected(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", "/v1/chat/completions")
        conn.putheader("Authorization", f"Bearer {TOKEN}")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(relay.REQUEST_LIMIT + 1))
        conn.endheaders()
        response = conn.getresponse()
        status = response.status
        response.read()
        conn.close()
        self.assertEqual(status, 413)
        self.assertEqual(self.upstream.calls, [])

    def test_json_session_file_is_not_accepted_as_a_worker_key(self):
        session = self.root / "auth.json"
        session.write_text('{"access_token":"session"}')
        session.chmod(0o600)
        with self.assertRaises(relay.RelayError):
            relay.read_key(str(session))

    def test_cli_pins_the_upstream_and_never_prints_the_key(self):
        source = (ROOT / "lib" / "worker" / "relay.py").read_text()
        self.assertIn('f"https://{UPSTREAM_HOST}"', source)
        self.assertNotIn("--upstream", source)
        token_r, token_w = os.pipe()
        ready_r, ready_w = os.pipe()
        proc = subprocess.Popen(
            [sys.executable, "-E", "-s", "-B", str(ROOT / "lib" / "worker" / "relay.py"),
             "--auth-file", str(self.key), "--token-fd", str(token_r),
             "--ready-fd", str(ready_w), "--model", MODEL],
            pass_fds=(token_r, ready_w), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        os.close(token_r)
        os.close(ready_w)
        os.write(token_w, TOKEN.encode() + b"\n")
        os.close(token_w)
        ready = os.read(ready_r, 128)
        os.close(ready_r)
        def stop_cli():
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)

        self.addCleanup(stop_cli)
        self.assertIn(b'"port":', ready)
        proc.send_signal(signal.SIGTERM)
        stdout, stderr = proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn(PLANTED.encode(), stdout + stderr + ready)
        self.assertNotIn(TOKEN.encode(), stdout + stderr)


class FakeClientTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.key = self.root / "grok-api-key"
        self.key.write_text(PLANTED + "\n")
        self.key.chmod(0o600)
        self.upstream = start_upstream()
        self.addCleanup(self.upstream.shutdown)
        self.addCleanup(self.upstream.server_close)
        host, port = self.upstream.server_address
        self.relay = start_relay(self.key, upstream=f"http://{host}:{port}")
        self.addCleanup(self.relay.shutdown)
        self.addCleanup(self.relay.server_close)
        self.port = self.relay.server_address[1]
        self.visible = self.root / "visible"
        self.visible.mkdir()

    def fake_client(self, extra=""):
        events = [
            {"type": "available_commands", "tools": ["read_file", "grep", "list_dir", "glob"], "commands": []},
            {"type": "text", "data": "Verified locally."},
            {"type": "end", "stopReason": "end_turn", "sessionId": "session-1"},
        ]
        script = self.root / "fake-grok"
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys, urllib.request\n"
            f"port = {self.port}\n"
            f"token = {TOKEN!r}\n"
            "req = urllib.request.Request(f'http://127.0.0.1:{port}/v1/models',\n"
            "    headers={'Authorization': 'Bearer ' + token})\n"
            "urllib.request.urlopen(req, timeout=5).read()\n"
            "home = os.environ.get('GROK_HOME', '')\n"
            f"roots = [os.environ.get('HOME', ''), home, {str(self.work)!r}, {str(self.visible)!r}]\n"
            "needles = []\n"
            "for root in roots:\n"
            "    if not root or not os.path.isdir(root):\n"
            "        continue\n"
            "    for dirpath, _, files in os.walk(root):\n"
            "        for name in files:\n"
            "            path = os.path.join(dirpath, name)\n"
            "            try:\n"
            "                needles.append(open(path, 'rb').read())\n"
            "            except OSError:\n"
            "                pass\n"
            f"secret = {PLANTED!r}.encode()\n"
            "if any(secret in item for item in needles) or secret.decode() in json.dumps(dict(os.environ)):\n"
            "    sys.stderr.write('leaked\\n')\n"
            "    raise SystemExit(9)\n"
            f"sys.stdout.write({(chr(10).join(json.dumps(row) for row in events) + chr(10))!r})\n"
            + extra
        )
        script.chmod(0o700)
        return script

    def run_fake(self, extra="", timeout=5, cancelled=lambda: False, alive=lambda: True):
        script = self.fake_client(extra)

        @contextmanager
        def runtime(_attempt, _tree, _manifest):
            yield [sys.executable, str(script)], [], [], (), frozenset(provider.GROK_INSPECT_TOOLS), alive

        manifest = {"provider": "grok", "mode": "inspect", "timeout_seconds": timeout,
                    "auth_file": str(self.key)}
        with patch.object(provider, "runtime", runtime):
            rc = provider.run(self.root, self.work, manifest, b"assignment\n",
                              lambda _report: {"criterion": "passed"}, cancelled)
        return rc, json.loads((self.root / "status.json").read_text())

    def test_success_and_planted_key_stays_out_of_worker_readable_files(self):
        rc, outcome = self.run_fake()
        self.assertEqual((rc, outcome["state"], outcome.get("reason")), (0, "complete", None))
        self.assertEqual(scan_for_secret(self.visible, PLANTED), [])
        self.assertEqual(scan_for_secret(self.work, PLANTED), [])
        leaked = [path for path in scan_for_secret(self.root, PLANTED)
                  if Path(path).name != "grok-api-key" and Path(path).name != "fake-grok"]
        self.assertEqual(leaked, [])
        for name in ("status.json", "events.jsonl", "stderr.log", "report.txt"):
            self.assertNotIn(PLANTED, (self.root / name).read_text())
        self.assertNotIn(PLANTED, json.dumps(outcome))

    def test_malformed_events_fail_closed(self):
        rc, outcome = self.run_fake("sys.stdout.write('not-json\\n')\n")
        self.assertEqual((rc, outcome["state"]), (1, "failed"))

    def test_nonzero_exit_fails_closed(self):
        rc, outcome = self.run_fake("raise SystemExit(7)\n")
        self.assertEqual((rc, outcome["state"], outcome["returncode"]), (1, "failed", 7))

    def test_timeout_fails_closed(self):
        rc, outcome = self.run_fake("import time; time.sleep(30)\n", timeout=1)
        self.assertEqual((rc, outcome["state"]), (1, "timed_out"))

    def test_cancellation_fails_closed(self):
        began = time.monotonic()
        rc, outcome = self.run_fake("import time; time.sleep(30)\n",
                                    cancelled=lambda: time.monotonic() - began > 0.3)
        self.assertEqual((rc, outcome["state"]), (1, "interrupted"))

    def test_relay_crash_fails_closed(self):
        def alive():
            return False

        rc, outcome = self.run_fake(alive=alive)
        self.assertEqual((rc, outcome["state"]), (1, "failed"))
        self.assertIn("relay stopped", outcome["reason"])

    def test_relay_cleanup_stops_the_listener(self):
        port = self.port
        self.relay.shutdown()
        self.relay.server_close()
        with self.assertRaises(OSError):
            request(port, "GET", "/v1/models")


class RuntimeScopeTest(unittest.TestCase):
    def test_grok_runtime_keeps_the_real_key_out_of_argv_config_and_environment(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "grok-api-key"
            auth.write_text(PLANTED + "\n")
            auth.chmod(0o600)
            tree = root / "tree"
            tree.mkdir()
            dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     start_new_session=True)
            self.addCleanup(lambda: dummy.poll() is None and dummy.kill())
            manifest = {"provider": "grok", "mode": "edit", "provider_bin": sys.executable,
                        "auth_file": str(auth)}
            with patch.object(provider.sys, "platform", "linux"), \
                    patch.object(provider, "BWRAP", sys.executable), \
                    patch.object(provider, "start_relay", return_value=(dummy, 54321)):
                with provider.grok_runtime(root, tree, manifest) as (prefix, args, probes, fds, tools, alive):
                    joined = " ".join(prefix + args)
                    self.assertNotIn(PLANTED, joined)
                    self.assertNotIn(str(auth), prefix)
                    self.assertIn("--ro-bind-data", prefix)
                    self.assertIn(provider.GROK_TOKEN_PATH, prefix)
                    self.assertEqual(tools, frozenset((*provider.GROK_INSPECT_TOOLS, *provider.GROK_EDIT_TOOLS)))
                    self.assertIn("search_replace,write", args[args.index("--tools") + 1])
                    self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
                    self.assertEqual(args[args.index("--allow") + 1], "Write")
                    self.assertEqual(args[args.index("--allow", args.index("--allow") + 1) + 1], "Edit")
                    self.assertNotIn("acceptEdits", args)
                    self.assertIn("run_terminal_cmd", args[args.index("--disallowed-tools") + 1])
                    self.assertIn("web_search", args[args.index("--disallowed-tools") + 1])
                    self.assertEqual(probes[0][1], ["--version"])
                    self.assertTrue(alive())
                    config = (root / "grok-home" / "config.toml").read_text()
                    self.assertIn("http://127.0.0.1:54321/v1", config)
                    self.assertIn(provider.GROK_TOKEN_ENV, config)
                    self.assertNotIn(PLANTED, config)
                    token = os.read(fds[0], 128).decode().strip()
                    self.assertTrue(token)
                    self.assertNotEqual(token, PLANTED)
            self.assertIsNotNone(dummy.poll())

    def test_inspect_scope_omits_edit_tools(self):
        self.assertEqual(provider.grok_tools("inspect"), list(provider.GROK_INSPECT_TOOLS))
        self.assertNotIn("write", provider.grok_tools("inspect"))
        self.assertNotIn("run_terminal_cmd", provider.grok_tools("edit"))

    def test_inspect_runtime_keeps_dontAsk(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            auth = root / "grok-api-key"
            auth.write_text(PLANTED + "\n")
            auth.chmod(0o600)
            tree = root / "tree"
            tree.mkdir()
            dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     start_new_session=True)
            self.addCleanup(lambda: dummy.poll() is None and dummy.kill())
            manifest = {"provider": "grok", "mode": "inspect", "provider_bin": sys.executable,
                        "auth_file": str(auth)}
            with patch.object(provider.sys, "platform", "linux"), \
                    patch.object(provider, "BWRAP", sys.executable), \
                    patch.object(provider, "start_relay", return_value=(dummy, 54321)):
                with provider.grok_runtime(root, tree, manifest) as (_prefix, args, _probes, _fds, tools, _alive):
                    self.assertEqual(tools, frozenset(provider.GROK_INSPECT_TOOLS))
                    self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
                    self.assertNotIn("--allow", args)
                    self.assertNotIn("write", args[args.index("--tools") + 1])
            self.assertIsNotNone(dummy.poll())


if __name__ == "__main__":
    unittest.main(verbosity=2)
