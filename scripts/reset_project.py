#!/usr/bin/env python3
"""Create a research workspace, or restore its documents to the pristine slurm-agentic-engineering templates.

The workspace layout comes from lib/workspace.sh (the WS_* lines); the documents come from
templates/workspace/, which mirrors that layout. The workspace is a directory in the host
repository, for example research/<name>/. It is never inside the harness.

Safe by construction:
  * DRY RUN unless --apply is given; the plan is printed either way.
  * Writes ONLY the template documents, the marker, config.sh and empty-directory .gitkeep files.
    Everything else -- code, git history, the ledger (logs/LEDGER.jsonl), monthly logs,
    artifacts/, handover/, the harness itself -- is never opened for writing.
  * Backs up every file it is about to overwrite to <workspace>/.reset-backups/<UTC stamp>/<path>.
  * Idempotent: a file already identical to its template is left alone (no backup, no write), so
    a second run is a no-op. Works from a dirty git tree (git is only read, to find workspaces).
  * Check the workspace plan before applying it. Explicit instruction modes can update the
    host Git exclude file before installing AGENTS.md.
  * Refuses symlinks, any destination outside the workspace, and a workspace that is the host
    repository root, is inside the harness, or contains the harness.

Modes:
  default          reset every template document to its template (with backup)
  --missing-only   only create what does not exist yet (what `ae init` runs)
  --spec <file>    with --missing-only: keep a verbatim copy of the owner's research specification
                   in project/owner/ (byte for byte; never edited afterwards). When <file> is the
                   workspace's own project/PROJECT.md, an unmarked directory that holds only that
                   file (and folders) is adopted, and the file stays in place as the owner wrote it.
  --defaults <file> with --missing-only: when this run creates a new workspace, add the owner's
                   personal worker defaults from <file> to its new project/config.sh. A missing
                   file adds nothing. An existing workspace never gets them.
Create-only files (never overwritten, even without --missing-only): the workspace marker,
.gitignore, project/config.sh (rendered from config.example.sh with this workspace's remote root,
tinker branch prefix and standby names), and <target>/CLAUDE.md pointing at agent.md.

Where a workspace may be: a directory inside --target, not --target itself, not under .git/,
neither inside nor around the harness or another workspace. A directory without the marker is
accepted only while it is empty or holds nothing but workspace entries (so `init` never adopts
a code directory). A full reset (without --missing-only) needs an existing workspace, so a typo
never creates a new one. config.sh is not created when its remote root, tinker prefix or a
standby name is already used by another workspace of the repository.

Usage:
  python3 scripts/reset_project.py --target /path/to/host-repo --workspace research/<name>            # dry run
  python3 scripts/reset_project.py --target /path/to/host-repo --workspace research/<name> --apply    # do it
A relative --workspace is relative to --target, never to the working directory.
"""
import argparse
import datetime as dt
import hashlib
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys

HARNESS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TEMPLATES = os.path.join(HARNESS, "templates", "workspace")
LAYOUT_FILE = os.path.join(HARNESS, "lib", "workspace.sh")


def load_layout(path=LAYOUT_FILE):
    """The WS_* layout lines of lib/workspace.sh, the single source of truth for workspace paths."""
    layout = {}
    with open(path) as f:
        for line in f:
            m = re.match(r'^WS_([A-Z_]+)="([^"]*)"(\s+#.*)?\s*$', line)
            if m:
                layout[m.group(1)] = m.group(2)
    return layout


LAYOUT = load_layout()
# create-only templates: they belong to the owner once created (none at present)
CREATE_ONLY = ()
# the workspace .gitignore: machine-local bookkeeping only; everything else is tracked
GITIGNORE_TEXT = ("# Machine-local bookkeeping only. Everything else in this research workspace is research\n"
                  "# state: the host repository tracks it.\n" + "/" + "{}\n" + ".DS_Store\n"
                  "# a harvest copy in progress (ae harvest removes leftovers)\n.incoming-*/\n")


def _template_docs():
    out = []
    for d, dirs, files in os.walk(TEMPLATES):
        dirs.sort()
        for f in sorted(files):
            rel = os.path.relpath(os.path.join(d, f), TEMPLATES).replace(os.sep, "/")
            if rel not in CREATE_ONLY:
                out.append(rel)
    return tuple(out)


# workspace-relative documents that a reset restores to their template
RESET_ALLOWLIST = _template_docs()
# workspace directories that must exist (created empty; never emptied)
WORKSPACE_DIRS = tuple(LAYOUT[k] for k in ("PROJECT", "CLUSTER", "LOGS", "ARTIFACTS", "EXP", "INV",
                                          "RESULTS", "HANDOVER", "REPORTS"))
