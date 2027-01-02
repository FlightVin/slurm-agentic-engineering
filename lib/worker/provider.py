#!/usr/bin/env python3
"""Isolate and supervise one noninteractive production worker turn."""
import hashlib
import json
import os
import posixpath
import pwd
import re
import secrets
import selectors
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from runner import HEARTBEAT_SECONDS, OUTPUT_LIMIT, set_status, stop_group, strict_object


PROBE_SECONDS = 15
REPORT_LIMIT = 24_576
BWRAP = "/usr/bin/bwrap"
WORK = "/workspace"
HOME = "/home/worker"
CODEX_AUTH = f"{HOME}/.codex/auth.json"
CLAUDE_AUTH = f"{HOME}/.claude/.credentials.json"
CLAUDE_KEY = f"{HOME}/.claude/api-key"
CLAUDE_TOKEN = f"{HOME}/.claude/oauth-token"
CLAUDE_TOKEN_MARK = b"sk-ant-oat"
CLAUDE_TOKEN_FORM = re.compile(rb"sk-ant-oat[0-9]{2}-[A-Za-z0-9_-]{32,512}")
CLAUDE_TOKEN_EXPORT = (
    'IFS= read -r CLAUDE_CODE_OAUTH_TOKEN < "$1" || [ -n "$CLAUDE_CODE_OAUTH_TOKEN" ]; '
    'test -n "$CLAUDE_CODE_OAUTH_TOKEN"; export CLAUDE_CODE_OAUTH_TOKEN; shift; exec "$@"'
)
CLAUDE_TOKEN_REJECTED = ("Anthropic rejected the Claude worker token; create a new one with "
                         "`claude setup-token` and replace the token in AE_CLAUDE_WORKER_AUTH_FILE")
CLAUDE_TOKEN_LEAKED = "Claude Code output held the worker token; the attempt was stopped and its output removed"
GROK_HOME = f"{HOME}/.grok"
GROK_TOKEN_PATH = f"{HOME}/.ae-grok-relay-token"
GROK_TOKEN_ENV = "AE_GROK_RELAY_TOKEN"
GROK_MODEL = "grok-4.7"
GROK_CATALOG = "ae-worker"
GROK_CONTEXT = {
    "grok-4.7": 500_000,
    "grok-4.7-latest": 500_000,
    "grok-4.5": 500_000,
}
GROK_EFFORT = "high"
GROK_EFFORTS = ("low", "medium", "high", "xhigh")
# `grok inspect` can disagree with a real turn about folder trust. Accept only
# builds that passed tests/integration/grok_canary.py. A person adds each entry.
GROK_VERSIONS = {
    "1.0.122": "6601fc1d2a9d",
    "2.0.31": "6601fc1d2a9d",
}
GROK_VERSION_LINE = re.compile(
    r"grok ([0-9.]{1,32}) \(([0-9a-f]{1,64})(?:, public [0-9.]{1,32})?\)(?: \[[a-z]+\])?", re.ASCII)
GROK_TRUST = '[folders."{work}"]\ntrusted = false\ndecided_at = {now}\n'
GROK_OUTSIDE = ("/ae", "/bin", "/dev", "/etc", "/home", "/lib", "/lib64", "/proc", "/sbin", "/tmp", "/usr")
# `Read(/*)` would also deny /workspace, so deny each top-level entry instead.
GROK_DENY = (
    *(f"{tool}({path}{suffix})" for path in GROK_OUTSIDE
      for tool in ("Read", "Grep", "Edit", "Write") for suffix in ("", "/**")),
    "Read(/)", "Grep(/)", "Edit(/*)", "Write(/*)", "Bash", "WebFetch", "MCPTool",
)
# With a shell, client rules protect nothing. Path rules would only stop
# ordinary commands, such as a test that writes to /tmp.
GROK_SHELL_DENY = ("WebFetch", "WebSearch", "MCPTool", "Task")
GROK_PATH_ARGS = ("target_file", "target_directory", "file_path", "path")
GROK_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
GROK_INSPECT_TOOLS = ("read_file", "grep", "list_dir", "glob")
GROK_EDIT_TOOLS = ("search_replace", "write", "run_terminal_cmd", "run_terminal_command")
GROK_SHELL_TOOLS = ("run_terminal_cmd", "run_terminal_command")
GROK_DENIED_TOOLS = (
    "search_tool", "use_tool", "run_terminal_cmd", "web_search", "web_fetch",
    "EditNotebook", "Agent", "task",
)
GROK_EVENTS = frozenset({
    "thought", "tool_call", "tool_call_update", "text", "usage", "plan",
    "available_commands", "end", "error", "max_turns_reached",
    "auto_compact_started", "auto_compact_completed", "auto_compact_cancelled",
    "auto_compact_failed",
})
GROK_CONFIG = '''
[cli]
auto_update = false

[features]
telemetry = false
web_fetch = false
feedback = false
image_gen = false
lsp_tools = false

[models]
default = "{catalog}"

[model.{catalog}]
model = "{model}"
base_url = "http://127.0.0.1:{port}/v1"
env_key = "{env_key}"
api_backend = "chat_completions"
context_window = {context_window}
supports_backend_search = false

[compat.claude]
skills = false
rules = false
agents = false
mcps = false
hooks = false

[compat.cursor]
skills = false
rules = false
agents = false
mcps = false
hooks = false

[compat.codex]
skills = false
hooks = false

[memory]
enabled = false

[memory_v2]
enabled = false

[subagents]
enabled = false

[workflows]
enabled = false

[goal]
enabled = false

[managed_mcps]
enabled = false
gateway_tools_enabled = false

[telemetry]
trace_upload = false
otel_enabled = false

[experiments]
enabled = false

[permission]
deny = {deny}
'''
GROK_TOKEN_EXPORT = (
    'IFS= read -r AE_GROK_RELAY_TOKEN < "$1" || [ -n "$AE_GROK_RELAY_TOKEN" ]; '
    'test -n "$AE_GROK_RELAY_TOKEN"; export AE_GROK_RELAY_TOKEN; shift; exec "$@"'
)

