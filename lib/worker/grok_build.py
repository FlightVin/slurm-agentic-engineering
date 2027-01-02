"""Saved copies of qualified Grok builds on the cluster (AE_GROK_WORKER_BIN=auto).

Each copy is named after its build and is never replaced. Harness versions with
different allowlists can therefore share one store. The worker checks the build
again at the start of every attempt.
"""
import os
import pwd
import shutil
import stat
import tempfile
from pathlib import Path

AUTO = "auto"
STORE = (".local", "share", "ae", "grok-builds")
MAX_BYTES = 2 * 1024 ** 3
HINT = "install a qualified Grok build on the cluster, or set AE_GROK_WORKER_BIN to its absolute path"


class BuildError(ValueError):
    """A fixed diagnostic that can be displayed."""


def home():
    value = os.environ.get("HOME", "")
    if not os.path.isabs(value):
        value = pwd.getpwuid(os.getuid()).pw_dir
    return Path(os.path.realpath(value))


def store():
    return home().joinpath(*STORE)


def name_of(build):
    return f"grok-{build[0]}-{build[1]}"


def label(build):
    return f"{build[0]} ({build[1]})"


def accepted(provider):
    def order(build):
        return [int(part) for part in build[0].split(".") if part.isdigit()]
    return sorted(provider.GROK_VERSIONS.items(), key=order, reverse=True)


def private(path, kind):
    """True for a path of this kind that this user owns and others cannot write."""
    info = os.lstat(path)
    return kind(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022


def store_exists():
    for path in (store().parent, store()):
        try:
            if not private(path, stat.S_ISDIR):
                raise BuildError("the store of saved Grok builds must be a directory that you own "
                                 "and that others cannot write")
        except FileNotFoundError:
            return False
    return True


def saved(provider, probe):
    """(path, build) of the newest usable saved copy, or None. Writes nothing."""
    if not store_exists():
        return None
    for build in accepted(provider):
        path = store() / name_of(build)
        try:
            if private(path, stat.S_ISREG) and os.access(path, os.X_OK) and probe(path) == build:
                return path, build
        except FileNotFoundError:
            continue
    return None


def installed():
    """Distinct Grok executables installed for this user, in search order."""
    found = []
    for candidate in (shutil.which("grok"), home() / ".local/bin/grok", home() / ".grok/bin/grok"):
        if not candidate or not os.path.isabs(candidate):
            continue
        path = Path(os.path.realpath(candidate))
        if path.is_file() and os.access(path, os.X_OK) and path not in found:
            found.append(path)
    return found


def candidate(provider, probe):
    """(path, build) of the first installed Grok with an accepted build."""
    seen = []
    for path in installed():
        build = probe(path)
        if build and provider.GROK_VERSIONS.get(build[0]) == build[1]:
            return path, build
        seen.append(label(build) if build else "an unreadable build")
    if not seen:
        raise BuildError(f"no saved Grok build and no installed Grok found; {HINT}")
    wanted = ", ".join(label(build) for build in sorted(provider.GROK_VERSIONS.items()))
    raise BuildError(f"no saved Grok build; installed {', '.join(seen)}: Grok version has not passed "
                     f"the worker canary test; accepted: {wanted}; {HINT}")


def make_store():
    path = home()
    for depth, part in enumerate(STORE):
        path = path / part
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            pass
        if depth >= 2 and not private(path, stat.S_ISDIR):
            raise BuildError("the store of saved Grok builds must be a directory that you own "
                             "and that others cannot write")
    return path


def save(source, build, probe):
    """Copy <source> into the store. The copy itself must report <build>."""
    directory = make_store()
    final = directory / name_of(build)
    unusable = BuildError(f"the saved copy of Grok {label(build)} is unusable; delete {name_of(build)} "
                          "from ~/.local/share/ae/grok-builds on the cluster and try again")

    def existing():
        # Another setup may have saved this build at the same time.
        if private(final, stat.S_ISREG) and os.access(final, os.X_OK) and probe(final) == build:
            return final
        raise unusable

    if os.path.lexists(final):
        return existing()
    fd, temp = tempfile.mkstemp(prefix=".incoming-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as out, open(source, "rb") as data:
            copied = 0
            while True:
                chunk = data.read(1024 * 1024)
                if not chunk:
                    break
                copied += len(chunk)
                if copied > MAX_BYTES:
                    raise BuildError("the installed Grok executable is too large to save")
                out.write(chunk)
            out.flush()
            os.fchmod(out.fileno(), 0o500)
            os.fsync(out.fileno())
        # Closed before the probe: Linux does not run a file that is open for writing.
        if probe(Path(temp)) != build:
            raise BuildError("the copy of the installed Grok did not report the same build; nothing was saved")
        try:
            os.link(temp, final)
        except FileExistsError:
            return existing()
    finally:
        os.unlink(temp)
    return final


def ensure(provider, probe):
    """(path, build, newly saved)."""
    found = saved(provider, probe)
    if found:
        return (*found, False)
    source, build = candidate(provider, probe)
    return save(source, build, probe), build, True
