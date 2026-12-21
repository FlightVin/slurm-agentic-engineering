#!/usr/bin/env python3
"""Copy a legacy workspace into a new research workspace. The source is never changed or deleted.

Before research workspaces existed, all research state lived at the top of one directory, by
default the harness directory itself: config.sh, PROJECT.md, cluster/, context/, state/, exp/,
inv/, results/, log/, reports/, .reset-backups/, .ae-watch-wm. This script copies that state
into the workspace layout of lib/workspace.sh:

  config.sh, PROJECT.md, cluster/, context/  -> project/
  state/ (incl. LEDGER.jsonl), log/, .ae-watch-wm -> logs/
  exp/, inv/, results/                         -> artifacts/exp/, artifacts/inv/, artifacts/results/
  reports/, .reset-backups/                    -> reports/, .reset-backups/

Safe by construction:
  * DRY RUN unless --apply is given; the plan is printed either way.
  * Copies only (metadata preserved). It never moves, deletes or edits a source file.
  * Refuses the whole migration, and writes nothing, when: a destination file exists with other
    content (an untouched template document is the one exception: it is replaced); two sources
    map to one destination; a source is a symlink; a destination folder resolves outside the
    workspace (a symlink); or the destination breaks the workspace rules of reset_project.py
    (inside the host repository, not its root, not in or around the harness).
  * The destination may lie inside the legacy directory (a legacy AE_HOME at the repository root),
    but not inside one of its legacy entries.
  * Copies each file atomically (temporary file, then rename), so an interrupted run leaves no
    half-written file. Verifies every copy byte for byte. Writes the marker last. If a check
    fails, it removes the files this run created and restores the templates it replaced, so
    the next run starts clean.
  * Lists every source entry it does not migrate.
  * The config keeps its legacy values (AE_REMOTE_ROOT, AE_INV_PREFIX, standby names), so live
    jobs, remote results and tinker branches stay reachable.

Usage:
  python3 scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name>            # dry run
  python3 scripts/migrate_workspace.py --from slurm-agentic-engineering --to research/<name> --apply
Relative --from and --to paths are relative to --target (default: $AE_REPO, else the directory
that holds the harness), never to the working directory.
"""
import argparse
import datetime as dt
import filecmp
import json
import os
import shutil
import sys

sys.dont_write_bytecode = True   # importing reset_project must not write __pycache__ into the harness
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import reset_project as RP  # noqa: E402  (shares the layout, templates and path checks)

L = RP.LAYOUT
MIGRATED_RECORD = L["MIGRATED"]
# (legacy path, workspace path); a directory maps recursively
MAPPING = (
    ("config.sh", L["CONFIG"]),
    ("PROJECT.md", L["PROJECT_MD"]),
    ("cluster", L["CLUSTER"]),
    ("context", L["PROJECT"] + "/context"),
    ("state", L["LOGS"]),
    ("log", L["LOGS"]),
    (".ae-watch-wm", L["WATERMARK"]),
    ("exp", L["EXP"]),
    ("inv", L["INV"]),
    ("results", L["RESULTS"]),
    ("reports", L["REPORTS"]),
    (".reset-backups", L["BACKUPS"]),
)
# entries of the harness itself: skipped without comment when the source is the harness directory
HARNESS_ENTRIES = {".git", ".gitignore", ".github", ".claude", ".agents", ".codex", "agent.md", "AGENTS.md", "CLAUDE.md",
                   "README.md", "config.example.sh", "bin", "lib", "scripts", "templates", "selftest", "docs", "procedures",
                   "examples", "tests", ".DS_Store", "__pycache__", ".pytest_cache"}


def pristine(dst, rel, target, workspace):
    """True when <dst> is still byte-identical to what `ae init` would have written there."""
    if rel == L["CONFIG"]:
        with open(dst, "rb") as f:
            return f.read() == RP.render_config(target, workspace)
    tpl = os.path.join(RP.TEMPLATES, rel)
    return os.path.isfile(tpl) and filecmp.cmp(tpl, dst, shallow=False)