GROK_SOCKET = "/ae/relay.sock"
GROK_FORWARDER = "/ae/forward.py"
# Host paths in the Grok namespace. It gets no host network or site configuration.
GROK_SYSTEM_PATHS = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc/ld.so.cache",
                     "/etc/alternatives", "/etc/ssl/certs", "/etc/pki")
GROK_GUIDE = (b"Shell commands run in a private sandbox without network, Slurm or GPU access. "
              b"Put scratch files and test output in /tmp. Leave no other new or changed file in "
              b"/workspace: any change outside the allowed paths fails the task. Wait for each "
              b"command to finish. Keep the final report under 20000 characters. Give that report in "
              b"your last reply. Write no report file, even when the brief asks for one such as "
              b".ae-report.md.\n\n")
GROK_OMITTED = "[Earlier narration omitted.]\n\n"
GROK_REFUSED = 97

# The client needs egress to its own service. Of the clients that share the host
# network, only the Codex command sandbox has shell execution, with a separate
# filesystem and network policy. Grok's shell runs in grok_namespace(), without network.
CODEX_POLICY = '''
default_permissions = "ae-worker"
approval_policy = "never"
notify = []
allow_login_shell = false
web_search = "disabled"
cli_auth_credentials_store = "file"
project_root_markers = []
project_doc_max_bytes = 0

[features]
apps = false
plugins = false
hooks = false
goals = false
multi_agent_v2 = false
request_permissions_tool = false
skill_mcp_dependency_install = false

[skills.bundled]
enabled = false

[agents]
enabled = false

[shell_environment_policy]
inherit = "none"

[shell_environment_policy.set]
PATH = "/usr/bin:/bin"
HOME = "/workspace"

[permissions.ae-worker.filesystem]
":root" = "deny"
":minimal" = "read"
"/home/worker/.codex/tmp/arg0-linux" = "read"
"/home/worker/.codex/tmp/arg0" = "read"
"/home/worker/.codex/auth.json" = "deny"
"/proc" = "deny"
"/ae/codex" = "read"
"/tmp" = "deny"
"/workspace" = "{access}"

[permissions.ae-worker.network]
enabled = false

[projects."/workspace"]
trust_level = "untrusted"
'''

# This never reads a credential. Opening the path successfully would falsify
# the effective command sandbox, before any model has been called.
CODEX_SANDBOX_CHECK = '''
import os, sys
try:
    fd = os.open(sys.argv[1], os.O_RDONLY)
except (PermissionError, FileNotFoundError):
    pass
else:
    os.close(fd)
    sys.exit(3)
if os.readlink('/proc/self/ns/pid') == sys.argv[2]:
    sys.exit(4)
'''
CODEX_NAMESPACE_PROBE = 'namespace=$(readlink /proc/self/ns/pid); exec "$@" "$namespace"'

SYSTEM_PATHS = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc/ld.so.cache",
                "/etc/hosts", "/etc/resolv.conf", "/etc/nsswitch.conf", "/etc/ssl/certs",
                "/etc/pki", "/etc/codex", "/etc/claude-code")


class ProviderError(ValueError):
    """A fixed diagnostic that can be displayed without printing client output."""


def credential(path):
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ProviderError("configure an absolute provider credential file")
    try:
        handle = os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
    except OSError as error:
        raise ProviderError("cannot open the configured provider credential file") from error
    info = os.fstat(handle.fileno())
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or not 0 < info.st_size <= 65_536):
        handle.close()
        raise ProviderError("provider credential file must be a nonempty private regular file owned by this user")
    return handle


def provider_path(provider, explicit):
    candidate = explicit or shutil.which(provider)
    if not candidate:
        local = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local" / "bin" / provider
        if local.is_file():
            candidate = str(local)
    if not isinstance(candidate, str) or not Path(candidate).is_absolute():
        raise ProviderError(f"configure an absolute {provider} executable on the compute node")
    binary = Path(candidate).resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ProviderError(f"configured {provider} executable is unavailable")
    return binary


