"""Host-side support for one Grok worker attempt: bridge, filter, stream and status.

Only Grok attempts ship this file. provider.py imports it on the Grok path alone.
"""
import collections
import json
import os
import platform
import re
import selectors
import shutil
import signal
import socket
import stat
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

MIB = 1024 * 1024
# Stream limits. The log stays within the 2 MiB that other providers use.
# Writing one file of 4 MiB can produce an event of about 16 MiB.
LINE_LIMIT = 32 * MIB
STREAM_LIMIT = 512 * MIB
EVENT_LIMIT = 2_000_000
CALL_LIMIT = 20_000
NESTING_LIMIT = 1_000_000
LOG_LIMIT = 2 * MIB
LOG_HEAD = 1 * MIB
LOG_TAIL = 768 * 1024
LOG_FIELD = 600
# Bounds for the host directory that an edit turn can write.
TREE_BYTES = 512 * MIB
TREE_ENTRIES = 20_000
TREE_DEPTH = 64
TREE_SECONDS = 2
BRIDGE_LIMIT = 32
REAP_SECONDS = 10
# Bounds for all processes of the namespace together. Slurm's cgroup is the hard
# memory limit. Stop earlier, so that the supervisor survives to report the cause.
MEMORY_SHARE = 0.9
MEMORY_LIMIT = None
PROCESS_LIMIT = 1024
WATCH_SECONDS = 1
DRAIN_SECONDS = 5

REASONS = {
    "key": "xAI rejected the Grok worker API key; replace the key in AE_GROK_WORKER_AUTH_FILE",
    "credit": "the xAI team of the Grok worker API key has no credits left or reached its spending limit",
    "model": "the Grok worker API key has no access to this model; check AE_GROK_WORKER_MODEL",
    "rate": "xAI rate limit reached for the Grok worker API key; retry later",
    "context": "the Grok worker turn exceeded the model context window; narrow the read scope or the task",
    "server": "xAI server error during the Grok worker turn; retry later",
    "unreachable": "the Grok relay could not reach the xAI API from the compute node",
    "rejected": "xAI rejected a Grok worker request",
    "budget": "the Grok worker attempt used its whole API budget",
}


class GrokError(ValueError):
    """A fixed diagnostic."""


class Token(str):
    """The attempt token, with the settings that the relay enforces."""

    def __new__(cls, value, effort, status_file):
        token = super().__new__(cls, value)
        token.effort, token.status_file = effort, str(status_file)
        return token

    def options(self):
        return ["--effort", self.effort, "--status-file", self.status_file]


# --- system call filter ------------------------------------------------------

# (audit arch, socket, denied calls: keyctl, add_key, request_key, bpf, perf_event_open,
#  userfaultfd, io_uring_setup)
ARCHES = {
    "x86_64": (0xC000003E, 41, (250, 248, 249, 321, 298, 323, 425)),
    "aarch64": (0xC00000B7, 198, (219, 217, 218, 280, 241, 282, 425)),
}
# Unix, IPv4, IPv6 and netlink. Other families, such as vsock, ignore network namespaces.
FAMILIES = (1, 2, 10, 16)


def seccomp_filter(machine=None):
    machine = machine or platform.machine()
    machine = "aarch64" if machine == "arm64" else machine
    if machine not in ARCHES:
        raise GrokError("Grok worker isolation does not support this CPU architecture")
    arch, socket_call, denied = ARCHES[machine]
    load, equal, atleast, ret = 0x20, 0x15, 0x35, 0x06
    allow, refuse, kill = 0x7FFF0000, 0x00050000 | 1, 0x80000000
    program = [(load, 0, 0, 4), (equal, 1, 0, arch), (ret, 0, 0, kill), (load, 0, 0, 0)]
    if machine == "x86_64":
        program += [(atleast, 0, 1, 0x40000000), (ret, 0, 0, refuse)]
    for call in denied:
        program += [(equal, 0, 1, call), (ret, 0, 0, refuse)]
    program += [(equal, 1, 0, socket_call), (ret, 0, 0, allow), (load, 0, 0, 16)]
    for index, family in enumerate(FAMILIES):
        program.append((equal, len(FAMILIES) - index, 0, family))
    program += [(ret, 0, 0, 0x00050000 | 97), (ret, 0, 0, allow)]
    return b"".join(struct.pack("=HBBI", *item) for item in program)


