#!/usr/bin/env python3
"""Relay one Grok worker attempt to the fixed xAI API without exposing the key."""
import argparse
import email.utils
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
EFFORTS = ("low", "medium", "high", "xhigh")
# Bounds for one attempt. A shell inside the namespace can use the relay token.
CALL_LIMIT = 1000
ATTEMPT_BYTES_LIMIT = 512 * 1024 * 1024
ATTEMPT_RESPONSE_LIMIT = 128 * 1024 * 1024
TOKEN_LIMIT = 131_072
# Bounds the memory that parsing one request can take.
STRUCTURE_LIMIT = 200_000
CONNECTION_LIMIT = 32
ERROR_BODY_LIMIT = 16 * 1024
RETRY_AFTER_LIMIT = 300
# Grok retries a server error for minutes. Stop the attempt after this many in a row.
TRANSIENT_LIMIT = 6
FATAL = {"key", "credit", "model", "budget"}
TRANSIENT = {"rate", "server", "unreachable"}
KEY_MARKS = ("incorrect api key", "invalid api key", "invalid_api_key", "api key is invalid",
             "api key is disabled", "api key is blocked", "api key has been", "no credentials presented",
             "bad credentials")
CREDIT_MARKS = ("credits", "spending limit")
CONTENT_MARKS = ("content moderation", "usage guidelines", "safety check")
CONTEXT_MARKS = ("input_too_large", "context window", "context length", "context_length",
                 "maximum prompt length", "maximum context", "prompt is too long", "too many tokens")
MODEL_MARKS = ("does not exist", "does not have access", "do not have access", "not have access",
               "model not found", "model_not_found", "no access", "access to the model")
MODEL_ERROR = re.compile(r"^(?:the )?model \S+ (?:does not exist|is not available|not found)"
                         r"|^model not found|^model_not_found|not have access to (?:the |this )?model")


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


def structure(data):
    """Count the values that parsing creates. Punctuation inside strings is free."""
    def count(part):
        return part.count(b"{") + part.count(b"[") + part.count(b",")
    found = count(data)
    if found <= STRUCTURE_LIMIT:
        return found
    bare = data.replace(b"\\\\", b"").replace(b'\\"', b"")
    if bare.count(b'"') > 2 * STRUCTURE_LIMIT:
        return found
    return count(b"".join(bare.split(b'"')[::2]))


def error_text(text):
    """The message of a JSON error, so that a pattern can match its start."""
    try:
        found = json.loads(text)
    except (ValueError, RecursionError):
        return text.strip()
    if isinstance(found, dict):
        found = found.get("error", found.get("message", ""))
        if isinstance(found, dict):
            found = " ".join(str(found.get(name) or "") for name in ("code", "message"))
    return found.strip() if isinstance(found, str) else ""


def classify(status, body):
    """Map an upstream error to one fixed code. The body itself is never kept."""
    text = body[:ERROR_BODY_LIMIT].decode("utf-8", "replace").lower()
    if status == 401:
        return "key"
    if status == 429:
        return "rate"
    if status >= 500:
        return "server"
    if status == 413 or (status in (400, 422) and any(mark in text for mark in CONTEXT_MARKS)):
        return "context"
    if status == 404:
        return "model"
    if status == 403:
        if any(mark in text for mark in CONTENT_MARKS):
            return "rejected"
        if any(mark in text for mark in CREDIT_MARKS):
            return "credit"
        if "model" in text and any(mark in text for mark in MODEL_MARKS):
            return "model"
        return "key"
    if status in (400, 422):
        # A validation error can quote the request. Match only known messages.
        message = error_text(text)
        if MODEL_ERROR.search(message):
            return "model"
        if status == 400 and any(message.startswith(mark) for mark in KEY_MARKS):
            return "key"
    return "rejected"


def retry_after(value, now=None):
    """Return a bounded whole number of seconds, or None for anything else."""
    if not isinstance(value, str) or len(value) > 64:
        return None
    value = value.strip()
    if re.fullmatch(r"[0-9]{1,9}", value, re.ASCII):
        seconds = int(value)
    else:
        try:
            when = email.utils.parsedate_to_datetime(value)
            if when.tzinfo is None:
                return None
            seconds = int(when.timestamp() - (time.time() if now is None else now))
        except (TypeError, ValueError, OverflowError, IndexError):
            return None
    return max(1, min(seconds, RETRY_AFTER_LIMIT))


