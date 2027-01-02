#!/usr/bin/env python3
"""Read-only readiness check of the Grok worker for `ae doctor`.

On the laptop this sends the worker modules over ssh. On the cluster they run
from memory and write no file. Output holds fixed text and checked values only.
With --keep (AE_GROK_WORKER_BIN=auto) the same bundle finds a saved Grok build
and saves one when none exists. Only that mode writes, and only in its store.
"""
import argparse
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MODULES = ("runner", "protocol", "provider", "relay", "grok", "grok_build")
KEPT = "ae-grok-build "
SAFE_PATH = re.compile(r"/[A-Za-z0-9_./+@-]{1,1000}", re.ASCII)
LOADER = '''
import json, sys, types
bundle = json.loads(BUNDLE)
for name, source in bundle["modules"]:
    module = types.ModuleType(name)
    module.__file__ = "/nonexistent/" + name + ".py"
    sys.modules[name] = module
    exec(compile(source, module.__file__, "exec"), module.__dict__)
scope = {"__name__": "grok_doctor_remote"}
exec(compile(bundle["doctor"], "grok_doctor.py", "exec"), scope)
scope["keep" if bundle["settings"].get("keep") else "remote"](bundle["settings"])
'''


def shown(path):
    """Print a path only when it cannot be a pasted key."""
    path = str(path)
    return path if SAFE_PATH.fullmatch(path) and "xai-" not in path else "(path not shown)"


