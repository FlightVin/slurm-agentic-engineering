#!/usr/bin/env python3
"""Offline tests of the ae-codex start command. A stub stands in for Codex."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPERVISED = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request",
              "-c", "approvals_reviewer=user", "-c", "sandbox_workspace_write.network_access=false"]


class CodexStartTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.harness = self.copy(self.root / "my host")
        stubs = self.root / "stubs"
        stubs.mkdir()
        (stubs / "codex").write_text('#!/bin/sh\nprintf "cwd=%s\\n" "$PWD"\n'
                                     'for a in "$@"; do printf "arg=%s\\n" "$a"; done\n'
                                     'env | grep "^AE_" || true\n')
        (stubs / "codex").chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("AE_") and k != "BASH_ENV"}
        self.env["PATH"] = f"{stubs}:/usr/bin:/bin"
        self.base = [*SUPERVISED, "--add-dir", str(self.harness.parent)]

    def copy(self, host):
        harness = host / "slurm-agentic-engineering"
        for rel in ("bin/ae-codex", "bin/ae", "lib/workspace.sh", "agent.md", "AGENTS.md"):
            (harness / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, harness / rel)
        return harness

    def start(self, *args, cwd=None, command=None):
        return subprocess.run([str(command or self.harness / "bin/ae-codex"), *args], cwd=cwd or self.root,
                              env=self.env, capture_output=True, text=True)

    def started(self, *args):
        done = self.start(*args)
        self.assertEqual(done.returncode, 0, done.stderr)
        cwd, *rest = done.stdout.splitlines()
        self.assertEqual(cwd, f"cwd={self.harness}")
        self.assertTrue(all(line.startswith("arg=") for line in rest), rest)
        return [line[4:] for line in rest]

    def test_starts_in_the_harness_with_the_documented_values(self):
        self.assertEqual(self.started(), self.base)
        documented = "codex " + " ".join(SUPERVISED) + ' --add-dir "$(dirname "$PWD")"'
        for rel in ("README.md", "docs/PLATFORMS.md"):
            self.assertIn(documented + "\n", (ROOT / rel).read_text())

    def test_passes_model_effort_and_prompt(self):
        self.assertEqual(self.started("-m", "gpt-6", "--effort=high", "--no-alt-screen", "Resume research/x"),
                         [*self.base, "-m", "gpt-6", "-c", "model_reasoning_effort=high", "--no-alt-screen",
                          "--", "Resume research/x"])
        self.assertEqual(self.started("--model=gpt-6", "--effort", "low"),
                         [*self.base, "--model=gpt-6", "-c", "model_reasoning_effort=low"])

    def test_resume_keeps_the_supervised_values(self):
        roots = ["-c", f'sandbox_workspace_write.writable_roots=["{self.harness.parent}"]']
        self.assertEqual(self.started("--resume"), ["resume", *SUPERVISED, *roots])
        self.assertEqual(self.started("--last", "Go on"),
                         ["resume", *SUPERVISED, *roots, "--last", "--", "Go on"])
        self.assertEqual(self.started("--resume=abc-1", "Go on"),
                         ["resume", *SUPERVISED, *roots, "abc-1", "--", "Go on"])
        odd = self.copy(self.root / 'a"b')
        done = self.start("--last", command=odd / "bin/ae-codex")
        self.assertEqual((done.returncode, done.stdout), (2, ""))

    def test_refuses_options_that_change_mode_or_folder(self):
        for args in (["--sandbox", "danger-full-access"], ["-s", "danger-full-access"],
                     ["--ask-for-approval", "never"], ["-a", "never"], ["--dangerously-bypass-approvals-and-sandbox"],
                     ["--yolo"], ["--approve-for-me"], ["-c", "approvals_reviewer=auto_review"],
                     ["--config=sandbox_mode=danger-full-access"], ["-p", "x"], ["--enable", "x"],
                     ["-C", "/"], ["--add-dir", "/"], ["--worktree"], ["--cloud"], ["--remote", "unix://"],
                     ["-w", "research/x"], ["--"], ["exec"], ["resume"], ["-m"], ["-m", "--yolo"],
                     ["--effort", "high -c x=1"], ["--effort=x.y"], ["--resume="], ["--resume=--all"],
                     ["--last", "--resume"], ["--resume", "one two"], ["one two", "three four"], ["  "]):
            with self.subTest(args=args):
                done = self.start(*args)
                self.assertEqual(done.returncode, 2)
                self.assertEqual(done.stdout, "")
        self.assertIn("Usage: ae-codex", self.start("--help").stdout)

    def test_needs_codex(self):
        (self.root / "stubs/codex").unlink()
        self.assertIn("codex is not on PATH", self.start().stderr)

    def test_a_link_uses_the_harness_of_the_current_directory(self):
        link = self.root / "stubs/ae-codex"
        link.symlink_to(self.harness / "bin/ae-codex")
        other = self.copy(self.root / "other")
        for cwd in (other, other.parent):
            out = self.start(cwd=cwd, command=link).stdout
            self.assertIn(f"cwd={other}\n", out)
            self.assertIn(f"arg=--add-dir\narg={other.parent}\n", out)
        self.assertEqual(self.start(command=link).returncode, 2)
        (other / "bin/ae-codex").unlink()
        self.assertIn("too old", self.start(cwd=other.parent, command=link).stderr)


if __name__ == "__main__":
    unittest.main()