# --- bridge from the private Unix socket to the relay -------------------------

def pump(source, target):
    try:
        while True:
            data = source.recv(65_536)
            if not data:
                break
            target.sendall(data)
    except OSError:
        pass
    finally:
        for end, how in ((target, socket.SHUT_WR), (source, socket.SHUT_RD)):
            try:
                end.shutdown(how)
            except OSError:
                pass


class Bridge:
    """Accept on a Unix socket in a private directory and connect to the relay port."""

    def __init__(self, port):
        self.port = port
        # A short node-local path: Unix socket addresses hold about 100 bytes.
        self.directory = tempfile.mkdtemp(prefix="ae-grok.", dir="/tmp")
        self.path = os.path.join(self.directory, "relay.sock")
        self.slots = threading.BoundedSemaphore(BRIDGE_LIMIT)
        self.open = set()
        self.lock = threading.Lock()
        self.closed = False
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.listener.bind(self.path)
            os.chmod(self.path, 0o600)
            self.listener.listen(BRIDGE_LIMIT)
            self.listener.settimeout(0.2)
        except OSError:
            self.close()
            raise
        self.thread = threading.Thread(target=self.accept, daemon=True)
        self.thread.start()

    def accept(self):
        while not self.closed:
            try:
                client, _peer = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            if not self.slots.acquire(blocking=False):
                client.close()
                continue
            try:
                threading.Thread(target=self.serve, args=(client,), daemon=True).start()
            except RuntimeError:
                client.close()
                self.slots.release()

    def serve(self, client):
        upstream = None
        try:
            client.settimeout(None)
            upstream = socket.create_connection(("127.0.0.1", self.port), timeout=10)
            upstream.settimeout(None)
            with self.lock:
                if self.closed:
                    return
                self.open.update((client, upstream))
            back = threading.Thread(target=pump, args=(upstream, client), daemon=True)
            back.start()
            pump(client, upstream)
            back.join()
        except (OSError, RuntimeError):
            pass
        finally:
            with self.lock:
                self.open.difference_update((client, upstream))
            client.close()
            if upstream is not None:
                upstream.close()
            self.slots.release()

    def close(self):
        with self.lock:
            self.closed = True
            for end in self.open:
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        thread = getattr(self, "thread", None)
        if thread:
            thread.join(2)
        self.listener.close()
        shutil.rmtree(self.directory, ignore_errors=True)


# --- supervision of one attempt ----------------------------------------------

class Session:
    """What the supervisor knows about one Grok attempt, apart from Grok's events."""

    def __init__(self, relay, bridge, status_file, tree, mode, timeout):
        self.relay, self.bridge = relay, bridge
        self.stream_bytes = 0
        self.status_file, self.tree, self.mode, self.timeout = Path(status_file), Path(tree), mode, timeout
        self.next_tree = 0.0
        self.cached, self.stamp = {}, None
        self.token = ""
        self.left = ""  # why a tree that broke a limit is still on disk

    def __call__(self):
        return self.relay.poll() is None

    def status(self):
        try:
            info = os.stat(self.status_file)
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
            if stamp != self.stamp and info.st_size <= 4096:
                found = json.loads(self.status_file.read_bytes())
                self.cached, self.stamp = (found if isinstance(found, dict) else {}), stamp
        except (OSError, ValueError):
            pass
        return self.cached

    def reason(self, fatal_only=False):
        found = self.status()
        code = found.get("error")
        if not isinstance(code, str) or code not in REASONS or (fatal_only and found.get("fatal") is not True):
            return None
        wait = found.get("retry_after")
        return REASONS[code] + (f" (Retry-After {wait} s)" if type(wait) is int and 0 < wait <= 3600 else "")

    def summary(self):
        found = self.status()
        calls, effort = found.get("calls"), found.get("effort")
        sent = found.get("sent_effort")
        return {"calls": calls if type(calls) is int else 0,
                "effort": effort if effort in ("low", "medium", "high", "xhigh") else None,
                "sent_effort": sent if sent in ("low", "medium", "high", "xhigh") else None,
                "stream_bytes": self.stream_bytes}

    def watch(self):
        reason = self.reason(fatal_only=True)
        if reason:
            raise GrokError(reason)
        now = time.monotonic()
        if self.mode == "edit" and now >= self.next_tree:
            self.next_tree = now + TREE_SECONDS
            check_tree_size(self.tree)