# directories that get a .gitkeep while empty, so a clone of the host repository keeps them
KEEP_DIRS = tuple(LAYOUT[k] for k in ("EXP", "INV", "RESULTS", "HANDOVER"))
# paths a reset must never write, whatever the arguments (defence in depth)
PROTECTED = (LAYOUT["LEDGER"], LAYOUT["ARTIFACTS"], LAYOUT["HANDOVER"], ".git")
MARKER_TEXT = ("# slurm-agentic-engineering research workspace. `ae` recognises the workspace by this file.\n"
               f"layout={LAYOUT['LAYOUT_VERSION']}\n")
GITIGNORE_TEXT = GITIGNORE_TEXT.format(LAYOUT["WATERMARK"])
# top-level entries a workspace may hold before it has its marker (the owner may pre-create them)
# files an unmarked directory may hold and still be adopted (at any depth)
ADOPTABLE_FILES = (".gitkeep", ".DS_Store")
# with --spec <workspace>/project/PROJECT.md, this one regular file may exist too (lib/workspace.sh
# ws_adopt_state "spec")
SPEC_ADOPTABLE = LAYOUT["PROJECT_MD"]
# where --spec keeps the owner's verbatim copy, and the most it accepts
SPECS_DIR = LAYOUT["OWNER"]
SPEC_MAX_BYTES = 2 * 1024 * 1024
# config.sh keys that must be unique per workspace, and their defaults (lib/workspace.sh)
UNIQUE_KEYS = tuple(LAYOUT["UNIQUE_KEYS"].split())
UNIQUE_DEFAULTS = dict(kv.replace("\\$", "$").split("=", 1) for kv in LAYOUT["UNIQUE_DEFAULTS"].split())
# characters a workspace path may not contain: git quotes them, or sparse checkout reads them as globs
BAD_NAME_CHARS = set('"\\*?[]') | {chr(c) for c in range(32)}


def inside(path, root):
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def within(path, d):
    """True when <path>, or one of its existing ancestors, IS the directory <d> (same file).
    Compares files, not strings: robust to letter case on case-insensitive filesystems."""
    if not os.path.exists(d):
        return False
    p = os.path.abspath(path)
    while True:
        if os.path.exists(p) and os.path.samefile(p, d):
            return True
        parent = os.path.dirname(p)
        if parent == p:
            return False
        p = parent


def is_legacy(d):
    """True when <d> holds the pre-workspace layout: an ae config.sh (it sets AE_REMOTE_REPO) or
    ae state (state/STATE.md, state/LEDGER.jsonl) at its top, as lib/workspace.sh ws_is_legacy."""
    if os.path.exists(os.path.join(d, LAYOUT["MARKER"])):
        return False
    try:
        with open(os.path.join(d, "config.sh"), errors="replace") as f:
            if any(re.match(r"\s*AE_REMOTE_REPO=", line) for line in f):
                return True
    except OSError:
        pass
    return any(os.path.isfile(os.path.join(d, "state", n)) for n in ("STATE.md", "LEDGER.jsonl"))


def canon(path):
    """<path> (absolute) with each existing part in its on-disk letter case (case-insensitive
    filesystems keep the case the user typed)."""
    out = os.sep
    for part in [p for p in path.split(os.sep) if p]:
        cand = os.path.join(out, part)
        if os.path.isdir(out) and os.path.exists(cand):
            try:
                names = os.listdir(out)
            except OSError:
                names = []
            if part not in names:
                match = [n for n in names if n.lower() == part.lower()]
                if match:
                    cand = os.path.join(out, match[0])
        out = cand
    return out


def workspaces_in(target):
    """Absolute roots of every initialised workspace under <target>: git's tracked and untracked,
    not ignored, files (read-only), or a directory walk when <target> is not a git work tree."""
    marker = LAYOUT["MARKER"]
    try:
        out = subprocess.run(["git", "-C", target, "-c", "core.quotePath=false", "ls-files", "-z", "-co",
                              "--exclude-standard", "--", f":(glob)**/{marker}"],
                             capture_output=True, check=True).stdout.decode()
        rels = [f for f in out.split("\0") if f.endswith("/" + marker)]
        return sorted({os.path.join(target, r[: -len(marker) - 1]) for r in rels})
    except (OSError, subprocess.CalledProcessError):
        found = []
        for d, dirs, files in os.walk(target):
            dirs[:] = [x for x in dirs if x != ".git" and not within(os.path.join(d, x), HARNESS)]
            if marker in files and d != target:
                found.append(d)
        return sorted(found)


def other_workspaces(target, workspace):
    """Every workspace of <target> except <workspace> itself."""
    return [o for o in workspaces_in(target)
            if not (os.path.exists(workspace) and os.path.samefile(o, workspace))]


def nesting_errors(workspace, others):
    return [f"{workspace} and the workspace {o} would nest; workspaces never nest"
            for o in others if within(workspace, o) or within(o, workspace)]