def connect(upstream, timeout):
    parsed = urlsplit(upstream)
    if parsed.scheme == "https":
        return http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=timeout,
                                           context=ssl.create_default_context())
    if parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost"):
        return http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=timeout)
    return None


def access(key, model, upstream=f"https://{UPSTREAM_HOST}", timeout=20):
    """Check the key and the model with one read-only call. Return a fixed code."""
    connection = connect(upstream, timeout)
    if connection is None:
        return "unreachable"
    try:
        connection.request("GET", "/v1/models", headers={
            "Authorization": "Bearer " + key, "Accept": "application/json",
            "Accept-Encoding": "identity", "User-Agent": "ae-grok-relay", "Connection": "close"})
        response = connection.getresponse()
        if response.status != 200:
            return classify(response.status, response.read(ERROR_BODY_LIMIT))
        found = json.loads(response.read(4 * 1024 * 1024))
        names = set()
        for item in found["data"]:
            names.add(item["id"])
            names.update(alias for alias in item.get("aliases") or [] if isinstance(alias, str))
        return "ok" if model in names else "model"
    except (OSError, http.client.HTTPException, ssl.SSLError):
        return "unreachable"
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return "server"
    finally:
        connection.close()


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
        self.connections = threading.BoundedSemaphore(CONNECTION_LIMIT)
        self.parsing = threading.Lock()
        self.effort = None
        self.status_file = None
        self.lock = threading.Lock()
        self.calls = self.sent = self.received = 0
        self.error = None
        self.failures = 0
        self.wait = None
        self.sent_effort = None

    def handle_error(self, _request, _client_address):
        return

    def process_request(self, request, client_address):
        # Bound the threads that unauthenticated connections can start.
        if not self.connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def configure(self, effort=None, status_file=None):
        if effort is not None and effort not in EFFORTS:
            raise RelayError("relay effort is invalid")
        self.effort, self.status_file = effort, status_file
        with self.lock:
            self.publish()
        return self

    def publish(self):
        if not self.status_file:
            return
        fatal = self.error in FATAL or (self.error in TRANSIENT and self.failures >= TRANSIENT_LIMIT)
        record = {"calls": self.calls, "effort": self.effort, "sent_effort": self.sent_effort,
                  "error": self.error,
                  "failures": self.failures, "fatal": fatal, "retry_after": self.wait}
        temporary = self.status_file + ".new"
        with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w") as out:
            json.dump(record, out)
        os.replace(temporary, self.status_file)

    def spend(self, size):
        with self.lock:
            if self.error in FATAL and self.status_file:
                return False
            if self.calls >= CALL_LIMIT or self.sent + self.received + size > ATTEMPT_BYTES_LIMIT:
                self.error, self.failures, self.wait = "budget", self.failures + 1, None
                self.publish()
                return False
            self.calls += 1
            self.sent += size
            self.publish()
            return True

    def charge(self, size):
        """Charge a refused request, so that refusals cannot keep the relay busy for free."""
        with self.lock:
            self.sent += size
            if self.sent + self.received > ATTEMPT_BYTES_LIMIT and self.error not in FATAL:
                self.error, self.failures, self.wait = "budget", self.failures + 1, None
                self.publish()

    def count(self, size):
        with self.lock:
            self.received += size
            if self.sent + self.received > ATTEMPT_BYTES_LIMIT or self.received > ATTEMPT_RESPONSE_LIMIT:
                self.error, self.failures, self.wait = "budget", self.failures + 1, None
                self.publish()
                raise RelayError("attempt exceeds its transfer limit")

    def accepted(self):
        """Record the effort of a request that the upstream accepted."""
        with self.lock:
            if self.effort is not None and self.sent_effort != self.effort:
                self.sent_effort = self.effort
                self.publish()

    def outcome(self, error=None, wait=None):
        with self.lock:
            if self.error in FATAL and self.status_file:
                return
            if error is None and self.error is None:
                return
            self.failures = 0 if error is None else self.failures + 1
            self.error, self.wait = error, wait
            self.publish()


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
            with self.server.parsing:
                refusal, body = self.checked(body)
            if refusal:
                self.server.charge(size)
                self.refuse(refusal)
                return
        if not self.server.spend(len(body)):
            self.refuse(403)
            return
        self.forward(path, body)

    def checked(self, body):
        """Return (refusal status, None) or (None, the body to forward)."""
        if structure(body) > STRUCTURE_LIMIT:
            return 413, None
        try:
            payload = json.loads(body.decode("utf-8"), object_pairs_hook=unique,
                                 parse_constant=refuse_constant)
        except (ValueError, UnicodeError, RecursionError):
            return 400, None
        if not isinstance(payload, dict) or payload.get("model") != self.server.model:
            return 403, None
        try:
            if not safe_request(payload):
                return 403, None
            if self.server.effort is not None:
                # The manifest decides the effort. The client cannot change it.
                payload["reasoning_effort"] = self.server.effort
            for name in ("max_tokens", "max_completion_tokens"):
                if type(payload.get(name)) in (int, float) and payload[name] > TOKEN_LIMIT:
                    payload[name] = TOKEN_LIMIT
            # Forward the checked object, so the upstream parses the same request.
            return None, json.dumps(payload, allow_nan=False).encode("ascii")
        except (TypeError, ValueError, RecursionError):
            return 403, None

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
        connection = connect(self.server.upstream, UPSTREAM_TIMEOUT)
        if connection is None:
            self.refuse(502)
            return
        headers_sent = False
        try:
            connection.request(self.command, path, body=body or None, headers=headers)
            response = connection.getresponse()
            if not 200 <= response.status < 300:
                # Upstream error text can quote the credential. Send a fixed one.
                status = response.status if 400 <= response.status < 600 else 502
                try:
                    detail = response.read(ERROR_BODY_LIMIT)
                except (OSError, http.client.HTTPException):
                    detail = b""
                code = classify(status, detail)
                wait = retry_after(response.getheader("Retry-After")) if code in TRANSIENT else None
                # Record the cause before the client can react to it.
                self.server.outcome(code, wait)
                message = json.dumps({"error": f"upstream returned HTTP {status}"}).encode()
                self.send_response(status)
                if wait is not None:
                    self.send_header("Retry-After", str(wait))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(message)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(message)
                return
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                self.server.outcome("server")
                self.refuse(502)
                return
            if self.command == "POST":
                self.server.accepted()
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
                self.server.count(len(chunk))
                self.chunk(redactor.feed(chunk))
            if response.length:
                raise RelayError("upstream response ended early")
            self.chunk(redactor.held)
            if self.command == "POST":
                # Only a complete response ends a run of failures.
                self.server.outcome()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (OSError, http.client.HTTPException, ssl.SSLError, RelayError) as error:
            if headers_sent:
                if not isinstance(error, (BrokenPipeError, ConnectionResetError)):
                    self.server.outcome("server")
                # A second status line would land in the body. Close instead.
                self.close_connection = True
                try:
                    self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return
            self.server.outcome("unreachable")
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


def serve(auth_file, token, model, ready_fd, upstream, effort=None, status_file=None):
    parent = os.getppid()
    key = read_key(auth_file)
    server = Relay(key, token, model, upstream).configure(effort, status_file)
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
    parser.add_argument("--effort", choices=EFFORTS)
    parser.add_argument("--status-file")
    args = parser.parse_args()
    if not args.model or any(char.isspace() for char in args.model) or len(args.model) > 128:
        raise RelayError("relay model is invalid")
    serve(args.auth_file, read_token(args.token_fd), args.model, args.ready_fd,
          f"https://{UPSTREAM_HOST}", args.effort, args.status_file)


if __name__ == "__main__":
    try:
        main()
    except (RelayError, OSError, ValueError) as error:
        sys.exit(f"ae grok relay: {error}")
