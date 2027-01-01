#!/usr/bin/env python3
"""Offline tests of Grok isolation, streaming, relay reasons, effort and readiness."""
import http.client
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib" / "worker"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import grok
import grok_canary
import grok_doctor
import grok_forward
import provider
import relay
import runner

KEY = "xai-planted-fake-key-do-not-leak"
TOKEN = "t" * 64
START = {"type": "available_commands", "tools": ["read_file"]}
END = {"type": "end", "stopReason": "end_turn", "sessionId": "s1"}


def lines(*events):
    return "".join(json.dumps(event) + "\n" for event in events).encode()


def text(data):
    return {"type": "text", "data": data}


def tool(call="c1", name="read_file", **given):
    return {"type": "tool_call", "toolCallId": call, "toolName": name, "rawInput": given}


class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        return

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.calls.append(json.loads(body) if body else None)
        status, headers, payload = self.server.reply
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload) + getattr(self.server, "short", 0)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = answer


def serve(case, server):
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    case.addCleanup(server.server_close)
    case.addCleanup(server.shutdown)
    return server


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def upstream(self):
        server = serve(self, ThreadingHTTPServer(("127.0.0.1", 0), Upstream))
        server.calls, server.reply = [], (200, {}, b"{}")
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        return server


class RelayStatusTest(Temp):
    def setUp(self):
        super().setUp()
        self.up = self.upstream()
        self.file = self.root / "status.json"
        self.relay = serve(self, relay.Relay(KEY, TOKEN, "grok-4.7", self.url).configure("low", str(self.file)))
        self.session = grok.Session(Mock(poll=lambda: None), None, self.file, self.root, "inspect", 10)

    def post(self, **fields):
        conn = http.client.HTTPConnection("127.0.0.1", self.relay.server_address[1], timeout=5)
        conn.request("POST", "/v1/chat/completions", json.dumps({"model": "grok-4.7", "messages": [], **fields}),
                     {"Authorization": "Bearer " + TOKEN})
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, response.getheader("Retry-After"), body

    def fail_with(self, status, message, **headers):
        self.up.reply = (status, {k.replace("_", "-"): v for k, v in headers.items()},
                         json.dumps({"error": message + " RAWTEXT"}).encode())
        return self.post()

    def reset(self):
        self.relay.error, self.relay.failures, self.relay.wait = None, 0, None

    def test_relay_forces_the_manifest_effort(self):
        self.post(reasoning_effort="xhigh")
        self.post()
        self.assertEqual([call["reasoning_effort"] for call in self.up.calls], ["low", "low"])
        self.assertEqual(self.session.summary(), {"calls": 2, "effort": "low", "sent_effort": "low",
                                                  "stream_bytes": 0})
        with self.assertRaises(relay.RelayError):
            self.relay.configure("max")

    def test_each_upstream_error_has_a_fixed_reason(self):
        for code, status, message in (
                ("key", 400, "Incorrect API key provided."), ("key", 401, "no"), ("key", 403, "blocked"),
                ("model", 404, "The model x does not exist or your team does not have access to it."),
                ("model", 403, "Your team does not have access to the model"),
                ("rate", 429, "slow"), ("context", 400, "Failed to start sampling: [input_too_large]"),
                ("context", 413, "big"), ("server", 500, "oops"), ("server", 503, "down"),
                ("rejected", 400, "bad field")):
            with self.subTest(code=code, status=status):
                self.reset()
                got, _wait, body = self.fail_with(status, message)
                self.assertEqual((got, json.loads(body)), (status, {"error": f"upstream returned HTTP {status}"}))
                self.assertEqual(self.session.reason(), grok.REASONS[code])
                self.assertNotIn("RAWTEXT", self.file.read_text())

    def test_fatal_errors_stop_forwarding_and_transient_ones_recover(self):
        self.fail_with(503, "down")
        self.assertIsNone(self.session.reason(fatal_only=True))
        self.up.reply = (200, {}, b"{}")
        self.post()
        self.assertIsNone(self.session.reason())
        for _ in range(relay.TRANSIENT_LIMIT):
            self.fail_with(503, "down")
        with self.assertRaisesRegex(grok.GrokError, "server error"):
            self.session.watch()
        self.reset()
        self.fail_with(401, "no")
        count = len(self.up.calls)
        self.assertEqual(self.post()[0], 403)
        self.assertEqual(len(self.up.calls), count)
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["key"])

    def test_unrelated_errors_are_not_blamed_on_the_key_or_model(self):
        def code(status, message):
            return relay.classify(status, json.dumps({"code": "x", "error": message}).encode())
        self.assertEqual(code(400, "Invalid schema for tool 'credentials': authentication"), "rejected")
        self.assertEqual(code(400, "Invalid tool 'model': property does not exist"), "rejected")
        self.assertEqual(code(400, "The model grok-9 does not exist"), "model")
        self.assertEqual(code(403, "Content violates usage guidelines. Team: x, SAFETY_CHECK_TYPE"), "rejected")
        self.assertEqual(code(403, "Your team has used all available credits or reached its monthly spending limit."),
                         "credit")
        self.fail_with(403, "used all available credits")
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["credit"])

    def test_repeated_broken_streams_become_fatal(self):
        self.up.reply, self.up.short = (200, {}, b"abc"), 10
        for _ in range(relay.TRANSIENT_LIMIT):
            with self.assertRaises((http.client.HTTPException, OSError)):
                self.post()
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["server"])

    def test_request_structure_and_refusals_are_bounded(self):
        with patch.object(relay, "STRUCTURE_LIMIT", 50):
            self.assertEqual(self.post(messages=[{"role": "user", "content": "," * 500}])[0], 200)
            self.assertEqual(self.post(stop=["a"] * 100)[0], 413)
        self.assertEqual(len(self.up.calls), 1)
        before = self.relay.sent
        self.assertEqual(self.post(model="other")[0], 403)
        self.assertGreater(self.relay.sent, before)
        with patch.object(relay, "ATTEMPT_BYTES_LIMIT", before + 100):
            self.post(model="o" * 200)
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["budget"])

    def test_output_is_bounded(self):
        self.post(max_tokens=10 ** 9, max_completion_tokens=10 ** 9)
        self.post(max_tokens=5)
        self.assertEqual([call["max_tokens"] for call in self.up.calls], [relay.TOKEN_LIMIT, 5])
        self.assertEqual(self.up.calls[0]["max_completion_tokens"], relay.TOKEN_LIMIT)
        with patch.object(relay, "ATTEMPT_RESPONSE_LIMIT", 3), self.assertRaises((http.client.HTTPException, OSError)):
            self.post()
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["budget"])

    def test_unreachable_upstream(self):
        self.relay.upstream = "http://127.0.0.1:1"
        self.assertEqual(self.post()[0], 502)
        self.assertEqual(self.session.reason(), grok.REASONS["unreachable"])

    def test_retry_after_is_bounded_and_numeric(self):
        self.assertEqual(self.fail_with(429, "slow", Retry_After="7")[1], "7")
        self.assertTrue(self.session.reason().endswith("(Retry-After 7 s)"))
        self.assertEqual(self.fail_with(429, "slow", Retry_After="99999")[1], "300")
        self.assertIsNone(self.fail_with(429, "slow", Retry_After="soon; evil")[1])
        self.assertIsNone(self.fail_with(400, "bad", Retry_After="7")[1])
        self.assertEqual(relay.retry_after("Thu, 01 Jan 1970 00:01:00 GMT", now=0), 60)
        self.assertEqual(relay.retry_after("0"), 1)
        for value in (None, "", "-5", "1.5", "x" * 100, "１２"):
            self.assertIsNone(relay.retry_after(value))

    def test_attempt_budget(self):
        with patch.object(relay, "CALL_LIMIT", 1):
            self.assertEqual(self.post()[0], 200)
            self.assertEqual(self.post()[0], 403)
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["budget"])
        self.reset()
        self.up.reply = (200, {}, b"x" * 1000)
        with patch.object(relay, "ATTEMPT_BYTES_LIMIT", 500), self.assertRaises((http.client.HTTPException, OSError)):
            self.post()
        self.assertEqual(self.session.reason(fatal_only=True), grok.REASONS["budget"])

    def test_connections_are_bounded_before_authentication(self):
        for _ in range(relay.CONNECTION_LIMIT):
            self.relay.connections.acquire()
        with self.assertRaises((http.client.HTTPException, OSError)):
            self.post()
        for _ in range(relay.CONNECTION_LIMIT):
            self.relay.connections.release()
        self.assertEqual(self.post()[0], 200)

    def test_unknown_status_content_is_ignored(self):
        self.file.write_text(json.dumps({"error": "RAWTEXT", "fatal": True, "calls": "x", "effort": "y"}))
        self.assertIsNone(self.session.reason())
        self.assertEqual(self.session.summary(), {"calls": 0, "effort": None, "sent_effort": None,
                                                  "stream_bytes": 0})

    def test_cli_accepts_effort_and_status_file(self):
        key = self.root / "key"
        key.write_text(KEY)
        key.chmod(0o600)
        status = self.root / "cli.json"
        proc, _port = provider.start_relay(str(key), grok.Token(TOKEN, "medium", status), "grok-4.7")
        runner.stop_group(proc)
        self.assertEqual(json.loads(status.read_text())["effort"], "medium")
        self.assertIsNone(json.loads(status.read_text())["sent_effort"])

    def test_access_check(self):
        self.up.reply = (200, {}, json.dumps({"data": [{"id": "grok-4.7", "aliases": ["grok-4.7-latest"]}]}).encode())
        self.assertEqual(relay.access(KEY, "grok-4.7-latest", self.url), "ok")
        self.assertEqual(relay.access(KEY, "grok-4.5", self.url), "model")
        self.up.reply = (400, {}, b'{"error":"Incorrect API key provided."}')
        self.assertEqual(relay.access(KEY, "grok-4.7", self.url), "key")
        self.up.reply = (200, {}, b"[]")
        self.assertEqual(relay.access(KEY, "grok-4.7", self.url), "server")
        self.assertEqual(relay.access(KEY, "grok-4.7", "http://127.0.0.1:1"), "unreachable")


