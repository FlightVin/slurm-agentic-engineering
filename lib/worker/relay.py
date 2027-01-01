#!/usr/bin/env python3
"""Relay one Grok worker attempt to the fixed xAI API without exposing the key."""
import argparse
import hmac
import http.client
import json
import os
import re
import signal
import socket
import ssl
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

UPSTREAM_HOST = "api.x.ai"
UPSTREAM_PORT = 443
ALLOWED = {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}
REQUEST_LIMIT = 8 * 1024 * 1024
RESPONSE_LIMIT = 64 * 1024 * 1024
IDLE_TIMEOUT = 30
UPSTREAM_TIMEOUT = 300
LIFETIME_LIMIT = 3900
CONCURRENCY_LIMIT = 8
KEY_FORMAT = re.compile(r"xai-[A-Za-z0-9_-]{8,256}", re.ASCII)
LENGTH_FORMAT = re.compile(r"[0-9]{1,12}", re.ASCII)
# Only these Chat Completions fields reach the upstream. Server-side search
# and tool fields stay out, because they would give the worker web access.
FIELDS = {"model", "messages", "stream", "stream_options", "tools", "tool_choice",
          "parallel_tool_calls", "max_tokens", "max_completion_tokens", "temperature",
          "top_p", "stop", "seed", "reasoning_effort", "response_format",
          "frequency_penalty", "presence_penalty"}
ROLES = {"system", "developer", "user", "assistant", "tool"}


class RelayError(ValueError):
    """A fixed diagnostic that never includes a key, token or body."""


def read_key(path):
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise RelayError("configure an absolute provider credential file")
    try:
        handle = os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    except OSError as error:
        raise RelayError("cannot open the configured provider credential file") from error
    info = os.fstat(handle.fileno())
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or not 0 < info.st_size <= 65_536):
        handle.close()
        raise RelayError("provider credential file must be a nonempty private regular file owned by this user")
    try:
        raw = handle.read(65_537)
    finally:
        handle.close()
    if len(raw) > 65_536:
        raise RelayError("provider credential file must be a nonempty private regular file owned by this user")
    try:
        text = raw.decode("utf-8")
    except UnicodeError as error:
        raise RelayError("Grok worker credential must be a dedicated API key") from error
    key = text.strip()
    if not KEY_FORMAT.fullmatch(key) or "auth.json" in Path(path).name:
        raise RelayError("Grok worker credential must be a dedicated API key")
    return key


def read_token(fd):
    data = os.read(fd, 256)
    os.close(fd)
    token = data.decode("ascii").strip()
    if not token or any(char.isspace() for char in token) or len(token) > 128:
        raise RelayError("relay token is missing")
    return token


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def refuse_constant(_name):
    raise ValueError("non-finite JSON number")


def function_tool(tool):
    return (isinstance(tool, dict) and tool.get("type") == "function"
            and set(tool) <= {"type", "function"} and isinstance(tool.get("function"), dict))


def local_part(part):
    """Accept text and inline images. A remote URL would let the upstream fetch it."""
    if not isinstance(part, dict):
        return False
    if part.get("type") == "text":
        return isinstance(part.get("text"), str)
    if part.get("type") == "image_url" and isinstance(part.get("image_url"), dict):
        url = part["image_url"].get("url")
        return isinstance(url, str) and url.startswith("data:image/")
    return False


def safe_message(message):
    if not isinstance(message, dict) or message.get("role") not in ROLES:
        return False
    content = message.get("content")
    if isinstance(content, list):
        if not all(local_part(part) for part in content):
            return False
    elif content is not None and not isinstance(content, str):
        return False
    calls = message.get("tool_calls")
    return calls is None or (isinstance(calls, list) and all(
        isinstance(call, dict) and call.get("type", "function") == "function" for call in calls))


def safe_request(payload):
    tools = payload.get("tools")
    choice = payload.get("tool_choice")
    messages = payload.get("messages")
    return (set(payload) <= FIELDS
            and isinstance(messages, list) and all(safe_message(item) for item in messages)
            and (tools is None or (isinstance(tools, list) and all(map(function_tool, tools))))
            and (choice is None or choice in ("none", "auto", "required") or function_tool(choice)))


class Redactor:
    """Stop a response that echoes the key, also across chunk boundaries."""

    def __init__(self, key):
        self.key = key.encode("ascii")
        self.held = b""

    def feed(self, chunk):
        data = self.held + chunk
        if self.key in data:
            raise RelayError("upstream response contained the credential")
        keep = 0
        for size in range(min(len(self.key) - 1, len(data)), 0, -1):
            if data.endswith(self.key[:size]):
                keep = size
                break
        self.held = data[len(data) - keep:]
        return data[:len(data) - keep]