def escapes(dst, workspace):
    """True when the folder that will hold <dst> resolves (through a symlink) outside <workspace>."""
    real = os.path.realpath(os.path.dirname(dst))
    root = os.path.realpath(workspace)
    return not (real == root or real.startswith(root + os.sep))


# names that only ae writes: always ae state
AE_ONLY = (".ae-watch-wm", ".reset-backups")
SKIP_FILES = (".DS_Store",)        # Finder files: never migrated (they would collide in logs/)


def _files(top):
    for d, _, fs in os.walk(top):
        for f in fs:
            yield os.path.join(d, f)


def ae_signature(top, name):
    """True when the legacy entry <top> (named <name>) holds ae's own files, not project content:
    the ae config, STATE.md or the ledger, recipes with #EXP lines, harvest markers, tinker
    briefs, the cluster card, monthly logs next to ae state, the PROJECT.md of the template."""
    try:
        if name in AE_ONLY:
            return True
        if name == "config.sh":
            with open(top, errors="replace") as f:
                return any(line.lstrip().startswith("AE_REMOTE_REPO=") for line in f)
        if name == "state":
            return any(os.path.isfile(os.path.join(top, n)) for n in ("STATE.md", "LEDGER.jsonl"))
        if name == "PROJECT.md":
            with open(top, errors="replace") as f:
                return f.readline().startswith("# PROJECT")
        if not os.path.isdir(top):
            return False
        if name == "exp":
            for p in _files(top):
                if p.endswith(".sh"):
                    with open(p, errors="replace") as f:
                        if any(line.startswith("#EXP ") for line in f):
                            return True
            return False
        if name == "results":
            return any(os.path.basename(p) == ".harvested" for p in _files(top))
        if name == "inv":
            return any(os.path.basename(p) == "brief.md" for p in _files(top))
        if name == "cluster":
            return os.path.isfile(os.path.join(top, "CARD.md"))
        if name == "log":      # monthly logs count only next to ae state (a project may keep a log/)
            import re
            return (ae_signature(os.path.join(os.path.dirname(top), "state"), "state")
                    and any(re.fullmatch(r"\d{4}-\d{2}\.md", f) for f in os.listdir(top)))
    except OSError:
        return False
    return False


# Entries that a host root may share with the project: there, only their ae units are migrated
# (a results/<expid>/ with a harvest marker, an exp/*.sh with #EXP lines, an inv/<id>/ with a
# brief, a log/YYYY-MM.md); everything else in them is project content and stays.
GRANULAR = ("results", "exp", "inv", "log")


def ae_unit(old, top, unit):
    """True when <unit> (first path component under the legacy entry <top>) is ae's own."""
    p = os.path.join(top, unit)
    try:
        if old == "results":
            return os.path.isfile(os.path.join(p, ".harvested"))
        if old == "inv":
            return os.path.isfile(os.path.join(p, "brief.md"))
        if old == "exp":
            if not (unit.endswith(".sh") and os.path.isfile(p)):
                return False
            with open(p, errors="replace") as f:
                return any(line.startswith("#EXP ") for line in f)
        if old == "log":
            import re
            return os.path.isfile(p) and re.fullmatch(r"\d{4}-\d{2}\.md", unit) is not None
    except OSError:
        return False
    return True


def host_root(src_root, target):
    return os.path.realpath(src_root) == os.path.realpath(target)


def project_entries(src_root, target):
    """Legacy names that hold project content, not ae state, when <src_root> is the host repository
    root: a legacy AE_HOME there shares its directory with the project, whose own results/, log/
    or exp/ must stay put. An entry there is migrated only when it carries an ae signature, tracked
    by git or not. Elsewhere (a directory of its own) every legacy entry is ae state."""
    if os.path.realpath(src_root) != os.path.realpath(target):
        return set()
    return {o for o, _ in MAPPING
            if os.path.lexists(os.path.join(src_root, o)) and not ae_signature(os.path.join(src_root, o), o)}