def namespace(worktree, manifest, binary, client):
    if sys.platform != "linux" or not os.access(BWRAP, os.X_OK):
        raise ProviderError("worker isolation requires Linux with system bubblewrap")
    args = [BWRAP, "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc",
            "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--dir", HOME, "--dir", f"{HOME}/.codex", "--dir", f"{HOME}/.claude",
            "--setenv", "HOME", HOME, "--setenv", "TMPDIR", "/tmp",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8"]
    for path in SYSTEM_PATHS:
        args.extend(("--ro-bind-try", path, path))
    bind = "--ro-bind" if manifest["mode"] == "inspect" else "--bind"
    return [*args, "--ro-bind", str(binary), client, bind, str(worktree), WORK, "--chdir", WORK]


def grok_tools(mode):
    tools = list(GROK_INSPECT_TOOLS)
    if mode == "edit":
        tools.extend(GROK_EDIT_TOOLS)
    return tools


class GrokShellScope(frozenset):
    """Tools of a turn with a shell. The namespace, not the events, confines it."""


def grok_deny(mode):
    return GROK_SHELL_DENY if mode == "edit" else GROK_DENY


def grok_effort(name=None):
    effort = GROK_EFFORT if name in (None, "") else name
    if not isinstance(effort, str) or effort not in GROK_EFFORTS:
        raise ProviderError("Grok worker effort is invalid")
    return effort


def grok_namespace(worktree, manifest, binary, client, etc):
    namespace(worktree, manifest, binary, client)
    args = [BWRAP, "--die-with-parent", "--new-session", "--unshare-user", "--unshare-pid",
            "--unshare-ipc", "--unshare-net", "--unshare-uts", "--unshare-cgroup-try",
            "--hostname", "ae-worker", "--cap-drop", "ALL",
            "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", HOME,
            "--setenv", "HOME", HOME, "--setenv", "TMPDIR", "/tmp",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8",
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", "PYTEST_ADDOPTS", "-p no:cacheprovider",
            "--setenv", "XDG_CACHE_HOME", "/tmp/.cache"]
    for path in GROK_SYSTEM_PATHS:
        args.extend(("--ro-bind-try", path, path))
    for name in ("hosts", "passwd", "group", "nsswitch.conf"):
        args.extend(("--ro-bind", str(etc / name), f"/etc/{name}"))
    bind = "--bind" if manifest["mode"] == "edit" else "--ro-bind"
    return [*args, "--ro-bind", str(binary), client, bind, str(worktree), WORK, "--chdir", WORK]


def grok_etc_files():
    uid, gid = os.getuid(), os.getgid()
    return {"hosts": "127.0.0.1 localhost ae-worker\n::1 localhost\n",
            "passwd": f"root:x:0:0::/root:/bin/sh\nworker:x:{uid}:{gid}::{HOME}:/bin/bash\n",
            "group": f"root:x:0:\nworker:x:{gid}:\n",
            "nsswitch.conf": "passwd: files\ngroup: files\nhosts: files\n"}


def grok_etc(directory):
    directory.mkdir(mode=0o700)
    for name, text in grok_etc_files().items():
        (directory / name).write_text(text, encoding="ascii")
    return directory


def grok_model(name=None):
    model = GROK_MODEL if name in (None, "") else name
    if not isinstance(model, str) or not GROK_MODEL_NAME.fullmatch(model) or model not in GROK_CONTEXT:
        raise ProviderError("Grok worker model is invalid")
    return model


def start_relay(auth_file, token, model):
    token_r, token_w = os.pipe()
    ready_r, ready_w = os.pipe()
    relay = Path(__file__).resolve().with_name("relay.py")
    proc = subprocess.Popen(
        [sys.executable, "-E", "-s", "-B", str(relay), "--auth-file", auth_file,
         "--token-fd", str(token_r), "--ready-fd", str(ready_w), "--model", model,
         *(token.options() if hasattr(token, "options") else [])],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        pass_fds=(token_r, ready_w), start_new_session=True,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    os.close(token_r)
    os.close(ready_w)
    ready = b""
    try:
        try:
            os.write(token_w, token.encode("ascii") + b"\n")
        finally:
            os.close(token_w)
        deadline = time.monotonic() + 5
        with selectors.DefaultSelector() as waiter:
            waiter.register(ready_r, selectors.EVENT_READ)
            while b"\n" not in ready and time.monotonic() < deadline:
                if not waiter.select(max(0.0, deadline - time.monotonic())):
                    break
                chunk = os.read(ready_r, 128)
                if not chunk:
                    break
                ready += chunk
    except OSError:
        ready = b""
    finally:
        os.close(ready_r)
    if proc.poll() is not None or b"\n" not in ready:
        stop_group(proc)
        raise ProviderError("Grok credential relay failed to start")
    try:
        port = json.loads(ready.decode("ascii"), object_pairs_hook=strict_object)["port"]
    except (ValueError, KeyError, TypeError) as error:
        stop_group(proc)
        raise ProviderError("Grok credential relay failed to start") from error
    if type(port) is not int or not 1 <= port <= 65535:
        stop_group(proc)
        raise ProviderError("Grok credential relay failed to start")
    return proc, port


class CheckedProbe(list):
    """Probe arguments whose standard output must pass a check."""

    def __init__(self, args, check):
        super().__init__(args)
        self.check = check


def grok_build(output):
    match = GROK_VERSION_LINE.fullmatch(output.decode("ascii", "replace").strip())
    return (match[1], match[2]) if match else None


def check_grok_version(output):
    build = grok_build(output)
    if not build or GROK_VERSIONS.get(build[0]) != build[1]:
        accepted = ", ".join(f"{version} ({build})" for version, build in sorted(GROK_VERSIONS.items()))
        raise ProviderError(f"Grok version has not passed the worker canary test; accepted: {accepted}")


def check_grok_scope(output, rules=None):
    """Require the worker's own policy and no project or extension sources."""
    try:
        found = json.loads(output, object_pairs_hook=strict_object)
        policy = found["permissions"]
        clean = (found["grokVersion"] in GROK_VERSIONS and found["cwd"] == WORK
                 and all(found[name] == [] for name in (
                     "projectInstructions", "hooks", "skills", "plugins", "mcpServers", "lspServers"))
                 and all(agent["source"]["type"] == "builtin" for agent in found["agents"])
                 and not found.get("configWarnings")
                 and [layer["path"] for layer in found["configSources"]["layers"]] == [f"{GROK_HOME}/config.toml"]
                 and policy["sources"] == [f"{GROK_HOME}/config.toml (config)"]
                 and policy["loaded"] == (len(GROK_DENY) if rules is None else rules) and policy["skipped"] == []
                 and policy["managedSettingsActive"] is False)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        clean = False
    if not clean:
        raise ProviderError("Grok isolation check found an unexpected configuration or project source")


def check_grok_tree(worktree):
    from protocol import protected, roots_for
    roots = roots_for("grok", [])

    def fail(error):
        raise error

    for directory, directories, files in os.walk(worktree, onerror=fail):
        for name in (*directories, *files):
            target = Path(directory) / name
            if target.is_symlink() or protected(target.relative_to(worktree).as_posix(), roots):
                raise ProviderError("Grok worker tree contains a project instruction, configuration or link")


def grok_inside(path):
    if not isinstance(path, str) or path.startswith("~"):
        return False
    resolved = posixpath.normpath("/" + posixpath.join(WORK, path).lstrip("/"))
    return resolved == WORK or resolved.startswith(WORK + "/")


def grok_result_paths(output):
    """Collect the resolved paths that Grok reports for a finished tool call."""
    if isinstance(output, dict):
        for key, value in output.items():
            if key == "absolute_path" and isinstance(value, str):
                yield value
            elif isinstance(value, dict):
                yield from grok_result_paths(value)


def grok_empty_search(event):
    """Grok 2 answers a search pattern such as `../*` with an empty result."""
    return (event.get("rawOutput") == {"type": "ListDir", "Content": {"content": "", "absolute_root_path": ""}}
            and not event.get("content") and not event.get("locations"))


def host_namespace(kind):
    try:
        return os.readlink(f"/proc/self/ns/{kind}")
    except OSError:
        return "unknown"


@contextmanager
def grok_runtime(attempt_dir, worktree, manifest):
    import grok
    binary = provider_path("grok", manifest.get("provider_bin"))
    client = "/ae/grok"
    mode = manifest["mode"]
    namespace(worktree, manifest, binary, client)
    model = grok_model(manifest.get("model"))
    effort = grok_effort(manifest.get("effort"))
    check_grok_tree(Path(worktree))
    try:
        rules = grok.seccomp_filter()
    except grok.GrokError as error:
        raise ProviderError(str(error)) from error
    status_file = Path(attempt_dir) / "relay-status.json"
    token = grok.Token(secrets.token_hex(32), effort, status_file)
    grok_home = Path(attempt_dir) / "grok-home"
    grok_home.mkdir(mode=0o700)
    box = grok_namespace(worktree, manifest, binary, client, grok_etc(Path(attempt_dir) / "grok-etc"))
    forwarder = Path(__file__).resolve().with_name("grok_forward.py")
    relay, port = start_relay(manifest["auth_file"], token, model)
    bridge = None
    try:
        bridge = grok.Bridge(port)
        deny = grok_deny(mode)
        config = grok_home / "config.toml"
        config.write_text(GROK_CONFIG.format(catalog=GROK_CATALOG, model=model, port=port,
                                             env_key=GROK_TOKEN_ENV,
                                             context_window=GROK_CONTEXT[model],
                                             deny=json.dumps(list(deny))), encoding="utf-8")
        config.chmod(0o600)
        # Record an explicit refusal, so that no default can trust the tree.
        trust = grok_home / "trusted_folders.toml"
        trust.write_text(GROK_TRUST.format(work=WORK, now=int(time.time())), encoding="utf-8")
        trust.chmod(0o600)
        with tempfile.TemporaryFile() as token_file, tempfile.TemporaryFile() as filter_file:
            token_file.write(token.encode("ascii") + b"\n")
            token_file.seek(0)
            filter_file.write(rules)
            filter_file.seek(0)
            # Grok's state lives in memory. Nothing it writes there reaches the host.
            prefix = [*box, "--seccomp", str(filter_file.fileno()),
                      "--ro-bind", bridge.path, GROK_SOCKET,
                      "--ro-bind", str(forwarder), GROK_FORWARDER,
                      "--tmpfs", GROK_HOME,
                      "--ro-bind", str(config), f"{GROK_HOME}/config.toml",
                      "--ro-bind", str(trust), f"{GROK_HOME}/trusted_folders.toml",
                      "--ro-bind-data", str(token_file.fileno()), GROK_TOKEN_PATH,
                      "--remount-ro", "/",
                      "--setenv", "GROK_HOME", GROK_HOME,
                      "--setenv", "GROK_DISABLE_AUTOUPDATER", "1",
                      "--setenv", "GROK_FOLDER_TRUST", "1",
                      "--setenv", "GROK_MEMORY", "0",
                      "--setenv", "DISABLE_TELEMETRY", "1",
                      "--setenv", "PATH", "/ae:/usr/bin:/bin",
                      "--", "/bin/sh", "-ec", GROK_TOKEN_EXPORT, "ae-grok", GROK_TOKEN_PATH,
                      "/usr/bin/python3", "-I", "-S", "-B", GROK_FORWARDER, str(port), GROK_SOCKET,
                      host_namespace("net"), host_namespace("pid"), mode, "--", client]
            tools = grok_tools(mode)
            if mode == "edit":
                # The namespace confines commands. Client prompts would only cancel the turn.
                denied = [tool for tool in GROK_DENIED_TOOLS if tool not in (*GROK_SHELL_TOOLS, "EditNotebook")]
                requested = [tool for tool in tools if tool != "run_terminal_command"]
                policy = ["--no-wait-for-background", "--permission-mode", "bypassPermissions",
                          "--allow", "Write", "--allow", "Edit"]
                scope = GrokShellScope(tools)
            else:
                # dontAsk runs only pre-approved tools.
                denied = [*GROK_DENIED_TOOLS, "search_replace", "write"]
                requested = tools
                policy = ["--permission-mode", "dontAsk"]
                scope = frozenset(tools)
            args = ["--cwd", WORK, "-m", GROK_CATALOG, "--tools", ",".join(requested),
                    "--disallowed-tools", ",".join(denied), "--no-subagents",
                    "--disable-web-search", "--no-memory", "--no-plan", *policy,
                    "--output-format", "streaming-json", "--verbatim", "-p"]
            probes = [("Grok version check failed", CheckedProbe(["--version"], check_grok_version)),
                      ("Grok isolation check failed",
                       CheckedProbe(["--cwd", WORK, "inspect", "--json"],
                                    lambda output: check_grok_scope(output, len(deny))))]
            session = grok.Session(relay, bridge, status_file, worktree, mode, manifest.get("timeout_seconds"))
            session.token = str(token)
            yield prefix, args, probes, (token_file.fileno(), filter_file.fileno()), scope, session
    finally:
        stop_group(relay)
        if bridge is not None:
            bridge.close()


class ClaudeTokenScope(frozenset):
    """Tools of a Claude turn that signs in with a long-lived OAuth token."""

    def __new__(cls, tools, token):
        scope = super().__new__(cls, tools)
        # A part of the secret is enough to recognize the token in output.
        scope.mark = token[13:45]
        return scope


def claude_token(handle):
    """Return the long-lived OAuth token in a credential file, or None for an API key."""
    data = os.pread(handle.fileno(), 65_537, 0)
    if CLAUDE_TOKEN_MARK not in data:
        return None
    token = data.strip()
    if not CLAUDE_TOKEN_FORM.fullmatch(token):
        raise ProviderError("the Claude credential file must hold one token from `claude setup-token` "
                            "on one line, with no other text")
    return token


def check_claude_token(output):
    try:
        found = json.loads(output, object_pairs_hook=strict_object)
        ready = found["loggedIn"] is True and found["authMethod"] == "oauth_token"
    except (ValueError, KeyError, TypeError, RecursionError):
        ready = False
    if not ready:
        raise ProviderError("Claude Code did not accept the worker token from AE_CLAUDE_WORKER_AUTH_FILE")


class GuardedLog:
    """A log that refuses to store the Claude worker token."""

    def __init__(self, output, mark):
        self.output, self.mark, self.tail = output, mark, b""

    def tell(self):
        return self.output.tell()

    def erase(self):
        self.output.seek(0)
        self.output.truncate()

    def write(self, data):
        seen = self.tail + data
        if self.mark in seen:
            self.erase()
            raise ProviderError(CLAUDE_TOKEN_LEAKED)
        self.tail = seen[-(len(self.mark) - 1):]
        self.output.write(data)


def remove_claude_token(worktree, mark):
    """Delete worker files that hold the token. True when one did."""
    found = False

    def fail(error):
        raise error

    for directory, directories, files in os.walk(worktree, onerror=fail):
        for name in list(directories):
            if mark in os.fsencode(name):
                target = os.path.join(directory, name)
                (os.unlink if os.path.islink(target) else shutil.rmtree)(target)
                directories.remove(name)
                found = True
        for name in files:
            target = os.path.join(directory, name)
            if mark in os.fsencode(name):
                found = True
            elif stat.S_ISREG(os.lstat(target).st_mode):
                with open(target, "rb") as handle:
                    tail = b""
                    while chunk := handle.read(1 << 20):
                        if mark in tail + chunk:
                            break
                        tail = chunk[-(len(mark) - 1):]
                    else:
                        continue
                found = True
            else:
                continue
            os.unlink(target)
    return found


@contextmanager
def runtime(attempt_dir, worktree, manifest):
    provider, mode = manifest["provider"], manifest["mode"]
    if provider not in ("codex", "claude", "grok") or mode not in ("inspect", "edit"):
        raise ProviderError("unsupported provider or worker mode")
    if provider == "grok":
        # Check the dedicated key, then run Grok through the loopback relay.
        with credential(manifest.get("auth_file")):
            pass
        with grok_runtime(attempt_dir, worktree, manifest) as grok:
            yield grok
        return
    binary = provider_path(provider, manifest.get("provider_bin"))
    client = f"/ae/{provider}"
    box = namespace(worktree, manifest, binary, client)
    if provider == "codex":
        helper = binary.with_name("codex-code-mode-host")
        if helper.is_file() and os.access(helper, os.X_OK):
            box.extend(("--ro-bind", str(helper.resolve(strict=True)), "/ae/codex-code-mode-host"))
    with credential(manifest.get("auth_file")) as auth, tempfile.TemporaryFile() as policy:
        fd = auth.fileno()
        if provider == "codex":
            policy.write(CODEX_POLICY.format(access="write" if mode == "edit" else "read").encode())
            policy.seek(0)
            prefix = [*box, "--ro-bind-data", str(fd), CODEX_AUTH, "--ro-bind-data",
                      str(policy.fileno()), f"{HOME}/.codex/config.toml", "--setenv", "CODEX_HOME", f"{HOME}/.codex",
                      "--", client]
            args = ["--strict-config", "exec", "--ephemeral", "--ignore-rules", "--no-subagents",
                    "--skip-git-repo-check", "--json", "-"]
            probes = [
                ("Codex command sandbox failed its credential and process isolation checks",
                 ["sandbox", "--permission-profile", "ae-worker", "--include-managed-config", "--",
                  "/usr/bin/python3", "-c",
                  CODEX_SANDBOX_CHECK, CODEX_AUTH]),
                ("Codex credential status check failed", ["login", "status"]),
            ]
            yield prefix, args, probes, (fd, policy.fileno()), frozenset()
        else:
            # Linux Claude native credentials use .credentials.json. A dedicated
            # single-line API key file selects bare mode instead.
            native = Path(manifest["auth_file"]).suffix == ".json"
            mounted_auth = CLAUDE_AUTH if native else CLAUDE_KEY
            token = None if native else claude_token(auth)
            if token:
                # A long-lived OAuth token needs the same mode as a native login.
                policy.write(token + b"\n")
                policy.flush()
                policy.seek(0)
                fd, native, mounted_auth = policy.fileno(), True, CLAUDE_TOKEN
            prefix = [*box, "--ro-bind-data", str(fd), mounted_auth,
                      "--setenv", "CLAUDE_CONFIG_DIR", f"{HOME}/.claude",
                      "--setenv", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1",
                      "--setenv", "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS", "1", "--"]
            if token:
                prefix.extend(("/bin/sh", "-ec", CLAUDE_TOKEN_EXPORT, "ae-claude", CLAUDE_TOKEN, client))
            elif native:
                prefix.append(client)
            else:
                # The credential is mounted only inside the namespace. Keep its
                # value out of argv, stdout, status JSON, and the supervisor's env.
                prefix.extend(("/bin/sh", "-ec", 'IFS= read -r ANTHROPIC_API_KEY < "$1" || [ -n "$ANTHROPIC_API_KEY" ]; '
                               'test -n "$ANTHROPIC_API_KEY"; export ANTHROPIC_API_KEY; shift; exec "$@"',
                               "ae-claude", CLAUDE_KEY, client))
            tools = ["Read", "Glob", "Grep"]
            if mode == "edit":
                tools.extend(("Edit", "Write"))
            scope = ["--safe-mode", "--restricted", "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                     "--disable-slash-commands"]
            if not native:
                scope.append("--bare")
            args = [*scope, "--permission-mode", "dontAsk", "--tools", ",".join(tools),
                    "--allowed-tools", ",".join(tools), "--disallowed-tools", "mcp__*",
                    "--no-session-persistence", "--print", "--verbose", "--output-format", "stream-json"]
            probes = [("Claude Code credential status check failed", [*scope, "auth", "status"])]
            if token:
                probes[0] = (probes[0][0], CheckedProbe(probes[0][1], check_claude_token))
                yield prefix, args, probes, (fd,), ClaudeTokenScope(tools, token)
            else:
                yield prefix, args, probes, (fd,), frozenset(tools)


class Turn:
    """Validate one startup and one successful terminal event from a client."""

    def __init__(self, provider, allowed_tools):
        self.provider = provider
        self.allowed_tools = allowed_tools
        self.session = None
        self.started = False
        self.completed = False
        self.report = None
        self.partial = b""
        self.grok_outside = set()
        self.grok_break = False
        self.grok_parts = []
        self.grok_calls = 0
        self.grok_omitted = False
        self.grok_excess = False
        self.grok_unknown = set()
        self.claude_token = isinstance(allowed_tools, ClaudeTokenScope)
        self.claude_rejected = False

    def accept(self, event):
        """Validate one parsed Grok event."""
        if self.completed:
            raise ProviderError("provider sent an event after completion")
        try:
            self.grok_event(event)
        except (RecursionError, TypeError) as error:
            raise ProviderError("invalid provider event JSON") from error

    def feed(self, data):
        *lines, self.partial = (self.partial + data).split(b"\n")
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line, object_pairs_hook=strict_object)
                if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                    raise ValueError
            except (ValueError, UnicodeError) as error:
                raise ProviderError("invalid provider event JSON") from error
            if self.completed:
                raise ProviderError("provider sent an event after completion")
            if self.provider == "codex":
                self.codex_event(event)
            elif self.provider == "claude":
                self.claude_event(event)
            elif self.provider == "grok":
                self.grok_event(event)
            else:
                raise ProviderError("unsupported provider or worker mode")

    def codex_event(self, event):
        kind = event["type"]
        if kind in ("error", "turn.failed"):
            raise ProviderError("Codex reported a failed turn")
        if kind == "thread.started":
            self.start_session(event.get("thread_id"))
        elif kind == "turn.started":
            if not self.session or self.started:
                raise ProviderError("invalid Codex turn startup")
            self.started = True
        elif kind == "item.completed":
            item = event.get("item")
            if not self.started or not isinstance(item, dict):
                raise ProviderError("invalid Codex completed item")
            if item.get("type") == "agent_message":
                self.report = item.get("text")
        elif kind == "turn.completed":
            if not self.started:
                raise ProviderError("Codex turn completed before startup")
            self.completed = True

    def claude_event(self, event):
        kind, subtype = event["type"], event.get("subtype")
        if kind == "system" and subtype == "init":
            tools = event.get("tools")
            if (not isinstance(tools, list) or any(not isinstance(tool, str) for tool in tools)
                    or set(tools) - self.allowed_tools - {"EndConversation"}
                    or event.get("mcp_servers") != [] or event.get("mcp_server_errors")):
                raise ProviderError("Claude Code initialized with an unexpected tool or MCP scope")
            self.start_session(event.get("session_id"))
            self.started = True
        elif kind == "result":
            if (not self.started or event.get("session_id") != self.session
                    or event.get("is_error") is not False or subtype != "success"):
                if self.claude_token and (self.claude_rejected or event.get("api_error_status") == 401):
                    raise ProviderError(CLAUDE_TOKEN_REJECTED)
                raise ProviderError("Claude Code reported an invalid or failed turn")
            self.report = event.get("result")
            self.completed = True
        elif kind == "error":
            raise ProviderError("Claude Code reported a failed turn")
        elif kind == "assistant" and self.claude_token:
            # Only the last message counts: Claude can recover from an earlier error.
            self.claude_rejected = event.get("error") == "authentication_failed"

    def grok_event(self, event):
        kind = event["type"]
        if kind not in GROK_EVENTS:
            raise ProviderError("Grok sent an unrecognized event")
        if kind in ("error", "max_turns_reached", "auto_compact_failed"):
            raise ProviderError("Grok reported a failed turn")
        if kind == "available_commands":
            tools = event.get("tools")
            # Grok 1.0.122 emits this startup event twice. A repeat is harmless
            # when the advertised tools stay inside the allowlist.
            if (not isinstance(tools, list)
                    or any(not isinstance(tool, str) for tool in tools)
                    or set(tools) - self.allowed_tools):
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.started = True
            return
        if not self.started:
            raise ProviderError("Grok sent an event before startup")
        if kind == "text":
            data = event.get("data")
            if not isinstance(data, str):
                raise ProviderError("Grok sent an invalid text event")
            self.grok_text(data)
        elif kind == "tool_call":
            if not self.grok_allows(event, event.get("toolName")) and not self.grok_defer(event):
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.grok_calls += 1
            if self.grok_calls > 20_000:
                raise ProviderError("Grok exceeded the tool call limit")
            self.grok_break = True
            self.grok_scope(event)
        elif kind == "tool_call_update":
            name = event.get("toolName")
            call = event.get("toolCallId")
            if isinstance(call, str) and call in self.grok_unknown:
                if event.get("status") == "failed":
                    self.grok_unknown.discard(call)
                elif event.get("status") is not None or event.get("rawOutput") is not None:
                    raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            elif name is not None and not self.grok_allows(event, name):
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.grok_scope(event)
        elif kind == "end":
            if event.get("stopReason") != "end_turn":
                raise ProviderError("Grok reported an invalid or failed turn")
            if self.grok_unknown:
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.start_session(event.get("sessionId"))
            self.completed = True
            self.grok_report()

    def grok_allows(self, event, name):
        if not isinstance(name, str):
            return False
        if name in self.allowed_tools:
            return True
        if isinstance(self.allowed_tools, GrokShellScope):
            import grok
            return grok.shell_companion(event, name)
        return False

    def grok_defer(self, event):
        """With a shell, a call to a tool that does not exist may fail without ending the turn."""
        call = event.get("toolCallId")
        if (not isinstance(self.allowed_tools, GrokShellScope) or not isinstance(event.get("toolName"), str)
                or event.get("status") not in ("pending", None) or not isinstance(call, str)
                or not 0 < len(call) <= 256 or len(self.grok_unknown) >= 64):
            return False
        self.grok_unknown.add(call)
        return True

    def grok_text(self, data):
        """Keep the text between tool calls as parts, and bound what is held."""
        if not data:
            return
        if self.grok_break or not self.grok_parts:
            if self.grok_parts:
                self.grok_parts[-1] = self.grok_parts[-1].rstrip()
                if not self.grok_parts[-1] or self.grok_excess:
                    self.grok_omitted = self.grok_omitted or self.grok_excess
                    self.grok_parts.pop()
            self.grok_excess = False
            self.grok_parts.append("")
            self.grok_trim(REPORT_LIMIT)
        self.grok_break = False
        if self.grok_excess:
            return
        self.grok_parts[-1] += data
        if len(self.grok_parts[-1]) > 4 * REPORT_LIMIT:
            self.grok_excess = True
            self.grok_parts[-1] = self.grok_parts[-1][:REPORT_LIMIT + 1]

    def grok_trim(self, limit):
        """Drop the oldest narration. The newest part always stays."""
        def size(text):
            return len(text.encode("utf-8", "replace")) + 2
        total = sum(map(size, self.grok_parts)) + (len(GROK_OMITTED) if self.grok_omitted else 0)
        while total > limit and len(self.grok_parts) > 1:
            if not self.grok_omitted:
                self.grok_omitted = True
                total += len(GROK_OMITTED)
            total -= size(self.grok_parts.pop(0))

    def grok_report(self):
        if self.grok_excess:
            raise ProviderError("provider report is invalid or exceeds the size limit")
        if self.grok_parts:
            self.grok_parts[-1] = self.grok_parts[-1].strip()
            self.grok_trim(REPORT_LIMIT + 1)
            self.report = (GROK_OMITTED if self.grok_omitted else "") + "\n\n".join(self.grok_parts)

    def grok_scope(self, event):
        """Backstop for the deny rules: a finished call outside the tree fails the turn."""
        if isinstance(self.allowed_tools, GrokShellScope):
            # Grok itself points the model at long command output in its private home.
            return
        call = event.get("toolCallId")
        call = call if isinstance(call, str) else ""
        given = event.get("rawInput")
        paths = [given[key] for key in GROK_PATH_ARGS
                 if isinstance(given, dict) and given.get(key) not in (None, "")]
        locations = event.get("locations")
        if isinstance(locations, list):
            paths.extend(item.get("path") for item in locations if isinstance(item, dict) and "path" in item)
        paths.extend(grok_result_paths(event.get("rawOutput")))
        if not all(map(grok_inside, paths)):
            self.grok_outside.add(call[:256])
        call = call[:256]
        if event.get("status") == "completed" and call in self.grok_outside and not grok_empty_search(event):
            raise ProviderError("Grok used a path outside the worker tree")

    def start_session(self, identity):
        if self.session or not isinstance(identity, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", identity):
            raise ProviderError("invalid provider session startup")
        self.session = identity

    def finish(self):
        if self.partial.strip() or not self.completed or not isinstance(self.report, str) or not self.report.strip():
            raise ProviderError("provider did not finish one complete turn with a report")
        if any(not char.isprintable() and char not in "\t\r\n" for char in self.report):
            raise ProviderError("provider report contains unsupported control characters")
        report = self.report.replace("\r\n", "\n").replace("\r", "\n").strip().encode("utf-8") + b"\n"
        if len(report) > REPORT_LIMIT:
            raise ProviderError("provider report is invalid or exceeds the size limit")
        return report


def execute(command, pass_fds, input_file, outputs, observe, deadline, cancelled, tick):
    """Stream two capped logs and return (state, exit status) for one process."""
    if cancelled():
        return "interrupted", None
    if time.monotonic() >= deadline:
        return "timed_out", None
    with subprocess.Popen(command, stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}, pass_fds=pass_fds,
                          start_new_session=True) as proc, selectors.DefaultSelector() as streams:
        streams.register(proc.stdout, selectors.EVENT_READ, 0)
        streams.register(proc.stderr, selectors.EVENT_READ, 1)
        size = [output.tell() if output is not None else 0 for output in outputs]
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
                        continue
                    index = key.data
                    spare = OUTPUT_LIMIT - size[index]
                    if outputs[index] is not None:
                        outputs[index].write(data[:spare])
                    if len(data) > spare:
                        raise ProviderError("provider exceeded the log size limit")
                    size[index] += len(data)
                    if index == 0:
                        observe(data)
                tick()
            return "exited", proc.returncode
        finally:
            stop_group(proc)


def grok_turn(prefix, command, fds, turn, prompt, events, errors, deadline, stopped, tick, session):
    import grok
    boxed = isinstance(session, grok.Session)
    if boxed and session.mode == "edit":
        prompt = GROK_GUIDE + prompt
    stream = grok.Stream(turn, events, strict_object, session.token if boxed else "")

    def watch():
        if boxed:
            session.watch()
        tick()

    tree = session.tree if boxed and session.mode == "edit" else None

    def discard(always):
        try:
            if always:
                grok.discard_tree(tree)
            else:
                grok.discard_if_over(tree)
        except grok.GrokError as error:
            session.left = str(error)
            raise ProviderError(str(error)) from error

    try:
        with grok.prompt_pipe(prompt) as input_file:
            phase, rc = grok.execute([*prefix, *command], fds, input_file, stream, errors,
                                     deadline, stopped, watch, stop_group, boxed, tree)
        if boxed and rc == GROK_REFUSED:
            raise grok.GrokError("Grok worker namespace failed its isolation check")
        if tree is not None:
            try:
                grok.check_tree_size(tree)
            except grok.TreeError:
                if phase == "exited":
                    raise
                discard(True)
        return phase, rc
    except grok.TreeError as error:
        if tree is not None:
            discard(True)
        raise ProviderError(str(error)) from error
    except grok.GrokError as error:
        if tree is not None:
            discard(False)
        raise ProviderError(str(error)) from error
    except ProviderError as error:
        if tree is not None:
            discard(False)
        # The relay knows why the API failed. Grok's own text is not trusted.
        reason = session.reason() if boxed and session() else None
        if reason:
            raise ProviderError(reason) from error
        raise
    finally:
        if boxed:
            session.stream_bytes = stream.bytes
        stream.close()


def grok_finish(turn, session):
    try:
        return turn.finish()
    except ProviderError as error:
        reason = session.reason()
        if reason:
            raise ProviderError(reason) from error
        raise


def claude_token_turn(command, fds, input_file, events, errors, turn, worktree, deadline, stopped, tick):
    """Run one turn and keep the long-lived token out of its logs and its tree."""
    leaked = False
    try:
        return execute(command, fds, input_file, (events, errors), turn.feed, deadline, stopped, tick)
    except ProviderError as error:
        leaked = str(error) == CLAUDE_TOKEN_LEAKED
        raise
    finally:
        try:
            leaked = remove_claude_token(worktree, events.mark) or leaked
        except OSError:
            if not leaked:
                raise
        if leaked:
            events.erase()
            errors.erase()
            raise ProviderError(CLAUDE_TOKEN_LEAKED)


def run(attempt_dir, worktree, manifest, prompt, verify, cancelled):
    """Pass the bounded report bytes to the verifier before publishing evidence."""
    deadline = time.monotonic() + manifest["timeout_seconds"]
    state, details = "failed", {}
    session = None
    token_scope = None
    set_status(attempt_dir, manifest, "starting")
    try:
        with runtime(attempt_dir, worktree, manifest) as runtime_value, \
                (attempt_dir / "stderr.log").open("xb") as errors:
            prefix, command, probes, fds, allowed_tools = runtime_value[:5]
            alive = runtime_value[5] if len(runtime_value) > 5 else (lambda: True)
            if manifest["provider"] == "grok" and hasattr(alive, "summary"):
                session = alive
            if isinstance(allowed_tools, ClaudeTokenScope):
                token_scope = allowed_tools
                errors = GuardedLog(errors, token_scope.mark)

            def stopped():
                if not alive():
                    raise ProviderError("Grok credential relay stopped")
                return cancelled()

            for diagnostic, args in probes:
                for fd in fds:
                    os.lseek(fd, 0, os.SEEK_SET)
                invocation = [*prefix, *args]
                if manifest["provider"] == "codex" and args[0] == "sandbox":
                    invocation = [*prefix[:-1], "/bin/sh", "-ec", CODEX_NAMESPACE_PROBE,
                                  "ae-codex-sandbox-probe", prefix[-1], *args]
                check = args.check if isinstance(args, CheckedProbe) else None
                seen = bytearray()
                phase, rc = execute(invocation, fds, subprocess.DEVNULL, (None, errors),
                                    seen.extend if check else (lambda _line: None),
                                    min(deadline, time.monotonic() + PROBE_SECONDS), stopped, lambda: None)
                if phase == "interrupted" or (phase == "timed_out" and time.monotonic() >= deadline):
                    state = phase
                    break
                if session is not None and rc == GROK_REFUSED:
                    raise ProviderError("Grok worker namespace failed its isolation check")
                if phase != "exited" or rc != 0:
                    raise ProviderError(diagnostic)
                if check:
                    check(bytes(seen))
            else:
                for fd in fds:
                    os.lseek(fd, 0, os.SEEK_SET)
                turn = Turn(manifest["provider"], allowed_tools)
                heartbeat = 0.0

                def tick():
                    nonlocal heartbeat
                    now = time.monotonic()
                    if turn.started and now >= heartbeat:
                        set_status(attempt_dir, manifest, "running")
                        heartbeat = now + HEARTBEAT_SECONDS

                with tempfile.TemporaryFile() as input_file, (attempt_dir / "events.jsonl").open("xb") as events:
                    if manifest["provider"] == "grok":
                        phase, rc = grok_turn(prefix, command, fds, turn, prompt, events, errors,
                                              deadline, stopped, tick, session)
                    else:
                        input_file.write(prompt)
                        input_file.seek(0)
                        if token_scope is None:
                            phase, rc = execute([*prefix, *command], fds, input_file, (events, errors),
                                                turn.feed, deadline, stopped, tick)
                        else:
                            phase, rc = claude_token_turn([*prefix, *command], fds, input_file,
                                                          GuardedLog(events, token_scope.mark), errors,
                                                          turn, worktree, deadline, stopped, tick)
                if rc is not None:
                    details["returncode"] = rc
                if phase != "exited":
                    state = phase
                elif rc != 0:
                    raise ProviderError((session.reason() if session is not None else None)
                                        or (CLAUDE_TOKEN_REJECTED if turn.claude_rejected else None)
                                        or "provider exited nonzero")
                else:
                    report = grok_finish(turn, session) if session is not None else turn.finish()
                    set_status(attempt_dir, manifest, "running", phase="verifying")
                    try:
                        evidence = verify(report)
                        if not isinstance(evidence, dict):
                            raise ValueError("verifier did not return an evidence object")
                        encoded = json.dumps(evidence, allow_nan=False).encode("utf-8")
                        if len(encoded) > REPORT_LIMIT:
                            raise ValueError("verification evidence exceeds size limit")
                    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
                        message = str(error)[:256] if isinstance(error, ValueError) else type(error).__name__
                        details["verification_error"] = "".join(char if char.isprintable() else " " for char in message)
                        raise ProviderError("independent verification failed") from error
                    if cancelled():
                        state = "interrupted"
                    elif time.monotonic() >= deadline:
                        state = "timed_out"
                    else:
                        with (attempt_dir / "report.txt").open("xb") as output:
                            output.write(report)
                            output.flush()
                            os.fsync(output.fileno())
                        details.update(verification=evidence, report_sha256=hashlib.sha256(report).hexdigest())
                        state = "complete"
    except ProviderError as error:
        if token_scope is not None and str(error) == CLAUDE_TOKEN_LEAKED:
            # The owner must learn of a leak, also after a stop or a timeout.
            details["reason"] = CLAUDE_TOKEN_LEAKED
        elif cancelled():
            state = "interrupted"
        elif time.monotonic() >= deadline:
            state = "timed_out"
        else:
            details["reason"] = str(error)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        details["reason"] = f"provider runtime failed ({type(error).__name__})"
    if manifest["provider"] == "grok":
        cause = session.reason() if session is not None else None
        if session is not None:
            details["relay"] = session.summary()
        if state == "interrupted":
            details["reason"] = "Grok worker attempt was stopped on request or by a signal"
        elif state == "timed_out":
            details["reason"] = (f"Grok worker attempt exceeded its time limit of {manifest['timeout_seconds']} s"
                                 + (f"; last API error: {cause}" if cause else ""))
        left = getattr(session, "left", "")
        if left and left not in details.get("reason", ""):
            details["reason"] = f"{details['reason']}; {left}" if details.get("reason") else left
    set_status(attempt_dir, manifest, state, **details)
    return 0 if state == "complete" else 1
