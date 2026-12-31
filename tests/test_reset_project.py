#!/usr/bin/env python3
"""Offline tests for scripts/reset_project.py (stdlib only): python3 tests/test_reset_project.py"""
import contextlib
import io
import os
import shlex
import re
import subprocess
import sys
import tempfile
from unittest import mock
import unittest

sys.dont_write_bytecode = True   # importing scripts/ must not write __pycache__ into the harness

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HARNESS, "scripts"))
import reset_project as RP  # noqa: E402

DOCS = RP.RESET_ALLOWLIST


def read(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = RP.main(list(args))
    return code, buf.getvalue()


def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        if os.sep + ".git" in d + os.sep:
            continue
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = read(p, "rb")
    return out


class ResetProjectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = os.path.join(self.tmp.name, "proj")
        self.ws = os.path.join(self.target, "research", "ws-a")
        os.makedirs(self.target)

    def tearDown(self):
        self.tmp.cleanup()

    def ws_path(self, rel):
        return os.path.join(self.ws, rel)

    def test_instruction_modes_are_additive_and_exclude_agents(self):
        for mode in ("none", "agents", "claude", "both"):
            with self.subTest(mode=mode):
                project = os.path.join(self.tmp.name, f"project {mode} ü")
                os.mkdir(project)
                subprocess.run(["git", "init", "-q", project], check=True)
                args = ["--target", project, "--workspace", "research/a", "--missing-only",
                        "--instructions", mode]
                before = read(os.path.join(project, ".git/info/exclude"), "rb")
                self.assertEqual(run(*args)[0], 0)
                self.assertEqual(before, read(os.path.join(project, ".git/info/exclude"), "rb"))
                rc, out = run(*args, "--apply")
                self.assertEqual(rc, 0, out)
                agents = os.path.join(project, "AGENTS.md")
                self.assertEqual(os.path.isfile(agents), mode in ("agents", "both"))
                self.assertEqual(os.path.isfile(os.path.join(project, "CLAUDE.md")), mode in ("claude", "both"))
                if os.path.isfile(agents):
                    subprocess.run(["git", "-C", project, "check-ignore", "-q", "--", "AGENTS.md"], check=True)
                    with open(agents, "w") as f:
                        f.write("Owner's router\n")
                    self.assertEqual(run(*args, "--apply")[0], 0)
                    self.assertEqual(read(agents), "Owner's router\n")
                    self.assertEqual(read(os.path.join(project, ".git/info/exclude")).splitlines().count("/AGENTS.md"), 1)

    def test_refused_exclusion_creates_no_workspace(self):
        subprocess.run(["git", "init", "-q", self.target], check=True)
        with open(os.path.join(self.target, ".gitignore"), "w") as f:
            f.write("!/AGENTS.md\n")
        rc, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply",
                      "--missing-only", "--instructions", "agents")
        self.assertEqual(rc, 2, out)
        self.assertIn("does not exclude", out)
        self.assertFalse(os.path.exists(self.ws))
        self.assertFalse(os.path.exists(os.path.join(self.target, "AGENTS.md")))

    def test_renamed_and_external_instruction_paths(self):
        for external in (False, True):
            prefix = self.tmp.name if external else self.target
            harness = os.path.join(prefix, "renamed ü harness")
            templates = os.path.join(harness, "templates")
            os.makedirs(templates)
            for name in ("AGENTS.md", "CLAUDE.md"):
                with open(os.path.join(templates, name), "w", encoding="utf-8") as f:
                    f.write(read(os.path.join(HARNESS, "templates", name)))
            with mock.patch.object(RP, "HARNESS", harness):
                agents = RP.agents_pointer(self.target)
                claude, _ = RP.claude_pointer(self.target, explicit=True)
                shown = harness if external else os.path.basename(harness)
                self.assertIn(f"](<{shown}/agent.md>)", agents)
                self.assertIn("'" + ("" if external else "./") + shown + "/bin/ae'", agents)
                self.assertIn("@" + shown.replace(" ", r"\ ") + "/agent.md", claude)

    def test_external_router_names_the_intended_host(self):
        real_harness = HARNESS
        subprocess.run(["git", "init", "-q", self.target], check=True)
        with mock.patch.object(RP, "HARNESS", real_harness):
            rc, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply",
                          "--missing-only", "--instructions", "both")
            self.assertEqual(rc, 0, out)
        router = read(os.path.join(self.target, "AGENTS.md"))
        invocation = re.search(r"Run `(AE_REPO=.*? bootstrap)`", router).group(1)
        cmd = invocation.replace("<workspace>", "research/ws-a")
        rc = subprocess.run(["bash", "-c", cmd], cwd=self.tmp.name, capture_output=True, text=True)
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertIn("condition:  FIRST-RUN-INTERRUPTED", rc.stdout)
        words = shlex.split(cmd)
        self.assertEqual(os.path.realpath(words[0].split("=", 1)[1]), os.path.realpath(self.target))
        self.assertIn("every fresh harness command", router)
        self.assertIn("every fresh harness command", read(os.path.join(self.target, "CLAUDE.md")))
        next_cmd = cmd[: -len(" bootstrap")] + " paths"
        result = subprocess.run(["bash", "-c", next_cmd], cwd=self.tmp.name, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(os.path.realpath(self.ws), result.stdout)

    def test_agents_installer_ignores_inherited_git_repository_selectors(self):
        other = os.path.join(self.tmp.name, "other-repo")
        for repo in (self.target, other):
            subprocess.run(["git", "init", "-q", repo], check=True)
        other_git = os.path.join(other, ".git")
        exclude = os.path.join(other_git, "info", "exclude")
        before = read(exclude, "rb")
        with mock.patch.dict(os.environ, GIT_DIR=other_git, GIT_WORK_TREE=self.target, GIT_COMMON_DIR=other_git):
            rc, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply",
                          "--missing-only", "--instructions=agents")
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.target, "AGENTS.md")))
        self.assertEqual(read(exclude, "rb"), before)

    def test_nested_host_does_not_modify_outer_exclude(self):
        subprocess.run(["git", "init", "-q", self.target], check=True)
        nested = os.path.join(self.target, "nested")
        os.mkdir(nested)
        exclude = os.path.join(self.target, ".git/info/exclude")
        before = read(exclude, "rb")
        rc, out = run("--target", nested, "--workspace", "research/a", "--apply",
                      "--missing-only", "--instructions=agents")
        self.assertEqual(rc, 2, out)
        self.assertIn("host Git root", out)
        self.assertEqual(read(exclude, "rb"), before)
        self.assertFalse(os.path.exists(os.path.join(nested, "research")))

    def test_symlinked_git_exclude_is_refused(self):
        subprocess.run(["git", "init", "-q", self.target], check=True)
        exc = os.path.join(self.target, ".git/info/exclude")
        other = os.path.join(self.tmp.name, "other-exclude")
        with open(other, "w") as f:
            f.write("existing\n")
        os.unlink(exc)
        os.symlink(other, exc)
        rc, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply",
                      "--missing-only", "--instructions=agents")
        self.assertEqual(rc, 2, out)
        self.assertEqual(read(other), "existing\n")
        self.assertFalse(os.path.exists(self.ws))

    def test_dry_run_writes_nothing(self):
        before = snapshot(self.tmp.name)
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertEqual(snapshot(self.tmp.name), before)
        self.assertFalse(os.path.exists(self.ws))

    def test_init_creates_everything_then_is_idempotent(self):
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        for rel in DOCS:
            self.assertTrue(os.path.isfile(self.ws_path(rel)), rel)
        for d in RP.WORKSPACE_DIRS:
            self.assertTrue(os.path.isdir(self.ws_path(d)), d)
        self.assertTrue(os.path.isfile(self.ws_path("project/config.sh")))
        self.assertTrue(os.path.isfile(self.ws_path(".ae-workspace")))
        claude = read(os.path.join(self.target, "CLAUDE.md"))
        self.assertIn("agent.md", claude)
        snap = snapshot(self.tmp.name)
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")          # full reset, nothing differs
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.tmp.name), snap)              # byte-identical: no-op
        self.assertFalse(os.path.exists(self.ws_path(".reset-backups")))

    def test_reset_backs_up_and_restores(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        edited = b"# STATE\nproject-specific content\n"
        with open(self.ws_path("logs/STATE.md"), "wb") as f:
            f.write(edited)
        code, out = run("--target", self.target, "--workspace", "research/ws-a")                      # dry run reports, does not write
        self.assertEqual(code, 0, out)
        self.assertIn("reset", out)
        self.assertEqual(read(self.ws_path("logs/STATE.md"), "rb"), edited)
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")
        self.assertEqual(code, 0, out)
        tpl = read(os.path.join(RP.TEMPLATES, "logs/STATE.md"), "rb")
        self.assertEqual(read(self.ws_path("logs/STATE.md"), "rb"), tpl)
        backups = os.listdir(self.ws_path(".reset-backups"))
        self.assertEqual(len(backups), 1)
        bak = os.path.join(self.ws_path(".reset-backups"), backups[0], "logs/STATE.md")
        self.assertEqual(read(bak, "rb"), edited)
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")          # repeat: nothing left to do
        self.assertEqual(code, 0, out)
        self.assertEqual(len(os.listdir(self.ws_path(".reset-backups"))), 1)

    def test_missing_only_never_overwrites(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        with open(self.ws_path("project/PROJECT.md"), "w") as f:
            f.write("mine\n")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.ws_path("project/PROJECT.md")), "mine\n")

    def test_protected_paths_and_config_untouched(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        keep = {
            "logs/LEDGER.jsonl": '{"expid":"x","jobid":"1"}\n',
            "artifacts/results/x/summary.json": "{}\n",
            "artifacts/exp/x.sh": "#!/bin/bash\n",
            "artifacts/inv/x/brief.md": "brief\n",
            "artifacts/figures/f.svg": "<svg/>\n",
            "logs/2026-01.md": "log\n",
            "handover/2026-12-18T1200Z-x.md": "handover\n",
            "reports/extra.md": "extra\n",
            "project/specs/spec.md": "spec\n",
            "project/config.sh": 'AE_HOST="mine"\n',
            ".gitignore": "mine\n",
            ".ae-workspace": "layout=1\n",
        }
        for rel, text in keep.items():
            os.makedirs(os.path.dirname(self.ws_path(rel)), exist_ok=True)
            with open(self.ws_path(rel), "w") as f:
                f.write(text)
        for rel in DOCS:
            with open(self.ws_path(rel), "a") as f:
                f.write("\nedited\n")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")
        self.assertEqual(code, 0, out)
        for rel, text in keep.items():
            self.assertEqual(read(self.ws_path(rel)), text, rel)

    def test_existing_claude_md_is_kept(self):
        with open(os.path.join(self.target, "CLAUDE.md"), "w") as f:
            f.write("# my own instructions\n")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertEqual(read(os.path.join(self.target, "CLAUDE.md")), "# my own instructions\n")
        self.assertIn("agent.md", out)                                # tells you the line to add

    def test_refuses_symlink(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        outside = os.path.join(self.tmp.name, "outside.md")
        with open(outside, "w") as f:
            f.write("do not touch\n")
        os.remove(self.ws_path("logs/STATE.md"))
        os.symlink(outside, self.ws_path("logs/STATE.md"))
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")
        self.assertEqual(code, 2, out)
        self.assertEqual(read(outside), "do not touch\n")

    def test_missing_target(self):
        code, out = run("--target", os.path.join(self.tmp.name, "nope"), "--workspace", "research/ws-a")
        self.assertEqual(code, 2, out)

    def test_dirty_git_repo_untouched(self):
        def git(*a):
            return subprocess.run(["git", "-C", self.target, *a], capture_output=True, text=True, check=True).stdout
        git("init", "-q")
        git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init")
        with open(os.path.join(self.target, "code.py"), "w") as f:
            f.write("print(1)\n")                                     # dirty, untracked
        head = git("rev-parse", "HEAD")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertEqual(git("rev-parse", "HEAD"), head)
        self.assertEqual(read(os.path.join(self.target, "code.py")), "print(1)\n")

    # --- research workspace rules -------------------------------------------------------------
    def test_layout_comes_from_lib_workspace_sh(self):
        self.assertEqual(RP.LAYOUT["LEDGER"], "logs/LEDGER.jsonl")
        self.assertEqual(RP.LAYOUT["REPORT"], "reports/report.md")
        self.assertIn(RP.LAYOUT["REPORT"], DOCS)
        for rel in DOCS:                       # every template sits at a layout directory
            self.assertTrue(any(rel.startswith(d + "/") for d in RP.WORKSPACE_DIRS), rel)

    def test_workspace_is_required(self):
        with self.assertRaises(SystemExit):
            run("--target", self.target)

    def test_refuses_workspace_in_or_around_the_harness_or_at_the_root(self):
        # dry runs: even if a guard regressed, nothing is written into the real repositories
        cases = [os.path.join(RP.HARNESS, "research", "x"), RP.HARNESS, os.path.dirname(RP.HARNESS), "."]
        if os.path.exists(RP.HARNESS.swapcase()) and os.path.samefile(RP.HARNESS, RP.HARNESS.swapcase()):
            cases.append(os.path.join(RP.HARNESS.swapcase(), "research", "x"))   # case-insensitive FS
        for ws in cases:
            code, out = run("--target", self.target, "--workspace", ws)
            self.assertEqual(code, 2, (ws, out))
        self.assertFalse(os.path.exists(os.path.join(self.target, "project")))

    def test_refuses_outside_target_under_git_and_non_directories(self):
        os.makedirs(os.path.join(self.target, ".git"))
        with open(os.path.join(self.target, "main.py"), "w") as f:
            f.write("code\n")
        for ws in (os.path.join(self.tmp.name, "elsewhere"), ".git/ws", "main.py", "research/../../x"):
            code, out = run("--target", self.target, "--workspace", ws, "--apply", "--missing-only")
            self.assertEqual(code, 2, (ws, out))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "elsewhere")))
        self.assertFalse(os.path.exists(os.path.join(self.target, ".git", "ws")))

    def test_refuses_to_adopt_a_code_directory(self):
        src = os.path.join(self.target, "src")
        os.makedirs(src)
        with open(os.path.join(src, "model.py"), "w") as f:
            f.write("code\n")
        code, out = run("--target", self.target, "--workspace", "src", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("never adopts", out)
        self.assertEqual(os.listdir(src), ["model.py"])

    def test_relative_workspace_is_relative_to_target_not_cwd(self):
        elsewhere = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(elsewhere)
        old = os.getcwd()
        try:
            os.chdir(elsewhere)
            code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        finally:
            os.chdir(old)
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(self.ws_path(".ae-workspace")))
        self.assertEqual(os.listdir(elsewhere), [])

    def test_config_is_rendered_per_workspace(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        run("--target", self.target, "--workspace", "research/ws-b", "--apply", "--missing-only")
        a = RP.config_values(self.ws_path("project/config.sh"))
        b = RP.config_values(os.path.join(self.target, "research", "ws-b", "project", "config.sh"))
        self.assertNotIn("{{", read(self.ws_path("project/config.sh")))
        self.assertRegex(a["AE_REMOTE_ROOT"], r"^\$HOME/ae/proj-ws-a-[0-9a-f]{6}$")
        self.assertRegex(b["AE_REMOTE_ROOT"], r"^\$HOME/ae/proj-ws-b-[0-9a-f]{6}$")
        self.assertEqual(a["AE_INV_PREFIX"], "inv-ws-a")
        wid = a["AE_REMOTE_ROOT"].rsplit("/", 1)[1]
        self.assertEqual(a["AE_DBG_CPU_NAME"], "ae-dbg-cpu-" + wid)
        self.assertEqual(a["AE_DBG_NAME"], "ae-dbg-" + wid)
        for k in RP.UNIQUE_KEYS:
            self.assertNotEqual(a[k], b[k], k)

    def test_same_basename_in_different_folders_gets_different_ids(self):
        for ws in ("research/2026/exp1", "research/2027/exp1"):
            code, out = run("--target", self.target, "--workspace", ws, "--apply", "--no-claude-md", "--missing-only")
            self.assertEqual(code, 0, out)
        a = RP.config_values(os.path.join(self.target, "research/2026/exp1/project/config.sh"))
        b = RP.config_values(os.path.join(self.target, "research/2027/exp1/project/config.sh"))
        for k in RP.UNIQUE_KEYS:
            self.assertNotEqual(a[k], b[k], k)
        self.assertEqual(a["AE_INV_PREFIX"], "inv-2026-exp1")

    def test_collision_with_another_workspace_is_refused(self):
        code, out = run("--target", self.target, "--workspace", "research/a-b", "--apply", "--no-claude-md", "--missing-only")
        self.assertEqual(code, 0, out)
        # research/a/b and research/a-b both get the name a-b: the tinker prefix would collide
        code, out = run("--target", self.target, "--workspace", "research/a/b", "--apply",
                        "--missing-only", "--no-claude-md")              # other workspaces are found
        self.assertEqual(code, 2, out)
        self.assertIn("AE_INV_PREFIX=inv-a-b is already used by the workspace", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "research", "a")))   # nothing written

    def test_lossy_names_get_a_hashed_prefix(self):
        for ws in ("research/exp 1", "research/exp-1", "research/αβ", "research/实验", "research/foo.lock"):
            code, out = run("--target", self.target, "--workspace", ws, "--apply", "--missing-only", "--no-claude-md")
            self.assertEqual(code, 0, (ws, out))
        prefixes = [RP.config_values(os.path.join(self.target, ws, "project/config.sh"))["AE_INV_PREFIX"]
                    for ws in ("research/exp 1", "research/exp-1", "research/αβ", "research/实验", "research/foo.lock")]
        self.assertEqual(len(set(prefixes)), 5, prefixes)
        self.assertEqual(prefixes[1], "inv-exp-1")
        for pfx in prefixes:
            self.assertRegex(pfx, r"^inv-[A-Za-z0-9_-]+$")             # no dots: never ends in .lock

    def test_nesting_refused_and_nothing_written(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        for ws in ("research/ws-a/artifacts/inner", "research"):
            code, out = run("--target", self.target, "--workspace", ws, "--apply", "--missing-only")
            self.assertEqual(code, 2, (ws, out))
            self.assertTrue("never nest" in out or "never adopts" in out, out)
            if "never nest" in out:                      # refused by the plan (not before it)
                self.assertIn("REFUSED (nothing written)", out)
            # a refusal lists only its reasons, never the writes it did not make
            self.assertFalse(re.search(r"^\s+(create|mkdir|reset)\s", out, re.M), out)
        self.assertFalse(os.path.exists(self.ws_path("artifacts/inner")))
        self.assertFalse(os.path.exists(os.path.join(self.target, "research", ".ae-workspace")))

    def test_protected_paths_are_never_written(self):
        for rel in ("logs/LEDGER.jsonl", "artifacts/results/x.json", "handover/h.md", ".git/config"):
            self.assertTrue(RP.protected(rel), rel)
        for rel in ("logs/STATE.md", "reports/report.md", "project/PROJECT.md"):
            self.assertFalse(RP.protected(rel), rel)

    def test_symlinked_host_claude_md_refused(self):
        outside = os.path.join(self.tmp.name, "elsewhere.md")
        with open(outside, "w") as f:
            f.write("keep\n")
        os.symlink(outside, os.path.join(self.target, "CLAUDE.md"))
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 2, out)
        self.assertEqual(read(outside), "keep\n")
        self.assertFalse(os.path.exists(self.ws))                         # all or nothing

    def test_special_characters_refused(self):
        for ws in ('research/q"ws', "research/a*b", "research/a[1]", "research/back\\slash", "research/tab\tname"):
            code, out = run("--target", self.target, "--workspace", ws, "--apply", "--missing-only")
            self.assertEqual(code, 2, (ws, out))
            self.assertIn("may not contain", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "research")))

    def test_skeleton_with_an_extra_empty_folder_is_accepted(self):
        os.makedirs(self.ws_path("notes/drafts"))                              # folders only, any names
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)

    def test_skeleton_with_top_level_ds_store_is_accepted(self):
        os.makedirs(self.ws_path("logs"))
        open(self.ws_path(".DS_Store"), "w").close()
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)

    def test_skeleton_with_a_symlinked_folder_is_refused(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        os.makedirs(self.ws)
        os.symlink(outside, self.ws_path("artifacts"))
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 2, out)
        self.assertEqual(os.listdir(outside), [])                      # nothing written through the link

    def test_skeleton_with_a_symlinked_file_is_refused(self):
        outside = os.path.join(self.tmp.name, "secret.txt")
        with open(outside, "w") as f:
            f.write("not research\n")
        os.makedirs(self.ws_path("logs"))
        os.symlink(outside, self.ws_path("logs/.gitkeep"))               # even under an allowed name
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 2, out)
        self.assertFalse(os.path.exists(self.ws_path(".ae-workspace")))

    def test_skeleton_with_nested_ds_store_is_accepted(self):
        os.makedirs(self.ws_path("project"))
        open(self.ws_path("project/.DS_Store"), "w").close()                  # Finder does this
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)

    def test_skeleton_with_gitkeep_is_accepted(self):
        os.makedirs(self.ws_path("logs"))
        for f in (".gitkeep", "logs/.gitkeep"):
            open(self.ws_path(f), "w").close()
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(self.ws_path(".ae-workspace")))

    def test_full_reset_needs_an_existing_workspace(self):
        code, out = run("--target", self.target, "--workspace", "research/typo", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("no workspace at", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "research")))

    def test_case_variant_path_uses_the_on_disk_case(self):
        os.makedirs(os.path.join(self.target, "research"))
        upper = os.path.join(self.target, "RESEARCH")
        if not os.path.exists(upper):
            self.skipTest("case-sensitive filesystem")
        code, out = run("--target", self.target, "--workspace", "RESEARCH/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertEqual(RP.config_values(self.ws_path("project/config.sh"))["AE_INV_PREFIX"], "inv-ws-a")
        self.assertIn(os.path.join("research", "ws-a"), out)

    def test_gitignore_comes_from_the_layout(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertIn("/" + RP.LAYOUT["WATERMARK"] + "\n", read(self.ws_path(".gitignore")))

    def test_slug_is_safe(self):
        self.assertEqual(RP.slug("01 Dec/18..2026!"), "01-Dec-18.2026")
        self.assertEqual(RP.slug("..."), "workspace")

    def test_gitkeep_only_in_empty_directories(self):
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        os.remove(self.ws_path("artifacts/exp/.gitkeep"))
        with open(self.ws_path("artifacts/exp/x.sh"), "w") as f:
            f.write("#!/bin/bash\n")
        run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertFalse(os.path.exists(self.ws_path("artifacts/exp/.gitkeep")))   # not empty: none added
        for d in ("artifacts/inv", "artifacts/results", "handover"):
            self.assertTrue(os.path.isfile(self.ws_path(d + "/.gitkeep")), d)

    def test_never_adopts_a_directory_with_files_at_any_depth(self):
        os.makedirs(self.ws_path("project"))
        with open(self.ws_path("project/model.py"), "w") as f:       # looks like a workspace on top
            f.write("code\n")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 2, out)
        self.assertIn("project/model.py", out)
        self.assertFalse(os.path.exists(self.ws_path(".ae-workspace")))

    def test_existing_empty_skeleton_is_completed(self):
        for d in ("artifacts", "handover", "logs", "project", "reports"):     # the owner's empty dirs
            os.makedirs(self.ws_path(d))
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply", "--missing-only")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(self.ws_path("reports/report.md")))
        self.assertTrue(os.path.isfile(self.ws_path("logs/STATE.md")))

    def test_refuses_legacy_workspace(self):
        os.makedirs(self.ws_path("state"))
        with open(self.ws_path("state/STATE.md"), "w") as f:
            f.write("# STATE\n")
        code, out = run("--target", self.target, "--workspace", "research/ws-a", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("migrate", out)
        self.assertFalse(os.path.exists(self.ws_path(".ae-workspace")))


if __name__ == "__main__":
    from test_vpn_login import LoginTests
    unittest.main(verbosity=2)