def protected(rel):
    rel = rel.replace(os.sep, "/")
    return any(rel == p or rel.startswith(p + "/") for p in PROTECTED)


def slug(text):
    """A name safe in a git branch, a Slurm job name and a remote path: [A-Za-z0-9._-]."""
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", text)
    s = re.sub(r"\.{2,}", ".", s).strip("-.")
    return s or "workspace"


def workspace_ids(target, workspace):
    """(name, id) of a workspace.
    name: its path relative to the host repository, without a leading research/ ('/' -> '-').
          Used for the tinker branch prefix; two paths can give the same name (research/x/y and
          research/x-y), and init then refuses the second (collision check).
    id:   <repo>-<name>-<hash>, where <hash> is 6 hex digits of the absolute workspace path, so two
          host repositories with the same name, or names that slug alike, still differ on the
          cluster account. Used for the remote root and the standby names."""
    rel = os.path.relpath(workspace, target).replace(os.sep, "/")
    if rel.startswith("research/"):
        rel = rel[len("research/"):]
    raw = rel.replace("/", "-")
    name = slug(raw)
    digest = hashlib.sha256(os.path.realpath(workspace).encode()).hexdigest()[:6]
    return name, f"{slug(os.path.basename(target))}-{name}-{digest}"


def inv_prefix(target, workspace):
    """The tinker branch prefix: inv-<name>, without dots (a ref part may not end in .lock).
    When the name lost characters (spaces, non-ASCII, dots), the hash keeps it unique."""
    name, wid = workspace_ids(target, workspace)
    rel = os.path.relpath(workspace, target).replace(os.sep, "/")
    raw = rel[len("research/"):] if rel.startswith("research/") else rel
    clean = name.replace(".", "-")
    if clean != raw.replace("/", "-"):
        clean = f"{clean}-{wid.rsplit('-', 1)[1]}"
    return "inv-" + clean


