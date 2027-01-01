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
# `grok inspect` can disagree with a real turn about folder trust. Accept only
# builds that passed tests/integration/grok_canary.py.
GROK_VERSIONS = {"1.0.122": "6601fc1d2a9d"}
GROK_VERSION_LINE = re.compile(r"grok ([0-9.]+) \(([0-9a-f]+)\)(?: \[[a-z]+\])?", re.ASCII)
GROK_TRUST = '[folders."{work}"]\ntrusted = false\ndecided_at = {now}\n'
GROK_OUTSIDE = ("/ae", "/bin", "/dev", "/etc", "/home", "/lib", "/lib64", "/proc", "/sbin", "/tmp", "/usr")
# `Read(/*)` would also deny /workspace, so deny each top-level entry instead.
GROK_DENY = (
    *(f"{tool}({path}{suffix})" for path in GROK_OUTSIDE
      for tool in ("Read", "Grep", "Edit", "Write") for suffix in ("", "/**")),
    "Read(/)", "Grep(/)", "Edit(/*)", "Write(/*)", "Bash", "WebFetch", "MCPTool",
)
GROK_PATH_ARGS = ("target_file", "target_directory", "file_path", "path")
GROK_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", re.ASCII)
GROK_INSPECT_TOOLS = ("read_file", "grep", "list_dir", "glob")
GROK_EDIT_TOOLS = ("search_replace", "write")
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

# The client needs egress to its own service. Only the Codex command sandbox
# has shell execution, with a separate filesystem and network policy.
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
         "--token-fd", str(token_r), "--ready-fd", str(ready_w), "--model", model],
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


def check_grok_version(output):
    match = GROK_VERSION_LINE.fullmatch(output.decode("ascii", "replace").strip())
    if not match or GROK_VERSIONS.get(match[1]) != match[2]:
        accepted = ", ".join(f"{version} ({build})" for version, build in sorted(GROK_VERSIONS.items()))
        raise ProviderError(f"Grok version has not passed the worker canary test; accepted: {accepted}")


def check_grok_scope(output):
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
                 and policy["loaded"] == len(GROK_DENY) and policy["skipped"] == []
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