def unmigrated_recipes(src_root, copies):
    """Ledger expids whose recipe exp/<expid>.sh exists in the source but is not migrated."""
    rels = {rel for _, _, rel, _ in copies}
    out = set()
    try:
        with open(os.path.join(src_root, "state", "LEDGER.jsonl"), errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line).get("expid", "")
                except ValueError:
                    continue
                if (e and os.path.isfile(os.path.join(src_root, "exp", e + ".sh"))
                        and f"{L['EXP']}/{e}.sh" not in rels):
                    out.add(e)
    except OSError:
        pass
    return sorted(out)


def plan_copies(src_root, workspace, target):   # noqa: C901
    """-> (copies [(src, dst, rel, kind)], skipped [names], errors [str])."""
    copies, errors, seen = [], [], {}
    mapped = {s for s, _ in MAPPING}
    is_harness = os.path.realpath(src_root) == RP.HARNESS
    ws_top = os.path.relpath(workspace, src_root).split(os.sep)[0] if RP.inside(workspace, src_root) else None
    skipped = sorted(n for n in os.listdir(src_root)
                     if n not in mapped and n != ".git" and n != ws_top
                     and not (is_harness and n in HARNESS_ENTRIES)
                     and not RP.within(RP.HARNESS, os.path.join(src_root, n)))   # never "copy the harness"
    project = project_entries(src_root, target)
    at_root = host_root(src_root, target)
    for old, new in MAPPING:
        top = os.path.join(src_root, old)
        if old in project:                   # at the host root without an ae signature
            skipped.append(f"{old}   (no ae files in it: project content, left in place)")
            continue
        if os.path.islink(top):
            errors.append(f"refusing symlink {top}")
            continue
        if os.path.isfile(top):
            pairs = [(top, new)]
        elif os.path.isdir(top):
            pairs = []
            for d, dirs, files in os.walk(top):
                for name in sorted(dirs + files):
                    p = os.path.join(d, name)
                    if os.path.islink(p):
                        errors.append(f"refusing symlink {p}")
                for f in sorted(files):
                    p = os.path.join(d, f)
                    if f not in SKIP_FILES and not os.path.islink(p):
                        pairs.append((p, new + "/" + os.path.relpath(p, top).replace(os.sep, "/")))
        else:
            continue
        if at_root and old in GRANULAR:      # only ae's units; the project's own files stay
            kept, left = [], set()
            for src, rel in pairs:
                unit = os.path.relpath(src, top).split(os.sep)[0]
                (kept.append((src, rel)) if ae_unit(old, top, unit) else left.add(unit))
            pairs = kept
            skipped += [f"{old}/{u}   (no ae files in it: project content, left in place)" for u in sorted(left)]
        for src, rel in pairs:
            if rel in seen:
                errors.append(f"two sources map to {rel}: {seen[rel]} and {src}")
                continue
            seen[rel] = src
            dst = os.path.join(workspace, rel)
            if os.path.islink(dst):
                errors.append(f"refusing symlink {dst}")
            elif escapes(dst, workspace):
                errors.append(f"refusing {rel}: its folder resolves outside the workspace (symlink)")
            elif os.path.exists(dst):
                if filecmp.cmp(src, dst, shallow=False):
                    copies.append((src, dst, rel, "same"))
                elif pristine(dst, rel, target, workspace):
                    copies.append((src, dst, rel, "replace-template"))
                else:
                    errors.append(f"{rel} already exists in the workspace with other content")
            else:
                copies.append((src, dst, rel, "copy"))
    return copies, skipped, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from", dest="src", required=True, help="the legacy workspace (e.g. slurm-agentic-engineering)")
    ap.add_argument("--to", dest="dst", required=True, help="the new research workspace (e.g. research/<name>)")
    ap.add_argument("--target", default=os.environ.get("AE_REPO") or os.path.dirname(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    help="host repository root (default: $AE_REPO, else the directory that holds the harness)")
    ap.add_argument("--apply", action="store_true", help="perform the copy (default: dry run)")
    a = ap.parse_args(argv)
    if not os.path.isabs(a.target):
        print(f"migrate_workspace: the host repository must be an absolute path (got '{a.target}'; "
              "check AE_REPO)", file=sys.stderr)
        return 2

    target = RP.canon(os.path.realpath(a.target))
    src = RP.canon(os.path.realpath(os.path.join(target, a.src)))
    if not os.path.isdir(src):
        print(f"migrate_workspace: source {src} is not a directory", file=sys.stderr)
        return 2
    if not RP.is_legacy(src):
        print(f"migrate_workspace: {src} holds no legacy workspace (no config.sh, no state/)", file=sys.stderr)
        return 2
    # adopt=False: an unmarked destination is checked below, against this migration's own plan
    workspace, err = RP.resolve_workspace(target, a.dst, adopt=False)
    if err:
        print(f"migrate_workspace: {err}", file=sys.stderr)
        return 2
    # Compare by file identity (case-insensitive filesystems): never write inside a legacy entry.
    if RP.within(src, workspace):
        print("migrate_workspace: the destination must not contain the source", file=sys.stderr)
        return 2
    for old, _ in MAPPING:
        if RP.within(workspace, os.path.join(src, old)):
            print(f"migrate_workspace: the destination is inside the legacy entry {old}/", file=sys.stderr)
            return 2

    copies, skipped, errors = plan_copies(src, workspace, target)
    # An unmarked destination may hold only files this migration would write with the same bytes
    # (left by an interrupted run): anything else could be code, which a workspace must not hold.
    if os.path.isdir(workspace) and not os.path.exists(os.path.join(workspace, L["MARKER"])):
        planned = {dst for _, dst, _, kind in copies if kind == "same"}
        planned |= {dst + ".ae-migrate.tmp" for _, dst, _, _ in copies}       # cut off mid-copy
        for d, _, files in os.walk(workspace):
            for f in files:
                p = os.path.join(d, f)
                if f not in (".gitkeep", ".DS_Store") and p not in planned:
                    errors.append(f"{os.path.relpath(p, workspace)} is in the destination but not part of "
                                  "this migration (a workspace never adopts other files)")
    # The same workspace rules as `ae init`: no nesting, no remote names another workspace uses.
    others = RP.other_workspaces(target, workspace)
    errors += RP.nesting_errors(workspace, others)
    cfg = os.path.join(src, "config.sh")
    if os.path.isfile(cfg):
        with open(cfg, "rb") as f:
            errors += [f"{k}={v} is already used by the workspace {o}" for k, v, o in RP.collisions(f.read(), others)]
    marker = os.path.join(workspace, L["MARKER"])
    if not copies:
        errors.append("nothing to migrate: no legacy file would be copied")
    print(f"migrate_workspace: {'REFUSED (nothing written)' if errors else 'APPLY' if a.apply else 'DRY RUN (nothing written; add --apply)'}")
    print(f"  from:      {src}   (never changed)")
    print(f"  to:        {workspace}")
    for _, dst, rel, kind in copies:
        print(f"  {kind:16} {rel}")
    for name in skipped:
        why = "" if "project content" in name else "   (not part of the legacy layout; copy it yourself if needed)"
        print(f"  not migrated     {name}{why}")
    lost = unmigrated_recipes(src, copies)
    if lost:
        print(f"  WARNING          the ledger names experiments whose recipe is not migrated: {' '.join(lost)}.\n"
              "                   Copy their recipes (and harvest markers) yourself, or ae cannot resubmit them.")
    for e in errors:
        print(f"  ERROR            {e}", file=sys.stderr)
    if errors:
        print("migrate_workspace: refused; nothing was written", file=sys.stderr)
        return 2
    if not a.apply:
        return 0

    done = []

    def undo():                              # remove this run's copies, so a rerun starts clean
        for dst, rel, kind in done:
            if kind == "replace-template":
                if rel == L["CONFIG"]:
                    data = RP.render_config(target, workspace)
                else:
                    with open(os.path.join(RP.TEMPLATES, rel), "rb") as f:
                        data = f.read()
                with open(dst, "wb") as f:
                    f.write(data)
            elif os.path.exists(dst):
                os.remove(dst)
        for _, dst, _, _ in copies:
            if os.path.exists(dst + ".ae-migrate.tmp"):
                os.remove(dst + ".ae-migrate.tmp")

    for _, dst, _, _ in copies:              # a temporary copy left by an interrupted run
        if os.path.isfile(dst + ".ae-migrate.tmp") and not os.path.islink(dst + ".ae-migrate.tmp"):
            os.remove(dst + ".ae-migrate.tmp")
    try:
        for s, dst, rel, kind in copies:
            if kind == "same":
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".ae-migrate.tmp"
            shutil.copy2(s, tmp)
            os.replace(tmp, dst)
            done.append((dst, rel, kind))
    except OSError as e:
        undo()
        print(f"migrate_workspace: copy failed ({e}); this run's copies were removed and the marker "
              "was NOT written. Fix the cause and run it again.", file=sys.stderr)
        return 2
    except BaseException:                    # Ctrl-C, SIGTERM: clean up, then stop as asked
        undo()
        print("migrate_workspace: interrupted; this run's copies were removed", file=sys.stderr)
        raise
    bad = [rel for s, dst, rel, _ in copies if not filecmp.cmp(s, dst, shallow=False)]
    if bad:
        for rel in bad:
            print(f"  ERROR            copy of {rel} does not match its source (did it change during the copy?)",
                  file=sys.stderr)
        undo()
        print("migrate_workspace: verification failed; this run's copies were removed and the marker "
              "was NOT written. Run it again.", file=sys.stderr)
        return 2
    os.makedirs(workspace, exist_ok=True)
    if not os.path.exists(marker):
        with open(marker, "w") as f:
            f.write(RP.MARKER_TEXT)
    # the legacy entries this migration copied: the only ones the owner may delete afterwards
    def unit_of(path):   # the deletable unit: a top entry, or at the host root an ae unit inside one
        parts = os.path.relpath(path, src).split(os.sep)
        return "/".join(parts[:2]) if host_root(src, target) and parts[0] in GRANULAR and len(parts) > 1 else parts[0]
    moved = sorted({unit_of(s_) for s_, _, _, _ in copies})
    legacy = " ".join(moved)
    record = os.path.join(workspace, MIGRATED_RECORD)     # create-only: `ae paths` reads it
    if not os.path.exists(record):
        with open(record, "w") as f:
            f.write(f"from={os.path.relpath(src, target) if RP.inside(src, target) else src}\n"
                    f"date={dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
                    f"entries={legacy}\n")
    rel_ws = os.path.relpath(workspace, target) if RP.inside(workspace, target) else workspace
    print(f"  verified         {len(copies)} file(s), byte for byte; marker written")
    print("next steps (from the host repository root):")
    ae = ("./" + os.path.relpath(os.path.join(RP.HARNESS, "bin", "ae"), target)
          if RP.inside(RP.HARNESS, target) else os.path.join(RP.HARNESS, "bin", "ae"))
    print(f"  1. {ae} -w {rel_ws} init --no-claude-md   # adds missing documents (e.g. reports/report.md); never overwrites")
    print(f"  2. {ae} -w {rel_ws} status                # the migrated ledger; NOT HARVESTED = no harvest marker came over")
    print(f"  3. commit the workspace: git add -- {rel_ws} && git commit -m '...' -- {rel_ws}")
    print(f"  4. only then, delete the legacy entries in {src} yourself: {legacy}")
    print("  note: old logs/FINDINGS.md lines cite legacy result paths; they are history, leave them")
    return 0


if __name__ == "__main__":
    sys.exit(main())
