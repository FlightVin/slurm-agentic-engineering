#!/usr/bin/env python3
"""Deliver typed scheduler notifications to a dedicated persistent Codex thread."""
import argparse
import fcntl
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
from watch_state import read_state, replace_state, state_for


ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")
DIGEST = re.compile(r"[a-f0-9]{64}")
READ_ONLY = {"type": "readOnly", "networkAccess": False}
DISABLED = ("apps", "code_mode", "goals", "hooks", "memories", "multi_agent", "multi_agent_v2",
            "plugins", "shell_snapshot", "shell_tool", "skill_mcp_dependency_install", "view_image")
FAILED = {"FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "BOOT_FAIL", "DEADLINE", "REVOKED"}
INSTRUCTIONS = ("This persistent thread receives scheduler notifications for one workspace. "
                "Acknowledge each receipt with the exact requested identifier. "
                "Use no tools. Make no research decisions or state changes.")
MAX_MESSAGE = 2 * 1024 * 1024
INBOX_LIMIT = 25


class RelayError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise RelayError(message)


def private_dir(path):
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077 and info.st_uid == os.getuid(),
            "relay directories must be private, owner-controlled directories")


def checked_id(value):
    require(isinstance(value, str) and ID.fullmatch(value), "invalid Codex session identifier")
    return value


class AppServer:
    def __init__(self, home, cwd):
        self.home, self.cwd = home, cwd
        self.buffer = b""
        self.index = 0
        self.process = None
        self.deadline = time.monotonic() + 240

    def __enter__(self):
        require(not os.path.lexists(self.home / "config.toml"),
                "use a dedicated relay Codex home without config.toml")
        args = ["codex", "app-server", "--strict-config", "--listen", "stdio://"]
        for name in DISABLED:
            args += ["--disable", name]
        for override in ('notify=[]', 'model_provider="openai"', 'mcp_servers={}',
                         'project_doc_max_bytes=0', 'project_root_markers=[]',
                         'web_search="disabled"', 'cli_auth_credentials_store="file"'):
            args += ["-c", override]
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TMPDIR") if key in os.environ}
        env.update(HOME=str(self.home), CODEX_HOME=str(self.home))
        self.process = subprocess.Popen(args, cwd=self.cwd, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        start_new_session=True)
        return self

    def __exit__(self, *_exc):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.process.wait()
        finally:
            self.process.stdout.close()

    def send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def receive(self):
        fd = self.process.stdout.fileno()
        while True:
            left = self.deadline - time.monotonic()
            require(left > 0, "Codex App Server timed out")
            if b"\n" in self.buffer:
                break
            require(select.select([fd], [], [], left)[0], "Codex App Server timed out")
            data = os.read(fd, 8192)
            require(data, "Codex App Server closed its connection")
            self.buffer += data
            require(len(self.buffer) <= MAX_MESSAGE, "Codex App Server sent an oversized message")
        line, self.buffer = self.buffer.split(b"\n", 1)
        message = json.loads(line)
        # A server request is never approved by the relay.
        require(not ("method" in message and "id" in message), "Codex requested an interactive action")
        return message

    def call(self, method, params, observe=None):
        self.index += 1
        self.send({"id": self.index, "method": method, "params": params})
        while True:
            message = self.receive()
            if message.get("id") == self.index:
                require("result" in message, f"Codex rejected {method}")
                return message["result"]
            if observe:
                observe(message)

    def initialize(self):
        result = self.call("initialize", {"clientInfo": {"name": "ae_watch_relay", "version": "1"}})
        require(Path(result["codexHome"]).resolve() == self.home, "Codex used another configuration directory")
        self.send({"method": "initialized", "params": {}})
        result = self.call("config/read", {"cwd": str(self.cwd), "includeLayers": False})["config"]
        features = result["features"]
        require(result["notify"] in (None, []) and result["model_provider"] == "openai"
                and not result["mcp_servers"] and result["project_doc_max_bytes"] == 0
                and result["web_search"] == "disabled"
                and all(features.get(key) is False for key in DISABLED),
                "Codex did not apply the restricted relay configuration")

    def check_thread(self, thread, expected):
        identifier = checked_id(thread["id"])
        require(expected is None or identifier == expected, "Codex returned another session")
        require(thread["ephemeral"] is False and Path(thread["cwd"]).resolve() == self.cwd,
                "Codex session is ephemeral or belongs to another workspace")
        require(thread["status"]["type"] in ("notLoaded", "idle"), "Codex session is busy or unavailable")
        return identifier

    def bind(self, thread_id):
        params = {"cwd": str(self.cwd), "sandbox": "read-only", "approvalPolicy": "never",
                  "developerInstructions": INSTRUCTIONS}
        if thread_id:
            saved = self.call("thread/read", {"threadId": thread_id, "includeTurns": False})
            self.check_thread(saved["thread"], thread_id)
            params.update(threadId=thread_id, excludeTurns=True)
            result = self.call("thread/resume", params)
        else:
            result = self.call("thread/start", dict(params, ephemeral=False))
        require(result["approvalPolicy"] == "never" and result["sandbox"] == READ_ONLY
                and result["modelProvider"] == "openai"
                and result["instructionSources"] == [] and Path(result["cwd"]).resolve() == self.cwd,
                "Codex did not apply the requested workspace and approval policy")
        return self.check_thread(result["thread"], thread_id)