class TreeError(GrokError):
    """The tree of an edit turn broke a limit. Its content is discarded."""


def check_tree_size(tree):
    unreadable = "Grok worker tree contains an unreadable directory"
    entries = size = 0
    queue = [(str(tree), 0)]
    while queue:
        directory, depth = queue.pop()
        if depth > TREE_DEPTH:
            raise TreeError("Grok worker tree exceeds its depth limit")
        try:
            with os.scandir(directory) as listing:
                for item in listing:
                    entries += 1
                    if entries > TREE_ENTRIES:
                        raise TreeError("Grok worker tree exceeds its file count limit")
                    try:
                        info = item.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        queue.append((item.path, depth + 1))
                    elif stat.S_ISREG(info.st_mode):
                        size += max(info.st_size, info.st_blocks * 512)
                        if size > TREE_BYTES:
                            raise TreeError("Grok worker tree exceeds its size limit")
        except FileNotFoundError:
            continue
        except OSError as error:
            # An entry that the supervisor cannot inspect could hide any amount of data.
            raise TreeError(unreadable) from error


def discard_tree(tree):
    """Empty a tree that broke a limit, without recursion and without following links.

    Each nested directory moves up to the root before it is emptied. No path then exceeds
    the system limit, and only two directories are open. Call this after every writer stopped.
    """
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    left = "Grok worker tree broke a limit and could not be emptied; remove it by hand"
    prefix = f".ae-discard-{os.urandom(6).hex()}-"
    moved = 0

    def enter(name, parent):
        os.chmod(name, 0o700, dir_fd=parent)
        return os.open(name, flags, dir_fd=parent)

    def empty(directory, root):
        nonlocal moved
        with os.scandir(directory) as listing:
            items = [(item.name, item.is_dir(follow_symlinks=False)) for item in listing]
        for name, nested in items:
            if not nested:
                os.unlink(name, dir_fd=directory)
            elif directory == root:
                queue.append(name)
            else:
                # Moving a directory to another parent needs write access to it.
                os.chmod(name, 0o700, dir_fd=directory)
                moved += 1
                os.rename(name, f"{prefix}{moved}", src_dir_fd=directory, dst_dir_fd=root)
                queue.append(f"{prefix}{moved}")

    queue = []
    try:
        os.chmod(str(tree), 0o700)
        root = os.open(str(tree), flags)
        try:
            empty(root, root)
            while queue:
                name = queue.pop()
                directory = enter(name, root)
                try:
                    empty(directory, root)
                finally:
                    os.close(directory)
                os.rmdir(name, dir_fd=root)
        finally:
            os.close(root)
    except OSError as error:
        raise GrokError(left) from error


def discard_if_over(tree):
    try:
        check_tree_size(tree)
    except TreeError:
        discard_tree(tree)


def hidden_bytes(members, device):
    """Bytes in deleted files that processes still hold open on one device."""
    seen = {}
    for pid in members:
        try:
            names = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for name in names:
            try:
                info = os.stat(f"/proc/{pid}/fd/{name}")
            except OSError:
                continue
            if info.st_nlink == 0 and info.st_dev == device and stat.S_ISREG(info.st_mode):
                seen[info.st_ino] = max(info.st_size, info.st_blocks * 512)
    return sum(seen.values())


