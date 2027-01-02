#!/usr/bin/env python3
"""Offline tests of personal defaults, saved Grok builds and the ae-grok start command."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib" / "worker"))
sys.path.insert(0, str(ROOT / "scripts"))
import grok_build
import grok_doctor
import provider
import reset_project
import workflow

FAKE_KEY = "xai-planted-fake-key-do-not-leak"
GOOD = ("# mine\nAE_WORKER_PROVIDER=grok\nexport AE_GROK_WORKER_AUTH_FILE='/remote/key'  # path only\n"
        'AE_GROK_WORKER_BIN="auto"\nAE_GROK_WORKER_EFFORT=medium\n')
OLD, NEW = ("1.0.122", "6601fc1d2a9d"), ("2.0.31", "6601fc1d2a9d")
FUTURE = ("9.9.9", "abc123")


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AE_", "GIT_"))}
        self.env.update(HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                              env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def host(self):
        repo = self.root / "host"
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "work")
        (repo / "main.py").write_text("print(1)\n")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "init")
        return repo


class DefaultsTest(Temp):
    def setUp(self):
        super().setUp()
        self.repo = self.host()
        self.file = self.home / ".config/ae/defaults.sh"
        self.file.parent.mkdir(parents=True)

    def write(self, text):
        self.file.write_text(text)
        self.file.chmod(0o600)

    def init(self, name="ws", *args, **env):
        return subprocess.run([str(ROOT / "bin/ae"), "-w", f"research/{name}", "init", "--no-vpn",
                               "--no-claude-md", *args], env={**self.env, "AE_REPO": str(self.repo), **env},
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def config(self, name="ws"):
        return self.repo / f"research/{name}/project/config.sh"

    def plain(self, name="ws"):
        return reset_project.render_config(str(self.repo), str(self.repo / f"research/{name}"))

    def test_new_workspace_gets_the_defaults(self):
        self.write(GOOD)
        done = self.init()
        self.assertEqual(done.returncode, 0, done.stderr)
        text = self.config().read_bytes()
        self.assertTrue(text.startswith(self.plain()))
        self.assertEqual(text[len(self.plain()):].decode(), "\n" + reset_project.DEFAULTS_HEADER + "\n"
                         "AE_WORKER_PROVIDER='grok'\nAE_GROK_WORKER_AUTH_FILE='/remote/key'\n"
                         "AE_GROK_WORKER_BIN='auto'\nAE_GROK_WORKER_EFFORT='medium'\n")
        self.assertIn("defaults:  from", done.stdout)
        self.assertIn("AE_GROK_WORKER_BIN=auto", done.stdout)
        with self.config().open("a") as f:
            f.write("AE_REMOTE_REPO=/r\nAE_BRANCH=work\n")
        paths = subprocess.run([str(ROOT / "bin/ae"), "-w", "research/ws", "paths"], text=True,
                               env={**self.env, "AE_REPO": str(self.repo)}, capture_output=True).stdout
        self.assertIn("(complete)", paths)

    def test_without_a_file_nothing_changes(self):
        done = self.init()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.config().read_bytes(), self.plain())
        self.assertNotIn("defaults:", done.stdout)
        self.write("# only a comment\n\n")
        self.assertEqual(self.init("two").returncode, 0)
        self.assertEqual(self.config("two").read_bytes(), self.plain("two"))

    def test_existing_workspaces_stay_untouched(self):
        self.assertEqual(self.init().returncode, 0)
        self.write(GOOD)
        self.assertEqual(self.init().returncode, 0)
        self.assertEqual(self.config().read_bytes(), self.plain())
        # A config that ae init restores in an existing workspace gets none either.
        self.config().unlink()
        self.assertEqual(self.init().returncode, 0)
        self.assertEqual(self.config().read_bytes(), self.plain())
        self.write("garbage line\n")
        self.assertEqual(self.init().returncode, 0)

    def test_opt_out_and_override(self):
        self.write(GOOD)
        self.assertEqual(self.init("a", "--no-defaults").returncode, 0)
        self.assertEqual(self.config("a").read_bytes(), self.plain("a"))
        self.assertEqual(self.init("b", AE_DEFAULTS_FILE="").returncode, 0)
        self.assertEqual(self.config("b").read_bytes(), self.plain("b"))
        other = self.root / "other.sh"
        other.write_text("AE_WORKER_PROVIDER=codex\n")
        other.chmod(0o600)
        self.assertEqual(self.init("c", AE_DEFAULTS_FILE=str(other)).returncode, 0)
        self.assertIn("AE_WORKER_PROVIDER='codex'", self.config("c").read_text())
        for bad in ("relative.sh", str(self.root / "missing")):
            self.assertNotEqual(self.init("d", AE_DEFAULTS_FILE=bad).returncode, 0)
        self.assertFalse((self.repo / "research/d").exists())

    def test_direct_script_use_ignores_the_file(self):
        self.write(GOOD)
        with patch.dict(os.environ, {"HOME": str(self.home)}), redirect_stdout(io.StringIO()):
            code = reset_project.main(["--target", str(self.repo), "--workspace", "research/ws",
                                       "--apply", "--missing-only", "--no-claude-md"])
        self.assertEqual(code, 0)
        self.assertEqual(self.config().read_bytes(), self.plain())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            reset_project.main(["--target", str(self.repo), "--workspace", "research/ws",
                                "--defaults", str(self.file)])

    def test_bad_settings_are_refused_before_any_write(self):
        marker = self.root / "ran"
        for text in ("AE_HARVEST_MAX_KB=999999", "AE_REMOTE_ROOT=/shared", "AE_AGENT_CMD=claude",
                     "AE_WORKER_PROVIDER=other", "AE_GROK_WORKER_MODEL=grok-5-beta",
                     "AE_GROK_WORKER_EFFORT=max", "AE_GROK_WORKER_AUTH_FILE=relative/key",
                     "AE_GROK_WORKER_AUTH_FILE='$HOME/key'", "AE_WORKER_BIN=auto", "AE_WORKER_BIN=/a/../b",
                     f"AE_WORKER_BIN=$(touch {marker})", f"touch {marker}", f"AE_WORKER_BIN=/a; touch {marker}",
                     "AE_WORKER_BIN=/a\nAE_WORKER_BIN=/b", "AE_WORKER_BIN=", "AE_WORKER_PROVIDER=grok",
                     f"AE_GROK_WORKER_AUTH_FILE={FAKE_KEY}", f"AE_GROK_WORKER_AUTH_FILE=/{FAKE_KEY}",
                     f"# {FAKE_KEY}", f"{FAKE_KEY.replace('-', '_')}=1", "AE_WORKER_BIN=/planted_value$(x)"):
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaises(ValueError) as caught:
                    reset_project.read_defaults(str(self.file))
                self.assertNotIn("planted", str(caught.exception))
        self.write(f"AE_GROK_WORKER_AUTH_FILE={FAKE_KEY}\n")
        done = self.init()
        self.assertEqual(done.returncode, 2)
        self.assertIn("--no-defaults", done.stderr)
        self.assertNotIn(FAKE_KEY, done.stdout + done.stderr)
        self.assertFalse((self.repo / "research/ws").exists())
        self.assertFalse(marker.exists())

    def test_unsafe_files_are_refused(self):
        self.write(GOOD)
        self.file.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "others cannot write"):
            reset_project.read_defaults(str(self.file))
        self.write("#" * (reset_project.DEFAULTS_MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "larger"):
            reset_project.read_defaults(str(self.file))
        self.file.write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            reset_project.read_defaults(str(self.file))
        with self.assertRaisesRegex(ValueError, "regular file"):
            reset_project.read_defaults(str(self.file.parent))
        self.file.unlink()
        self.file.symlink_to(self.root / "gone")
        with self.assertRaisesRegex(ValueError, "broken link"):
            reset_project.read_defaults(str(self.file))

    def test_choices_match_the_worker(self):
        self.assertEqual(set(reset_project.DEFAULT_CHOICES["AE_GROK_WORKER_MODEL"]), set(provider.GROK_CONTEXT))
        self.assertEqual(reset_project.DEFAULT_CHOICES["AE_GROK_WORKER_EFFORT"], provider.GROK_EFFORTS)
        self.assertIn("codex|claude|grok", (ROOT / "bin/ae").read_text())
        self.assertIn(reset_project.DEFAULTS_HEADER.split(" (")[0].lstrip("# -"),
                      (ROOT / "procedures/first-run.md").read_text())


def fake(path, build):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.chmod(0o700)
    path.write_text(f"grok {build[0]} ({build[1]}) [stable]\n")
    path.chmod(0o700)
    return path


def probe(path):
    return provider.grok_build(Path(path).read_bytes())


def boxed(_provider, _grok, binary, _command):
    return Mock(returncode=0, stdout=Path(binary).read_bytes() if binary else b"")


class BuildTest(Temp):
    def setUp(self):
        super().setUp()
        self.path = self.root / "path"
        self.path.mkdir()
        patcher = patch.dict(os.environ, {"HOME": str(self.home), "PATH": str(self.path)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = self.home / ".local/share/ae/grok-builds"

    def test_first_find_is_saved_and_survives_an_update(self):
        real = fake(self.home / ".grok/downloads/grok-linux", OLD)
        (self.path / "grok").symlink_to(real)
        path, build, new = grok_build.ensure(provider, probe)
        self.assertEqual((path, build, new), (self.store / "grok-1.0.122-6601fc1d2a9d", OLD, True))
        self.assertFalse(path.is_symlink())
        self.assertEqual(path.stat().st_mode & 0o777, 0o500)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        fake(real, FUTURE)
        self.assertEqual(grok_build.ensure(provider, probe), (path, OLD, False))
        fake(real, NEW)   # an existing usable copy stays
        self.assertEqual(grok_build.ensure(provider, probe), (path, OLD, False))
        self.assertEqual(os.listdir(self.store), [path.name])

    def test_finds_installs_outside_path(self):
        fake(self.home / ".grok/bin/grok", NEW)
        self.assertEqual(grok_build.ensure(provider, probe)[1], NEW)

    def test_unqualified_or_missing_builds_are_not_saved(self):
        with self.assertRaisesRegex(grok_build.BuildError, "no installed Grok"):
            grok_build.ensure(provider, probe)
        fake(self.path / "grok", FUTURE)
        with self.assertRaisesRegex(grok_build.BuildError, r"9\.9\.9 \(abc123\).*has not passed"):
            grok_build.ensure(provider, probe)
        self.assertFalse((self.home / ".local").exists())
        fake(self.home / ".local/bin/grok", OLD)   # a later candidate can still qualify
        self.assertEqual(grok_build.ensure(provider, probe)[1], OLD)

    def test_the_copy_itself_is_checked(self):
        source = fake(self.path / "grok", OLD)

        def changed(path):
            return OLD if Path(path) == source else FUTURE
        with self.assertRaisesRegex(grok_build.BuildError, "did not report the same build"):
            grok_build.ensure(provider, changed)
        self.assertEqual(os.listdir(self.store), [])
        with patch.object(grok_build, "MAX_BYTES", 3), self.assertRaisesRegex(grok_build.BuildError, "too large"):
            grok_build.ensure(provider, probe)
        self.assertEqual(os.listdir(self.store), [])

    def test_newest_accepted_copy_wins_and_others_are_ignored(self):
        grok_build.make_store()
        fake(self.store / grok_build.name_of(OLD), OLD)
        newest = fake(self.store / grok_build.name_of(NEW), NEW)
        fake(self.store / grok_build.name_of(FUTURE), FUTURE)
        self.assertEqual(grok_build.saved(provider, probe), (newest, NEW))
        with patch.dict(provider.GROK_VERSIONS, {OLD[0]: OLD[1]}, clear=True):
            self.assertEqual(grok_build.saved(provider, probe)[1], OLD)

    def test_a_damaged_copy_is_neither_used_nor_replaced(self):
        grok_build.make_store()
        damaged = fake(self.store / grok_build.name_of(OLD), FUTURE)
        fake(self.path / "grok", OLD)
        with self.assertRaisesRegex(grok_build.BuildError, "unusable"):
            grok_build.ensure(provider, probe)
        self.assertEqual(probe(damaged), FUTURE)
        damaged.unlink()
        damaged.symlink_to(self.path / "grok")
        self.assertIsNone(grok_build.saved(provider, probe))

    def test_a_concurrent_save_is_reused(self):
        source = fake(self.path / "grok", OLD)
        final = self.store / grok_build.name_of(OLD)

        def racing(path):
            if Path(path).name.startswith(".incoming-"):
                fake(final, OLD)
            return probe(path)
        self.assertEqual(grok_build.save(source, OLD, racing), final)
        self.assertEqual(os.listdir(self.store), [final.name])

    def test_unsafe_store_is_refused(self):
        grok_build.make_store()
        self.store.chmod(0o777)
        with self.assertRaisesRegex(grok_build.BuildError, "others cannot write"):
            grok_build.ensure(provider, probe)
        self.store.rmdir()
        self.store.symlink_to(self.path)
        with self.assertRaisesRegex(grok_build.BuildError, "others cannot write"):
            grok_build.ensure(provider, probe)

    def keep(self, box=boxed):
        out = io.StringIO()
        with patch.object(grok_doctor, "boxed", box), redirect_stdout(out):
            grok_doctor.keep({})
        return json.loads(out.getvalue()[len(grok_doctor.KEPT):])

    def test_remote_keep(self):
        self.assertIn("no installed Grok", self.keep()["error"])
        fake(self.path / "grok", OLD)
        self.assertIn("bubblewrap", self.keep(lambda *_a: Mock(returncode=1, stdout=b""))["error"])
        self.assertFalse(self.store.exists())
        reply = self.keep()
        self.assertEqual(reply, {"path": str(self.store / grok_build.name_of(OLD)),
                                 "build": "1.0.122 (6601fc1d2a9d)", "new": True})
        self.assertFalse(self.keep()["new"])

    def doctor(self):
        out = io.StringIO()
        with patch.object(grok_doctor, "boxed", boxed), redirect_stdout(out):
            grok_doctor.remote({"auth": "/missing/key", "bin": "auto"})
        return out.getvalue()

    def test_doctor_reports_auto_and_writes_nothing(self):
        self.assertIn("no installed Grok", self.doctor())
        fake(self.path / "grok", OLD)
        out = self.doctor()
        self.assertIn("not saved yet", out)
        self.assertIn("NOT READY (key file, API)", out)
        self.assertFalse((self.home / ".local").exists())
        grok_build.ensure(provider, probe)
        fake(self.path / "grok", FUTURE)
        out = self.doctor()
        self.assertIn("saved build, AE_GROK_WORKER_BIN=auto", out)
        self.assertIn("1.0.122 (6601fc1d2a9d)", out)

    def test_bundle_carries_the_store_code(self):
        done = subprocess.run([sys.executable, "-E", "-s", "-B", "-"], capture_output=True, timeout=60,
                              input=grok_doctor.bundle({"keep": True}), env={"HOME": str(self.home), "PATH": ""})
        self.assertIn(grok_doctor.KEPT.encode(), done.stdout, done.stderr)

    def laptop(self, reply, *args):
        text = reply if isinstance(reply, str) else grok_doctor.KEPT + json.dumps(reply) + "\n"
        with patch.object(grok_doctor.subprocess, "run",
                          return_value=Mock(returncode=0, stdout=text.encode())) as run:
            try:
                return grok_doctor.kept_build("h", *args)
            finally:
                self.command = run.call_args[0][0][-1]

    def test_laptop_side_checks_the_reply(self):
        good = {"path": "/h/grok", "build": "1.0.122 (6601fc1d2a9d)", "new": False}
        self.assertEqual(self.laptop(good), ("/h/grok", "1.0.122 (6601fc1d2a9d)", False))
        self.assertEqual(self.command, "python3 -E -s -B -")
        self.laptop(good, 42, "n1")
        self.assertIn("srun --jobid=42 --overlap --nodes=1 --ntasks=1 --nodelist=n1 python3", self.command)
        for bad in ("noise\n", grok_doctor.KEPT + "{\n", {**good, "path": "rel"}, {**good, "path": "/a/../b"},
                    {**good, "path": "/a b"}, {**good, "build": "x"}, {"path": "/a"}, {**good, "new": 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.laptop(bad)
        with self.assertRaises(ValueError) as caught:
            self.laptop({"error": f"bad {FAKE_KEY}"})
        self.assertNotIn(FAKE_KEY, str(caught.exception))


class LaunchTest(Temp):
    def launch(self, name, binary, account="acct"):
        repo = self.root / "host"
        if not repo.exists():
            repo = self.host()
            (repo / "verify.py").write_text("assert True\n")
            self.git(repo, "add", ".")
            self.git(repo, "commit", "-qm", "verify")
            remote = self.root / "remote.git"
            remote.mkdir()
            self.git(remote, "init", "-q", "--bare")
            self.git(repo, "remote", "add", "origin", str(remote))
            self.git(repo, "push", "-q", "origin", "work", "HEAD:refs/heads/inv/one")
        brief = self.root / "brief.md"
        brief.write_text("Look.\n")
        (self.root / "worker.json").write_text(json.dumps(dict(
            mode="inspect", read=["main.py", "verify.py"], write=[], verify="verify.py", timeout_seconds=20)))
        route = ["standby", "preempt", "q"]
        endpoint = Mock(root="/fixture/root", host="h")
        endpoint.script.side_effect = [dict(job_id=42, restart=0, node="n1", route=route, account="acct"),
                                       {"state": "running"}]
        sent = {}
        endpoint.copy.side_effect = lambda paths, _d: sent.update({p.name: p.read_bytes() for p in paths})
        args = SimpleNamespace(id="one", provider=name, auth_file="/k", provider_bin=binary, authoritative="work",
                               repo=repo, remote="origin", branch="inv/one", brief=brief, exclude=[],
                               route=[route], job=42, retry=False, account=account, node="")
        self.kept = Mock(return_value=("/saved/grok", "1.0.122 (6601fc1d2a9d)", False))
        with patch.object(grok_doctor, "kept_build", self.kept), redirect_stdout(io.StringIO()):
            workflow.launch(args, endpoint, "/server")
        return json.loads(sent["manifest.json"]), sent

    def test_auto_records_the_saved_build(self):
        manifest, sent = self.launch("grok", "auto")
        self.assertEqual(manifest["provider_bin"], "/saved/grok")
        self.kept.assert_called_once_with("h", 42, "n1")
        self.assertNotIn("grok_build.py", sent)

    def test_other_launches_never_look_for_a_saved_build(self):
        for name, binary in (("grok", "/pin/grok"), ("grok", ""), ("codex", "/c"), ("claude", "")):
            self.assertEqual(self.launch(name, binary)[0]["provider_bin"], binary)
            self.kept.assert_not_called()
        for name in ("codex", "claude"):
            with self.assertRaisesRegex(ValueError, "AE_WORKER_BIN must be an absolute"):
                self.launch(name, "auto")
            self.kept.assert_not_called()

    def test_a_refused_standby_gets_no_probe(self):
        with self.assertRaisesRegex(ValueError, "account or node pins"):
            self.launch("grok", "auto", account="other")
        self.kept.assert_not_called()


class StartTest(Temp):
    def setUp(self):
        super().setUp()
        self.harness = self.copy(self.root / "my host")
        stubs = self.root / "stubs"
        stubs.mkdir()
        (stubs / "grok").write_text('#!/bin/sh\nprintf "cwd=%s\\n" "$PWD"\n'
                                    'for a in "$@"; do printf "arg=%s\\n" "$a"; done\n'
                                    'env | grep "^AE_" || true\n')
        (stubs / "grok").chmod(0o755)
        self.env["PATH"] = f"{stubs}:/usr/bin:/bin"

    def copy(self, host):
        harness = host / "slurm-agentic-engineering"
        for rel in ("bin/ae-grok", "bin/ae", "lib/workspace.sh", "agent.md", ".grok/config.toml"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, harness / rel)
        return harness

    def start(self, *args, cwd=None, command=None):
        return subprocess.run([str(command or self.harness / "bin/ae-grok"), *args], cwd=cwd or self.root,
                              env=self.env, capture_output=True, text=True)

    def test_starts_in_the_harness_in_ask_mode(self):
        done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines(),
                         [f"cwd={self.harness}", "arg=--permission-mode", "arg=default"])
        done = self.start("-m", "grok-5-beta", "--effort=high", "-c", "Resume research/x")
        self.assertEqual(done.stdout.splitlines()[1:], ["arg=" + a for a in (
            "--permission-mode", "default", "-m", "grok-5-beta", "--effort=high", "-c", "Resume research/x")])

    def test_refuses_options_that_change_mode_or_folder(self):
        for args in (["--permission-mode", "auto"], ["--permission-mode=bypassPermissions"], ["--always-approve"],
                     ["--yolo"], ["--cwd", "/"], ["--add-dir", ".."], ["--allow", "Bash"], ["--sandbox", "x"],
                     ["-w", "research/x"], ["--worktree"], ["--"], ["update"], ["-m"], ["-m", "--yolo"],
                     ["one two", "three four"], ["-r", "one two"], ["  "]):
            with self.subTest(args=args):
                done = self.start(*args)
                self.assertEqual(done.returncode, 2)
                self.assertEqual(done.stdout, "")
        self.assertIn("Usage: ae-grok", self.start("--help").stdout)

    def test_needs_the_ask_rules_and_grok(self):
        (self.root / "stubs/grok").unlink()
        self.assertIn("grok is not on PATH", self.start().stderr)
        (self.harness / ".grok/config.toml").unlink()
        self.assertIn("lacks .grok/config.toml", self.start().stderr)

    def test_a_link_uses_the_harness_of_the_current_directory(self):
        link = self.root / "stubs/ae-grok"
        link.symlink_to(self.harness / "bin/ae-grok")
        other = self.copy(self.root / "other")
        for cwd in (other, other.parent):
            self.assertIn(f"cwd={other}\n", self.start(cwd=cwd, command=link).stdout)
        self.assertEqual(self.start(command=link).returncode, 2)
        (other / "bin/ae-grok").unlink()
        self.assertIn("too old", self.start(cwd=other.parent, command=link).stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