def event_prompt(event):
    rows = []
    for row in event["events"][:32]:
        kind = row["type"]
        if kind == "group":
            completed, target = row["completed"], row["target"]
            require(type(completed) is int and type(target) is int and 1 <= target <= completed,
                    "invalid group event")
            rows.append({"type": "group", "completed": completed, "target": target})
            continue
        job, state = row["job_id"], row["state"]
        permitted = {"failed": FAILED, "completed": {"COMPLETED"}, "restarted": {"RESTARTED"},
                     "preempted": {"PREEMPTED"}}
        require(re.fullmatch(r"[0-9]{1,20}", job) and state in permitted.get(kind, ()), "invalid job event")
        restart = row.get("restarts", 0)
        require(type(restart) is int and 0 <= restart < 2**31, "invalid restart count")
        rows.append({"type": kind, "job_id": job, "state": state, "restarts": restart})
    payload = {"id": event["id"], "workspace_id": event["workspace_id"],
               "events": rows, "total": len(event["events"])}
    return "Scheduler receipt " + json.dumps(payload, sort_keys=True, separators=(",", ":")) + (
        "\nReply with the following exact text and use no tools: ACK " + event["id"])


def final_ack(items, ack):
    messages = [item["text"] for item in items if item["type"] == "agentMessage"]
    allowed = {"userMessage", "agentMessage", "reasoning", "contextCompaction"}
    return bool(messages and messages[-1].strip() == ack
                and all(item["type"] in allowed for item in items))


def deliver(server, event, state, journal):
    thread_id = state["thread_id"]
    prompt = event_prompt(event)
    ack = "ACK " + event["id"]
    if state["phase"] == "dispatching":
        history = server.call("thread/turns/list", {"threadId": thread_id, "itemsView": "full", "limit": 8})
        matches = []
        for turn in history["data"]:
            if state["turn_id"] is not None and turn["id"] != state["turn_id"]:
                continue
            if any(part.get("text") == prompt for item in turn["items"] if item["type"] == "userMessage"
                   for part in item["content"] if part["type"] == "text"):
                matches.append(turn)
        require(len(matches) == 1 and matches[0]["status"] == "completed" and final_ack(matches[0]["items"], ack),
                "previous dispatch is unresolved. Inspect the saved thread and resolve the pending receipt attended")
        state["turn_id"] = checked_id(matches[0]["id"])
        return
    state.update(phase="dispatching", event_id=event["id"], turn_id=None)
    replace_state(journal, state)
    items, completions = {}, {}

    def observe(notification):
        params = notification.get("params", {})
        if params.get("threadId") != thread_id:
            return
        if notification.get("method") == "item/completed":
            items.setdefault(params["turnId"], []).append(params["item"])
            require(sum(map(len, items.values())) <= 128, "Codex exceeded the notification limit")
        elif notification.get("method") == "turn/completed":
            completions[params["turn"]["id"]] = params["turn"]["status"]
            require(len(completions) <= 8, "Codex returned too many finished turns")

    result = server.call("turn/start", {"threadId": thread_id,
                                      "input": [{"type": "text", "text": prompt}],
                                      "approvalPolicy": "never", "sandboxPolicy": READ_ONLY}, observe)
    turn_id = checked_id(result["turn"]["id"])
    state["turn_id"] = turn_id
    replace_state(journal, state)
    while turn_id not in completions:
        observe(server.receive())
    require(completions[turn_id] == "completed" and final_ack(items.get(turn_id, []), ack),
            "Codex did not complete the expected acknowledgment. The receipt is still pending")