def resident(pid):
    try:
        with open(f"/proc/{pid}/statm", encoding="ascii") as statm:
            return int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return 0


def proportional(pid):
    """This process's share of memory. Pages that forked children share count once in total."""
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="ascii", errors="replace") as rollup:
            for line in rollup:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return resident(pid)


def process_table():
    """Map each live process to its parent. Zombies are left out."""
    table = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", "rb") as info:
                    fields = info.read().rsplit(b")", 1)[1].split()
                if fields[0] not in (b"Z", b"X"):
                    table[int(name)] = int(fields[1])
            except (OSError, ValueError, IndexError):
                pass
    return table


def tree_of(roots, table):
    children = {}
    for pid, parent in table.items():
        children.setdefault(parent, []).append(pid)
    found, queue = [], [pid for pid in roots if pid in table]
    while queue:
        pid = queue.pop()
        found.append(pid)
        queue.extend(children.get(pid, ()))
    return found


def memory_groups():
    """Each cgroup above this process that limits memory, with its limit."""
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    groups = []
    try:
        with open("/proc/self/cgroup", encoding="utf-8", errors="replace") as listing:
            for line in listing:
                _id, controllers, path = line.strip().split(":", 2)
                if controllers == "":
                    base, name = Path("/sys/fs/cgroup"), "memory.max"
                elif "memory" in controllers.split(","):
                    base, name = Path("/sys/fs/cgroup/memory"), "memory.limit_in_bytes"
                else:
                    continue
                here = base / path.lstrip("/")
                for directory in (here, *here.parents):
                    if directory == base or base not in directory.parents:
                        break
                    try:
                        value = (directory / name).read_text().strip()
                    except OSError:
                        continue
                    if value.isdigit() and int(value) <= total:
                        groups.append((directory, int(value)))
    except (OSError, ValueError):
        pass
    return groups


def memory_limit():
    """Share of the memory that this job may use."""
    total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    return int(min([total, *(limit for _group, limit in memory_groups())]) * MEMORY_SHARE)


def group_memory(group):
    """Memory that a cgroup cannot reclaim. This includes files in the tmpfs mounts."""
    try:
        fields = dict(line.split() for line in (group / "memory.stat").read_text().splitlines())
        if "anon" in fields:
            names = ("anon", "shmem", "sock", "slab_unreclaimable", "kernel_stack")
        else:
            names = ("total_rss", "total_shmem")
        return sum(int(fields.get(name, 0)) for name in names)
    except (OSError, ValueError):
        return 0


class Namespace:
    """Track and end every process that one bubblewrap call starts.

    The supervisor adopts orphans, so a process that outlives bubblewrap
    returns here instead of going to the host's init.
    """

    def __init__(self):
        import ctypes
        if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise GrokError("Grok worker supervision cannot adopt child processes")
        self.me = os.getpid()
        self.before = {pid for pid, parent in process_table().items() if parent == self.me}
        self.outer = None
        self.next_watch = 0.0
        self.memory = MEMORY_LIMIT or memory_limit()
        self.groups = memory_groups()
        self.device = None

    def roots(self, table):
        return [pid for pid, parent in table.items() if parent == self.me and pid not in self.before]

    def watch(self):
        now = time.monotonic()
        if now < self.next_watch:
            return
        self.next_watch = now + WATCH_SECONDS
        table = process_table()
        members = tree_of(self.roots(table), table)
        if len(members) > PROCESS_LIMIT:
            raise GrokError("Grok worker exceeded its process limit")
        device = getattr(self, "device", None)
        if device is not None and hidden_bytes(members, device) > TREE_BYTES:
            raise TreeError("Grok worker tree exceeds its size limit")
        # The sum of resident sizes overcounts shared pages. Measure exactly only when it is high.
        if ((sum(map(resident, members)) > self.memory and sum(map(proportional, members)) > self.memory)
                or any(group_memory(group) > limit * MEMORY_SHARE for group, limit in getattr(self, "groups", ()))):
            raise GrokError("Grok worker exceeded its memory limit")

    def reap(self):
        """Return only when no descendant of this call is left."""
        deadline = time.monotonic() + REAP_SECONDS
        empty = 0
        while True:
            table = process_table()
            roots = self.roots(table)
            if not roots:
                # A second scan catches an orphan adopted during the first.
                empty += 1
                if empty == 2:
                    self.collect()
                    return
                continue
            empty = 0
            for pid in roots:
                try:
                    # An unreaped child of this process keeps its number.
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            if time.monotonic() >= deadline:
                raise GrokError("Grok worker processes did not stop")
            time.sleep(0.05)

    def collect(self):
        for name in os.listdir("/proc"):
            if name.isdigit() and int(name) not in self.before and int(name) != self.outer:
                try:
                    with open(f"/proc/{name}/stat", "rb") as info:
                        fields = info.read().rsplit(b")", 1)[1].split()
                    if fields[0] == b"Z" and int(fields[1]) == self.me:
                        os.waitpid(int(name), os.WNOHANG)
                except (OSError, ValueError, IndexError):
                    pass


