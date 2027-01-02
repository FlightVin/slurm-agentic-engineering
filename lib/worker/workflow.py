"""Laptop orchestration and trusted Git publication for scoped Tinkers."""
import argparse
import contextlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from protocol import ATTEMPT, SHA, decode_entry, digest, encoded, git, load, read_plan, roots_for, snapshot, validate_changes
from runner import NAME, read_input

FILES = ("attempt.py", "protocol.py", "provider.py", "runner.py")
GROK_FILES = (*FILES, "relay.py", "grok.py", "grok_forward.py")
SOURCE = Path(__file__).resolve().parent


class Endpoint:
    def __init__(self, host, root):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", host):
            raise ValueError("invalid worker SSH host")
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", root) or ".." in root.split("/"):
            raise ValueError("worker remote root must be a safe absolute path")
        self.host = host
        self.root = root.rstrip("/")

    def shell(self, command, timeout=70):
        return self.call(["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", self.host, command], timeout)

    def call(self, command, timeout):
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        if result.returncode:
            detail = (result.stderr or result.stdout).decode("utf-8", errors="replace").strip()[:2000]
            raise ValueError(f"worker transport exited {result.returncode}: {detail}")
        return result.stdout

    def copy(self, paths, directory):
        self.call(["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
                   *map(str, paths), f"{self.host}:{directory}/"], 120)

    def script(self, server, investigation, action, *args, step=None):
        argv = ["python3", "-E", "-s", "-B", server, self.root, investigation, action, *args]
        if step:
            argv = ["srun", f"--jobid={step['job_id']}", "--overlap", "--nodes=1", "--ntasks=1",
                    f"--nodelist={step['node']}", *argv]
        return json.loads(self.shell(shlex.join(argv)))

    @contextlib.contextmanager
    def control(self):
        path = f"{self.root}/worker-control-{uuid.uuid4().hex}"
        self.shell(f"umask 077; mkdir -- {shlex.quote(path)}")
        try:
            self.copy([SOURCE / file for file in FILES], path)
            yield f"{path}/attempt.py"
        finally:
            files = " ".join(shlex.quote(f"{path}/{file}") for file in FILES)
            failure = sys.exc_info()[0]
            try:
                self.shell(f"rm -f -- {files} && rmdir -- {shlex.quote(path)}")
            except (OSError, ValueError, subprocess.SubprocessError):
                if failure is None:
                    raise
                print(f"ae worker: could not remove temporary control files at {path}", file=sys.stderr)


def workspace_roots(repo, base, extra):
    names = git(repo, "ls-tree", "-rz", "--name-only", "--full-tree", base).decode("utf-8").split("\0")
    return sorted({"research", *extra, *(name.rsplit("/", 1)[0] for name in names if name.endswith("/.ae-workspace"))})


def fetch_tip(repo, remote, branch):
    # FETCH_HEAD is shared among all investigations. A private ref pins this fetch.
    ref = f"refs/ae/worker-fetch/{uuid.uuid4().hex}"
    try:
        git(repo, "fetch", "--quiet", "--no-write-fetch-head", "--no-tags", remote, f"refs/heads/{branch}:{ref}")
        return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").decode("ascii").strip()
    finally:
        git(repo, "update-ref", "-d", ref)


def destination_for(repo, remote):
    urls = git(repo, "remote", "get-url", "--push", "--all", remote).decode("utf-8").splitlines()
    if len(urls) != 1:
        raise ValueError("worker publication requires exactly one configured push destination")
    fetch = git(repo, "remote", "get-url", "--all", remote)
    return urls[0], digest(encoded([remote, fetch.decode("utf-8"), urls[0]]))


