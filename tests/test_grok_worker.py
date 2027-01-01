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
MODEL = "grok-4.7"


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

    def test_cli_stops_cleanly_fifty_times(self):
        source = (ROOT / "lib" / "worker" / "relay.py").read_text()
        ready_at = source.index("os.write(ready_fd")
        handler_at = source.index("signal.signal(signal.SIGTERM, stop)")
        self.assertLess(handler_at, ready_at)
        for _ in range(50):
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
            self.assertIn(b'"port":', ready)
            proc.send_signal(signal.SIGTERM)
            stdout, stderr = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, stderr)
            self.assertNotIn(PLANTED.encode(), stdout + stderr + ready)

    def test_non_ascii_authorization_returns_401_without_a_traceback(self):
        import socket
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall(b"GET /v1/models HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer caf\xe9\r\n\r\n")
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        sock.close()
        self.assertTrue(data.startswith(b"HTTP/1.1 401"))
        self.assertNotIn(b"Traceback", data)
        self.assertEqual(self.upstream.calls, [])

    def test_idle_client_times_out(self):
        import socket
        old = relay.Handler.timeout
        relay.Handler.timeout = 1
        self.addCleanup(lambda: setattr(relay.Handler, "timeout", old))
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        began = time.monotonic()
        sock.settimeout(4)
        try:
            leftover = sock.recv(16)
        except socket.timeout:
            leftover = b"still-open"
        elapsed = time.monotonic() - began
        sock.close()
        self.assertEqual(leftover, b"")
        self.assertLess(elapsed, 3.5)

    def test_first_stream_event_arrives_before_upstream_finishes(self):
        hold = threading.Event()
        first = b'data: {"id":"first"}\n\n'
        rest = b'data: {"id":"second"}\n\n'

        class StreamUpstream(FakeUpstream):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                chunk = first
                self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                self.wfile.flush()
                hold.wait(5)
                chunk = rest
                self.wfile.write(b"%x\r\n" % len(chunk) + chunk + b"\r\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), StreamUpstream)
        upstream.calls = []
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(hold.set)
        self.addCleanup(upstream.shutdown)
        self.addCleanup(upstream.server_close)
        host, port = upstream.server_address
        streamed = start_relay(self.key, upstream=f"http://{host}:{port}")
        self.addCleanup(streamed.shutdown)
        self.addCleanup(streamed.server_close)
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", streamed.server_address[1], timeout=5)
        body = json.dumps({"model": MODEL, "stream": True, "messages": []}).encode()
        conn.request("POST", "/v1/chat/completions", body=body,
                     headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        began = time.monotonic()
        got = b""
        while b"first" not in got and time.monotonic() - began < 2:
            piece = response.read1(65_536)
            if not piece:
                break
            got += piece
        self.assertIn(b"first", got)
        self.assertNotIn(b"second", got)
        self.assertFalse(hold.is_set())
        hold.set()
        rest_got = response.read()
        conn.close()
        self.assertIn(b"second", got + rest_got)

    def test_upstream_failure_after_headers_closes_without_a_second_response(self):
        class BrokenUpstream(FakeUpstream):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", "64")
                self.end_headers()
                self.wfile.write(b"data: partial\n\n")
                self.wfile.flush()
                self.close_connection = True
                self.connection.close()

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), BrokenUpstream)
        upstream.calls = []
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(upstream.shutdown)
        self.addCleanup(upstream.server_close)
        host, port = upstream.server_address
        broken = start_relay(self.key, upstream=f"http://{host}:{port}")
        self.addCleanup(broken.shutdown)
        self.addCleanup(broken.server_close)
        import socket
        sock = socket.create_connection(("127.0.0.1", broken.server_address[1]), timeout=5)
        payload = json.dumps({"model": MODEL, "stream": True, "messages": []}).encode()
        sock.sendall(
            b"POST /v1/chat/completions HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            + f"Authorization: Bearer {TOKEN}\r\n".encode()
            + b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(payload)}\r\n\r\n".encode()
            + payload
        )
        data = b""
        sock.settimeout(5)
        while True:
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            data += chunk
        sock.close()
        self.assertIn(b"HTTP/1.1 200", data)
        self.assertEqual(data.count(b"HTTP/1.1 "), 1)
        self.assertNotIn(b"HTTP/1.1 502", data)

    def test_start_relay_does_not_leave_stderr_undrained(self):
        source = (ROOT / "lib" / "worker" / "provider.py").read_text()
        self.assertIn("stderr=subprocess.DEVNULL", source)
        self.assertNotIn("stderr=subprocess.PIPE", source.split("def start_relay", 1)[1].split("def grok_runtime", 1)[0])