def _unique_values(text, defaults=False):
    """The UNIQUE_KEYS values a config.sh text assigns (last assignment wins; quotes stripped).
    With defaults, unset keys take UNIQUE_DEFAULTS, as `ae` does (lib/workspace.sh)."""
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(?:export\s+)?(AE_[A-Z_]+)=(['\"]?)([^'\"#\s]*)\2", line)
        if m and m.group(1) in UNIQUE_KEYS:
            out[m.group(1)] = m.group(3)
    if defaults:
        for k, v in UNIQUE_DEFAULTS.items():
            out.setdefault(k, v)
    return out


def config_values(path, defaults=False):
    """The UNIQUE_KEYS values of the config.sh at <path> (see _unique_values)."""
    try:
        with open(path, errors="replace") as f:
            return _unique_values(f.read(), defaults)
    except OSError:
        return {}


def collisions(config_bytes, others):
    """[(key, value, other workspace)] for every unique value, defaults included, that another
    workspace already uses -- the same rule `ae` applies on every command."""
    mine = _unique_values(config_bytes.decode(errors="replace"), defaults=True)
    found = []
    for other in others:
        cfg = os.path.join(other, LAYOUT["CONFIG"])
        if not os.path.isfile(cfg):
            continue
        theirs = config_values(cfg, defaults=True)
        for k, v in mine.items():
            if theirs.get(k) == v:
                found.append((k, v, other))
    return found


def render_config(target, workspace):
    name, wid = workspace_ids(target, workspace)
    with open(os.path.join(HARNESS, "config.example.sh")) as f:
        text = f.read()
    return (text.replace("inv-{{WORKSPACE_NAME}}", inv_prefix(target, workspace))
                .replace("{{WORKSPACE_ID}}", wid).replace("{{WORKSPACE_NAME}}", name).encode())


# Personal defaults: worker settings only. Guards, quotas and per-workspace names stay out.
# tests/test_personal_defaults.py keeps the Grok values equal to lib/worker/provider.py.
DEFAULTS_MAX_BYTES = 16 * 1024
DEFAULTS_HEADER = "# --- PERSONAL DEFAULTS (copied by ae init; edit them here for this workspace) ---"
DEFAULT_PATH = re.compile(r"/[A-Za-z0-9_./+@-]{1,1000}", re.ASCII)
DEFAULT_CHOICES = {
    "AE_WORKER_PROVIDER": ("codex", "claude", "grok"),
    "AE_GROK_WORKER_MODEL": ("grok-4.7", "grok-4.7-latest", "grok-4.5"),
    "AE_GROK_WORKER_EFFORT": ("low", "medium", "high", "xhigh"),
}
DEFAULT_PATHS = ("AE_CODEX_WORKER_AUTH_FILE", "AE_CLAUDE_WORKER_AUTH_FILE", "AE_GROK_WORKER_AUTH_FILE",
                 "AE_GROK_WORKER_BIN", "AE_WORKER_BIN")
DEFAULT_LINE = re.compile(r"""[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)=(?:'([^']*)'|"([^"]*)"|([^'" \t#;]*))"""
                          r"""(?:[ \t]+#.*|[ \t]*)""")
SECRET_LIKE = re.compile(r"(?:^|[^A-Za-z0-9])(?:xai-|sk-)[A-Za-z0-9_-]{8,}", re.ASCII)


def read_defaults(path):
    """[(key, value)] of a personal defaults file. The file is parsed, never run.
    Errors name the line and never repeat a value, which could be a pasted key."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        if os.path.lexists(path):
            raise ValueError(f"{path} is a broken link")
        return []
    except OSError as error:
        raise ValueError(f"cannot read {path} ({error.strerror})")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(f"{path} must be a regular file that you own and that others cannot write")
        with os.fdopen(fd, "rb", closefd=False) as f:
            raw = f.read(DEFAULTS_MAX_BYTES + 1)
    except OSError as error:
        raise ValueError(f"cannot read {path} ({error.strerror})")
    finally:
        os.close(fd)
    if len(raw) > DEFAULTS_MAX_BYTES:
        raise ValueError(f"{path} is larger than {DEFAULTS_MAX_BYTES // 1024} KB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text")
    found = {}
    for number, line in enumerate(text.split("\n"), 1):
        line = line[:-1] if line.endswith("\r") else line
        where = f"{path}, line {number}"
        if SECRET_LIKE.search(line):
            raise ValueError(f"{where} holds what looks like an API key. Remove it and give the path "
                             "of the key file on the cluster")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = DEFAULT_LINE.fullmatch(line)
        if not m:
            raise ValueError(f"{where}: write one KEY=value setting per line")
        key, value = m.group(1), next(v for v in m.groups()[1:] if v is not None)
        if key not in DEFAULT_CHOICES and key not in DEFAULT_PATHS:
            raise ValueError(f"{where}: this setting is not accepted. Accepted: "
                             + ", ".join([*DEFAULT_CHOICES, *DEFAULT_PATHS]))
        if key in found:
            raise ValueError(f"{where}: {key} is set twice")
        if key in DEFAULT_CHOICES:
            if value not in DEFAULT_CHOICES[key]:
                raise ValueError(f"{where}: {key} must be one of {', '.join(DEFAULT_CHOICES[key])}")
        elif not (key == "AE_GROK_WORKER_BIN" and value == "auto"):
            if not DEFAULT_PATH.fullmatch(value) or ".." in value.split("/"):
                extra = ", or auto" if key == "AE_GROK_WORKER_BIN" else ""
                raise ValueError(f"{where}: {key} must be an absolute path on the cluster{extra}")
        found[key] = value
    if found.get("AE_WORKER_PROVIDER") == "grok" and "AE_GROK_WORKER_AUTH_FILE" not in found:
        raise ValueError(f"{path}: AE_WORKER_PROVIDER=grok also needs AE_GROK_WORKER_AUTH_FILE")
    return list(found.items())


def defaults_block(defaults):
    if not defaults:
        return b""
    return ("\n" + DEFAULTS_HEADER + "\n" + "".join(f"{k}='{v}'\n" for k, v in defaults)).encode()


class Plan:
    def __init__(self, apply, backup_root, root=None):
        self.apply, self.backup_root, self.actions, self.errors = apply, backup_root, [], []
        self.root = root or os.path.dirname(os.path.dirname(backup_root))

    def note(self, kind, path, why=""):
        self.actions.append((kind, path, why))

    def write(self, dst, root, rel, overwrite, src=None, data=None):
        """Write <data>, or the bytes of <src>, to <dst> (= <root>/<rel>)."""
        if protected(rel):
            self.errors.append(f"refusing protected path {rel}")
            return
        if os.path.islink(dst):
            self.errors.append(f"refusing symlink {dst}")
            return
        if not inside(os.path.dirname(dst) or ".", root):
            self.errors.append(f"refusing {dst}: outside {root}")
            return
        if data is None:
            with open(src, "rb") as f:
                data = f.read()
        if os.path.exists(dst):
            with open(dst, "rb") as f:
                if f.read() == data:
                    self.note("unchanged", dst)
                    return
            if not overwrite:
                self.note("keep", dst, "exists; create-only / --missing-only")
                return
            bak = os.path.join(self.backup_root, rel)
            self.note("reset", dst, f"backup -> {bak}")
            if self.apply:
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dst, bak)
                with open(dst, "wb") as f:
                    f.write(data)
        else:
            self.note("create", dst)
            if self.apply:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(data)

    def mkdir(self, path):
        if os.path.islink(path) or (os.path.isdir(path) and not inside(path, self.root)):
            self.errors.append(f"refusing {path}: a symlink, or outside the workspace")
            return
        if os.path.isdir(path):
            return
        self.note("mkdir", path)
        if self.apply:
            os.makedirs(path, exist_ok=True)

    def keep_empty(self, path):
        """A .gitkeep in <path> while it has no entries: git does not track empty directories."""
        if os.path.islink(path):
            self.errors.append(f"refusing symlink {path}")
            return
        if os.path.isdir(path) and os.listdir(path):
            return
        keep = os.path.join(path, ".gitkeep")
        self.note("create", keep)
        if self.apply:
            os.makedirs(path, exist_ok=True)
            open(keep, "a").close()


def describe_host_binding(text, target):
    prefix = shlex.quote(target)
    note = (f"Run every fresh harness command with `AE_REPO={prefix}`, including commands printed "
            "by bootstrap, and calls to ae-watch, ae-capacity and ae-topup.")
    lines = text.splitlines(keepends=True)
    # Put the note below the title without changing the Claude import or Antigravity include.
    return "".join(lines[:2]) + note + "\n\n" + "".join(lines[2:])


def claude_pointer(target, explicit=False):
    """Host-root CLAUDE.md text with the real relative path to agent.md."""
    agent = os.path.join(HARNESS, "agent.md")
    rel = os.path.relpath(agent, target).replace(os.sep, "/")
    if rel.startswith(".."):            # harness outside the host repository: an absolute import is clearer
        rel = agent
    with open(os.path.join(HARNESS, "templates", "CLAUDE.md")) as f:
        text = f.read()
    ae = os.path.relpath(os.path.join(HARNESS, "bin", "ae"), target).replace(os.sep, "/")
    ae = os.path.join(HARNESS, "bin", "ae") if ae.startswith("..") else "./" + ae
    if explicit:
        command = shlex.quote(ae)
        ae = command if os.path.dirname(HARNESS) == target else f"AE_REPO={shlex.quote(target)} {command}"
        rel = rel.replace(" ", r"\ ")
    text = text.replace("./slurm-agentic-engineering/bin/ae", ae)   # the bootstrap line
    rendered = text.replace("slurm-agentic-engineering/agent.md", rel)
    if explicit and os.path.dirname(HARNESS) != target:
        rendered = describe_host_binding(rendered, target)
    return rendered, rel


def agents_pointer(target):
    """Render the host router, preserving the shell quoting and Antigravity include."""
    rel = os.path.relpath(HARNESS, target).replace(os.sep, "/")
    external = rel == ".." or rel.startswith("../")
    prefix = HARNESS if external else rel
    ae = shlex.quote(("" if external else "./") + f"{prefix}/bin/ae")
    if os.path.dirname(HARNESS) != target:
        ae = f"AE_REPO={shlex.quote(target)} {ae}"
    agent = f"{prefix}/agent.md"
    link = f"<{agent}>" if re.search(r"[\s()]", agent) else agent
    with open(os.path.join(HARNESS, "templates", "AGENTS.md"), encoding="utf-8") as template:
        text = template.read()
    placeholders = {
        "./slurm-agentic-engineering/bin/ae": ae,
        "](slurm-agentic-engineering/agent.md)": f"]({link})",
        "slurm-agentic-engineering/": f"{prefix}/",
    }
    pattern = "|".join(re.escape(token) for token in placeholders)
    rendered = re.sub(pattern, lambda match: placeholders[match.group()], text)
    return describe_host_binding(rendered, target) if os.path.dirname(HARNESS) != target else rendered


def host_git_environment():
    return {key: value for key, value in os.environ.items()
            if not key.startswith("GIT_") or key in {"GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"}}


def prepare_agents(target):
    dst = os.path.join(target, "AGENTS.md")
    if os.path.lexists(dst):
        return None
    git = ["git", "-C", target]
    env = host_git_environment()
    top = subprocess.check_output(git + ["rev-parse", "--show-toplevel"], text=True, env=env).rstrip("\n")
    if os.path.realpath(top) != target:
        raise ValueError("install AGENTS.md at the host Git root")
    tracked = subprocess.check_output(git + ["ls-files", "-z", "--", "AGENTS.md"], env=env)
    if tracked:
        raise ValueError("AGENTS.md is tracked; restore or manage it in the host repository")
    common = subprocess.check_output(git + ["rev-parse", "--git-common-dir"], text=True, env=env).rstrip("\n")
    if not common:
        raise ValueError("cannot resolve the host Git common directory")
    info = os.path.join(os.path.realpath(os.path.join(target, common)), "info")
    exclude = os.path.join(info, "exclude")
    if (os.path.islink(info) or os.path.islink(exclude)
            or (os.path.exists(exclude) and not os.path.isfile(exclude))):
        raise ValueError("host Git info and exclude must be local, regular paths")
    return dst, exclude, agents_pointer(target)


def install_agents(target, prepared):
    dst, exclude, text = prepared
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    fd = os.open(exclude, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o666)
    with os.fdopen(fd, "a+b") as file:
        file.seek(0)
        if b"/AGENTS.md" not in file.read().splitlines():
            file.write(b"\n/AGENTS.md\n")
    if subprocess.run(["git", "-C", target, "check-ignore", "-q", "--", "AGENTS.md"],
                      env=host_git_environment()).returncode:
        raise ValueError("host Git does not exclude AGENTS.md")
    try:
        with open(dst, "x", encoding="utf-8") as file:
            file.write(text)
    except FileExistsError:
        # An owner file appeared after preflight.
        return


def resolve_workspace(target, workspace, adopt=True, spec_inside=False):
    """The absolute workspace path, or an error message. A relative path is relative to <target>.
    adopt=False skips the check that an unmarked directory holds only workspace entries.
    spec_inside=True also accepts the owner's own project/PROJECT.md (a regular file) there."""
    ws = canon(os.path.realpath(os.path.join(target, workspace)))
    if ws == target or (os.path.exists(ws) and os.path.samefile(ws, target)):
        return None, "the workspace cannot be the host repository root; use e.g. research/<name>"
    if within(ws, HARNESS):
        return None, f"the workspace {ws} is inside the harness {HARNESS}; research state never goes there"
    if within(HARNESS, ws):
        return None, f"the workspace {ws} contains the harness {HARNESS}; use a dedicated directory"
    if not within(ws, target):
        return None, f"the workspace {ws} is outside the host repository {target}"
    if within(ws, os.path.join(target, ".git")):
        return None, f"the workspace {ws} is inside {target}/.git"
    if os.path.exists(ws) and not os.path.isdir(ws):
        return None, f"{ws} exists and is not a directory"
    bad = sorted(set(os.path.relpath(ws, target)) & BAD_NAME_CHARS)
    if bad:
        return None, f"the workspace path may not contain {' '.join(repr(c) for c in bad)}"
    if is_legacy(ws):
        return None, (f"{ws} holds a legacy workspace (config.sh, state/); migrate it with "
                      "scripts/migrate_workspace.py instead")
    if adopt and os.path.isdir(ws) and not os.path.exists(os.path.join(ws, LAYOUT["MARKER"])):
        # Only folders without files (as the owner may pre-create them) are adopted: any file, at
        # any depth, could be code that the clean-tree check would then ignore. `ae paths` applies
        # the same rule (bin/ae, "NOT A WORKSPACE").
        foreign = []
        for d, dirs, files in os.walk(ws):
            foreign += [os.path.relpath(os.path.join(d, f), ws) for f in dirs + files
                        if os.path.islink(os.path.join(d, f))]               # never follow a link out
            foreign += [os.path.relpath(os.path.join(d, f), ws) for f in files
                        if f not in ADOPTABLE_FILES and not os.path.islink(os.path.join(d, f))]
        if spec_inside:
            foreign = [f for f in foreign if f.replace(os.sep, "/") != SPEC_ADOPTABLE]
        if foreign:
            return None, (f"{ws} is not empty and holds entries that are not part of a workspace "
                          f"({', '.join(sorted(set(foreign))[:5])}); init never adopts such a directory")
    return ws, None


def spec_source(target, workspace, spec):
    """(absolute path of the owner's specification, workspace-relative destination of its copy,
    whether it is the workspace's own PROJECT.md), or an error message."""
    src = os.path.join(target, spec) if not os.path.isabs(spec) else spec
    if os.path.islink(src):
        return None, f"refusing the specification {src}: it is a symlink (give the file itself)"
    if not os.path.isfile(src):
        return None, f"no specification file at {src} (a relative --spec is relative to the host repository root)"
    if os.path.getsize(src) == 0:
        return None, f"the specification {src} is empty"
    if os.path.getsize(src) > SPEC_MAX_BYTES:
        return None, f"the specification {src} is larger than {SPEC_MAX_BYTES // 1024} KB; keep large material in project/ yourself"
    with open(src, "rb") as f:
        if b"\0" in f.read():
            return None, f"the specification {src} is not a text file"
    src = canon(os.path.realpath(src))
    own = os.path.join(workspace, SPEC_ADOPTABLE)
    is_own = os.path.exists(own) and os.path.samefile(src, own)
    if not is_own and inside(src, workspace):
        return None, (f"the specification {src} is inside the workspace; give a file outside it, "
                      f"or the workspace's own {SPEC_ADOPTABLE}")
    base = os.path.basename(src)
    dest = SPECS_DIR + "/" + ("owner-PROJECT.md" if base == "PROJECT.md" else base)
    copy = os.path.join(workspace, dest)
    if is_own and os.path.exists(os.path.join(workspace, LAYOUT["MARKER"])) and not os.path.exists(copy):
        # an initialised workspace's PROJECT.md is the working contract, not the owner's original
        return None, (f"the workspace is initialised: its {SPEC_ADOPTABLE} is the working contract, not the "
                      f"owner's original. Give the owner's own file (a path outside the workspace)")
    return (src, dest, is_own), None


def build(a, target, workspace, others, stamp, apply, spec=None):
    """The plan (and the CLAUDE.md note); writes only when apply is true."""
    plan = Plan(apply, os.path.join(workspace, LAYOUT["BACKUPS"], stamp), root=workspace)

    plan.mkdir(workspace)
    for d in WORKSPACE_DIRS:
        plan.mkdir(os.path.join(workspace, d))
    for rel in RESET_ALLOWLIST:
        plan.write(os.path.join(workspace, rel), workspace, rel, overwrite=not a.missing_only,
                   src=os.path.join(TEMPLATES, rel))
    for rel in CREATE_ONLY:
        plan.write(os.path.join(workspace, rel), workspace, rel, overwrite=False,
                   src=os.path.join(TEMPLATES, rel))
    plan.write(os.path.join(workspace, ".gitignore"), workspace, ".gitignore", overwrite=False,
               data=GITIGNORE_TEXT.encode())
    plan.write(os.path.join(workspace, LAYOUT["MARKER"]), workspace, LAYOUT["MARKER"], overwrite=False,
               data=MARKER_TEXT.encode())
    if not a.no_config:
        cfg = os.path.join(workspace, LAYOUT["CONFIG"])
        data = render_config(target, workspace) + defaults_block(getattr(a, "personal", ()))
        clash = [] if os.path.exists(cfg) else collisions(data, others)
        for k, v, other in clash:
            plan.errors.append(f"{k}={v} is already used by the workspace {other}; "
                               "choose another workspace name")
        if not clash:
            plan.write(cfg, workspace, LAYOUT["CONFIG"], overwrite=False, data=data)
    for d in KEEP_DIRS:
        plan.keep_empty(os.path.join(workspace, d))
    if spec:
        src, dest, _ = spec
        dst = os.path.join(workspace, dest)
        with open(src, "rb") as f:
            data = f.read()
        if os.path.exists(dst) and not os.path.islink(dst):
            with open(dst, "rb") as f:
                if f.read() != data:
                    plan.errors.append(f"{dest} already exists with other content; the owner's "
                                       "specification copy is never replaced (rename the new file)")
        if not plan.errors:
            plan.mkdir(os.path.join(workspace, SPECS_DIR))
            plan.write(dst, workspace, dest, overwrite=False, data=data)

    claude_note = None
    if not a.no_claude_md:
        text, rel = claude_pointer(target, explicit=a.instructions is not None)
        dst = os.path.join(target, "CLAUDE.md")
        if os.path.islink(dst):
            plan.errors.append(f"refusing symlink {dst}")
        elif os.path.exists(dst):
            with open(dst, errors="replace") as f:
                points = "agent.md" in f.read()
            if points:
                plan.note("unchanged", dst, "already points at agent.md")
            else:
                plan.note("keep", dst, "exists; add this line yourself:")
                claude_note = f"    @{rel}"
        else:
            plan.note("create", dst, f"points at @{rel}")
            if apply:
                try:
                    with open(dst, "x") as f:
                        f.write(text)
                except FileExistsError:
                    pass

    return plan, claude_note


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--target", required=True, help="host repository root (the git repo the harness serves)")
    ap.add_argument("--workspace", required=True,
                    help="research workspace, e.g. research/<name> (relative to --target)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the plan only (default)")
    mode.add_argument("--apply", action="store_true", help="perform the plan")
    ap.add_argument("--missing-only", action="store_true", help="only create what does not exist")
    ap.add_argument("--no-config", action="store_true", help="do not create project/config.sh")
    instructions = ap.add_mutually_exclusive_group()
    instructions.add_argument("--no-claude-md", action="store_true", help="do not create the host-root CLAUDE.md")
    instructions.add_argument("--instructions", choices=("none", "agents", "claude", "both"),
                              help="host instruction files to create (ae init only)")
    ap.add_argument("--spec", help="the owner's research specification: keep a verbatim copy in "
                    "project/owner/ (with --missing-only; a relative path is relative to --target)")
    ap.add_argument("--defaults", help="personal defaults file for a new workspace (ae init only)")
    a = ap.parse_args(argv)
    if a.defaults and not a.missing_only:
        ap.error("--defaults is for creating a workspace (ae init)")
    if a.instructions and not a.missing_only:
        ap.error("--instructions is for creating a workspace (ae init)")
    if a.instructions is not None:
        a.no_claude_md = a.instructions in ("none", "agents")
    if a.spec and not a.missing_only:
        print("reset_project: --spec is for creating a workspace (ae init); a reset never takes one", file=sys.stderr)
        return 2

    target = canon(os.path.realpath(a.target))
    if not os.path.isdir(target):
        print(f"reset_project: target {target} is not a directory", file=sys.stderr)
        return 2
    if not os.path.isdir(TEMPLATES):
        print(f"reset_project: templates missing at {TEMPLATES}", file=sys.stderr)
        return 2
    spec_inside = False
    if a.spec:   # is it the workspace's own project/PROJECT.md? (decides what may be adopted)
        ws0, err = resolve_workspace(target, a.workspace, adopt=False)
        if err:
            print(f"reset_project: {err}", file=sys.stderr)
            return 2
        own = os.path.join(ws0, SPEC_ADOPTABLE)
        given = a.spec if os.path.isabs(a.spec) else os.path.join(target, a.spec)
        spec_inside = (os.path.isfile(own) and not os.path.islink(own) and os.path.exists(given)
                       and os.path.samefile(given, own))
    workspace, err = resolve_workspace(target, a.workspace, spec_inside=spec_inside)
    if err:
        print(f"reset_project: {err}", file=sys.stderr)
        return 2
    spec = None
    if a.spec:
        spec, err = spec_source(target, workspace, a.spec)
        if err:
            print(f"reset_project: {err}", file=sys.stderr)
            return 2

    # Decide before build() writes the marker: only a new workspace gets personal defaults.
    a.personal = []
    if (a.defaults and not a.no_config and not os.path.lexists(os.path.join(workspace, LAYOUT["MARKER"]))
            and not os.path.lexists(os.path.join(workspace, LAYOUT["CONFIG"]))):
        try:
            a.personal = read_defaults(a.defaults)
        except ValueError as error:
            print(f"reset_project: personal defaults refused: {error}. Nothing was written. "
                  "Fix the file, or run ae init --no-defaults", file=sys.stderr)
            return 2

    others = other_workspaces(target, workspace)
    pre = nesting_errors(workspace, others)
    if not a.missing_only and not os.path.exists(os.path.join(workspace, LAYOUT["MARKER"])):
        pre.append(f"no workspace at {workspace} to reset (create one with: ae -w <workspace> init)")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    # Check the whole plan first; write only when every check passed.
    plan, claude_note = build(a, target, workspace, others, stamp, apply=False, spec=spec)
    plan.errors[:0] = pre
    agents_note = None
    if not plan.errors and a.instructions in ("agents", "both"):
        try:
            prepared = prepare_agents(target)
            if prepared:
                if a.apply:
                    install_agents(target, prepared)
                agents_note = "  AGENTS.md: git-excluded host router" if a.apply else "  AGENTS.md: would create git-excluded host router"
            else:
                agents_note = "  AGENTS.md: keeping existing host file"
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"reset_project: could not prepare host instructions: {error}", file=sys.stderr)
            return 2
    if a.apply and not plan.errors:
        plan, claude_note = build(a, target, workspace, others, stamp, apply=True, spec=spec)

    verb = ("REFUSED (nothing written)" if plan.errors
            else "APPLY" if a.apply else "DRY RUN (nothing written; add --apply)")
    name, wid = workspace_ids(target, workspace)
    print(f"reset_project: {verb}")
    print(f"  target:    {target}")
    print(f"  workspace: {workspace}")
    print(f"  ids:       name={name}  id={wid}  (config.sh: AE_REMOTE_ROOT, AE_INV_PREFIX, standby names)")
    print(f"  mode:      {'create missing only' if a.missing_only else 'reset template documents'}")

    def shown(path):    # relative inside the host repository, absolute outside it
        return os.path.relpath(path, target) if inside(path, target) else path
    for kind, path, why in ([] if plan.errors else plan.actions):   # a refusal lists only its reasons
        print(f"  {kind:9} {shown(path)}{('  (' + why + ')') if why else ''}")
    if claude_note:
        print(claude_note)
    if agents_note:
        print(agents_note)
    if a.personal and not plan.errors:
        print(f"  defaults:  from {a.defaults} into {LAYOUT['CONFIG']} (confirm them with the owner):")
        for k, v in a.personal:
            print(f"               {k}={v}")
    if spec and not plan.errors:
        print(f"  spec:      {shown(spec[0])} -> {spec[1]} (verbatim)"
              + (f"; the owner's {SPEC_ADOPTABLE} stays as written" if spec[2] else ""))
    if any(k == "reset" for k, _, _ in plan.actions) and not plan.errors:
        print(f"  backups:   {shown(plan.backup_root)}" + ("" if a.apply else " (would be written)"))
    if a.instructions not in ("agents", "both") and os.path.isdir(os.path.join(target, ".git")):
        print("  note:      git is only read (to find workspaces); a dirty tree is fine and stays as it was")
    for e in plan.errors:
        print(f"  ERROR     {e}", file=sys.stderr)
    return 2 if plan.errors else 0


if __name__ == "__main__":
    sys.exit(main())