def launch(args, endpoint, server):
    if args.provider not in ("codex", "claude", "grok") or not Path(args.auth_file).is_absolute():
        raise ValueError("scoped workers require a supported provider and absolute remote AE_WORKER_AUTH_FILE")
    auto = args.provider == "grok" and args.provider_bin == "auto"
    provider_bin = "" if auto else args.provider_bin
    if args.provider == "grok" and provider_bin and not Path(provider_bin).is_absolute():
        raise ValueError("AE_GROK_WORKER_BIN (or AE_WORKER_BIN) must be an absolute remote executable path")
    if provider_bin and not Path(provider_bin).is_absolute():
        raise ValueError("AE_WORKER_BIN must be an absolute remote executable path")
    model = effort = ""
    if args.provider == "grok":
        from provider import ProviderError, grok_effort, grok_model
        try:
            model = grok_model(getattr(args, "model", "") or None)
            effort = grok_effort(getattr(args, "effort", "") or None)
        except ProviderError as error:
            raise ValueError(str(error)) from error
    base = fetch_tip(args.repo, args.remote, args.branch)
    destination, fingerprint = destination_for(args.repo, args.remote)
    if remote_sha(args.repo, destination, args.branch) != base:
        raise ValueError("configured fetch and push destinations disagree on the investigation base")
    roots = roots_for(args.provider, workspace_roots(args.repo, base, args.exclude))
    plan = read_plan(load(args.brief.with_name("worker.json")), roots)
    brief = read_input(args.brief, 32_768)
    if not brief.decode("utf-8").strip():
        raise ValueError("worker brief is empty")
    content = encoded(snapshot(args.repo, base, plan, roots))
    routes = [route for route in args.route if all(route)]
    allocation = endpoint.script(server, args.id, "binding", str(args.job), json.dumps(routes))
    if (args.account and allocation["account"] != args.account) or (args.node and allocation["node"] != args.node):
        raise ValueError("running standby differs from the configured account or node pins")
    if auto:
        # The manifest records the exact saved build. The worker checks that build again.
        from grok_doctor import kept_build
        provider_bin, build, new = kept_build(endpoint.host, allocation["job_id"], allocation["node"])
        print(f"grok build: {'saved' if new else 'using saved'} {build} at {provider_bin}")
    git(args.repo, "update-ref", f"refs/ae/scoped/{args.branch}", base)
    attempt = uuid.uuid4().hex
    manifest = {
        "schema": 2, "workspace": digest(os.fsencode(endpoint.root)), "investigation": args.id,
        "attempt": attempt, "allocation": allocation, "branch": args.branch, "base_sha": base,
        "destination_sha256": fingerprint, "authoritative": args.authoritative,
        "brief_sha256": digest(brief), "snapshot_sha256": digest(content), "plan": plan, "roots": roots,
        "provider": args.provider, "auth_file": args.auth_file, "provider_bin": provider_bin,
        "mode": plan["mode"], "timeout_seconds": plan["timeout_seconds"], "created": int(time.time()),
    }
    if model:
        manifest["model"] = model
        manifest["effort"] = effort
    remote_dir = f"{endpoint.root}/worker-v2/{args.id}/{attempt}"
    endpoint.shell("umask 077; " + shlex.join(["mkdir", "--", remote_dir]))
    with tempfile.TemporaryDirectory(prefix="ae-worker.") as temp:
        directory = Path(temp)
        files = {"brief.txt": brief, "manifest.json": encoded(manifest), "snapshot.json": content}
        for name, data in files.items():
            (directory / name).write_bytes(data)
        endpoint.copy([*(directory / name for name in files), *(SOURCE / name for name in (GROK_FILES if model else FILES))], remote_dir)
    result = endpoint.script(f"{remote_dir}/attempt.py", args.id, "dispatch", attempt,
                             "retry" if args.retry else "new", step=allocation)
    print(f"worker {result['state']}: attempt {attempt}, job {args.job}, restart {allocation['restart']}")
    print(f"Read the report with ae report {args.id}")


def remote_sha(repo, destination, branch):
    ref = f"refs/heads/{branch}"
    rows = git(repo, "ls-remote", "--refs", destination, ref).decode("utf-8").splitlines()
    if len(rows) != 1:
        raise ValueError("configured push destination does not expose the exact investigation ref")
    oid, name = rows[0].split("\t")
    if name != ref or not SHA.fullmatch(oid):
        raise ValueError("invalid remote investigation head")
    return oid