def watch_call(watcher, workspace, *args):
    owner, liveness = os.pipe()
    try:
        try:
            proc = subprocess.Popen([watcher, "-w", workspace, *args], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, start_new_session=True, pass_fds=(owner,),
                                    env=dict(os.environ, AE_WATCH_RELAY_OWNER=str(owner)))
        finally:
            os.close(owner)
        try:
            stdout, _ = proc.communicate()
        except BaseException:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                except ProcessLookupError:
                    pass
            raise
        finally:
            proc.stdout.close()
    finally:
        os.close(liveness)
    result = json.loads(stdout)
    require(result.get("schema") == 1 and result.get("type") != "error", "watcher did not produce a valid delivery")
    return result


def watch_receipt(watcher, workspace, identifier):
    result = watch_call(watcher, workspace, "--receipt", identifier)
    require(result.get("id") == identifier and result["type"] == "receipt", "watcher receipt did not match")


def inbox_entry(directory, workspace_id, identifier):
    require(DIGEST.fullmatch(identifier), "expected a full event ID")
    record = read_state(directory / (identifier + ".json"))
    require(record["event"]["id"] == identifier and record["event"]["workspace_id"] == workspace_id,
            "relay inbox entry belongs to another workspace or event")
    return record


def archive_event(directory, workspace_id, state, event):
    directory.mkdir(exist_ok=True)
    private_dir(directory)
    identifier = event["id"]
    record = {"schema": 1, "event": event, "thread_id": state["thread_id"], "turn_id": state["turn_id"]}
    try:
        existing = inbox_entry(directory, workspace_id, identifier)
    except FileNotFoundError:
        replace_state(directory / (identifier + ".json"), record)
    else:
        require(existing == record, "relay inbox already contains different evidence for this event")


def attended_inbox(command, directory, workspace_id, options):
    require(len(options) <= 1 and (command == "inbox" or options), "usage: inbox [ID] or handled ID")
    if options:
        private_dir(directory)
        identifier = options[0]
        record = inbox_entry(directory, workspace_id, identifier)
        marker = directory / (identifier + ".handled")
        if command == "handled":
            replace_state(marker, {"schema": 1, "id": identifier})
            record = {"id": identifier}
        print(json.dumps(dict(record, handled=marker.exists())), flush=True)
        return 0
    entries = []
    if directory.exists():
        private_dir(directory)
        entries = sorted((item.stat().st_mtime_ns, item.stem) for item in directory.glob("*.json")
                         if DIGEST.fullmatch(item.stem) and not (directory / (item.stem + ".handled")).exists())
    summary = []
    for _, identifier in entries[:INBOX_LIMIT]:
        record = inbox_entry(directory, workspace_id, identifier)
        summary.append({"id": identifier, "thread_id": record["thread_id"], "count": len(record["event"]["events"])})
    print(json.dumps({"events": summary, "remaining": max(0, len(entries) - INBOX_LIMIT)}), flush=True)
    return 0