def boxed(provider, grok, binary, command):
    """Run a command in the worker's namespace, with every input held in memory."""
    files = []

    def held(data):
        handle = (os.fdopen(os.memfd_create("ae"), "w+b") if hasattr(os, "memfd_create")
                  else tempfile.TemporaryFile())
        files.append(handle)
        handle.write(data)
        handle.flush()
        handle.seek(0)
        return str(handle.fileno())

    try:
        etc = Path("/ae-etc")
        args = provider.grok_namespace("/ae-tree", {"mode": "inspect"}, binary or "/usr/bin/true", "/ae/grok", etc)
        contents = provider.grok_etc_files()
        out, index = [], 0
        while index < len(args):
            arg = args[index]
            if arg == "--ro-bind" and args[index + 1].startswith(str(etc) + "/"):
                out += ["--ro-bind-data", held(contents[args[index + 1].rsplit("/", 1)[1]].encode()), args[index + 2]]
                index += 3
            elif arg == "--ro-bind" and args[index + 1] == "/ae-tree":
                out += ["--tmpfs", args[index + 2]]
                index += 3
            else:
                out.append(arg)
                index += 1
        out += ["--seccomp", held(grok.seccomp_filter()), "--remount-ro", "/", "--", *command]
        return subprocess.run(out, stdin=subprocess.DEVNULL, capture_output=True, timeout=provider.PROBE_SECONDS,
                              pass_fds=[handle.fileno() for handle in files],
                              env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
    finally:
        for handle in files:
            handle.close()


def isolation(provider, grok):
    """True when bubblewrap creates the worker namespace on this node."""
    probe = ("import os, socket, sys; sys.exit(0 if [n for _, n in socket.if_nameindex()] == ['lo'] "
             "and os.readlink('/proc/self/ns/net') != sys.argv[1] else 1)")
    done = boxed(provider, grok, None, ["/usr/bin/python3", "-I", "-S", "-c", probe,
                                        provider.host_namespace("net")])
    return done.returncode == 0


def build_of(provider, grok, binary):
    """The build that <binary> reports inside the worker namespace, or None."""
    try:
        done = boxed(provider, grok, binary, ["/ae/grok", "--version"])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return provider.grok_build(done.stdout) if done.returncode == 0 else None


def keep(_settings):
    import grok
    import grok_build
    import provider
    try:
        if not isolation(provider, grok):
            raise grok_build.BuildError("bubblewrap could not create the worker namespace on this node")
        path, build, new = grok_build.ensure(provider, lambda binary: build_of(provider, grok, binary))
        if shown(path) != str(path):
            raise grok_build.BuildError("the path of the saved Grok build holds unsupported characters")
        reply = {"path": str(path), "build": grok_build.label(build), "new": new}
    except (grok_build.BuildError, provider.ProviderError, grok.GrokError) as error:
        reply = {"error": str(error)}
    except (OSError, subprocess.SubprocessError, KeyError):
        reply = {"error": "could not read or save the Grok build in ~/.local/share/ae/grok-builds on the cluster"}
    print(KEPT + json.dumps(reply), flush=True)


def remote(settings, upstream=None):
    import socket
    import grok
    import provider
    import relay
    failed = []

    def line(ok, label, text):
        if not ok:
            failed.append(label)
        print(f"  {'ok:  ' if ok else 'FAIL:'} {label:<11} {text}", flush=True)

    print(f"  checked on  {shown('/' + socket.gethostname())[1:]} ({settings.get('where', 'login node')})")
    model = effort = None
    try:
        model = provider.grok_model(settings.get("model"))
        line(True, "model", model)
    except provider.ProviderError as error:
        line(False, "model", f"{error}; accepted: {', '.join(provider.GROK_CONTEXT)}")
    try:
        effort = provider.grok_effort(settings.get("effort"))
        line(True, "effort", effort)
    except provider.ProviderError as error:
        line(False, "effort", f"{error}; accepted: {', '.join(provider.GROK_EFFORTS)}")

    binary = None
    auto = settings.get("bin") == "auto"
    if auto:
        import grok_build
        try:
            if not isolation(provider, grok):
                raise grok_build.BuildError("not chosen without bubblewrap")

            def probe(path):
                return build_of(provider, grok, path)
            found = grok_build.saved(provider, probe)
            if found:
                binary = found[0]
                line(True, "binary", f"{shown(binary)} (saved build, AE_GROK_WORKER_BIN=auto)")
            else:
                binary = grok_build.candidate(provider, probe)[0]
                line(True, "binary", f"{shown(binary)} (not saved yet; ae setup or ae launch saves a copy)")
        except (grok_build.BuildError, provider.ProviderError, grok.GrokError) as error:
            line(False, "binary", str(error))
        except (OSError, RuntimeError, subprocess.SubprocessError, KeyError):
            line(False, "binary", "cannot look for a saved Grok build on this node")
    else:
        try:
            binary = provider.provider_path("grok", settings.get("bin"))
            line(True, "binary", f"{shown(binary)} (from {settings.get('bin_source', 'PATH')})")
        except provider.ProviderError as error:
            line(False, "binary", f"{error}; set AE_GROK_WORKER_BIN")
        except (OSError, RuntimeError):
            line(False, "binary", "configured grok executable is unavailable; check AE_GROK_WORKER_BIN")

    isolated = False
    try:
        isolated = isolation(provider, grok)
        line(isolated, "bubblewrap", "private network and process namespaces work" if isolated
             else "bubblewrap could not create the worker namespace on this node")
    except (provider.ProviderError, grok.GrokError) as error:
        line(False, "bubblewrap", str(error))
    except (OSError, subprocess.SubprocessError):
        line(False, "bubblewrap", "bubblewrap did not run on this node")

    if binary and isolated:
        try:
            done = boxed(provider, grok, binary, ["/ae/grok", "--version"])
            build = provider.grok_build(done.stdout) if done.returncode == 0 else None
            try:
                provider.check_grok_version(done.stdout if build else b"")
                line(True, "build", f"{build[0]} ({build[1]})")
            except provider.ProviderError as error:
                found = f"{build[0]} ({build[1]}): " if build else ""
                line(False, "build", found + str(error))
        except (OSError, subprocess.SubprocessError, ValueError):
            line(False, "build", "Grok version check failed")
    else:
        line(False, "build", "not checked without a binary and bubblewrap")

    key = None
    auth = settings.get("auth") or ""
    try:
        key = relay.read_key(auth)
        mode = stat.S_IMODE(os.stat(auth).st_mode)
        line(True, "key file", f"{shown(auth)} mode {mode:04o}, private, holds an xAI key")
    except relay.RelayError as error:
        detail = ""
        try:
            if os.path.isabs(auth):
                detail = f" (mode {stat.S_IMODE(os.lstat(auth).st_mode):04o})"
        except (OSError, ValueError):
            pass
        line(False, "key file", str(error) + detail)
    except OSError:
        key = None
        line(False, "key file", "cannot read the configured provider credential file")

    if key:
        code = relay.access(key, model or provider.GROK_MODEL, *([upstream] if upstream else []))
        key = None
        if code in ("ok", "model"):
            line(True, "API", f"{relay.UPSTREAM_HOST} accepts the key")
            if model:
                line(code == "ok", "access", f"{model} is available" if code == "ok" else grok.REASONS["model"])
        else:
            line(False, "API", grok.REASONS.get(code, grok.REASONS["rejected"]))
    else:
        line(False, "API", "not checked without a usable key file")
    print("  grok worker: " + ("ready" if not failed else "NOT READY (" + ", ".join(failed) + ")"), flush=True)
    return not failed


def bundle(settings):
    here = Path(__file__).resolve().parent
    data = {"modules": [[name, (here / f"{name}.py").read_text(encoding="utf-8")] for name in MODULES],
            "doctor": Path(__file__).read_text(encoding="utf-8"), "settings": settings}
    return f"BUNDLE = {json.dumps(data)!r}\n{LOADER}".encode("utf-8")


def kept_build(host, job="", node=""):
    """(path, build, newly saved) of a saved qualified build on the cluster. Raises ValueError."""
    command = ["python3", "-E", "-s", "-B", "-"]
    if re.fullmatch(r"[1-9][0-9]*", str(job)):
        command = ["srun", f"--jobid={job}", "--overlap", "--nodes=1", "--ntasks=1",
                   *([f"--nodelist={node}"] if node else []), *command]
    try:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", host,
                               shlex.join(command)], input=bundle({"keep": True}), capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("the search for a saved Grok build did not finish") from None
    replies = [row[len(KEPT):] for row in done.stdout.decode("utf-8", "replace").splitlines()
               if row.startswith(KEPT)]
    try:
        reply = json.loads(replies[-1])
        if "error" in reply:
            error = re.sub(r"xai-[A-Za-z0-9_-]+", "[hidden]", str(reply["error"]))[:600]
            raise LookupError("".join(c for c in error if c.isprintable()))
        path, build, new = reply["path"], reply["build"], reply["new"]
        if (shown(path) != path or ".." in path.split("/") or type(new) is not bool
                or not re.fullmatch(r"[0-9.]{1,32} \([0-9a-f]{1,64}\)", build)):
            raise ValueError
    except LookupError as error:
        if isinstance(error, (IndexError, KeyError)):
            raise ValueError(f"the search for a saved Grok build stopped early (exit {done.returncode})") from None
        raise ValueError(str(error)) from None
    except (ValueError, TypeError):
        raise ValueError("the search for a saved Grok build gave an invalid reply") from None
    return path, build, new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--job", default="")
    parser.add_argument("--keep", action="store_true")
    for name in ("auth", "bin", "bin-source", "model", "effort"):
        parser.add_argument(f"--{name}", default="")
    args = parser.parse_args()
    if args.keep:
        try:
            path, build, new = kept_build(args.host, args.job)
        except ValueError as error:
            print(f"  FAIL: Grok build: {error}")
            return 1
        print(f"  grok build: {'saved' if new else 'using saved'} {build} at {path}")
        return 0
    command = ["python3", "-E", "-s", "-B", "-"]
    where = "login node; compute nodes can differ"
    if re.fullmatch(r"[1-9][0-9]*", args.job):
        command = ["srun", f"--jobid={args.job}", "--overlap", "--nodes=1", "--ntasks=1", *command]
        where = f"standby job {args.job}"
    settings = {"auth": args.auth, "bin": args.bin, "bin_source": args.bin_source,
                "model": args.model, "effort": args.effort, "where": where}
    try:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", args.host,
                               shlex.join(command)], input=bundle(settings), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        print("  FAIL: the Grok worker check did not finish")
        return 0
    text = done.stdout.decode("utf-8", "replace")
    text = re.sub(r"xai-[A-Za-z0-9_-]+", "[hidden]", text)
    sys.stdout.write("".join(c for c in text if c == "\n" or c.isprintable()))
    if "grok worker:" not in text:
        print(f"  FAIL: the Grok worker check stopped early (exit {done.returncode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