def commit_for(repo, manifest, edits):
    plan, base = manifest["plan"], manifest["base_sha"]
    roots = roots_for(manifest.get("provider"), workspace_roots(repo, base, manifest["roots"]))
    validate_changes(edits, read_plan(plan, roots), roots)
    ref = f"refs/ae/worker-checkpoint/{manifest['attempt']}"
    identity = {
        "GIT_AUTHOR_NAME": "Slurm Agentic Engineering", "GIT_AUTHOR_EMAIL": "worker@ae.invalid",
        "GIT_COMMITTER_NAME": "Slurm Agentic Engineering", "GIT_COMMITTER_EMAIL": "worker@ae.invalid",
        "GIT_AUTHOR_DATE": f"@{manifest['created']} +0000", "GIT_COMMITTER_DATE": f"@{manifest['created']} +0000",
    }
    with tempfile.TemporaryDirectory(prefix="ae-worker-index.") as directory:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / "index"), **identity)
        git(repo, "read-tree", base, env=env)
        for path, value in edits.items():
            if value is None:
                git(repo, "update-index", "--force-remove", "--", path, env=env)
            else:
                blob = git(repo, "hash-object", "-w", "--stdin", input=decode_entry(value)).decode("ascii").strip()
                git(repo, "update-index", "--add", "--cacheinfo", f"{value['mode']},{blob},{path}", env=env)
        tree = git(repo, "write-tree", env=env).decode("ascii").strip()
        if tree == git(repo, "rev-parse", f"{base}^{{tree}}").decode("ascii").strip():
            raise ValueError("worker change set produced no Git change")
        message = f"Tinker {manifest['investigation']}\n\nWorker-attempt: {manifest['attempt']}\n"
        commit = git(repo, "-c", "commit.gpgsign=false", "commit-tree", tree, "-p", base,
                     input=message.encode("utf-8"), env=env).decode("ascii").strip()
    try:
        git(repo, "update-ref", ref, commit, "0" * len(commit))
    except ValueError:
        # A concurrent checkpoint may already have stored the same commit.
        pass
    if git(repo, "rev-parse", "--verify", ref).decode("ascii").strip() != commit:
        raise ValueError("a different local commit already owns this attempt")
    return commit


def push_checkpoint(repo, remote, branch, base, commit, expected_destination=None):
    destination, fingerprint = destination_for(repo, remote)
    if expected_destination is not None and fingerprint != expected_destination:
        raise ValueError("investigation Git destination changed since launch")
    head = remote_sha(repo, destination, branch)
    if head == commit:
        return
    if head != base:
        raise ValueError("investigation diverged from the worker base; local checkpoint retained")
    ref = f"refs/heads/{branch}"
    # Git's normal fast-forward check also protects the push. The hook fences a
    # concurrent backward ref change between ls-remote and receive-pack.
    with tempfile.TemporaryDirectory(prefix="ae-worker-push.") as directory:
        hook = Path(directory) / "pre-push"
        existing = os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-push").rstrip(b"\n"))
        hook.write_text("#!/bin/sh\n"
                        "read -r source oid target old || exit 0\n"
                        f'[ "$oid" = {shlex.quote(commit)} ] && [ "$target" = {shlex.quote(ref)} ] && '
                        f'[ "$old" = {shlex.quote(base)} ] && ! read -r extra || exit 1\n'
                        f'if [ -x {shlex.quote(existing)} ]; then\n'
                        f'    printf "%s %s %s %s\\n" "$source" "$oid" "$target" "$old" | '
                        f'{shlex.quote(existing)} {shlex.quote(remote)} "$2"\nfi\n', encoding="utf-8")
        hook.chmod(0o700)
        try:
            git(repo, "-c", f"core.hooksPath={directory}", "push", "--porcelain", "--no-follow-tags",
                "--recurse-submodules=no", "--", destination, f"{commit}:{ref}")
        except (ValueError, subprocess.SubprocessError) as error:
            if remote_sha(repo, destination, branch) != commit:
                raise ValueError(f"checkpoint push unresolved; local commit {commit} retained") from error
        if remote_sha(repo, destination, branch) != commit:
            raise ValueError(f"checkpoint push could not be verified; local commit {commit} retained")


def validate_identity(args, endpoint, status):
    data = status["identity"]
    if (data["schema"] != 2 or data["workspace"] != digest(os.fsencode(endpoint.root)) or
            data["investigation"] != args.id or data["branch"] != args.branch or data["authoritative"] != args.authoritative or
            not ATTEMPT.fullmatch(data["attempt"]) or not SHA.fullmatch(data["base_sha"])):
        raise ValueError("remote worker identity differs from the selected investigation")
    return data