def prompt_pipe(prompt):
    """Return the read end of a pipe that carries the prompt. A shell cannot store data in it."""
    read, write = os.pipe()

    def fill():
        try:
            with os.fdopen(write, "wb") as out:
                out.write(prompt)
        except OSError:
            pass
    threading.Thread(target=fill, daemon=True).start()
    return os.fdopen(read, "rb", buffering=0)


def execute(command, pass_fds, input_file, stream, errors, deadline, cancelled, tick, stop_group, boxed,
            tree=None):
    """Run one Grok turn. Validate events as they arrive and keep bounded logs."""
    if cancelled():
        return "interrupted", None
    if time.monotonic() >= deadline:
        return "timed_out", None
    box = Namespace() if boxed and os.path.isdir("/proc/self") else None
    if box and tree is not None:
        box.device = os.stat(tree).st_dev
    spare = LOG_LIMIT - errors.tell()
    noise = 0
    ended = None
    try:
        with subprocess.Popen(command, stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, pass_fds=pass_fds,
                              start_new_session=True) as proc, selectors.DefaultSelector() as streams:
            if box:
                box.outer = proc.pid
            streams.register(proc.stdout, selectors.EVENT_READ, 0)
            streams.register(proc.stderr, selectors.EVENT_READ, 1)
            try:
                while streams.get_map() or proc.poll() is None:
                    if cancelled():
                        return "interrupted", None
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return "timed_out", None
                    for key, _ in streams.select(min(remaining, 0.15)):
                        data = os.read(key.fd, 65_536)
                        if not data:
                            streams.unregister(key.fileobj)
                        elif key.data == 0:
                            stream.feed(data)
                        else:
                            noise += len(data)
                            if noise > STREAM_LIMIT:
                                raise GrokError("Grok exceeded the event stream size limit")
                            kept = data[:max(spare, 0)]
                            errors.write(kept)
                            spare -= len(kept)
                    if box:
                        box.watch()
                        if proc.poll() is not None and streams.get_map():
                            # A survivor that holds a pipe must not delay the end.
                            ended = ended or time.monotonic()
                            if time.monotonic() - ended > DRAIN_SECONDS:
                                box.reap()
                    tick()
                return "exited", proc.returncode
            finally:
                stop_group(proc)
                if box:
                    box.reap()
    finally:
        if box:
            box.reap()


# --- event stream -------------------------------------------------------------

def clip(value, limit=LOG_FIELD):
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=True, default=str)
    value = value.encode("utf-8", "replace").decode("utf-8")
    return value if len(value) <= limit else f"{value[:limit]}... [{len(value) - limit} more characters]"