class Relay(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, key, token, model, upstream):
        super().__init__(("127.0.0.1", 0), Handler)
        self.key = key
        self.token = token
        self.model = model
        self.upstream = upstream
        self.slots = threading.BoundedSemaphore(CONCURRENCY_LIMIT)

    def handle_error(self, _request, _client_address):
        return


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = IDLE_TIMEOUT

    def log_message(self, _format, *_args):
        return

    def do_GET(self):
        self.relay()

    def do_POST(self):
        self.relay()

    def do_PUT(self):
        self.refuse(405)

    def do_DELETE(self):
        self.refuse(405)

    def do_PATCH(self):
        self.refuse(405)

    def do_HEAD(self):
        self.refuse(405)

    def refuse(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def relay(self):
        if not self.server.slots.acquire(blocking=False):
            try:
                self.refuse(429)
            except OSError:
                pass
            return
        try:
            self._relay()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            return
        finally:
            self.server.slots.release()

    def _relay(self):
        peer = self.client_address[0]
        if peer not in ("127.0.0.1", "::1"):
            self.refuse(403)
            return
        offered = self.headers.get("Authorization", "")
        expected = "Bearer " + self.server.token
        try:
            offered_bytes = offered.encode("latin-1")
            expected_bytes = expected.encode("ascii")
        except UnicodeError:
            self.refuse(401)
            return
        if not hmac.compare_digest(offered_bytes, expected_bytes):
            self.refuse(401)
            return
        path = self.path
        if (self.command, path) not in ALLOWED:
            self.refuse(404)
            return
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") is not None or len(lengths) > 1:
            self.refuse(400)
            return
        length = lengths[0] if lengths else None
        if self.command == "GET":
            if length not in (None, "0"):
                self.refuse(413)
                return
            body = b""
        else:
            if length is None or not LENGTH_FORMAT.fullmatch(length):
                self.refuse(411)
                return
            size = int(length)
            if size > REQUEST_LIMIT:
                self.refuse(413)
                return
            body = self.rfile.read(size)
            if len(body) != size:
                self.refuse(400)
                return
            try:
                payload = json.loads(body.decode("utf-8"), object_pairs_hook=unique,
                                     parse_constant=refuse_constant)
            except (ValueError, UnicodeError, RecursionError):
                self.refuse(400)
                return
            if not isinstance(payload, dict) or payload.get("model") != self.server.model:
                self.refuse(403)
                return
            try:
                allowed = safe_request(payload)
                # Forward the checked object, so the upstream parses the same request.
                body = json.dumps(payload, allow_nan=False).encode("ascii")
            except (TypeError, ValueError, RecursionError):
                allowed = False
            if not allowed:
                self.refuse(403)
                return
        self.forward(path, body)

    def chunk(self, data):
        if data:
            self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
            self.wfile.flush()

    def forward(self, path, body):
        parsed = urlsplit(self.server.upstream)
        # Client headers never reach the upstream: some of them select a model.
        headers = {"Host": parsed.hostname, "Authorization": "Bearer " + self.server.key,
                   "Accept": "text/event-stream, application/json",
                   "Accept-Encoding": "identity", "User-Agent": "ae-grok-relay",
                   "Connection": "close"}
        if body:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
        if parsed.scheme == "https":
            connection = http.client.HTTPSConnection(
                parsed.hostname, parsed.port or 443, timeout=UPSTREAM_TIMEOUT,
                context=ssl.create_default_context())
        elif parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port or 80,
                                                    timeout=UPSTREAM_TIMEOUT)
        else:
            self.refuse(502)
            return
        headers_sent = False
        try:
            connection.request(self.command, path, body=body or None, headers=headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                # Upstream error text can quote the credential. Send a fixed one.
                status = response.status if 400 <= response.status < 600 else 502
                message = json.dumps({"error": f"upstream returned HTTP {status}"}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(message)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(message)
                return
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                self.refuse(502)
                return
            kind = response.getheader("Content-Type", "").split(";")[0].strip().lower()
            self.send_response(response.status)
            self.send_header("Content-Type", "text/event-stream" if kind == "text/event-stream"
                             else "application/json")
            # Chunked framing lets the client see a response that ended early.
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            headers_sent = True
            redactor = Redactor(self.server.key)
            total = 0
            while True:
                chunk = response.read1(65_536)
                if not chunk:
                    break
                total += len(chunk)
                if total > RESPONSE_LIMIT:
                    raise RelayError("upstream response exceeds the size limit")
                self.chunk(redactor.feed(chunk))
            if response.length:
                raise RelayError("upstream response ended early")
            self.chunk(redactor.held)
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (OSError, http.client.HTTPException, ssl.SSLError, RelayError):
            if headers_sent:
                # A second status line would land in the body. Close instead.
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return
            if not self.wfile.closed:
                try:
                    self.refuse(502)
                except OSError:
                    return
        finally:
            connection.close()


def watch_parent(server, parent):
    """Stop when the supervisor dies without cleanup, or after the longest attempt."""
    deadline = time.monotonic() + LIFETIME_LIMIT
    while os.getppid() == parent and time.monotonic() < deadline:
        time.sleep(0.5)
    server.shutdown()


def serve(auth_file, token, model, ready_fd, upstream):
    parent = os.getppid()
    key = read_key(auth_file)
    server = Relay(key, token, model, upstream)
    host, port = server.server_address
    if host != "127.0.0.1":
        raise RelayError("relay must listen on loopback")
    def stop(_signum, _frame):
        # shutdown() waits for serve_forever, so it cannot run in this thread.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=watch_parent, args=(server, parent), daemon=True).start()
    os.write(ready_fd, json.dumps({"port": port}).encode("ascii") + b"\n")
    os.close(ready_fd)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        key = None
        server.key = None
        server.token = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth-file", required=True)
    parser.add_argument("--token-fd", type=int, required=True)
    parser.add_argument("--ready-fd", type=int, required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    if not args.model or any(char.isspace() for char in args.model) or len(args.model) > 128:
        raise RelayError("relay model is invalid")
    serve(args.auth_file, read_token(args.token_fd), args.model, args.ready_fd,
          f"https://{UPSTREAM_HOST}")


if __name__ == "__main__":
    try:
        main()
    except (RelayError, OSError, ValueError) as error:
        sys.exit(f"ae grok relay: {error}")