def raw_request(port, data):
    import socket
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.sendall(data)
        received = b""
        while True:
            try:
                chunk = sock.recv(4096)
            except ConnectionResetError:
                break
            if not chunk:
                break
            received += chunk
    return received


def raw_post(port, body, headers=None, path="/v1/chat/completions"):
    head = f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {TOKEN}\r\n".encode()
    head += headers if headers is not None else f"Content-Length: {len(body)}\r\n".encode()
    return raw_request(port, head + b"\r\n" + body)


class ScriptedUpstream(FakeUpstream):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append((dict(self.headers), body))
        status, headers, payload, extra = self.server.reply
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload) + extra))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)


class RelayHardeningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedUpstream)
        threading.Thread(target=cls.upstream.serve_forever, daemon=True).start()
        cls.relay = start_relay(None, upstream=f"http://127.0.0.1:{cls.upstream.server_address[1]}")
        cls.port = cls.relay.server_address[1]

    @classmethod
    def tearDownClass(cls):
        for server in (cls.relay, cls.upstream):
            server.shutdown()
            server.server_close()

    def setUp(self):
        self.upstream.calls = []
        self.reply()

    def reply(self, payload=b"data: {}\n\n", status=200, headers=None, extra=0):
        self.upstream.reply = (status, headers or {"Content-Type": "text/event-stream"}, payload, extra)

    def post(self, **fields):
        return request(self.port, "POST", "/v1/chat/completions", body={"model": MODEL, "messages": [], **fields})

    def test_only_a_dedicated_xai_key_is_accepted(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "key"
            for value in ("sk-ant-0123456789abcdef", "session-token-value", "xai-short"):
                path.write_text(value)
                path.chmod(0o600)
                with self.subTest(value=value), self.assertRaises(relay.RelayError):
                    relay.read_key(str(path))

    def test_path_must_match_exactly(self):
        for path in ("/v1/models?x=1", "http://example.com/v1/models"):
            data = raw_request(self.port, f"GET {path} HTTP/1.1\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode())
            self.assertTrue(data.startswith(b"HTTP/1.1 404"), data)

    def test_ambiguous_framing_is_rejected(self):
        body = json.dumps({"model": MODEL, "messages": []}).encode()
        size = f"Content-Length: {len(body)}\r\n".encode()
        for headers, status in ((size + size, b"400"), (size + b"Transfer-Encoding: chunked\r\n", b"400"),
                                (b"Content-Length: \xb2\r\n", b"411")):
            self.assertTrue(raw_post(self.port, body, headers).startswith(b"HTTP/1.1 " + status))
        self.assertEqual(self.upstream.calls, [])

    def test_ambiguous_json_is_rejected_and_the_checked_body_is_forwarded(self):
        for body in (b'{"model":"other","model":"grok-4.7","messages":[]}',
                     b'{"model":"grok-4.7","messages":[],"temperature":NaN}'):
            self.assertTrue(raw_post(self.port, body).startswith(b"HTTP/1.1 400"))
        self.assertEqual(self.upstream.calls, [])
        raw_post(self.port, b'{ "model" : "grok-4.7" ,"messages":[] }')
        self.assertEqual(self.upstream.calls[0][1], b'{"model": "grok-4.7", "messages": []}')

    def test_server_side_tools_and_remote_content_are_rejected(self):
        image = {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}
        for fields in ({"search_parameters": {"mode": "on"}}, {"tools": [{"type": "web_search"}]},
                       {"tool_choice": {"type": "web_search"}}, {"messages": [{"role": "user", "content": [image]}]},
                       {"messages": [{"role": ["user"]}]}, {"messages": "text"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.post(**fields)[0], 403)
        self.assertEqual(self.upstream.calls, [])
        tool = {"type": "function", "function": {"name": "read_file"}}
        inline = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
        self.assertEqual(self.post(tools=[tool], tool_choice="auto", stream=True, max_tokens=5,
                                   messages=[{"role": "user", "content": [{"type": "text", "text": "x"}, inline]},
                                             {"role": "assistant", "content": "", "model_id": MODEL,
                                              "tool_calls": [dict(tool, id="1")]}])[0], 200)

    def test_client_and_upstream_headers_are_not_forwarded(self):
        self.reply(headers={"Content-Type": "text/event-stream", "Set-Cookie": "a=b", "X-Echo": PLANTED})
        body = json.dumps({"model": MODEL, "messages": []}).encode()
        data = raw_post(self.port, body, f"Content-Length: {len(body)}\r\nx-grok-model-override: other\r\n"
                                         "Accept-Encoding: gzip\r\n".encode())
        sent = {name.lower(): value for name, value in self.upstream.calls[0][0].items()}
        self.assertNotIn("x-grok-model-override", sent)
        self.assertEqual(sent["accept-encoding"], "identity")
        self.assertNotIn(b"Set-Cookie", data)
        self.assertNotIn(PLANTED.encode(), data)

    def test_upstream_errors_do_not_reach_the_client(self):
        self.reply(b"Incorrect API key provided: " + PLANTED.encode(), status=400)
        status, payload = self.post()
        self.assertEqual((status, json.loads(payload)), (400, {"error": "upstream returned HTTP 400"}))
        self.reply(b"", status=302, headers={"Location": "https://example.com"})
        self.assertEqual(self.post()[0], 502)

    def assert_aborted(self):
        import http.client
        with self.assertRaises((http.client.IncompleteRead, ConnectionResetError)):
            self.post()

    def test_truncated_oversized_or_leaking_responses_abort(self):
        self.reply(b"data: partial\n\n", extra=50)
        self.assert_aborted()
        self.reply(b"data: " + PLANTED.encode() + b"\n\n")
        self.assert_aborted()
        self.reply(b"x" * 100)
        with patch.object(relay, "RESPONSE_LIMIT", 50):
            self.assert_aborted()

    def test_key_split_across_chunks_is_caught(self):
        redactor = relay.Redactor(PLANTED)
        self.assertEqual(redactor.feed(b"abc" + PLANTED[:6].encode()), b"abc")
        with self.assertRaises(relay.RelayError):
            redactor.feed(PLANTED[6:].encode())

    def test_concurrency_is_bounded(self):
        for _ in range(relay.CONCURRENCY_LIMIT):
            self.relay.slots.acquire()
        try:
            self.assertEqual(self.post()[0], 429)
        finally:
            for _ in range(relay.CONCURRENCY_LIMIT):
                self.relay.slots.release()

    def test_https_upstream_verifies_certificates(self):
        import ssl
        from unittest.mock import Mock
        connection = Mock()
        connection.request.side_effect = OSError()
        factory = Mock(return_value=connection)
        with patch.object(self.relay, "upstream", "https://api.x.ai"), \
                patch.object(relay.http.client, "HTTPSConnection", factory):
            self.assertEqual(self.post()[0], 502)
        (host, port), seen = factory.call_args
        seen.update(host=host, port=port)
        self.assertEqual((seen["host"], seen["port"], seen["timeout"]), ("api.x.ai", 443, relay.UPSTREAM_TIMEOUT))
        self.assertEqual(seen["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(seen["context"].check_hostname)


class RelayLifetimeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = self.root / "grok-api-key"
        self.key.write_text(PLANTED + "\n")
        self.key.chmod(0o600)

    def test_relay_exits_when_its_supervisor_is_killed(self):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import provider; "
                "proc, port = provider.start_relay(sys.argv[2], 'tok', 'grok-4.7'); "
                "print(proc.pid, port, flush=True); time.sleep(60)")
        parent = subprocess.Popen([sys.executable, "-B", "-c", code, str(ROOT / "lib" / "worker"), str(self.key)],
                                  stdout=subprocess.PIPE)
        pid, port = map(int, parent.stdout.read1(100).split())
        self.addCleanup(lambda: subprocess.run(["kill", "-9", str(pid)], stderr=subprocess.DEVNULL))
        self.assertEqual(request(port, "GET", "/v1/models", token="wrong")[0], 401)
        parent.kill()
        parent.wait()
        parent.stdout.close()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                request(port, "GET", "/v1/models", token="wrong")
            except OSError:
                return
            time.sleep(0.2)
        self.fail("relay outlived its supervisor")

    def test_relay_lifetime_is_bounded(self):
        from unittest.mock import Mock
        server = Mock()
        with patch.object(relay, "LIFETIME_LIMIT", 0):
            relay.watch_parent(server, os.getppid())
        server.shutdown.assert_called_once_with()

    def test_startup_pipe_error_stops_the_relay(self):
        started = []
        real = subprocess.Popen

        def spawn(*args, **kwargs):
            started.append(real(*args, **kwargs))
            return started[-1]

        with patch.object(provider.subprocess, "Popen", spawn), \
                patch.object(provider.os, "write", side_effect=BrokenPipeError()):
            with self.assertRaises(provider.ProviderError):
                provider.start_relay(str(self.key), "tok", MODEL)
        self.assertIsNotNone(started[0].poll())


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
                    # Edit mode has a shell. The namespace confines it, so client prompts are off.
                    self.assertEqual(args[args.index("--permission-mode") + 1], "bypassPermissions")
                    self.assertIn("--unshare-net", prefix)
                    self.assertIn("--seccomp", prefix)
                    self.assertEqual(args[args.index("--allow") + 1], "Write")
                    self.assertEqual(args[args.index("--allow", args.index("--allow") + 1) + 1], "Edit")
                    self.assertNotIn("acceptEdits", args)
                    self.assertIn("run_terminal_cmd", args[args.index("--tools") + 1])
                    self.assertNotIn("run_terminal_cmd", args[args.index("--disallowed-tools") + 1])
                    self.assertIn("web_search", args[args.index("--disallowed-tools") + 1])
                    self.assertEqual(probes[0][1], ["--version"])
                    self.assertTrue(alive())
                    config = (root / "grok-home" / "config.toml").read_text()
                    self.assertIn("http://127.0.0.1:54321/v1", config)
                    self.assertIn(provider.GROK_TOKEN_ENV, config)
                    self.assertIn('model = "grok-4.7"', config)
                    self.assertIn("context_window = 500000", config)
                    self.assertIn("api_backend = \"chat_completions\"", config)
                    self.assertIn("GROK_FOLDER_TRUST", prefix)
                    self.assertNotIn("--trust", args)
                    self.assertNotIn("folder_trust", config)
                    self.assertNotIn(PLANTED, config)
                    token = os.read(fds[0], 128).decode().strip()
                    self.assertTrue(token)
                    self.assertNotEqual(token, PLANTED)
            self.assertIsNotNone(dummy.poll())

    def test_inspect_scope_omits_edit_tools(self):
        self.assertEqual(provider.grok_tools("inspect"), list(provider.GROK_INSPECT_TOOLS))
        self.assertNotIn("write", provider.grok_tools("inspect"))
        self.assertNotIn("run_terminal_cmd", provider.grok_tools("inspect"))
        self.assertNotIn("run_terminal_command", provider.grok_tools("inspect"))
        self.assertIn("run_terminal_cmd", provider.grok_tools("edit"))

    def test_grok_model_defaults_and_rejects_unknown_names(self):
        self.assertEqual(provider.grok_model(), "grok-4.7")
        self.assertEqual(provider.grok_model("grok-4.5"), "grok-4.5")
        with self.assertRaises(provider.ProviderError):
            provider.grok_model("other-model")
        with self.assertRaises(provider.ProviderError):
            provider.grok_model("grok 4.7")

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
                    self.assertIn("run_terminal_cmd", args[args.index("--disallowed-tools") + 1])
            self.assertIsNotNone(dummy.poll())


def scope_report(**changes):
    config = f"{provider.GROK_HOME}/config.toml"
    found = {"grokVersion": "1.0.122", "cwd": "/workspace", "projectTrusted": True, "projectInstructions": [],
             "hooks": [], "skills": [], "plugins": [], "mcpServers": [], "lspServers": [],
             "agents": [{"name": "explore", "source": {"type": "builtin"}}],
             "configSources": {"layers": [{"role": "user", "path": config}]},
             "permissions": {"sources": [f"{config} (config)"], "loaded": len(provider.GROK_DENY),
                             "skipped": [], "managedSettingsActive": False}}
    found.update(changes)
    return json.dumps(found).encode()


class SupervisedGrokTest(unittest.TestCase):
    """Run provider.run through the real grok_runtime, with a stand-in for bubblewrap."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.key = self.root / "grok-api-key"
        self.key.write_text(PLANTED + "\n")
        self.key.chmod(0o600)
        self.tree = self.root / "tree"
        self.tree.mkdir()
        (self.tree / "a.txt").write_text("a\n")
        self.attempt = self.root / "attempt"
        self.attempt.mkdir()
        self.manifest = {"provider": "grok", "mode": "inspect", "provider_bin": sys.executable,
                         "auth_file": str(self.key), "timeout_seconds": 20}

    def supervise(self, version="grok 1.0.122 (6601fc1d2a9d) [stable]", scope=None, events=None, tail=""):
        events = events or [{"type": "available_commands", "tools": ["read_file"]},
                            {"type": "text", "data": "Verified."},
                            {"type": "end", "stopReason": "end_turn", "sessionId": "s1"}]
        box = self.root / "bwrap"
        box.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            "args = sys.argv[1:]\n"
            "fd = int(args[args.index('--ro-bind-data') + 1])\n"
            "assert len(os.read(fd, 200).strip()) == 64, 'token was not rewound'\n"
            "client = args[args.index('/ae/grok', args.index('--')) + 1:]\n"
            f"open({str(self.root / 'calls')!r}, 'a').write(json.dumps(args) + '\\n')\n"
            f"if client == ['--version']: print({version!r})\n"
            f"elif 'inspect' in client: sys.stdout.write({(scope or scope_report()).decode()!r})\n"
            "else:\n"
            f"    sys.stdout.write({''.join(json.dumps(row) + chr(10) for row in events)!r}); sys.stdout.flush()\n"
            f"    {tail or 'pass'}\n")
        box.chmod(0o700)
        self.relays = []
        real = provider.start_relay

        def start(*args):
            self.relays.append(real(*args))
            return self.relays[-1]

        with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", str(box)), \
                patch.object(provider, "start_relay", start):
            provider.run(self.attempt, self.tree, self.manifest, b"brief\n", lambda _r: {"ok": True},
                         getattr(self, "cancelled", lambda: False))
        for proc, port in self.relays:
            self.assertIsNotNone(proc.poll())
            with self.assertRaises(OSError):
                request(port, "GET", "/v1/models")
        self.assertEqual(scan_for_secret(self.attempt, PLANTED), [])
        return json.loads((self.attempt / "status.json").read_text())

    def calls(self):
        path = self.root / "calls"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_qualified_build_runs_with_explicit_distrust_and_deny_rules(self):
        status = self.supervise()
        self.assertEqual((status["state"], status.get("reason")), ("complete", None))
        home = self.attempt / "grok-home"
        self.assertIn('[folders."/workspace"]\ntrusted = false', (home / "trusted_folders.toml").read_text())
        config = (home / "config.toml").read_text()
        for rule in ("Read(/home/**)", "Grep(/)", "Read(/etc/**)", "Write(/tmp/**)", "Bash", "WebFetch", "MCPTool"):
            self.assertIn(f'"{rule}"', config)
        for setting in ("supports_backend_search = false", "[memory_v2]\nenabled = false",
                        "[workflows]\nenabled = false", "[managed_mcps]\nenabled = false"):
            self.assertIn(setting, config)
        args = self.calls()[-1]
        self.assertEqual(args[args.index("--remount-ro") + 1], "/")
        self.assertIn(f"{provider.GROK_HOME}/config.toml", args)
        self.assertNotIn(PLANTED, json.dumps(self.calls()))

    def test_unqualified_build_stops_before_the_turn(self):
        status = self.supervise(version="grok 2.0.31 (0123456789ab) [stable]")
        self.assertEqual(status["state"], "failed")
        self.assertIn("has not passed the worker canary test", status["reason"])
        self.assertIn("1.0.122", status["reason"])
        self.assertEqual(len(self.calls()), 1)
        for line in (b"grok 1.0.122 (ffffffffffff)", b"", b"grok 1.0.1220 (6601fc1d2a9d)"):
            with self.assertRaises(provider.ProviderError):
                provider.check_grok_version(line)

    def test_unexpected_scope_stops_before_the_turn(self):
        status = self.supervise(scope=scope_report(projectInstructions=[{"path": "/workspace/X.md"}]))
        self.assertIn("isolation check", status["reason"])
        self.assertEqual(len(self.calls()), 2)
        policy = json.loads(scope_report())["permissions"]
        for change in ({"hooks": [{}]}, {"skills": [{}]}, {"plugins": [{}]}, {"mcpServers": [{}]},
                       {"agents": [{"source": {"type": "project"}}]}, {"configWarnings": [{}]},
                       {"permissions": dict(policy, loaded=0)}, {"permissions": None},
                       {"configSources": {"layers": [{"path": "/workspace/c.toml"}]}}):
            with self.subTest(change=change), self.assertRaises(provider.ProviderError):
                provider.check_grok_scope(scope_report(**change))

    def test_project_files_in_the_tree_stop_before_the_relay_starts(self):
        for name in ("sub/AGENT.md", ".cursorrules", ".cursor/rules/a.md", ".grok/config.toml", "AGENTS.md"):
            target = self.tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")
            with self.subTest(name=name), self.assertRaises(provider.ProviderError):
                provider.check_grok_tree(self.tree)
            target.unlink()
        (self.tree / "AGENTS.md").write_text("x")
        status = self.supervise()
        self.assertIn("project instruction", status["reason"])
        self.assertEqual(self.relays, [])

    def test_relay_stops_after_failure(self):
        self.assertEqual(self.supervise(tail="sys.exit(3)")["state"], "failed")
        self.assertEqual(len(self.relays), 1)

    def test_relay_stops_after_timeout(self):
        self.manifest["timeout_seconds"] = 3
        self.assertEqual(self.supervise(tail="__import__('time').sleep(30)")["state"], "timed_out")
        self.assertEqual(len(self.relays), 1)

    def test_relay_stops_after_cancellation(self):
        self.cancelled = lambda: len(self.calls()) >= 3
        self.assertEqual(self.supervise(tail="__import__('time').sleep(30)")["state"], "interrupted")
        self.assertEqual(len(self.relays), 1)


class GrokTurnTest(unittest.TestCase):
    def turn(self, *events):
        turn = provider.Turn("grok", frozenset(provider.grok_tools("edit")))
        rows = [{"type": "available_commands", "tools": ["read_file"]}, *events,
                {"type": "end", "stopReason": "end_turn", "sessionId": "s1"}]
        turn.feed("".join(json.dumps(row) + "\n" for row in rows).encode())
        return turn.finish()

    @staticmethod
    def call(path, status="completed", resolved=None):
        output = {"type": "ReadFile", "FileContent": {"absolute_path": resolved}} if resolved else None
        return [{"type": "tool_call", "toolCallId": "c1", "toolName": "read_file", "rawInput": {"target_file": path}},
                {"type": "tool_call_update", "toolCallId": "c1", "status": None, "locations": [{"path": path}]},
                {"type": "tool_call_update", "toolCallId": "c1", "status": status, "rawOutput": output}]

    def test_completed_access_outside_the_tree_fails(self):
        text = {"type": "text", "data": "ok"}
        for path in ("/etc/hosts", "../home/worker/x", "~/.grok/config.toml", "/", "//etc/hosts", "/workspace2/a"):
            with self.subTest(path=path), self.assertRaisesRegex(provider.ProviderError, "outside"):
                self.turn(*self.call(path), text)
        with self.assertRaisesRegex(provider.ProviderError, "outside"):
            self.turn(*self.call("a.txt", resolved="/etc/hosts"), text)
        for path in ("a.txt", "/workspace/sub/../a.txt", ".", "/workspace/"):
            self.assertEqual(self.turn(*self.call(path, resolved="/workspace/a.txt"), text), b"ok\n")
        self.assertEqual(self.turn(*self.call("/etc/hosts", "failed"), text), b"ok\n")

    def test_text_around_tool_calls_stays_separate(self):
        report = self.turn({"type": "text", "data": "Be"}, {"type": "text", "data": "fore"}, *self.call("a"),
                           {"type": "text", "data": "After"})
        self.assertEqual(report, b"Before\n\nAfter\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