def checkpoint(args, endpoint, server):
    status = endpoint.script(server, args.id, "export", args.attempt)
    data = validate_identity(args, endpoint, status)
    if status["state"] != "complete" or data["mode"] != "edit":
        raise ValueError("attempt has no independently verified edit")
    if digest(encoded(status["changes"])) != status["verification"]["changes_sha256"]:
        raise ValueError("attempt change digest differs from its verification")
    refreshed = dict(data, roots=[*data["roots"], *args.exclude])
    commit = commit_for(args.repo, refreshed, status["changes"])
    if "published" in status and status["published"]["sha"] != commit:
        raise ValueError("attempt has a different published checkpoint")
    destination, fingerprint = destination_for(args.repo, args.remote)
    if fingerprint != data["destination_sha256"] or remote_sha(args.repo, destination, args.branch) not in (data["base_sha"], commit):
        raise ValueError(f"Git publication destination changed or diverged; local commit {commit} retained")
    endpoint.script(server, args.id, "claim", args.attempt)
    push_checkpoint(args.repo, args.remote, args.branch, data["base_sha"], commit, fingerprint)
    endpoint.script(server, args.id, "published", data["attempt"], commit)
    print(f"Published verified investigation {args.id} at {commit}")
    print(f"Review the diff and run ae accept {args.id} --expected-head {commit}")


def safe_text(value):
    return "".join(c for c in value if c in "\n\t" or (c.isprintable() and ord(c) != 127))


def preview(value, lines, width, limit):
    rows = safe_text(value).splitlines()
    selected = rows[:lines] if lines else rows
    raw = [row.encode("utf-8") for row in selected]
    narrow = [row[:width] for row in raw] if width else raw
    result = b"\n".join(narrow)
    bounded = result[:limit] if limit else result
    return bounded.decode("utf-8", errors="ignore"), (len(selected) < len(rows) or narrow != raw or bounded != result)