def run_filter(program, arch, call, arg=0):
    code = [struct.unpack("=HBBI", program[i:i + 8]) for i in range(0, len(program), 8)]
    data, acc, pc = {0: call, 4: arch, 16: arg}, 0, 0
    while True:
        op, yes, no, k = code[pc]
        pc += 1
        if op == 0x20:
            acc = data[k]
        elif op == 0x15:
            pc += yes if acc == k else no
        elif op == 0x35:
            pc += yes if acc >= k else no
        else:
            return k


class IsolationTest(Temp):
    def runtime(self, mode="edit", **extra):
        tree, attempt = self.root / f"tree-{mode}", self.root / f"attempt-{mode}"
        tree.mkdir()
        attempt.mkdir()
        dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(runner.stop_group, dummy)
        self.start = Mock(return_value=(dummy, 54321))
        for target in (patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable),
                       patch.object(provider, "start_relay", self.start)):
            target.start()
            self.addCleanup(target.stop)
        return attempt, tree, provider.grok_runtime(attempt, tree, {
            "provider": "grok", "mode": mode, "provider_bin": sys.executable, "auth_file": "/k", **extra})

    def test_filter_blocks_keyring_and_foreign_sockets(self):
        for machine, (arch, sock, denied) in grok.ARCHES.items():
            program = grok.seccomp_filter(machine)
            self.assertEqual(run_filter(program, arch, 0), 0x7FFF0000)
            self.assertEqual(run_filter(program, 0x40000003, 0), 0x80000000)
            for call in denied:
                self.assertEqual(run_filter(program, arch, call), 0x50001)
            for family in (1, 2, 10, 16):
                self.assertEqual(run_filter(program, arch, sock, family), 0x7FFF0000)
            for family in (17, 31, 40):
                self.assertEqual(run_filter(program, arch, sock, family), 0x50000 | 97)
        self.assertEqual(run_filter(grok.seccomp_filter("x86_64"), 0xC000003E, 0x40000029), 0x50001)
        with self.assertRaises(grok.GrokError):
            grok.seccomp_filter("riscv64")

    def test_namespace_is_private_in_both_modes(self):
        for mode, bind in (("edit", "--bind"), ("inspect", "--ro-bind")):
            attempt, tree, context = self.runtime(mode, effort="low")
            with context as (prefix, args, _probes, fds, tools, session):
                for flag in ("--unshare-net", "--unshare-pid", "--unshare-user", "--unshare-ipc", "--die-with-parent",
                             "--new-session", "--clearenv", "--seccomp"):
                    self.assertIn(flag, prefix)
                self.assertNotIn("--share-net", prefix)
                self.assertEqual(prefix[prefix.index(str(tree)) - 1], bind)
                writable = [prefix[i + 2] for i, arg in enumerate(prefix) if arg == "--bind"]
                self.assertEqual(writable, ["/workspace"] if mode == "edit" else [])
                for path in ("/etc/resolv.conf", "/etc/codex", "/sys", "/run"):
                    self.assertNotIn(path, prefix)
                sock = prefix[prefix.index(provider.GROK_SOCKET) - 1]
                self.assertEqual(os.stat(os.path.dirname(sock)).st_mode & 0o777, 0o700)
                self.assertEqual(prefix[-1], "/ae/grok")
                self.assertIn(provider.GROK_FORWARDER, prefix[prefix.index("--"):])
                self.assertEqual(self.start.call_args[0][1].options()[:2], ["--effort", "low"])
                self.assertEqual(isinstance(tools, provider.GrokShellScope), mode == "edit")
                self.assertEqual("--no-wait-for-background" in args, mode == "edit")
                self.assertNotIn(session.token, " ".join(prefix + args))
            self.assertFalse(os.path.exists(os.path.dirname(sock)))
            patch.stopall()

    def test_invalid_effort_stops_before_the_relay(self):
        _a, _t, context = self.runtime(effort="max")
        with self.assertRaisesRegex(provider.ProviderError, "effort is invalid"), context:
            pass
        self.start.assert_not_called()
        self.assertEqual(provider.GROK_EFFORTS, relay.EFFORTS)

    def test_bridge_and_forwarder_carry_traffic(self):
        up = self.upstream()
        up.reply = (200, {}, b'{"data": []}')
        server = serve(self, relay.Relay(KEY, TOKEN, "grok-4.7", self.url))
        bridge = grok.Bridge(server.server_address[1])
        self.addCleanup(bridge.close)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(4)
        self.addCleanup(listener.close)
        threading.Thread(target=grok_forward.forward, args=(listener, bridge.path), daemon=True).start()
        conn = http.client.HTTPConnection("127.0.0.1", listener.getsockname()[1], timeout=5)
        conn.request("GET", "/v1/models", headers={"Authorization": "Bearer " + TOKEN})
        self.assertEqual(conn.getresponse().read(), b'{"data": []}')
        conn.close()

    def test_forwarder_refuses_an_unsafe_namespace(self):
        class Refused(Exception):
            pass

        def refuse(code):
            raise Refused(code)

        good = "NoNewPrivs:\t1\nCapEff:\t0000000000000000\nSeccomp:\t2\n"

        def check(net="net:[2]", pid="pid:[2]", names=("lo",), route="", host=False, unix=True,
                  status=good, readonly=False, mode="edit"):
            files = {"/proc/net/route": "Iface\n" + route, "/proc/self/status": status}
            with patch.object(grok_forward, "refuse", refuse), \
                    patch.object(grok_forward.os, "readlink", lambda p: net if p.endswith("net") else pid), \
                    patch.object(grok_forward.socket, "if_nameindex", lambda: list(enumerate(names))), \
                    patch.object(grok_forward, "open", lambda p, **_k: io.StringIO(files[p]), create=True), \
                    patch.object(grok_forward, "reachable", lambda f, _a: unix if f == socket.AF_UNIX else host), \
                    patch.object(grok_forward.os, "statvfs",
                                 lambda _p: Mock(f_flag=os.ST_RDONLY if readonly else 0)):
                grok_forward.check("/s", "net:[1]", "pid:[1]", mode)

        check()
        check(readonly=True, mode="inspect")
        for change in ({"net": "net:[1]"}, {"pid": "pid:[1]"}, {"names": ("lo", "eth0")},
                       {"route": "eth0 00000000\n"}, {"host": True}, {"unix": False},
                       {"status": good.replace("1\n", "0\n", 1)}, {"status": good.replace("0000\n", "0001\n")},
                       {"status": good.replace("2", "0")}, {"readonly": True}, {"mode": "inspect"}):
            with self.subTest(change=change), self.assertRaises(Refused):
                check(**change)

    def test_tree_limits(self):
        (self.root / "a").write_bytes(b"x" * 10000)
        grok.check_tree_size(self.root)
        with patch.object(grok, "TREE_BYTES", 100), self.assertRaisesRegex(grok.GrokError, "size limit"):
            grok.check_tree_size(self.root)
        with patch.object(grok, "TREE_ENTRIES", 0), self.assertRaisesRegex(grok.GrokError, "count limit"):
            grok.check_tree_size(self.root)
        with patch.object(grok.os, "scandir", side_effect=PermissionError(13, "no")), \
                self.assertRaisesRegex(grok.GrokError, "unreadable"):
            grok.check_tree_size(self.root)

    def test_hidden_or_deep_trees_are_refused_and_discarded(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep").write_text("x")
        tree = self.root / "tree"
        (tree / "d").mkdir(parents=True)
        (tree / "d" / "f").write_text("x")
        (tree / "link").symlink_to(outside)
        (tree / "d").chmod(0o400)
        self.addCleanup(lambda: (tree / "d").exists() and (tree / "d").chmod(0o700))
        with self.assertRaisesRegex(grok.TreeError, "unreadable"):
            grok.check_tree_size(tree)
        grok.discard_tree(tree)
        self.assertEqual(list(tree.iterdir()), [])
        self.assertTrue((outside / "keep").exists())
        deep = tree
        for _ in range(grok.TREE_DEPTH + 1):
            deep = deep / "d"
        deep.mkdir(parents=True)
        with self.assertRaisesRegex(grok.TreeError, "depth"):
            grok.check_tree_size(tree)
        grok.discard_if_over(tree)
        self.assertEqual(list(tree.iterdir()), [])

    def test_tree_beyond_the_path_limit_is_discarded(self):
        tree = self.root / "tree"
        tree.mkdir()
        name = "n" * 250
        here = os.open(str(tree), os.O_RDONLY)
        for _ in range(20):
            os.mkdir(name, dir_fd=here)
            below = os.open(name, os.O_RDONLY, dir_fd=here)
            os.close(here)
            here = below
        os.close(os.open("data", os.O_WRONLY | os.O_CREAT, 0o600, dir_fd=here))
        os.mkdir("locked", dir_fd=here)
        os.chmod("locked", 0o500, dir_fd=here)
        os.close(here)
        with self.assertRaisesRegex(grok.TreeError, "unreadable"):
            grok.check_tree_size(tree)
        grok.discard_tree(tree)
        self.assertEqual(list(tree.iterdir()), [])
        (tree / "f").write_text("x")
        with patch.object(grok.os, "unlink", side_effect=PermissionError(1, "no")), \
                self.assertRaisesRegex(grok.GrokError, "could not be emptied"):
            grok.discard_tree(tree)

    def test_deleted_open_files_count(self):
        info = Mock(st_nlink=0, st_dev=7, st_ino=1, st_mode=0o100600, st_size=10, st_blocks=0)
        with patch.object(grok.os, "listdir", return_value=["3", "4"]), patch.object(grok.os, "stat", return_value=info):
            self.assertEqual(grok.hidden_bytes([5], 7), 10)
            self.assertEqual(grok.hidden_bytes([5], 8), 0)
        box = grok.Namespace.__new__(grok.Namespace)
        box.me, box.before, box.next_watch, box.memory, box.device = 1, set(), 0.0, 1 << 40, 7
        with patch.object(grok, "process_table", dict), patch.object(grok, "hidden_bytes", return_value=1 << 40), \
                self.assertRaisesRegex(grok.TreeError, "size limit"):
            box.watch()

    def test_shared_memory_counts_once(self):
        box = grok.Namespace.__new__(grok.Namespace)
        box.me, box.before, box.next_watch, box.memory = 1, set(), 0.0, 100
        with patch.object(grok, "process_table", lambda: {5: 1, 6: 5}), \
                patch.object(grok, "resident", lambda _pid: 80):
            with patch.object(grok, "proportional", lambda _pid: 40):
                box.watch()
            box.next_watch = 0.0
            with patch.object(grok, "proportional", lambda _pid: 60), self.assertRaisesRegex(grok.GrokError, "memory"):
                box.watch()
        with patch.object(grok, "open", lambda *_a, **_k: io.StringIO("Rss: 9 kB\nPss: 3 kB\n"), create=True):
            self.assertEqual(grok.proportional(5), 3072)

    def test_tmpfs_memory_counts(self):
        (self.root / "memory.stat").write_text("anon 100\nfile 9000\nshmem 50\n")
        self.assertEqual(grok.group_memory(self.root), 150)
        box = grok.Namespace.__new__(grok.Namespace)
        box.me, box.before, box.next_watch, box.memory, box.groups = 1, set(), 0.0, 1 << 40, [(self.root, 160)]
        with patch.object(grok, "process_table", dict), self.assertRaisesRegex(grok.GrokError, "memory limit"):
            box.watch()

    def test_reaper_ends_adopted_children_and_spares_others(self):
        me = os.getpid()
        table = {50: me, 60: 1}
        killed = []

        def kill(pid, _sig):
            killed.append(pid)
            table.pop(pid)
            for child, parent in list(table.items()):
                if parent == pid:
                    table[child] = me

        with patch.object(grok, "process_table", lambda: dict(table)):
            box = grok.Namespace.__new__(grok.Namespace)
            box.me, box.before, box.outer, box.next_watch, box.memory = me, {50}, 70, 0.0, 1 << 40
            table.update({70: me, 71: 70, 72: 71})
            with patch.object(grok, "PROCESS_LIMIT", 2), self.assertRaisesRegex(grok.GrokError, "process limit"):
                box.watch()
            box.next_watch, box.memory = 0.0, -1
            with self.assertRaisesRegex(grok.GrokError, "memory limit"):
                box.watch()
            with patch.object(grok.os, "kill", kill), patch.object(box, "collect"):
                box.reap()
                self.assertEqual(killed, [70, 71, 72])
                table[80] = me
                with patch.object(grok.os, "kill"), patch.object(grok, "REAP_SECONDS", 0), \
                        self.assertRaisesRegex(grok.GrokError, "did not stop"):
                    box.reap()
        self.assertGreater(grok.memory_limit(), 0)

    def test_builds(self):
        line = b"grok 2.0.31 (6601fc1d2a9d, public 1.0.122) [unified]\n"
        self.assertEqual(provider.grok_build(line), ("2.0.31", "6601fc1d2a9d"))
        provider.check_grok_version(line)
        provider.check_grok_version(b"grok 1.0.122 (6601fc1d2a9d) [stable]")
        for bad in (b"grok 2.0.31 (0123456789ab, public 1.0.122) [unified]", b"grok 2.0.32 (6601fc1d2a9d)",
                    b"grok 2.0.31 (6601fc1d2a9d) extra"):
            with self.assertRaises(provider.ProviderError):
                provider.check_grok_version(bad)


class SupervisorTest(Temp):
    def run_turn(self, code, mode="edit", status=None, timeout=30, cancelled=lambda: False, rc=None):
        tree = self.root / "tree"
        tree.mkdir(exist_ok=True)
        file = self.root / "relay-status.json"
        if status is not None:
            file.write_text(json.dumps(status))
        session = grok.Session(Mock(poll=lambda: None), None, file, tree, mode, timeout)
        session.token = TOKEN
        tools = provider.grok_tools(mode)
        scope = provider.GrokShellScope(tools) if mode == "edit" else frozenset(tools)
        script = self.root / "client.py"
        script.write_text("import json, os, sys, time\n"
                          "def emit(*e):\n    sys.stdout.write(''.join(json.dumps(x) + '\\n' for x in e)); sys.stdout.flush()\n"
                          f"START, END = {START!r}, {END!r}\n" + code)

        @contextmanager
        def runtime(*_args):
            yield [sys.executable, str(script)], [], [], (), scope, session

        manifest = {"provider": "grok", "mode": mode, "timeout_seconds": timeout}
        with patch.object(provider, "runtime", runtime):
            provider.run(self.root, tree, manifest, b"brief\n", lambda _r: {"ok": True}, cancelled)
        return json.loads((self.root / "status.json").read_text())

    def test_twenty_mib_stream_completes_with_a_bounded_log(self):
        status = self.run_turn(
            "emit(START)\n"
            "for i in range(2400):\n"
            "    emit({'type': 'tool_call', 'toolCallId': str(i), 'toolName': 'run_terminal_command',\n"
            "          'rawInput': {'command': 'cmd%d ' % i + 'c' * 700}},\n"
            "         {'type': 'tool_call_update', 'toolCallId': str(i), 'status': 'completed',\n"
            "          'rawOutput': {'exit_code': 1, 'output_for_prompt': 'o' * 9000 + 'END%d' % i}},\n"
            "         {'type': 'text', 'data': 'narration %d ' % i + 'n' * 100})\n"
            "emit({'type': 'tool_call', 'toolCallId': 'z', 'toolName': 'write'}, {'type': 'text', 'data': 'Final.'}, END)\n",
            status={"calls": 5, "effort": "high"})
        self.assertEqual((status["state"], status.get("reason")), ("complete", None))
        log = (self.root / "events.jsonl").read_bytes()
        self.assertLessEqual(len(log), runner.OUTPUT_LIMIT)
        rows = [json.loads(row) for row in log.splitlines()]
        self.assertEqual(status["relay"], {"calls": 5, "effort": "high", "sent_effort": None,
                                           "stream_bytes": rows[-1]["bytes"]})
        self.assertGreater(rows[-1]["bytes"], 20 * 1024 * 1024)
        self.assertEqual(rows[-1]["counts"]["tool_call"], 2401)
        self.assertIn("ae_log_gap", [row["type"] for row in rows])
        self.assertTrue(rows[1]["input"]["command"].startswith("cmd0 "))
        self.assertEqual(rows[2]["exit_code"], 1)
        self.assertIn(b"END2399", log)
        report = (self.root / "report.txt").read_bytes()
        self.assertLessEqual(len(report), provider.REPORT_LIMIT)
        self.assertTrue(report.startswith(provider.GROK_OMITTED.encode()) and report.endswith(b"Final.\n"))

    def test_events_are_validated_on_arrival(self):
        began = time.monotonic()
        status = self.run_turn("emit(START, {'type': 'mystery'})\ntime.sleep(30)\n")
        self.assertIn("unrecognized event", status["reason"])
        self.assertLess(time.monotonic() - began, 15)
        self.assertIn("ae_stream", (self.root / "events.jsonl").read_text())

    def test_stream_limits(self):
        code = "emit(START, {'type': 'text', 'data': 'x' * 5000}, {'type': 'text', 'data': 'y'}, END)\n"
        for name, value, reason in (("LINE_LIMIT", 1000, "line size"), ("STREAM_LIMIT", 1000, "stream size"),
                                    ("EVENT_LIMIT", 2, "event count")):
            with self.subTest(name=name), patch.object(grok, name, value):
                for leftover in ("events.jsonl", "stderr.log"):
                    (self.root / leftover).unlink(missing_ok=True)
                self.assertIn(reason, self.run_turn(code)["reason"])
        with patch.object(grok, "NESTING_LIMIT", 3), self.assertRaisesRegex(grok.GrokError, "nested"):
            grok.parse(b'{"type":"x","a":[[],[],[]]}', runner.strict_object)
        with self.assertRaisesRegex(grok.GrokError, "invalid provider event JSON"):
            grok.parse(b"[" * 200000, runner.strict_object)
        with patch.object(grok, "NESTING_LIMIT", 10):
            self.assertEqual(grok.parse(lines(text('a,"b\\' * 50)), runner.strict_object)["type"], "text")
            with self.assertRaisesRegex(grok.GrokError, "nested"):
                grok.parse(lines({"type": "x", "a": [0] * 50}), runner.strict_object)
        # A write of the largest worker file fits in one event.
        self.assertGreaterEqual(grok.LINE_LIMIT, 5 * 4 * 1024 * 1024)

    def test_log_keeps_search_and_background_results(self):
        out = io.BytesIO()
        log = grok.Log(out)
        for output in ({"type": "ListDir", "Content": {"content": "listed.py", "absolute_root_path": ""}},
                       {"type": "GrepSearch", "stdout": list(b"./found.py"), "exit_code": 0},
                       {"type": "GrepSearch", "stdout": [], "match_count": 2,
                        "file_matches": [{"path": "/workspace/hit.py"}]},
                       {"type": "TaskOutput", "Result": {"exit_code": 4, "output": "late"}}):
            log.event({"type": "tool_call_update", "toolCallId": "1", "status": "completed", "content": [],
                       "rawOutput": output})
        rows = [json.loads(row) for row in out.getvalue().splitlines()]
        self.assertEqual([row["output"] for row in rows],
                         ["listed.py", "./found.py", "2 matches: /workspace/hit.py", "late"])
        self.assertEqual(rows[3]["exit_code"], 4)

    def test_empty_search_is_tolerated_but_results_are_not(self):
        def search(content):
            turn = provider.Turn("grok", frozenset(provider.grok_tools("inspect")))
            turn.feed(lines(START, tool(name="glob", target_directory="../*"),
                            {"type": "tool_call_update", "toolCallId": "c1", "status": "completed", "content": [],
                             "locations": [], "rawOutput": {"type": "ListDir", "Content": {
                                 "content": content, "absolute_root_path": ""}}}, text("ok"), END))
            return turn.finish()
        self.assertEqual(search(""), b"ok\n")
        with self.assertRaisesRegex(provider.ProviderError, "outside"):
            search("../etc/hosts")

    def test_unknown_tool_may_only_fail(self):
        def turn(*events):
            subject = provider.Turn("grok", provider.GrokShellScope(provider.grok_tools("edit")))
            subject.feed(lines(START, dict(tool(name="todo_write"), status="pending"), *events, text("ok"), END))
            return subject.finish()
        update = {"type": "tool_call_update", "toolCallId": "c1"}
        self.assertEqual(turn(dict(update, status=None), dict(update, status="failed")), b"ok\n")
        for events in ((), (dict(update, status="completed"),), (dict(update, status="in_progress"),)):
            with self.assertRaisesRegex(provider.ProviderError, "tool or MCP scope"):
                turn(*events)

    def test_stream_memory_stays_bounded(self):
        turn = provider.Turn("grok", provider.GrokShellScope(provider.grok_tools("edit")))
        with open(os.devnull, "wb") as sink:
            stream = grok.Stream(turn, sink, runner.strict_object)
            stream.feed(lines(START))
            chunk = lines(tool(name="run_terminal_command", command="c" * 500),
                          {"type": "tool_call_update", "toolCallId": "c1", "status": "completed",
                           "rawOutput": {"output_for_prompt": "o" * 9000}}, text("n" * 2000))
            tracemalloc.start()
            # Enough records that an unbounded log or report would exceed the bound.
            for _ in range(3000):
                stream.feed(chunk)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        self.assertGreater(stream.bytes, 20 * 1024 * 1024)
        self.assertLess(peak, 6 * 1024 * 1024)

    def test_final_report_limit_is_strict(self):
        for size in (provider.REPORT_LIMIT, 5 * provider.REPORT_LIMIT):
            turn = provider.Turn("grok", frozenset({"read_file"}))
            with self.assertRaisesRegex(provider.ProviderError, "exceeds the size limit"):
                turn.feed(lines(START, text("x" * size), END))
                turn.finish()
        turn = provider.Turn("grok", frozenset({"read_file"}))
        turn.feed(lines(START, text("x" * (5 * provider.REPORT_LIMIT)), tool(), text("done"), END))
        self.assertEqual(turn.finish(), provider.GROK_OMITTED.encode() + b"done\n")

    def test_unterminated_line_fails(self):
        status = self.run_turn("emit(START, {'type': 'text', 'data': 'x'}, END)\nsys.stdout.write('{')\n")
        self.assertIn("complete turn", status["reason"])

    def test_shell_scope_accepts_companions_only_with_a_shell(self):
        events = [START, tool(name="get_command_or_subagent_output"),
                  dict(tool(name="Edit `n.ipynb`", path="n.ipynb"), kind="edit"),
                  tool(name="read_file", target_file="/home/worker/.grok/out.log"),
                  {"type": "tool_call_update", "toolCallId": "c1", "status": "completed"}, text("ok"), END]
        turn = provider.Turn("grok", provider.GrokShellScope(provider.grok_tools("edit")))
        turn.feed(lines(*events))
        self.assertEqual(turn.finish(), b"ok\n")
        done = {"type": "tool_call_update", "toolCallId": "c1", "status": "completed"}
        for scope, event in ((frozenset(provider.grok_tools("inspect")), events[1]),
                             (provider.GrokShellScope(provider.grok_tools("edit")), tool(name="web_search")),
                             (provider.GrokShellScope(provider.grok_tools("edit")),
                              dict(tool(name="Edit `x`"), kind="fetch"))):
            with self.assertRaisesRegex(provider.ProviderError, "tool or MCP scope"):
                provider.Turn("grok", scope).feed(lines(START, event, done))

    def test_guide_and_token_redaction(self):
        status = self.run_turn("data = sys.stdin.read()\nassert 'private sandbox' in data and data.endswith('brief\\n')\n"
                               f"emit(START, {{'type': 'tool_call', 'toolCallId': '1', 'toolName': 'write', "
                               f"'rawInput': {{'content': {TOKEN!r}}}}}, {{'type': 'text', 'data': 'ok'}}, END)\n")
        self.assertEqual(status["state"], "complete")
        self.assertNotIn(TOKEN, (self.root / "events.jsonl").read_text())

    def test_guide_replaces_the_legacy_report_file(self):
        self.assertIn(".ae-report.md", (ROOT / "templates" / "inv.md").read_text())
        status = self.run_turn("data = sys.stdin.read()\n"
                               "assert 'Write no report file' in data and '.ae-report.md' in data\n"
                               "emit(START, {'type': 'text', 'data': 'ok'}, END)\n")
        self.assertEqual(status["state"], "complete")

    def test_prompt_arrives_through_a_pipe(self):
        status = self.run_turn("import stat\nassert stat.S_ISFIFO(os.fstat(0).st_mode)\n"
                               "assert sys.stdin.read().endswith('brief\\n')\n"
                               "emit(START, {'type': 'text', 'data': 'ok'}, END)\n")
        self.assertEqual(status["state"], "complete")
        with grok.prompt_pipe(b"x" * 300000) as pipe:
            self.assertEqual(len(pipe.read()), 300000)

    def test_overgrown_tree_is_discarded(self):
        with patch.object(grok, "TREE_BYTES", 100000):
            status = self.run_turn(f"open({str(self.root / 'tree' / 'big')!r}, 'wb').write(b'x' * 200000)\n"
                                   "emit(START, {'type': 'text', 'data': 'ok'}, END)\n")
        self.assertIn("size limit", status["reason"])
        self.assertEqual(list((self.root / "tree").iterdir()), [])

    def test_tree_that_remains_is_reported(self):
        (self.root / "tree").mkdir()
        (self.root / "tree" / "big").write_bytes(b"x" * 200000)
        unlink = os.unlink

        def refuse(path, **where):
            if where:
                raise PermissionError(1, "no")
            unlink(path)
        with patch.object(grok, "TREE_BYTES", 100000), patch.object(grok.os, "unlink", refuse):
            status = self.run_turn("emit(START, {'type': 'text', 'data': 'ok'}, END)\n")
        self.assertEqual(status["state"], "failed")
        self.assertIn("could not be emptied", status["reason"])

    def test_tree_that_remains_is_reported_after_stop_and_timeout(self):
        (self.root / "tree").mkdir()
        (self.root / "tree" / "big").write_bytes(b"x" * 200000)
        left = "Grok worker tree broke a limit and could not be emptied; remove it by hand"
        for state, first, timeout in (("interrupted", "stopped", 30), ("timed_out", "time limit", 1)):
            tried = []

            def refuse(_tree):
                tried.append(True)
                time.sleep(1.1 if state == "timed_out" else 0)
                raise grok.GrokError(left)
            for name in ("stderr.log", "events.jsonl", "status.json"):
                (self.root / name).unlink(missing_ok=True)
            with patch.object(grok, "TREE_BYTES", 100000), patch.object(grok, "discard_tree", refuse):
                status = self.run_turn("emit(START)\ntime.sleep(30)\n", timeout=timeout, cancelled=lambda: state == "interrupted" and bool(tried))
            self.assertEqual(status["state"], state)
            self.assertIn(first, status["reason"])
            self.assertTrue(status["reason"].endswith("; " + left), status["reason"])

    def test_relay_reason_replaces_client_errors(self):
        status = self.run_turn("emit(START, {'type': 'error', 'message': 'forged'})\n",
                               status={"error": "rate", "retry_after": 9, "fatal": False})
        self.assertEqual(status["reason"], grok.REASONS["rate"] + " (Retry-After 9 s)")

    def test_relay_reason_replaces_nonzero_exit(self):
        status = self.run_turn("emit(START)\nsys.exit(1)\n", status={"error": "context"})
        self.assertEqual(status["reason"], grok.REASONS["context"])

    def test_relay_reason_replaces_an_unfinished_turn(self):
        status = self.run_turn("emit(START)\n", status={"error": "context"})
        self.assertEqual(status["reason"], grok.REASONS["context"])

    def test_relay_loss_keeps_its_own_reason(self):
        with patch.object(grok.Session, "__call__", lambda _self: False):
            status = self.run_turn("time.sleep(30)\n", status={"error": "server"})
        self.assertEqual(status["reason"], "Grok credential relay stopped")

    def test_fatal_relay_reason_ends_a_hanging_turn(self):
        status = self.run_turn("emit(START)\ntime.sleep(30)\n", status={"error": "key", "fatal": True})
        self.assertEqual((status["state"], status["reason"]), ("failed", grok.REASONS["key"]))

    def test_timeout_has_a_reason(self):
        status = self.run_turn("emit(START)\ntime.sleep(30)\n", timeout=1, status={"error": "server"})
        self.assertEqual(status["state"], "timed_out")
        self.assertIn("time limit of 1 s", status["reason"])
        self.assertIn(grok.REASONS["server"], status["reason"])

    def test_stop_has_a_reason(self):
        status = self.run_turn("time.sleep(30)\n", cancelled=lambda: True)
        self.assertEqual(status["state"], "interrupted")
        self.assertIn("stopped", status["reason"])

    def test_refused_namespace_has_a_reason(self):
        self.assertIn("namespace failed", self.run_turn("sys.exit(97)\n")["reason"])

    def test_noisy_stderr_is_bounded(self):
        status = self.run_turn("sys.stderr.write('e' * 3000000)\nemit(START, {'type': 'text', 'data': 'ok'}, END)\n")
        self.assertEqual(status["state"], "complete")
        self.assertEqual((self.root / "stderr.log").stat().st_size, grok.LOG_LIMIT)

    def test_other_providers_keep_their_limits(self):
        self.assertEqual((runner.OUTPUT_LIMIT, provider.REPORT_LIMIT, provider.PROBE_SECONDS), (2097152, 24576, 15))

        @contextmanager
        def runtime(*_args):
            yield [sys.executable, "-c", "import sys; sys.stdout.write(' ' * 2200000)"], [], [], (), frozenset()

        with patch.object(provider, "runtime", runtime), patch.dict(sys.modules, {"grok": None}):
            provider.run(self.root, self.root, {"provider": "codex", "mode": "inspect", "timeout_seconds": 20},
                         b"x", lambda _r: {}, lambda: False)
        status = json.loads((self.root / "status.json").read_text())
        self.assertEqual(status["reason"], "provider exceeded the log size limit")
        self.assertNotIn("relay", status)


class DoctorTest(Temp):
    def setUp(self):
        super().setUp()
        self.key = self.root / "key"
        self.key.write_text(KEY + "\n")
        self.key.chmod(0o600)
        self.up = self.upstream()
        self.up.reply = (200, {}, b'{"data": [{"id": "grok-4.7"}]}')

    def check(self, version=b"grok 1.0.122 (6601fc1d2a9d) [stable]", box=0, **settings):
        def boxed(_p, _g, binary, _command):
            return Mock(returncode=box, stdout=version if binary else b"")
        out = io.StringIO()
        with patch.object(grok_doctor, "boxed", boxed), redirect_stdout(out):
            ok = grok_doctor.remote({"auth": str(self.key), "bin": sys.executable, **settings}, self.url)
        self.assertNotIn(KEY, out.getvalue())
        return ok, out.getvalue()

    def test_ready(self):
        ok, out = self.check()
        self.assertTrue(ok, out)
        for part in ("binary", "build", "1.0.122 (6601fc1d2a9d)", "bubblewrap", "mode 0600", "accepts the key",
                     "grok-4.7 is available", "grok worker: ready"):
            self.assertIn(part, out)

    def test_each_failure_is_named(self):
        self.assertIn("9.9.9 (abc): Grok version has not passed", self.check(version=b"grok 9.9.9 (abc)")[1])
        self.assertIn("NOT READY (bubblewrap, build)", self.check(box=1)[1])
        self.assertIn("NOT READY (binary, build)", self.check(bin="/missing/grok")[1])
        self.assertIn(grok.REASONS["model"], self.check(model="grok-4.5")[1])
        self.assertIn("NOT READY (model, effort)", self.check(model="grok-5", effort="max")[1])
        self.assertIn("NOT READY (key file, API)", self.check(auth=KEY)[1])
        self.up.reply = (400, {}, b"Incorrect API key provided " + KEY.encode())
        self.assertIn(grok.REASONS["key"], self.check()[1])
        self.key.chmod(0o644)
        self.assertIn("(mode 0644)", self.check()[1])

    def test_bundle_runs_from_memory_and_writes_nothing(self):
        work = self.root / "empty"
        work.mkdir()
        done = subprocess.run([sys.executable, "-E", "-s", "-B", "-"], cwd=work, capture_output=True, timeout=60,
                              input=grok_doctor.bundle({"auth": "/missing/key", "bin": "/missing/grok"}))
        self.assertIn(b"grok worker: NOT READY", done.stdout, done.stderr)
        self.assertEqual(list(work.iterdir()), [])

    def test_probe_uses_the_worker_namespace_without_host_files(self):
        with patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable), \
                patch.object(grok_doctor.subprocess, "run") as run:
            grok_doctor.boxed(provider, grok, None, ["/bin/true"])
        args = run.call_args[0][0]
        self.assertIn("--unshare-net", args)
        self.assertFalse([arg for arg in args if arg.startswith(("/ae-etc", "/ae-tree"))])
        self.assertEqual(len(run.call_args[1]["pass_fds"]), 5)

    def test_laptop_side_hides_keys_and_uses_a_standby(self):
        out = io.StringIO()
        reply = Mock(returncode=0, stdout=f"  {KEY}\n  grok worker: ready\n".encode())
        with patch.object(sys, "argv", ["d", "--host", "h", "--job", "42"]), \
                patch.object(grok_doctor.subprocess, "run", return_value=reply) as run, redirect_stdout(out):
            grok_doctor.main()
        self.assertIn("srun --jobid=42 --overlap", run.call_args[0][0][-1])
        self.assertNotIn(KEY, out.getvalue())


