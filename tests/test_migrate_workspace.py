#!/usr/bin/env python3
"""Offline tests for scripts/migrate_workspace.py (stdlib only): python3 tests/test_migrate_workspace.py"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True   # importing scripts/ must not write __pycache__ into the harness

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
import migrate_workspace as MW  # noqa: E402
import reset_project as RP  # noqa: E402

LEGACY = {
    "config.sh": 'AE_REMOTE_ROOT=\'$HOME/ae\'\nAE_BRANCH="main"\n',
    "PROJECT.md": "# PROJECT legacy\n",
    "cluster/CARD.md": "# card\n",
    "context/notes.md": "notes\n",
    "state/STATE.md": "# STATE legacy\n",
    "state/CHECKLIST.md": "# CHECKLIST legacy\n",
    "state/FINDINGS.md": "- results=slurm-agentic-engineering/results/e1/\n",
    "state/LEDGER.jsonl": '{"expid":"e1","jobid":"42","sha":"abc","expsha":"def"}\n',
    "log/2026-11.md": "reasoning\n",
    "exp/e1.sh": "#EXP gpus=0\n",
    "inv/t1/brief.md": "brief\n",
    "results/e1/summary.json": "{}\n",
    "results/e1/.harvested": "2026-11-01T00:00:00Z\nabc1234-def\njob=42\n",
    "reports/final.md": "report\n",
    ".ae-watch-wm": "C:ae-e1:42\n",
    "stray.txt": "not part of the layout\n",
}
EXPECT = {
    "config.sh": "project/config.sh", "PROJECT.md": "project/PROJECT.md",
    "cluster/CARD.md": "project/cluster/CARD.md", "context/notes.md": "project/context/notes.md",
    "state/STATE.md": "logs/STATE.md", "state/CHECKLIST.md": "logs/CHECKLIST.md",
    "state/FINDINGS.md": "logs/FINDINGS.md", "state/LEDGER.jsonl": "logs/LEDGER.jsonl",
    "log/2026-11.md": "logs/2026-11.md", "exp/e1.sh": "artifacts/exp/e1.sh",
    "inv/t1/brief.md": "artifacts/inv/t1/brief.md", "results/e1/summary.json": "artifacts/results/e1/summary.json",
    "results/e1/.harvested": "artifacts/results/e1/.harvested", "reports/final.md": "reports/final.md",
    ".ae-watch-wm": "logs/.ae-watch-wm",
}


def read(p):
    with open(p) as f:
        return f.read()


def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = (read(p), os.stat(p).st_mtime)
    return out


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = MW.main(list(args))
    return code, buf.getvalue()


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = os.path.realpath(os.path.join(self.tmp.name, "proj"))
        self.old = os.path.join(self.target, "old-harness")
        for rel, text in LEGACY.items():
            p = os.path.join(self.old, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        self.ws = os.path.join(self.target, "research", "ws-m")

    def tearDown(self):
        self.tmp.cleanup()

    def migrate(self, *extra):
        return run("--target", self.target, "--from", "old-harness", "--to", "research/ws-m", *extra)

    def test_dry_run_writes_nothing(self):
        code, out = self.migrate()
        self.assertEqual(code, 0, out)
        self.assertIn("DRY RUN", out)
        self.assertFalse(os.path.exists(self.ws))

    def test_copies_everything_and_never_touches_the_source(self):
        before = snapshot(self.old)
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        for old, new in EXPECT.items():
            self.assertEqual(read(os.path.join(self.ws, new)), LEGACY[old], new)
        self.assertTrue(os.path.isfile(os.path.join(self.ws, ".ae-workspace")))
        self.assertIn("not migrated     stray.txt", out)
        self.assertFalse(os.path.exists(os.path.join(self.ws, "stray.txt")))
        self.assertEqual(snapshot(self.old), before)               # source unchanged, mtimes too

    def test_second_run_is_a_noop(self):
        self.migrate("--apply")
        snap = snapshot(self.ws)
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.ws), snap)

    def test_after_ae_init_templates_are_replaced_but_edits_refused(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = RP.main(["--target", self.target, "--workspace", "research/ws-m", "--apply",
                            "--missing-only", "--no-claude-md"])
        self.assertEqual(code, 0)
        code, out = self.migrate("--apply")                        # pristine templates: replaced
        self.assertEqual(code, 0, out)
        self.assertEqual(read(os.path.join(self.ws, "logs/STATE.md")), LEGACY["state/STATE.md"])
        self.assertEqual(read(os.path.join(self.ws, "project/config.sh")), LEGACY["config.sh"])
        self.assertTrue(os.path.isfile(os.path.join(self.ws, "reports/report.md")))   # init's doc kept

    def test_conflict_refuses_and_writes_nothing(self):
        with contextlib.redirect_stdout(io.StringIO()):
            RP.main(["--target", self.target, "--workspace", "research/ws-m", "--apply", "--missing-only", "--no-claude-md"])
        with open(os.path.join(self.ws, "logs/STATE.md"), "w") as f:
            f.write("edited by the owner\n")
        before = snapshot(self.ws)
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("already exists", out)
        self.assertEqual(snapshot(self.ws), before)
        self.assertFalse(os.path.exists(os.path.join(self.ws, ".ae-migrated")))

    def test_unmarked_destination_with_files_refused(self):
        os.makedirs(os.path.join(self.ws, "logs"))
        with open(os.path.join(self.ws, "logs/STATE.md"), "w") as f:
            f.write("edited by the owner\n")
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertFalse(os.path.exists(os.path.join(self.ws, ".ae-workspace")))

    def test_unmarked_destination_with_code_refused(self):
        os.makedirs(os.path.join(self.ws, "src"))
        with open(os.path.join(self.ws, "src", "main.py"), "w") as f:
            f.write("print('code')\n")
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("src/main.py is in the destination but not part of this migration", out)
        self.assertFalse(os.path.exists(os.path.join(self.ws, ".ae-workspace")))
        self.assertEqual(read(os.path.join(self.ws, "src", "main.py")), "print('code')\n")

    def test_migration_record_written_once(self):
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        rec = read(os.path.join(self.ws, ".ae-migrated"))
        self.assertIn("from=old-harness\n", rec)                       # relative to the host repository
        self.migrate("--apply")
        self.assertEqual(read(os.path.join(self.ws, ".ae-migrated")), rec)      # create-only

    def test_crash_during_copy_rolls_back(self):
        real = MW.shutil.copy2
        calls = []

        def failing(src, dst, *a, **k):
            calls.append(dst)
            if len(calls) == 4:
                raise OSError("disk full")
            return real(src, dst, *a, **k)
        MW.shutil.copy2 = failing
        try:
            code, out = self.migrate("--apply")
        finally:
            MW.shutil.copy2 = real
        self.assertEqual(code, 2, out)
        self.assertIn("copy failed", out)
        self.assertFalse(any(fs for _, _, fs in os.walk(self.ws)))          # nothing left behind
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)

    def test_interrupt_during_copy_rolls_back_and_reruns(self):
        real = MW.shutil.copy2
        calls = []

        def interrupted(src, dst, *a, **k):
            calls.append(dst)
            if len(calls) == 3:
                raise KeyboardInterrupt
            return real(src, dst, *a, **k)
        MW.shutil.copy2 = interrupted
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.migrate("--apply")
        finally:
            MW.shutil.copy2 = real
        self.assertFalse(any(fs for _, _, fs in os.walk(self.ws)))
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)

    def test_interrupt_after_a_partial_temporary_copy_leaves_nothing(self):
        real = MW.shutil.copy2
        calls = []

        def partial(src, dst, *a, **k):
            calls.append(dst)
            if len(calls) == 2:
                with open(dst, "w") as f:
                    f.write("part")                                      # half a temporary copy
                raise KeyboardInterrupt
            return real(src, dst, *a, **k)
        MW.shutil.copy2 = partial
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.migrate("--apply")
        finally:
            MW.shutil.copy2 = real
        self.assertFalse(any(fs for _, _, fs in os.walk(self.ws)))

    def test_symlinked_legacy_entry_refused(self):
        outside = os.path.join(self.tmp.name, "outside-exp")
        os.makedirs(outside)
        shutil.rmtree(os.path.join(self.old, "exp"))
        os.symlink(outside, os.path.join(self.old, "exp"))
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)

    def test_project_config_is_not_a_legacy_workspace(self):
        proj = os.path.join(self.target, "proj-like")
        os.makedirs(os.path.join(proj, "state"))
        with open(os.path.join(proj, "config.sh"), "w") as f:
            f.write("PORT=8080\n")
        with open(os.path.join(proj, "state", "notes.md"), "w") as f:
            f.write("notes\n")
        code, out = run("--target", self.target, "--from", "proj-like", "--to", "research/x")
        self.assertEqual(code, 2, out)
        self.assertIn("holds no legacy workspace", out)

    def test_rerun_after_power_loss_accepts_identical_leftovers(self):
        for old, new in (("state/STATE.md", "logs/STATE.md"), ("config.sh", "project/config.sh")):
            dst = os.path.join(self.ws, new)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(self.old, old), dst)          # copied, then the power went out
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.isfile(os.path.join(self.ws, ".ae-workspace")))

    def test_rerun_removes_a_temporary_copy_left_by_a_kill(self):
        tmp = os.path.join(self.ws, "logs", "STATE.md.ae-migrate.tmp")
        os.makedirs(os.path.dirname(tmp))
        with open(tmp, "w") as f:
            f.write("half")                                                # killed mid-copy
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(tmp))

    def test_stale_temporary_copy_removed_even_when_nothing_is_copied(self):
        dst = os.path.join(self.ws, "logs", "STATE.md")
        os.makedirs(os.path.dirname(dst))
        shutil.copy2(os.path.join(self.old, "state/STATE.md"), dst)       # already copied ("same")
        with open(dst + ".ae-migrate.tmp", "w") as f:
            f.write("half")
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(dst + ".ae-migrate.tmp"))

    def test_destination_skeleton_with_ds_store_is_accepted(self):
        os.makedirs(os.path.join(self.ws, "logs"))
        for f in (".DS_Store", "logs/.DS_Store"):
            open(os.path.join(self.ws, f), "w").close()
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)

    def test_versioned_legacy_home_is_migrated_in_full(self):
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", self.old]
        subprocess.run(["git", "init", "-q", g[-1]], check=True)
        subprocess.run(g + ["add", "-A"], check=True)
        subprocess.run(g + ["commit", "-q", "-m", "legacy home under version control"], check=True)
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        for old, new in EXPECT.items():
            self.assertEqual(read(os.path.join(self.ws, new)), LEGACY[old], new)

    def test_host_root_keeps_tracked_project_dirs_but_migrates_tracked_ae_state(self):
        root = os.path.join(self.tmp.name, "hostroot")
        os.makedirs(os.path.join(root, "state"))
        os.makedirs(os.path.join(root, "results"))
        with open(os.path.join(root, "config.sh"), "w") as f:
            f.write("AE_REMOTE_REPO='x'\n")
        with open(os.path.join(root, "state", "LEDGER.jsonl"), "w") as f:
            f.write('{"expid":"e","jobid":"1"}\n')
        with open(os.path.join(root, "results", "table.csv"), "w") as f:
            f.write("a,b\n")
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", root]
        subprocess.run(["git", "init", "-q", g[-1]], check=True)
        subprocess.run(g + ["add", "-A"], check=True)                 # all tracked, ae state too
        subprocess.run(g + ["commit", "-q", "-m", "c"], check=True)
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertTrue(os.path.isfile(os.path.join(ws, "project", "config.sh")))
        self.assertTrue(os.path.isfile(os.path.join(ws, "logs", "LEDGER.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(ws, "artifacts", "results", "table.csv")))
        self.assertIn("results   (no ae files in it: project content", out)

    def _host_root(self, files):
        root = os.path.join(self.tmp.name, "hostroot2")
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
            with open(os.path.join(root, rel), "w") as f:
                f.write(text)
        g = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-C", root]
        subprocess.run(["git", "init", "-q", root], check=True)
        subprocess.run(g + ["add", "-A"], check=True)
        subprocess.run(g + ["commit", "-q", "-m", "c"], check=True)
        return root

    def test_host_root_versioned_home_migrates_ae_files_by_signature(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/LEDGER.jsonl": '{"expid":"e1","jobid":"1"}\n',
            "exp/e1.sh": "#!/usr/bin/env bash\n#EXP gpus=1\n",
            "results/e1/.harvested": "job=1\n",
            "cluster/CARD.md": "# card\n",
            "PROJECT.md": "# PROJECT — x\n",
            "log/2026-11.md": "notes\n",
            "inv/t1/brief.md": "brief\n",
            "state/.DS_Store": "finder", "log/.DS_Store": "finder",
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        for rel in ("artifacts/exp/e1.sh", "artifacts/results/e1/.harvested", "project/cluster/CARD.md",
                    "project/PROJECT.md", "logs/2026-11.md", "artifacts/inv/t1/brief.md"):
            self.assertTrue(os.path.isfile(os.path.join(ws, rel)), rel)
        self.assertNotIn("WARNING", out)
        self.assertFalse(os.path.exists(os.path.join(ws, "logs", ".DS_Store")))   # Finder files skipped
        with open(os.path.join(ws, ".ae-migrated")) as f:
            self.assertIn("entries=PROJECT.md cluster config.sh exp/e1.sh inv/t1 log/2026-11.md results/e1 state", f.read())

    def test_host_root_log_keeps_project_files(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n", "state/STATE.md": "# state\n",
            "log/2026-11.md": "notes\n", "log/notes.txt": "project log\n",
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertTrue(os.path.isfile(os.path.join(ws, "logs", "2026-11.md")))
        self.assertFalse(os.path.exists(os.path.join(ws, "logs", "notes.txt")))
        self.assertIn("log/notes.txt   (no ae files in it", out)

    def test_host_root_mixed_results_keep_project_files(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/STATE.md": "# state\n",
            "results/e1/.harvested": "job=1\n", "results/e1/metrics.json": "{}\n",
            "results/paper/fig.png": "png",                     # the project's own results
            "exp/e1.sh": "#EXP gpus=1\n", "exp/build.sh": "make\n",   # a project script
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertTrue(os.path.isfile(os.path.join(ws, "artifacts", "results", "e1", "metrics.json")))
        self.assertFalse(os.path.exists(os.path.join(ws, "artifacts", "results", "paper")))
        self.assertFalse(os.path.exists(os.path.join(ws, "artifacts", "exp", "build.sh")))
        self.assertIn("results/paper   (no ae files in it", out)
        step4 = out.split("4. only then", 1)[1].splitlines()[0]
        self.assertIn("results/e1", step4)
        self.assertNotIn("results/paper", step4)
        self.assertNotIn("exp/build.sh", step4)

    def test_host_root_leaves_project_dirs_without_ae_files(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/LEDGER.jsonl": '{"expid":"e1","jobid":"1"}\n',
            "results/run7/model.txt": "project result\n",          # no .harvested
        })
        os.makedirs(os.path.join(root, "log"))
        with open(os.path.join(root, "log", "server.log"), "w") as f:  # untracked, no monthly log
            f.write("x\n")
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertFalse(os.path.exists(os.path.join(ws, "artifacts", "results", "run7")))
        self.assertFalse(os.path.exists(os.path.join(ws, "logs", "server.log")))
        step4 = out.split("4. only then", 1)[1].splitlines()[0]
        self.assertNotIn("results", step4)
        self.assertNotIn("log ", step4 + " ")

    def test_host_root_project_md_needs_the_template_heading(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/LEDGER.jsonl": '{"expid":"e1","jobid":"1"}\n',
            "PROJECT.md": "# Acme project\n",                       # the project's own file
            ".ae-watch-wm": "wm\n",
            ".reset-backups/20260101T000000Z/logs/STATE.md": "old\n",
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertIn("PROJECT.md   (no ae files in it", out)
        self.assertFalse(os.path.isfile(os.path.join(ws, "project", "PROJECT.md")))
        self.assertTrue(os.path.isfile(os.path.join(ws, "logs", ".ae-watch-wm")))      # ae-only names
        self.assertTrue(os.path.isfile(os.path.join(ws, ".reset-backups", "20260101T000000Z", "logs", "STATE.md")))
        with open(os.path.join(ws, ".ae-migrated")) as f:
            entries = [l for l in f.read().splitlines() if l.startswith("entries=")][0]
        self.assertNotIn("PROJECT.md", entries)
        self.assertIn(".ae-watch-wm", entries)
        self.assertIn(".reset-backups", entries)

    def test_relative_target_refused(self):
        code, out = run("--target", "relative/dir", "--from", "x", "--to", "research/y")
        self.assertEqual(code, 2, out)
        self.assertIn("must be an absolute path", out)

    def test_host_root_state_without_ae_files_is_not_migrated(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/__init__.py": "",                                 # a project package named state
            "log/2025-01.md": "changelog\n",                         # monthly-looking, but no ae state
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        ws = os.path.join(root, "research", "m")
        self.assertFalse(os.path.exists(os.path.join(ws, "logs", "__init__.py")))
        self.assertFalse(os.path.exists(os.path.join(ws, "logs", "2025-01.md")))

    def test_host_root_warns_when_a_ledger_recipe_stays_behind(self):
        root = self._host_root({
            "config.sh": "AE_REMOTE_REPO='x'\n",
            "state/LEDGER.jsonl": '{"expid":"e1","jobid":"1"}\n',
            "exp/e1.sh": "#!/usr/bin/env bash\necho no ae header\n",     # looks like project code
        })
        code, out = run("--target", root, "--from", ".", "--to", "research/m")
        self.assertEqual(code, 0, out)
        self.assertIn("WARNING", out)
        self.assertIn("e1", out.split("WARNING", 1)[1])

    def test_second_legacy_workspace_with_the_same_defaults_refused(self):
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        other = os.path.join(self.target, "old2")
        shutil.copytree(self.old, other)
        code, out = run("--target", self.target, "--from", "old2", "--to", "research/ws-n", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("is already used by the workspace", out)                 # $HOME/ae and default inv
        self.assertFalse(os.path.exists(os.path.join(self.target, "research", "ws-n", ".ae-workspace")))

    def test_collision_through_a_default_value_refused(self):
        with open(os.path.join(self.old, "config.sh"), "w") as f:      # no AE_INV_PREFIX: default inv
            f.write("AE_REMOTE_ROOT='$HOME/ae-one'\nAE_DBG_NAME=a1\nAE_DBG_CPU_NAME=a2\nAE_DBG_GEN_NAME=a3\n")
        code, out = self.migrate("--apply")
        self.assertEqual(code, 0, out)
        other = os.path.join(self.target, "old2")
        shutil.copytree(self.old, other)
        with open(os.path.join(other, "config.sh"), "w") as f:
            f.write("AE_REMOTE_ROOT='$HOME/ae-two'\nAE_DBG_NAME=b1\nAE_DBG_CPU_NAME=b2\nAE_DBG_GEN_NAME=b3\n")
        code, out = run("--target", self.target, "--from", "old2", "--to", "research/ws-n", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("AE_INV_PREFIX=inv is already used", out)

    def test_no_bytecode_written_into_the_harness(self):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        cache = os.path.join(os.path.dirname(MW.__file__), "__pycache__")
        existed = os.path.exists(cache)
        subprocess.run([sys.executable, MW.__file__, "--target", self.target, "--from", "old-harness",
                        "--to", "research/ws-m"], env=env, capture_output=True)
        if not existed:
            self.assertFalse(os.path.exists(cache))

    def test_two_sources_for_one_destination_refused(self):
        with open(os.path.join(self.old, "log", "STATE.md"), "w") as f:
            f.write("clash\n")
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("two sources map to logs/STATE.md", out)
        self.assertFalse(os.path.exists(self.ws))

    def test_symlink_refused(self):
        os.symlink(os.path.join(self.old, "PROJECT.md"), os.path.join(self.old, "exp", "link.sh"))
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertFalse(os.path.exists(self.ws))

    def test_destination_rules(self):
        # dry runs: a regressed guard cannot write into the real harness
        cases = [".", "old-harness/state/x", "old-harness/results/x", RP.HARNESS + "/research/x",
                 os.path.join(self.tmp.name, "outside")]
        if os.path.exists(os.path.join(self.target, "OLD-HARNESS")):       # case-insensitive filesystem
            cases.append("OLD-HARNESS/STATE/x")
        for to in cases:
            code, out = run("--target", self.target, "--from", "old-harness", "--to", to)
            self.assertEqual(code, 2, (to, out))

    def test_destination_inside_another_workspace_refused(self):
        with contextlib.redirect_stdout(io.StringIO()):
            RP.main(["--target", self.target, "--workspace", "research/ws1", "--apply", "--missing-only", "--no-claude-md"])
        code, out = run("--target", self.target, "--from", "old-harness", "--to", "research/ws1/artifacts/old", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("never nest", out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "research/ws1/artifacts/old")))

    def test_destination_that_contains_the_source_refused(self):
        with contextlib.redirect_stdout(io.StringIO()):
            RP.main(["--target", self.target, "--workspace", "research/y", "--apply", "--missing-only", "--no-claude-md"])
        inner = os.path.join(self.target, "research", "y", "artifacts", "old")
        os.rename(self.old, inner)                       # a legacy directory inside a workspace
        before = snapshot(inner)
        code, out = run("--target", self.target, "--from", "research/y/artifacts/old", "--to", "research/y", "--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("must not contain the source", out)
        self.assertEqual(snapshot(inner), before)

    def test_legacy_home_that_contains_the_destination(self):
        # a legacy AE_HOME at the repository root: research/<name> lies inside it, outside its entries
        legacy_root = os.path.join(self.tmp.name, "proj2")
        os.makedirs(legacy_root)
        for rel, text in LEGACY.items():
            p = os.path.join(legacy_root, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        code, out = run("--target", legacy_root, "--from", ".", "--to", "research/m", "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(read(os.path.join(legacy_root, "research/m/logs/LEDGER.jsonl")), LEGACY["state/LEDGER.jsonl"])
        self.assertNotIn("not migrated     research", out)

    def test_symlinked_destination_folder_refused(self):
        other = os.path.join(self.target, "research", "other", "logs")
        os.makedirs(other)
        os.makedirs(self.ws)
        os.symlink(other, os.path.join(self.ws, "logs"))
        code, out = self.migrate("--apply")
        self.assertEqual(code, 2, out)
        self.assertIn("resolves outside the workspace", out)
        self.assertEqual(os.listdir(other), [])

    def test_failed_copy_restores_replaced_templates(self):
        with contextlib.redirect_stdout(io.StringIO()):
            RP.main(["--target", self.target, "--workspace", "research/ws-m", "--apply", "--missing-only", "--no-claude-md"])
        real = MW.shutil.copy2

        def truncating(src, dst, *a, **k):
            real(src, dst, *a, **k)
            if dst.endswith("LEDGER.jsonl.ae-migrate.tmp"):
                open(dst, "w").close()
        MW.shutil.copy2 = truncating
        try:
            code, out = self.migrate("--apply")
        finally:
            MW.shutil.copy2 = real
        self.assertEqual(code, 2, out)
        tpl = os.path.join(RP.TEMPLATES, "project/PROJECT.md")
        self.assertEqual(read(os.path.join(self.ws, "project/PROJECT.md")), read(tpl))   # template restored
        self.assertTrue(os.path.isfile(os.path.join(self.ws, ".ae-workspace")))           # init's marker kept

    def test_failed_copy_verification_writes_no_marker(self):
        real = MW.shutil.copy2

        def truncating(src, dst, *a, **k):
            real(src, dst, *a, **k)
            if dst.endswith("LEDGER.jsonl.ae-migrate.tmp"):
                with open(dst, "w") as f:
                    f.write("")
        MW.shutil.copy2 = truncating
        try:
            code, out = self.migrate("--apply")
        finally:
            MW.shutil.copy2 = real
        self.assertEqual(code, 2, out)
        self.assertIn("does not match its source", out)
        self.assertFalse(os.path.exists(os.path.join(self.ws, ".ae-workspace")))
        self.assertFalse(any(f.endswith(".ae-migrate.tmp") for _, _, fs in os.walk(self.ws) for f in fs))
        self.assertFalse(any(fs for _, _, fs in os.walk(self.ws)))          # this run's copies removed
        code, out = self.migrate("--apply")                                # so a rerun succeeds
        self.assertEqual(code, 0, out)
        self.assertEqual(read(os.path.join(self.ws, "logs/LEDGER.jsonl")), LEGACY["state/LEDGER.jsonl"])

    def test_source_without_legacy_workspace_refused(self):
        empty = os.path.join(self.target, "empty")
        os.makedirs(empty)
        code, out = run("--target", self.target, "--from", "empty", "--to", "research/ws-m")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