def relay(watcher, repo, workspace, workspace_id, state_dir, journal, options):
    try:
        state = read_state(journal)
    except FileNotFoundError:
        state = {"schema": 1, "workspace_id": workspace_id, "thread_id": None, "phase": "ready"}
    require(state["workspace_id"] == workspace_id, "relay state belongs to another workspace")
    home = Path(os.environ.get("AE_RELAY_CODEX_HOME", ""))
    require(home.is_absolute(), "set AE_RELAY_CODEX_HOME to an absolute path")
    private_dir(home)
    home = home.resolve(strict=True)
    require(home != (Path.home() / ".codex").resolve() and not home.is_relative_to(repo),
            "use a separate relay Codex home outside the host repository")
    require(state.get("codex_home", str(home)) == str(home), "relay was bound with another Codex home")
    cwd = state_dir / "relay-context"
    cwd.mkdir(exist_ok=True)
    private_dir(cwd)
    cwd = cwd.resolve()
    while True:
        if state["phase"] in ("acknowledged", "dispatching"):
            pending = watch_call(watcher, workspace, "--pending-json")
            if pending.get("id") != state["event_id"]:
                # Only an exact, idempotent receipt can prove that an attended operator resolved it.
                watch_receipt(watcher, workspace, state["event_id"])
                state.update(phase="ready", event_id=None, turn_id=None)
                replace_state(journal, state)
        if state["phase"] == "acknowledged":
            event = pending
        else:
            event = watch_call(watcher, workspace, "--event-json", "--static-config", *options)
        if event["type"] != "event":
            print(json.dumps({"type": event["type"]}), flush=True)
            return {"idle": 0, "expired": 0, "query_error": 4}.get(event["type"], 2)
        identifier = event["id"]
        require(DIGEST.fullmatch(identifier) and event["workspace_id"] == workspace_id,
                "watcher event belongs to another workspace")
        require(state["phase"] == "ready" or state["event_id"] == identifier, "unresolved previous dispatch")
        if state["phase"] != "acknowledged":
            with AppServer(home, cwd) as server:
                server.initialize()
                state["thread_id"] = server.bind(state["thread_id"])
                state["codex_home"] = str(home)
                replace_state(journal, state)
                deliver(server, event, state, journal)
                state["phase"] = "acknowledged"
                replace_state(journal, state)
        archive_event(state_dir / "relay-inbox", workspace_id, state, event)
        watch_receipt(watcher, workspace, identifier)
        print(json.dumps({"type": "acknowledged", "event_id": identifier, "thread_id": state["thread_id"]}), flush=True)
        state.update(phase="ready", event_id=None, turn_id=None)
        replace_state(journal, state)
        if "--once" in options:
            return 0


def main(repo, workspace, watcher, command, options):
    os.umask(0o077)
    repo = Path(repo).resolve(strict=True)
    workspace = Path(workspace).resolve(strict=True)
    workspace_id, state_dir = state_for(repo, workspace)
    journal = state_dir / "relay.json"
    if command in ("inbox", "handled"):
        return attended_inbox(command, state_dir / "relay-inbox", workspace_id, options)
    if command == "status":
        require(not options, "status does not take watch options")
        try:
            state = read_state(journal)
        except FileNotFoundError:
            state = {}
        pending = watch_call(watcher, workspace, "--pending-json")
        print(json.dumps({"phase": state.get("phase", "unbound"), "thread_id": state.get("thread_id"),
                          "pending_event_id": pending.get("id"), "dispatch_event_id": state.get("event_id")}))
        return 0
    parser = argparse.ArgumentParser(prog="ae-relay run", allow_abbrev=False)
    parser.add_argument("--once", action="store_true")
    for option in ("--interval", "--max-hours", "--max-errors", "--suppress-done"):
        parser.add_argument(option)
    parser.add_argument("--when-complete", action="append")
    parsed = parser.parse_args(options)
    options = ["--once"] if parsed.once else []
    for name in ("interval", "max_hours", "max_errors", "suppress_done"):
        value = getattr(parsed, name)
        if value is not None:
            options.extend((f"--{name.replace('_', '-')}", value))
    for value in parsed.when_complete or ():
        options.extend(("--when-complete", value))
    state_dir.mkdir(parents=True, exist_ok=True)
    private_dir(state_dir)
    with os.fdopen(os.open(state_dir / "relay-lease", os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RelayError("another relay owns this workspace") from error
        return relay(watcher, repo, workspace, workspace_id, state_dir, journal, options)


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        require(len(sys.argv) >= 5 and sys.argv[4] in ("status", "run", "inbox", "handled"),
                "expected status, run, inbox, or handled")
        sys.exit(main(*sys.argv[1:5], sys.argv[5:]))
    except RelayError as error:
        sys.exit(f"ae-relay: {error}")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"ae-relay: delivery unavailable ({type(error).__name__}). Check status before rearming")
    except KeyboardInterrupt:
        sys.exit(130)
