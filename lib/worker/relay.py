#!/usr/bin/env python3
"""Relay one Grok worker attempt to the fixed xAI API without exposing the key."""
import argparse
import hmac
import http.client
import json
import os
import signal
import socket
import ssl
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

UPSTREAM_HOST = "api.x.ai"
UPSTREAM_PORT = 443
ALLOWED = {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}
REQUEST_LIMIT = 8 * 1024 * 1024
IDLE_TIMEOUT = 30
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
       "te", "trailers", "transfer-encoding", "upgrade", "host", "authorization",
       "content-length"}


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
    if (not key or any(char.isspace() for char in key) or key[0] in "{["
            or "auth.json" in Path(path).name):
        raise RelayError("Grok worker credential must be a dedicated API key")
    return key


def read_token(fd):
    data = os.read(fd, 256)
    os.close(fd)
    token = data.decode("ascii").strip()
    if not token or any(char.isspace() for char in token) or len(token) > 128:
        raise RelayError("relay token is missing")
    return token


class Relay(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, key, token, model, upstream):
        super().__init__(("127.0.0.1", 0), Handler)
        self.key = key
        self.token = token
        self.model = model
        self.upstream = upstream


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
        try:
            self._relay()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            return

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
        path = urlsplit(self.path).path
        if urlsplit(self.path).query or (self.command, path) not in ALLOWED:
            self.refuse(404)
            return
        length = self.headers.get("Content-Length")
        if self.command == "GET":
            if length not in (None, "0"):
                self.refuse(413)
                return
            body = b""
        else:
            if length is None or not length.isdigit():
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
                payload = json.loads(body.decode("utf-8"))
            except (ValueError, UnicodeError):
                self.refuse(400)
                return
            if not isinstance(payload, dict) or payload.get("model") != self.server.model:
                self.refuse(403)
                return
        self.forward(path, body)

    def forward(self, path, body):
        parsed = urlsplit(self.server.upstream)
        headers = {key: value for key, value in self.headers.items()
                   if key.lower() not in HOP}
        headers["Host"] = parsed.hostname
        headers["Authorization"] = "Bearer " + self.server.key
        headers["Connection"] = "close"
        if body:
            headers["Content-Length"] = str(len(body))
        if parsed.scheme == "https":
            connection = http.client.HTTPSConnection(
                parsed.hostname, parsed.port or 443, timeout=120,
                context=ssl.create_default_context())
        elif parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=120)
        else:
            self.refuse(502)
            return
        headers_sent = False
        try:
            connection.request(self.command, path, body=body or None, headers=headers)
            response = connection.getresponse()
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() not in HOP:
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            headers_sent = True
            while True:
                chunk = response.read1(65_536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException, ssl.SSLError):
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


def serve(auth_file, token, model, ready_fd, upstream):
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