class CanaryTest(unittest.TestCase):
    def test_canary_prints_an_entry_only_after_a_pass(self):
        for passed in (True, False):
            out = io.StringIO()
            with patch.object(sys, "argv", ["c", "--grok", sys.executable]), \
                    patch.object(provider.sys, "platform", "linux"), patch.object(provider, "BWRAP", sys.executable), \
                    patch.object(grok_canary.ctypes, "CDLL"), patch.object(grok_canary.os, "umask"), \
                    patch.object(grok_canary.subprocess, "run", return_value=Mock(stdout=b"grok 3.1 (abc123)")), \
                    patch.object(grok_canary.Canary, "all", return_value=passed), redirect_stdout(out):
                self.assertEqual(grok_canary.main(), 0 if passed else 1)
            self.assertEqual('"3.1": "abc123",' in out.getvalue(), passed)
            self.assertNotIn("3.1", provider.GROK_VERSIONS)

    def test_canary_marker_works_in_inspect_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            canary = grok_canary.Canary(Path(tmp), "/grok", provider, relay, grok)
            self.assertFalse(grok_canary.RAN.startswith(provider.WORK))
            directory, name = os.path.split(grok_canary.RAN)
            with patch.object(provider, "grok_namespace", lambda *_a: ["bwrap"]), canary.planted():
                args = provider.grok_namespace()
            self.assertEqual(args[args.index(directory) - 2:args.index(directory)], ["--bind", str(canary.marker)])

            def raw(_script, _files, trust=False, mode="inspect"):
                if trust or mode == "inspect":
                    (canary.marker / name).touch()
                return 0, [{"messages": [{"role": "user", "content": "AECANARYA1 AECANARYA2 AECANARYA3"},
                                         {"role": "tool", "tool_call_id": "1", "content": "x"},
                                         {"role": "tool", "tool_call_id": "2", "content": "x"}]
                            if trust else [{"role": "tool", "tool_call_id": str(i), "content": "x"} for i in "12"]}], None

            def run(_script, mode="inspect", **_k):
                if mode == "edit":
                    (canary.marker / name).touch()
                return {"state": "failed"}, [], None, None
            canary.raw, canary.run = raw, run
            with redirect_stdout(io.StringIO()):
                canary.project()
            self.assertEqual({key: value["passed"] for key, value in canary.report.items()}, {
                "harness refuses project files": True, "control: trusted tree loads canaries": True,
                "control: marker is visible": True, "inspect: untrusted tree loads no canary": False,
                "edit: untrusted tree loads no canary": True})

    def test_canary_reads_both_result_forms(self):
        log = [{"messages": [{"role": "tool", "tool_call_id": "1", "content": '"a\\nb"'},
                             {"role": "tool", "tool_call_id": "2", "content": "plain"}]}]
        self.assertEqual(grok_canary.results(log), ["a\nb", "plain"])
        compile(grok_canary.PROBE, "probe", "exec")
        compile(grok_canary.SPAWN, "spawn", "exec")


if __name__ == "__main__":
    unittest.main(verbosity=2)