def content_text(event):
    output = event.get("rawOutput")
    if isinstance(output, dict) and isinstance(output.get("output_for_prompt"), str) and output["output_for_prompt"]:
        return output["output_for_prompt"]
    parts = []
    content = event.get("content")
    for item in content[:8] if isinstance(content, list) else []:
        if isinstance(item, dict):
            inner = item.get("content")
            if isinstance(inner, dict) and isinstance(inner.get("text"), str):
                parts.append(inner["text"])
            elif isinstance(item.get("path"), str):
                parts.append(item["path"])
    return "\n".join(parts) or raw_text(output)


def raw_text(output):
    """Text of search, listing and background results, which carry no content."""
    if not isinstance(output, dict):
        return ""
    for key, field in (("Content", "content"), ("Result", "output")):
        inner = output.get(key)
        if isinstance(inner, dict) and isinstance(inner.get(field), str):
            return inner[field]
    data = output.get("stdout")
    if isinstance(data, list) and data:
        return bytes(item for item in data[-4 * LOG_FIELD:] if type(item) is int and 0 <= item < 256).decode(
            "utf-8", "replace")
    matches = output.get("file_matches")
    if isinstance(matches, list) and matches:
        found = [item["path"] for item in matches[:50] if isinstance(item, dict) and isinstance(item.get("path"), str)]
        count = output.get("match_count")
        return (f"{count} matches: " if type(count) is int else "") + " ".join(found)
    return ""


def tail(text, limit=LOG_FIELD):
    return text if len(text) <= limit else f"[{len(text) - limit} earlier characters] ..." + text[-limit:]


def numbers(value):
    if not isinstance(value, dict):
        return {}
    return {clip(key, 40): item for key, item in list(value.items())[:16] if type(item) in (int, float)}


class Log:
    """A bounded digest of the stream: its start, its end and its totals."""

    def __init__(self, output, secret=""):
        self.output, self.secret = output, secret
        self.head = 0
        self.tail = collections.deque()
        self.tail_size = 0
        self.dropped = 0
        self.counts = collections.Counter()
        self.pending, self.pending_kind, self.pending_size = [], None, 0
        self.started = False

    def add(self, record):
        line = json.dumps(record, ensure_ascii=True)
        if self.secret:
            line = line.replace(self.secret, "[relay token]")
        data = line.encode("ascii") + b"\n"
        if not self.tail and self.head + len(data) <= LOG_HEAD:
            self.output.write(data)
            self.output.flush()
            self.head += len(data)
            return
        self.tail.append(data)
        self.tail_size += len(data)
        while self.tail_size > LOG_TAIL:
            self.tail_size -= len(self.tail.popleft())
            self.dropped += 1

    def flush(self):
        if self.pending_kind:
            record = {"type": self.pending_kind, "data": clip("".join(self.pending), 2000)}
            if self.pending_size > 2000:
                record["characters"] = self.pending_size
            self.add(record)
        self.pending, self.pending_kind, self.pending_size = [], None, 0

    def event(self, event):
        kind = event["type"]
        self.counts[kind if len(self.counts) < 64 or kind in self.counts else "other"] += 1
        if kind in ("text", "thought"):
            if kind != self.pending_kind:
                self.flush()
                self.pending_kind = kind
            data = event.get("data") if isinstance(event.get("data"), str) else ""
            if self.pending_size <= 2000:
                self.pending.append(data[:2001])
            self.pending_size += len(data)
            return
        if kind == "available_commands":
            if not self.started:
                self.started = True
                tools = event.get("tools")
                self.add({"type": kind, "tools": [clip(tool, 80) for tool in tools[:32]]
                          if isinstance(tools, list) else []})
            return
        record = {"type": clip(kind, 60)}
        if kind == "tool_call":
            self.flush()
            given = event.get("rawInput")
            record.update(id=clip(event.get("toolCallId"), 80), tool=clip(event.get("toolName"), 120))
            if isinstance(given, dict):
                record["input"] = {clip(key, 40): clip(value) for key, value in list(given.items())[:8]}
        elif kind == "tool_call_update":
            if event.get("status") not in ("completed", "failed"):
                return
            self.flush()
            record.update(id=clip(event.get("toolCallId"), 80), status=event["status"])
            output = event.get("rawOutput")
            if isinstance(output, dict) and isinstance(output.get("Result"), dict):
                output = output["Result"]
            if isinstance(output, dict) and type(output.get("exit_code")) is int:
                record["exit_code"] = output["exit_code"]
            record["output"] = clip(tail(content_text(event)), LOG_FIELD + 60)
        elif kind == "usage":
            return
        else:
            self.flush()
            for key in ("stopReason", "sessionId", "message", "error"):
                if event.get(key) is not None:
                    record[key] = clip(event[key])
            if type(event.get("num_turns")) is int:
                record["num_turns"] = event["num_turns"]
            if numbers(event.get("usage")):
                record["usage"] = numbers(event["usage"])
        self.add(record)

    def close(self, stream_bytes, events):
        self.flush()
        if self.dropped:
            self.output.write(json.dumps({"type": "ae_log_gap", "dropped_records": self.dropped}).encode() + b"\n")
        self.output.writelines(self.tail)
        self.tail.clear()
        counts = {clip(key, 60): value for key, value in self.counts.items()}
        self.output.write(json.dumps({"type": "ae_stream", "bytes": stream_bytes, "events": events,
                                      "counts": counts}).encode() + b"\n")
        self.output.flush()