@contextmanager
def grok_runtime(attempt_dir, worktree, manifest):
    binary = provider_path("grok", manifest.get("provider_bin"))
    client = "/ae/grok"
    box = namespace(worktree, manifest, binary, client)
    model = grok_model(manifest.get("model"))
    check_grok_tree(Path(worktree))
    token = secrets.token_hex(32)
    grok_home = Path(attempt_dir) / "grok-home"
    grok_home.mkdir(mode=0o700)
    relay, port = start_relay(manifest["auth_file"], token, model)
    try:
        config = grok_home / "config.toml"
        config.write_text(GROK_CONFIG.format(catalog=GROK_CATALOG, model=model, port=port,
                                             env_key=GROK_TOKEN_ENV,
                                             context_window=GROK_CONTEXT[model],
                                             deny=json.dumps(list(GROK_DENY))), encoding="utf-8")
        config.chmod(0o600)
        # Record an explicit refusal, so that no default can trust the tree.
        trust = grok_home / "trusted_folders.toml"
        trust.write_text(GROK_TRUST.format(work=WORK, now=int(time.time())), encoding="utf-8")
        trust.chmod(0o600)
        with tempfile.TemporaryFile() as token_file:
            token_file.write(token.encode("ascii") + b"\n")
            token_file.seek(0)
            prefix = [*box, "--bind", str(grok_home), GROK_HOME,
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
                      "--", "/bin/sh", "-ec", GROK_TOKEN_EXPORT, "ae-grok", GROK_TOKEN_PATH, client]
            tools = grok_tools(manifest["mode"])
            denied = list(GROK_DENIED_TOOLS)
            if manifest["mode"] != "edit":
                denied.extend(GROK_EDIT_TOOLS)
            # dontAsk runs only pre-approved tools. Native grok -p ignores
            # acceptEdits, so edit mode pre-approves Write and Edit.
            args = ["--cwd", WORK, "-m", GROK_CATALOG, "--tools", ",".join(tools),
                    "--disallowed-tools", ",".join(denied), "--no-subagents",
                    "--disable-web-search", "--no-memory", "--no-plan",
                    "--permission-mode", "dontAsk"]
            if manifest["mode"] == "edit":
                args.extend(["--allow", "Write", "--allow", "Edit"])
            args.extend(["--output-format", "streaming-json", "--verbatim", "-p"])
            probes = [("Grok version check failed", CheckedProbe(["--version"], check_grok_version)),
                      ("Grok isolation check failed",
                       CheckedProbe(["--cwd", WORK, "inspect", "--json"], check_grok_scope))]

            def alive():
                return relay.poll() is None

            yield prefix, args, probes, (token_file.fileno(),), frozenset(tools), alive
    finally:
        stop_group(relay)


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
            prefix = [*box, "--ro-bind-data", str(fd), mounted_auth,
                      "--setenv", "CLAUDE_CONFIG_DIR", f"{HOME}/.claude",
                      "--setenv", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1",
                      "--setenv", "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS", "1", "--"]
            if native:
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
                raise ProviderError("Claude Code reported an invalid or failed turn")
            self.report = event.get("result")
            self.completed = True
        elif kind == "error":
            raise ProviderError("Claude Code reported a failed turn")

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
            if self.grok_break and self.report and data:
                self.report = self.report.rstrip() + "\n\n"
            if data:
                self.grok_break = False
            self.report = (self.report or "") + data
        elif kind == "tool_call":
            name = event.get("toolName")
            if not isinstance(name, str) or name not in self.allowed_tools:
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.grok_break = True
            self.grok_scope(event)
        elif kind == "tool_call_update":
            name = event.get("toolName")
            if name is not None and (not isinstance(name, str) or name not in self.allowed_tools):
                raise ProviderError("Grok initialized with an unexpected tool or MCP scope")
            self.grok_scope(event)
        elif kind == "end":
            if event.get("stopReason") != "end_turn":
                raise ProviderError("Grok reported an invalid or failed turn")
            self.start_session(event.get("sessionId"))
            self.completed = True

    def grok_scope(self, event):
        """Backstop for the deny rules: a finished call outside the tree fails the turn."""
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
            self.grok_outside.add(call)
        if event.get("status") == "completed" and call in self.grok_outside:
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


def run(attempt_dir, worktree, manifest, prompt, verify, cancelled):
    """Pass the bounded report bytes to the verifier before publishing evidence."""
    deadline = time.monotonic() + manifest["timeout_seconds"]
    state, details = "failed", {}
    set_status(attempt_dir, manifest, "starting")
    try:
        with runtime(attempt_dir, worktree, manifest) as runtime_value, \
                (attempt_dir / "stderr.log").open("xb") as errors:
            prefix, command, probes, fds, allowed_tools = runtime_value[:5]
            alive = runtime_value[5] if len(runtime_value) > 5 else (lambda: True)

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
                    input_file.write(prompt)
                    input_file.seek(0)
                    phase, rc = execute([*prefix, *command], fds, input_file, (events, errors), turn.feed,
                                        deadline, stopped, tick)
                if rc is not None:
                    details["returncode"] = rc
                if phase != "exited":
                    state = phase
                elif rc != 0:
                    raise ProviderError("provider exited nonzero")
                else:
                    report = turn.finish()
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
        if cancelled():
            state = "interrupted"
        elif time.monotonic() >= deadline:
            state = "timed_out"
        else:
            details["reason"] = str(error)
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        details["reason"] = f"provider runtime failed ({type(error).__name__})"
    set_status(attempt_dir, manifest, state, **details)
    return 0 if state == "complete" else 1