def grok_preview(report, evidence, lines, width, limit):
    """Keep the end of a long Grok report, where the final reply is, and the verifier output."""
    text = f"Provider report\n{report}\nIndependent verifier output\n{evidence}"
    whole = preview(text, lines, width, limit)
    rows = safe_text(f"{report}\n").splitlines()
    proof = safe_text(evidence).splitlines()

    def size(row):
        count = len(row.encode("utf-8"))
        return (min(count, width) if width else count) + 1

    if (not lines or len(rows) + len(proof) + 2 <= lines) and (
            not limit or sum(map(size, rows + proof)) + 50 <= limit):
        return whole
    def clip(row, budget):
        return row.encode("utf-8")[:budget - 1].decode("utf-8", errors="ignore")

    def head(count, budget):
        kept, used = [], 0
        for row in proof[:count]:
            if used + size(row) > budget:
                # A first line that alone exceeds the share is clipped, so some output shows.
                if not kept and budget > 1:
                    kept.append(clip(row, budget))
                    used = size(kept[0])
                break
            kept.append(row)
            used += size(row)
        return kept, used

    # The verifier output gets up to a third of the room. The report gets the rest.
    room = max(lines - 3, 0) if lines else len(rows) + len(proof)
    spare = max(limit - 80, 0) if limit else sum(map(size, rows + proof))
    kept, used = head(max(room // 3, 1) if room else 0, spare // 3)
    room, spare = room - len(kept), spare - used
    start = len(rows)
    while start and room and size(rows[start - 1]) <= spare:
        start -= 1
        room -= 1
        spare -= size(rows[start])
    tail = rows[start:]
    if start and room and spare > 1 and not any(row.strip() for row in tail):
        start -= 1
        tail = [clip(rows[start], spare), *tail]
        room -= 1
        spare -= size(tail[0])
    # Room that the report did not use goes back to the verifier output.
    if room and spare > 1 and kept != proof:
        kept, used = head(len(kept) + room, used + spare)
    shown = ["Provider report", *([f"[ae: {start} earlier lines omitted]"] if start else []), *tail,
             "Independent verifier output", *kept]
    return preview("\n".join(shown), lines, width, limit)[0], True


def report(args, endpoint, server):
    status = endpoint.script(server, args.id, "show")
    if status["state"] == "none":
        raise ValueError("no scoped worker attempt has been launched")
    identity = validate_identity(args, endpoint, status)
    print(f"Attempt {identity['attempt']} ({identity['provider']}, {identity['mode']}): {status['state']}")
    print(f"Base {identity['base_sha']}, allocation {identity['allocation']['job_id']}, restart {identity['allocation']['restart']}")
    if identity.get("provider") == "grok" and identity.get("effort"):
        used = status.get("relay") if isinstance(status.get("relay"), dict) else {}
        calls = f", {used['calls']} API calls" if type(used.get("calls")) is int else ""
        if used.get("sent_effort"):
            calls += f", effort {used['sent_effort']} accepted by the API"
        if type(used.get("stream_bytes")) is int:
            calls += f", {used['stream_bytes']} event bytes"
        print(safe_text(f"Model {identity.get('model')}, effort {identity['effort']}{calls}"))
    if "reason" in status:
        print(safe_text(status["reason"]))
    if identity.get("provider") == "grok" and isinstance(status.get("verification_error"), str):
        print(safe_text(status["verification_error"]))
    if "report" in status:
        text = f"Provider report\n{status['report']}\nIndependent verifier output\n{status['evidence']}"
        if identity.get("provider") == "grok":
            visible, truncated = grok_preview(status["report"], status["evidence"], args.lines, args.width, args.bytes)
        else:
            visible, truncated = preview(text, args.lines, args.width, args.bytes)
        print(visible)
        if truncated:
            print("[ae: truncated; use --full to read the bounded raw evidence]")
    if "published" in status:
        print(f"Published head {status['published']['sha']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("launch", "report", "checkpoint", "stop", "check-accept"))
    parser.add_argument("id")
    parser.add_argument("--host", required=True)
    parser.add_argument("--root", required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--authoritative", required=True)
    parser.add_argument("--attempt")
    parser.add_argument("--brief", type=Path)
    parser.add_argument("--route", action="append", nargs=3, default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--provider")
    parser.add_argument("--auth-file", default="")
    parser.add_argument("--provider-bin", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--effort", default="")
    parser.add_argument("--account", default="")
    parser.add_argument("--node", default="")
    parser.add_argument("--job", type=int)
    parser.add_argument("--retry", action="store_true")
    parser.add_argument("--expected", default="")
    parser.add_argument("--lines", type=int, default=120)
    parser.add_argument("--width", type=int, default=400)
    parser.add_argument("--bytes", type=int, default=24_576)
    args = parser.parse_args()
    if not NAME.fullmatch(args.id) or ".." in args.id:
        raise ValueError("invalid worker investigation name")
    git(args.repo, "check-ref-format", f"refs/heads/{args.branch}")
    if args.branch == args.authoritative:
        raise ValueError("the investigation and authoritative refs must differ")
    if args.action in ("stop", "checkpoint") and not ATTEMPT.fullmatch(args.attempt or ""):
        raise ValueError("an exact attempt identifier is required")
    endpoint = Endpoint(args.host, args.root)
    canonical = endpoint.shell(shlex.join(["realpath", "-e", "--", endpoint.root])).decode("utf-8").strip()
    endpoint = Endpoint(args.host, canonical)
    with endpoint.control() as server:
        if args.action == "launch":
            launch(args, endpoint, server)
        elif args.action == "checkpoint":
            checkpoint(args, endpoint, server)
        elif args.action == "report":
            report(args, endpoint, server)
        else:
            status = (endpoint.script(server, args.id, "stop", args.attempt) if args.action == "stop" else
                      endpoint.script(server, args.id, "show"))
            identity = validate_identity(args, endpoint, status)
            if args.action == "stop":
                print(f"Stop requested for attempt {identity['attempt']}")
            elif (not args.expected or status["state"] != "complete" or
                  destination_for(args.repo, args.remote)[1] != identity["destination_sha256"] or
                  status.get("published", {}).get("sha") != args.expected or
                  status["published"]["attempt"] != identity["attempt"]):
                raise ValueError("accept requires the exact published SHA of a verified worker attempt")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"ae worker: {error}")
