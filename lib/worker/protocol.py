"""Validate and transport the scoped contents of one investigation."""
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

from runner import read_input, strict_object

SNAPSHOT_LIMIT = 32 * 1024 * 1024
FILE_LIMIT = 4 * 1024 * 1024
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", re.ASCII)
ATTEMPT = re.compile(r"[0-9a-f]{32}", re.ASCII)
FORBIDDEN = {
    ".git", ".gitmodules", ".codex", ".claude", ".agents", ".mcp.json", ".ae-workspace",
    "agents.md", "agents.override.md", "claude.md", "claude.local.md",
}
# Further names from which Grok loads instructions, settings or code.
GROK_FORBIDDEN = {
    ".grok", ".grok-plugin", ".claude-plugin", ".cursor", ".cursorrules", ".envrc",
    ".lsp.json", "agent.md",
}


class GrokRoots(list):
    """Excluded roots of a Grok attempt. Other providers keep plain lists."""


def roots_for(provider, roots):
    return GrokRoots(roots) if provider == "grok" else roots


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")


def load(path, limit=16_384):
    return json.loads(read_input(path, limit), object_pairs_hook=strict_object)


def path_parts(path):
    if not isinstance(path, str) or not path or len(path) > 1024 or any(ord(c) < 32 for c in path):
        raise ValueError("invalid worker path")
    parts = path.split("/")
    if any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError(f"invalid worker path: {path!r}")
    return parts


def protected(path, roots):
    parts = path_parts(path)
    if isinstance(roots, GrokRoots) and any(part.casefold() in GROK_FORBIDDEN for part in parts):
        return True
    return any(within(path.casefold(), root.casefold()) for root in roots) or any(part.casefold() in FORBIDDEN for part in parts)


def within(path, prefix):
    return prefix == "." or path == prefix or path.startswith(prefix + "/")


def read_plan(plan, roots):
    if not isinstance(plan, dict) or plan.keys() != {"mode", "read", "write", "verify", "timeout_seconds"}:
        raise ValueError("worker.json needs mode, read, write, verify and timeout_seconds")
    mode = plan["mode"]
    if mode not in ("inspect", "edit"):
        raise ValueError("worker mode must be inspect or edit")
    for field in ("read", "write"):
        paths = plan[field]
        if not isinstance(paths, list) or len(paths) > 256:
            raise ValueError(f"invalid worker {field} scope")
        for path in paths:
            if field == "read" and path == ".":
                continue
            if protected(path, roots):
                raise ValueError(f"worker scope includes protected path: {path!r}")
        if len(set(paths)) != len(paths):
            raise ValueError(f"duplicate worker {field} path")
    if not plan["read"] or bool(plan["write"]) != (mode == "edit"):
        raise ValueError("edit mode needs exact write paths and inspect mode forbids write paths")
    verifier = plan["verify"]
    if protected(verifier, roots) or not verifier.endswith(".py") or verifier in plan["write"]:
        raise ValueError("verify must name a pinned Python file outside the write scope")
    for path in [verifier, *plan["write"]]:
        if not any(within(path, prefix) for prefix in plan["read"]):
            raise ValueError(f"worker path is outside the read scope: {path!r}")
    timeout = plan["timeout_seconds"]
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("worker timeout must be 1–3600 seconds")
    return plan


def git(repo, *args, input=None, env=None):
    command = ["git", "-C", str(repo), *args]
    result = subprocess.run(command, input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=dict(os.environ if env is None else env, GIT_NO_REPLACE_OBJECTS="1"), timeout=60)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()[:1000]
        raise ValueError(f"git {args[0]} failed: {detail}")
    return result.stdout


def snapshot(repo, base, plan, roots):
    entries = {}
    listing = git(repo, "ls-tree", "-rz", "--full-tree", base)
    for record in listing.split(b"\0"):
        if not record:
            continue
        info, path_bytes = record.split(b"\t", 1)
        path = path_bytes.decode("utf-8")
        mode, kind, oid = info.decode("ascii").split()
        if protected(path, roots) or not any(within(path, p) for p in plan["read"]):
            continue
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError(f"worker read scope includes a symlink or submodule: {path!r}")
        entries[path] = (mode, oid)
    if plan["verify"] not in entries:
        raise ValueError("pinned verifier is absent from the worker snapshot")

    bundle = {}
    total = 0
    # Batch headers expose object sizes so large objects can be rejected before reading them.
    with subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")) as proc:
        try:
            for path, (mode, oid) in entries.items():
                proc.stdin.write(oid.encode("ascii") + b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline(256).split()
                if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
                    raise ValueError("Git returned unexpected snapshot data")
                size = int(header[2])
                total += size
                if size < 0 or size > FILE_LIMIT or total > SNAPSHOT_LIMIT:
                    raise ValueError("worker snapshot exceeds its size limit")
                data = proc.stdout.read(size)
                if len(data) != size or proc.stdout.read(1) != b"\n":
                    raise ValueError("worker snapshot data is incomplete")
                bundle[path] = entry(mode, data)
            proc.stdin.close()
            if proc.wait(timeout=5):
                raise ValueError("cannot read Git objects for worker snapshot")
        finally:
            if proc.poll() is None:
                proc.kill()
    return bundle


def entry(mode, data):
    return {"mode": mode, "data": base64.b64encode(data).decode("ascii")}


def decode_entry(value):
    if not isinstance(value, dict) or value.keys() != {"mode", "data"} or value["mode"] not in ("100644", "100755"):
        raise ValueError("invalid worker file record")
    data = base64.b64decode(value["data"], validate=True)
    if len(data) > FILE_LIMIT:
        raise ValueError("worker file is too large")
    return data


def materialize(tree, bundle, roots):
    tree.mkdir(mode=0o700)
    for path, value in bundle.items():
        if protected(path, roots):
            raise ValueError("worker snapshot contains protected input")
        target = tree / path
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(decode_entry(value))
        target.chmod(0o700 if value["mode"] == "100755" else 0o600)


def changes(tree, original, plan, roots):
    seen = set()
    result = {}
    total = 0
    if tree.is_symlink() or not tree.is_dir():
        raise ValueError("worker replaced its working directory")
    def fail(error):
        raise error

    for directory, directories, files in os.walk(tree, followlinks=False, onerror=fail):
        for name in directories:
            target = Path(directory) / name
            if target.is_symlink() or protected(target.relative_to(tree).as_posix(), roots):
                raise ValueError("worker created a symlink or protected directory")
        for name in files:
            target = Path(directory) / name
            path = target.relative_to(tree).as_posix()
            meta = target.lstat()
            if protected(path, roots) or not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ValueError(f"worker created unsupported or protected file: {path!r}")
            data = read_input(target, FILE_LIMIT)
            total += len(data)
            if total > SNAPSHOT_LIMIT:
                raise ValueError("worker output tree exceeds its size limit")
            value = entry("100755" if meta.st_mode & 0o111 else "100644", data)
            if value != original.get(path):
                result[path] = value
            seen.add(path)
    for path in original.keys() - seen:
        result[path] = None
    validate_changes(result, plan, roots)
    return result


def validate_changes(result, plan, roots):
    if not isinstance(result, dict):
        raise ValueError("invalid worker change set")
    for path, value in result.items():
        if protected(path, roots) or path not in plan["write"]:
            raise ValueError(f"worker changed a path outside its write scope: {path!r}")
        if value is not None:
            decode_entry(value)