def structure(line):
    """Count the values that parsing this line creates. Punctuation in strings is free."""
    def count(data):
        return data.count(b"{") + data.count(b"[") + data.count(b",")
    found = count(line)
    if found <= NESTING_LIMIT:
        return found
    # After escaped quotes go, every odd piece between quotes is inside a string.
    bare = line.replace(b"\\\\", b"").replace(b'\\"', b"")
    if bare.count(b'"') > 2 * NESTING_LIMIT:
        return found
    pieces = bare.split(b'"')
    return count(b"".join(pieces[::2]))


def parse(line, hook):
    # Bound the memory that one parsed line can take.
    if structure(line) > NESTING_LIMIT:
        raise GrokError("Grok event has too many nested values")
    try:
        event = json.loads(line, object_pairs_hook=hook)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise GrokError("invalid provider event JSON") from error
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise GrokError("invalid provider event JSON")
    return event


class Stream:
    """Validate each event when it arrives and keep no more than one line."""

    def __init__(self, turn, output, hook, secret=""):
        self.turn, self.hook = turn, hook
        self.log = Log(output, secret)
        self.buffer = bytearray()
        self.bytes = self.events = 0

    def feed(self, data):
        self.bytes += len(data)
        if self.bytes > STREAM_LIMIT:
            raise GrokError("Grok exceeded the event stream size limit")
        start = 0
        while True:
            end = data.find(b"\n", start)
            if end < 0:
                self.buffer += data[start:]
                if len(self.buffer) > LINE_LIMIT:
                    raise GrokError("Grok event exceeds the line size limit")
                return
            if len(self.buffer) + end - start > LINE_LIMIT:
                raise GrokError("Grok event exceeds the line size limit")
            line = bytes(self.buffer) + data[start:end] if self.buffer else data[start:end]
            self.buffer.clear()
            start = end + 1
            if not line.strip():
                continue
            self.events += 1
            if self.events > EVENT_LIMIT:
                raise GrokError("Grok exceeded the event count limit")
            event = parse(line, self.hook)
            self.log.event(event)
            self.turn.accept(event)

    def close(self):
        self.turn.partial = bytes(self.buffer[:1]) if self.buffer.strip() else b""
        self.log.close(self.bytes, self.events)


NOTEBOOK = re.compile(r"Edit `[^`\n]{1,1024}`")


def shell_companion(event, name):
    """Calls that Grok 2 makes beside its shell and edit tools without advertising them."""
    if name in ("get_command_or_subagent_output", "kill_command_or_subagent"):
        return True
    return bool(NOTEBOOK.fullmatch(name)) and event.get("kind") in ("edit", None)
