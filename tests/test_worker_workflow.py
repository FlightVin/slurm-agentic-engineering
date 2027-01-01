#!/usr/bin/env python3
"""Offline tests for scoped worker snapshots, attempt evidence, and Git publication."""
import json
import os
import pwd
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib" / "worker"))
import attempt
import protocol
import workflow


BRANCH = "investigation/one"
FIRST = "a" * 32
SECOND = "b" * 32
VALUE = "src/value.txt"
VERIFY = "tests/verify.py"
ROUTE = ["standby", "general", "normal"]


def edit_plan(**overrides):
    return dict(mode="edit", read=["src", "tests"], write=[VALUE], verify=VERIFY, timeout_seconds=20) | overrides


def git(repo, *args):
    return protocol.git(repo, *args).decode("utf-8").strip()


class GitFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / "local"
        self.remote = self.root / "remote.git"
        self.repo.mkdir()
        self.remote.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.remote, "init", "-q", "--bare")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        git(self.repo, "config", "user.name", "Fixture")
        for path, value in {
            VALUE: b"3\n",
            VERIFY: b"assert True\n",
            "research/private/result.txt": b"private research state\n",
            "team/nested/project/.ae-workspace": b"",
            "team/nested/project/state.txt": b"private workspace state\n",
            "src/AGENTS.md": b"host instructions\n",
            "src/agent-notes.txt": b"ordinary project data\n",
            "src/.claude/settings.json": b"{}",
            "outside.txt": b"outside file\n",
        }.items():
            self.write(path, value)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "remote", "add", "publication", str(self.remote))
        git(self.repo, "push", "-q", "publication", "main", f"HEAD:refs/heads/{BRANCH}")
        self.roots = workflow.workspace_roots(self.repo, self.base, [])
        self.manifest = dict(attempt=FIRST, investigation="one", base_sha=self.base, roots=self.roots,
                             plan=edit_plan(), created=1_700_000_000)
        self.edits = {VALUE: protocol.entry("100644", b"4\n")}

    def write(self, path, data):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def dirty_local(self):
        self.write(VALUE, b"uncommitted worker-file change\n")
        self.write("outside.txt", b"staged unrelated bytes\n")
        git(self.repo, "add", "outside.txt")

    def published(self, branch=BRANCH):
        return workflow.remote_sha(self.repo, str(self.remote), branch)

    def test_snapshot_reads_pinned_objects_and_excludes_nested_research_and_instruction_files(self):
        self.dirty_local()
        self.assertIn("team/nested/project", self.roots)
        plan = protocol.read_plan(edit_plan(read=["."]), self.roots)
        bundle = protocol.snapshot(self.repo, self.base, plan, self.roots)
        self.assertEqual(set(bundle), {"outside.txt", "src/agent-notes.txt", VALUE, VERIFY})
        self.assertEqual(protocol.decode_entry(bundle[VALUE]), b"3\n")
        self.assertEqual(protocol.decode_entry(bundle["outside.txt"]), b"outside file\n")
        for path in ("team/nested/project/state.txt", "src/.ClAuDe/settings.json",
                     "src/AGENTS.override.md", "research/private/result.txt"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "protected path"):
                protocol.read_plan(edit_plan(read=["."], write=[path]), self.roots)

    def test_grok_instruction_paths_are_protected_only_for_grok(self):
        paths = ("src/.grok/config.toml", "src/agent.md", "src/AGENT.md", ".cursorrules",
                 "src/.cursor/rules/a.mdc", ".grok-plugin/plugin.json", ".claude-plugin/plugin.json",
                 ".envrc", ".lsp.json")
        grok = protocol.roots_for("grok", self.roots)
        for path in paths:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "protected path"):
                protocol.read_plan(edit_plan(read=["."], write=[path]), grok)
            for other in ("codex", "claude", None):
                roots = protocol.roots_for(other, self.roots)
                self.assertIs(roots, self.roots)
                protocol.read_plan(edit_plan(read=["."], write=[path]), roots)

    def launch_with(self, provider, **extra):
        brief = self.root / "brief.md"
        brief.write_text("Change the scoped value only.\n")
        (self.root / "worker.json").write_text(json.dumps(edit_plan()))
        allocation = dict(job_id=42, restart=2, node="allowed-node", route=ROUTE, account="approved")
        endpoint = Mock(root="/fixture/root")
        endpoint.script.side_effect = [allocation, {"state": "running"}]
        uploaded = {}
        endpoint.copy.side_effect = lambda paths, _d: uploaded.update({p.name: p.read_bytes() for p in paths})
        args = SimpleNamespace(id="one", provider=provider, auth_file="/fixture/auth", provider_bin="",
                               authoritative="main", repo=self.repo, remote="publication", branch=BRANCH,
                               brief=brief, exclude=[], route=[ROUTE], job=42, retry=extra.pop("retry", False),
                               account="approved", node="allowed-node", **extra)
        with redirect_stdout(StringIO()):
            workflow.launch(args, endpoint, "/fixture/server")
        return uploaded, endpoint.script.call_args

    def test_launch_and_checkpoint_apply_grok_rules_only_to_grok(self):
        self.write("src/agent.md", b"notes\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "notes")
        git(self.repo, "push", "-q", "publication", f"HEAD:refs/heads/{BRANCH}")
        for other in ("codex", "claude"):
            uploaded, _ = self.launch_with(other)
            self.assertIn("src/agent.md", json.loads(uploaded["snapshot.json"]))
            self.assertNotIn("relay.py", uploaded)
            self.assertNotIn("model", json.loads(uploaded["manifest.json"]))
        self.assertNotIn("relay.py", workflow.FILES)
        uploaded, dispatch = self.launch_with("grok", model="grok-4.5", retry=True)
        manifest = json.loads(uploaded["manifest.json"])
        self.assertNotIn("src/agent.md", json.loads(uploaded["snapshot.json"]))
        self.assertEqual(manifest["model"], "grok-4.5")
        self.assertEqual(dispatch.args[4], "retry")
        self.assertTrue(workflow.commit_for(self.repo, manifest, self.edits))
        forged = dict(manifest, plan=edit_plan(write=["src/agent.md"]))
        with self.assertRaisesRegex(ValueError, "protected path"):
            workflow.commit_for(self.repo, forged, {"src/agent.md": protocol.entry("100644", b"x")})
        with self.assertRaisesRegex(ValueError, "model is invalid"):
            self.launch_with("grok", model="grok-5")

    def test_grok_launch_records_effort_and_ships_its_modules(self):
        uploaded, _ = self.launch_with("grok", effort="xhigh")
        self.assertEqual(json.loads(uploaded["manifest.json"])["effort"], "xhigh")
        self.assertTrue({"relay.py", "grok.py", "grok_forward.py"} <= set(uploaded))
        uploaded, _ = self.launch_with("grok")
        self.assertEqual(json.loads(uploaded["manifest.json"])["effort"], "high")
        with self.assertRaisesRegex(ValueError, "effort is invalid"):
            self.launch_with("grok", effort="max")
        for other in ("codex", "claude"):
            uploaded, _ = self.launch_with(other, effort="xhigh")
            self.assertNotIn("effort", json.loads(uploaded["manifest.json"]))
            self.assertEqual(sorted(name for name in uploaded if name.endswith(".py")),
                             ["attempt.py", "protocol.py", "provider.py", "runner.py"])

    def test_report_shows_grok_reasons_and_leaves_others_unchanged(self):
        endpoint = Mock(root="/fixture/root")
        args = SimpleNamespace(id="one", branch=BRANCH, authoritative="main", lines=10, width=100, bytes=1000)
        identity = {"schema": 2, "workspace": protocol.digest(b"/fixture/root"), "investigation": "one",
                    "attempt": "a" * 32, "branch": BRANCH, "authoritative": "main", "base_sha": self.base,
                    "mode": "edit", "allocation": {"job_id": 42, "restart": 0}}
        status = {"state": "failed", "reason": "fixed reason", "verification_error": "detail",
                  "relay": {"calls": 3, "effort": "low"}}

        def show(**extra):
            endpoint.script.side_effect = [dict(status, identity=dict(identity, **extra))]
            out = StringIO()
            with redirect_stdout(out):
                workflow.report(args, endpoint, "/fixture/server")
            return out.getvalue()

        text = show(provider="grok", model="grok-4.7", effort="low")
        self.assertIn("Model grok-4.7, effort low, 3 API calls\nfixed reason\ndetail\n", text)
        status["relay"].update(sent_effort="low", stream_bytes=99)
        self.assertIn("3 API calls, effort low accepted by the API, 99 event bytes\n",
                      show(provider="grok", model="grok-4.7", effort="low"))
        text = show(provider="codex")
        self.assertTrue(text.endswith("restart 0\nfixed reason\n"))
        status.clear()
        status.update(state="complete", report="short\n", evidence="verified\n")
        self.assertIn("Provider report\nshort\n\nIndependent verifier output\nverified\n", show(provider="grok"))
        self.assertNotIn("truncated", show(provider="grok"))
        status["report"] = "".join(f"note {i}\n\n" for i in range(80)) + "FINAL\n"
        text = show(provider="grok")
        self.assertIn("earlier lines omitted]", text)
        self.assertIn("FINAL\n\nIndependent verifier output\nverified\n[ae: truncated", text)
        self.assertNotIn("FINAL", show(provider="codex"))
        self.assertEqual(workflow.grok_preview(status["report"], "v", 0, 0, 0)[1], False)
        shown, cut = workflow.grok_preview("x" * 90 + "\n" + ("y" * 90 + "\n") * 50 + "FINAL\n", "v\n" * 500,
                                           120, 400, 2000)
        self.assertTrue(cut and "FINAL" in shown and shown.endswith("\nv") and len(shown) <= 2000)
        self.assertIn("earlier lines omitted", shown)

    def test_grok_preview_uses_spare_room_and_clips_oversized_lines(self):
        shown, cut = workflow.grok_preview("a\nb\nc\nd\ne\n", "v\n" * 200, 120, 400, 24576)
        self.assertTrue(cut and "a\nb\nc\nd\ne\n" in shown)
        self.assertEqual(shown.splitlines().count("v"), 111)
        shown, cut = workflow.grok_preview("FINAL\n", "v" * 30000, 120, 0, 24576)
        self.assertTrue(cut and "FINAL" in shown and "v" * 20000 in shown and len(shown) <= 24576)
        shown, cut = workflow.grok_preview("p" * 380 + "\n", "v\n", 120, 400, 400)
        self.assertTrue(cut and "p" * 250 in shown and shown.endswith("\nv") and len(shown) <= 400)

    def test_snapshot_refuses_tracked_symlink_in_a_read_scope(self):
        (self.repo / "src/link").symlink_to("../outside.txt")
        git(self.repo, "add", "src/link")
        git(self.repo, "commit", "-qm", "tracked link")
        linked = git(self.repo, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "symlink or submodule"):
            protocol.snapshot(self.repo, linked, edit_plan(), self.roots)

    def test_inspect_rejects_edits_and_the_verifier_is_immutable(self):
        with self.assertRaisesRegex(ValueError, "inspect mode forbids write"):
            protocol.read_plan(edit_plan(mode="inspect"), self.roots)
        with self.assertRaisesRegex(ValueError, "verifier|verify"):
            protocol.read_plan(edit_plan(write=[VERIFY]), self.roots)
        original = protocol.snapshot(self.repo, self.base, edit_plan(), self.roots)
        tree = self.root / "attempt-tree"
        protocol.materialize(tree, original, self.roots)
        self.assertEqual(protocol.changes(tree, original, edit_plan(mode="inspect", write=[]), self.roots), {})
        (tree / VALUE).write_text("4\n")
        self.assertEqual(protocol.changes(tree, original, edit_plan(), self.roots), self.edits)
        with self.assertRaisesRegex(ValueError, "outside its write scope"):
            protocol.changes(tree, original, edit_plan(mode="inspect", write=[]), self.roots)
        (tree / VALUE).unlink()
        (tree / VALUE).symlink_to(self.repo / "outside.txt")
        with self.assertRaisesRegex(ValueError, "unsupported or protected"):
            protocol.changes(tree, original, edit_plan(), self.roots)

    def test_launch_input_is_attempt_specific_and_preserves_unrelated_fetch_head(self):
        (self.repo / ".git/FETCH_HEAD").write_text("fixture sentinel\n")
        self.dirty_local()
        brief = self.root / "brief.md"
        brief.write_text("Change the scoped value only.\n")
        (self.root / "worker.json").write_text(json.dumps(edit_plan()))
        allocation = dict(job_id=42, restart=2, node="allowed-node", route=ROUTE, account="approved")
        endpoint = Mock(root="/fixture/root")
        endpoint.script.side_effect = [allocation, {"state": "running"}]
        uploaded = {}

        def record(paths, directory):
            uploaded.update({path.name: path.read_bytes() for path in paths})
            self.assertRegex(directory, r"^/fixture/root/worker-v2/one/[a-f0-9]{32}$")

        endpoint.copy.side_effect = record
        args = SimpleNamespace(id="one", provider="codex", auth_file="/fixture/auth", provider_bin="", authoritative="main",
                               repo=self.repo, remote="publication", branch=BRANCH, brief=brief,
                               exclude=[], route=[ROUTE], job=42, retry=False, account="approved", node="allowed-node")
        with redirect_stdout(StringIO()):
            workflow.launch(args, endpoint, "/fixture/server")
        manifest = json.loads(uploaded["manifest.json"])
        bundle = json.loads(uploaded["snapshot.json"])
        self.assertEqual(manifest["branch"], BRANCH)
        self.assertEqual(manifest["base_sha"], self.base)
        self.assertEqual(manifest["allocation"], allocation)
        self.assertEqual(manifest["brief_sha256"], protocol.digest(uploaded["brief.txt"]))
        self.assertEqual(manifest["snapshot_sha256"], protocol.digest(uploaded["snapshot.json"]))
        self.assertEqual(protocol.decode_entry(bundle[VALUE]), b"3\n")
        with (self.repo / ".git/FETCH_HEAD").open() as value:
            self.assertEqual(value.read(), "fixture sentinel\n")
        self.assertEqual(git(self.repo, "for-each-ref", "refs/ae/worker-fetch/"), "")
        dispatch = endpoint.script.call_args
        self.assertEqual(dispatch.args[1:5], ("one", "dispatch", manifest["attempt"], "new"))
        self.assertEqual(dispatch.kwargs["step"], allocation)

    def test_grok_launch_is_accepted(self):
        self.dirty_local()
        brief = self.root / "brief.md"
        brief.write_text("Change the scoped value only.\n")
        (self.root / "worker.json").write_text(json.dumps(edit_plan()))
        allocation = dict(job_id=42, restart=2, node="allowed-node", route=ROUTE, account="approved")
        endpoint = Mock(root="/fixture/root")
        endpoint.script.side_effect = [allocation, {"state": "running"}]
        uploaded = {}

        def record(paths, directory):
            uploaded.update({path.name: path.read_bytes() for path in paths})

        endpoint.copy.side_effect = record
        args = SimpleNamespace(id="one", provider="grok", auth_file="/fixture/auth", provider_bin="",
                               authoritative="main", repo=self.repo, remote="publication", branch=BRANCH,
                               brief=brief, exclude=[], route=[ROUTE], job=42, retry=False,
                               account="approved", node="allowed-node")
        with redirect_stdout(StringIO()):
            workflow.launch(args, endpoint, "/fixture/server")
        manifest = json.loads(uploaded["manifest.json"])
        self.assertEqual(manifest["provider"], "grok")
        self.assertEqual(manifest["model"], "grok-4.7")
        self.assertIn("relay.py", uploaded)

    def test_checkpoint_preserves_staging_worktree_and_local_only_commits(self):
        git(self.repo, "commit", "--allow-empty", "-qm", "local-only parent")
        local = git(self.repo, "rev-parse", "HEAD")
        self.dirty_local()
        before = git(self.repo, "status", "--porcelain=v1")
        staged = git(self.repo, "diff", "--cached")
        checkpoint = workflow.commit_for(self.repo, self.manifest, self.edits)
        self.assertEqual(git(self.repo, "rev-parse", f"{checkpoint}^"), self.base)
        self.assertEqual(git(self.repo, "show", f"{checkpoint}:{VALUE}"), "4")
        self.assertEqual(git(self.repo, "diff-tree", "--no-commit-id", "--name-only", "-r", checkpoint), VALUE)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), local)
        self.assertEqual(git(self.repo, "status", "--porcelain=v1"), before)
        self.assertEqual(git(self.repo, "diff", "--cached"), staged)
        self.assertEqual(workflow.commit_for(self.repo, self.manifest, self.edits), checkpoint)
        workflow.push_checkpoint(self.repo, "publication", BRANCH, self.base, checkpoint)
        self.assertEqual(self.published(), checkpoint)
        self.assertEqual(self.published("main"), self.base)
        workflow.push_checkpoint(self.repo, "publication", BRANCH, self.base, checkpoint)
        with self.assertRaisesRegex(ValueError, "different local commit"):
            workflow.commit_for(self.repo, self.manifest, {VALUE: protocol.entry("100644", b"shifted\n")})

    def test_distinct_attempts_and_divergence_preserve_the_unpublished_commit(self):
        checkpoint = workflow.commit_for(self.repo, self.manifest, self.edits)
        other = workflow.commit_for(self.repo, dict(self.manifest, attempt=SECOND, investigation="two"), self.edits)
        self.assertNotEqual(checkpoint, other)
        git(self.repo, "push", "publication", f"{other}:refs/heads/{BRANCH}")
        with self.assertRaisesRegex(ValueError, "diverged"):
            workflow.push_checkpoint(self.repo, "publication", BRANCH, self.base, checkpoint)
        self.assertEqual(self.published(), other)
        self.assertEqual(git(self.repo, "rev-parse", f"refs/ae/worker-checkpoint/{FIRST}"), checkpoint)
        with self.assertRaisesRegex(ValueError, "outside its write scope"):
            workflow.commit_for(self.repo, self.manifest, {"outside.txt": self.edits[VALUE]})

    def test_concurrent_investigations_publish_only_their_own_refs(self):
        second_branch = "investigation/two"
        git(self.repo, "push", "publication", f"HEAD:refs/heads/{second_branch}")
        self.dirty_local()
        original_status = git(self.repo, "status", "--porcelain=v1")

        def publish(manifest, branch, data):
            edit = {VALUE: protocol.entry("100644", data)}
            checkpoint = workflow.commit_for(self.repo, manifest, edit)
            workflow.push_checkpoint(self.repo, "publication", branch, self.base, checkpoint)
            return checkpoint

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(publish, self.manifest, BRANCH, b"first\n")
            second = workers.submit(publish, dict(self.manifest, attempt=SECOND, investigation="two"),
                                    second_branch, b"second\n")
            first_sha, second_sha = first.result(), second.result()
        self.assertEqual(self.published(), first_sha)
        self.assertEqual(self.published(second_branch), second_sha)
        self.assertEqual(git(self.remote, "show", f"{first_sha}:{VALUE}"), "first")
        self.assertEqual(git(self.remote, "show", f"{second_sha}:{VALUE}"), "second")
        self.assertEqual(git(self.repo, "status", "--porcelain=v1"), original_status)

    def test_ambiguous_push_reconciles_exact_remote_head(self):
        checkpoint = workflow.commit_for(self.repo, self.manifest, self.edits)
        calls = []

        def dropped_reply(repo, *args, **kwargs):
            result = protocol.git(repo, *args, **kwargs)
            if "push" in args:
                calls.append(args)
                raise subprocess.TimeoutExpired("fixture push", timeout=1)
            return result

        with patch.object(workflow, "git", side_effect=dropped_reply):
            workflow.push_checkpoint(self.repo, "publication", BRANCH, self.base, checkpoint)
        self.assertEqual(self.published(), checkpoint)
        self.assertEqual(len(calls), 1)

    def test_ambiguous_push_preserves_checkpoint_when_ref_did_not_move(self):
        checkpoint = workflow.commit_for(self.repo, self.manifest, self.edits)

        def failed_push(repo, *args, **kwargs):
            if "push" in args:
                raise subprocess.TimeoutExpired("fixture push", timeout=1)
            return protocol.git(repo, *args, **kwargs)

        with patch.object(workflow, "git", side_effect=failed_push), self.assertRaisesRegex(ValueError, "unresolved"):
            workflow.push_checkpoint(self.repo, "publication", BRANCH, self.base, checkpoint)
        self.assertEqual(self.published(), self.base)
        self.assertEqual(git(self.repo, "rev-parse", f"refs/ae/worker-checkpoint/{FIRST}"), checkpoint)

    def test_push_fences_backward_ref_shift_between_preflight_and_advertisement(self):
        git(self.repo, "commit", "--allow-empty", "-qm", "investigation advanced")
        advanced = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "push", "publication", f"{advanced}:refs/heads/{BRANCH}")
        checkpoint = workflow.commit_for(self.repo, dict(self.manifest, base_sha=advanced), self.edits)

        def ref_shift(repo, *args, **kwargs):
            if "push" in args:
                git(self.remote, "update-ref", f"refs/heads/{BRANCH}", self.base, advanced)
            return protocol.git(repo, *args, **kwargs)

        with patch.object(workflow, "git", side_effect=ref_shift), self.assertRaisesRegex(ValueError, "unresolved"):
            workflow.push_checkpoint(self.repo, "publication", BRANCH, advanced, checkpoint)
        self.assertEqual(self.published(), self.base)


class AttemptTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.directory = self.root / "one"
        self.path = self.directory / FIRST
        self.path.mkdir(parents=True)
        self.allocation = dict(job_id=42, restart=2, node="allowed-node", route=ROUTE, account="approved")
        self.manifest = dict(schema=2, workspace=protocol.digest(os.fsencode(self.root)), investigation="one",
                             attempt=FIRST, branch=BRANCH, base_sha="e" * 40, plan=edit_plan(),
                             roots=["research"], allocation=self.allocation)
        attempt.store(self.directory / "current.json", {"attempt": FIRST})

    def test_binding_requires_exact_owner_node_route_and_generation(self):
        owner = pwd.getpwuid(os.getuid()).pw_name
        row = dict(BatchHost="allowed-node", NodeList="allowed-node", JobName="standby", Partition="general",
                   QOS="normal", Restarts="2", NumNodes="1", JobState="RUNNING", UserId=f"{owner}(1)", Account="approved")
        (self.root / "standby").mkdir()
        ready = self.root / "standby/42.2.ready"
        ready.write_text("42 2 allowed-node\n")
        with patch.object(attempt, "slurm_record", return_value=row):
            self.assertEqual(attempt.binding(self.root, 42, [ROUTE]), self.allocation)
            ready.write_text("42 1 allowed-node\n")
            with self.assertRaisesRegex(ValueError, "readiness does not match"):
                attempt.binding(self.root, 42, [ROUTE])
        for modification in (dict(NumNodes="2"), dict(QOS="special"), dict(NodeList="elsewhere"),
                             dict(UserId="another(1)"), dict(JobState="PENDING"), dict(Reservation="another")):
            with self.subTest(modification=modification), patch.object(attempt, "slurm_record",
                    return_value=dict(row, **modification)), self.assertRaisesRegex(ValueError, "standby"):
                attempt.binding(self.root, 42, [ROUTE])

    def test_report_reconciles_a_lost_supervisor_without_another_launch(self):
        attempt.set_status(self.path, self.manifest, "running")
        with attempt.supervisor_lock(self.path) as lease:
            attempt.fcntl.flock(lease.fileno(), attempt.fcntl.LOCK_EX)
            self.assertEqual(attempt.request(self.directory, "show")["state"], "running")
        status = attempt.request(self.directory, "show")
        self.assertEqual(status["state"], "interrupted")
        self.assertEqual(attempt.status_for(self.path), status)
        with self.assertRaisesRegex(ValueError, "already terminal"):
            attempt.request(self.directory, "stop", FIRST)

    def test_report_preserves_terminal_status_written_during_lock_check(self):
        attempt.set_status(self.path, self.manifest, "starting")
        lock = attempt.supervisor_lock

        def finished(path):
            attempt.set_status(path, self.manifest, "timed_out")
            return lock(path)

        with patch.object(attempt, "supervisor_lock", side_effect=finished):
            self.assertEqual(attempt.request(self.directory, "show")["state"], "timed_out")

    def test_queued_attempt_has_bounded_grace_and_fences_late_launch(self):
        with patch.object(attempt.time, "time_ns", return_value=100):
            attempt.set_status(self.path, self.manifest, "queued")
            self.assertEqual(attempt.request(self.directory, "show")["state"], "queued")
            second = self.directory / SECOND
            second.mkdir()
            with patch.object(attempt, "manifest_at", return_value=dict(self.manifest, attempt=SECOND)), \
                    patch.object(attempt, "binding", return_value=self.allocation), \
                    patch.dict(os.environ, {"SLURM_JOB_ID": "42", "SLURMD_NODENAME": "allowed-node"}):
                with self.assertRaisesRegex(ValueError, "still active"):
                    attempt.dispatch(self.root, self.directory, second, retry=True)
        with patch.object(attempt.time, "time_ns", return_value=100 + attempt.QUEUE_GRACE_NS):
            self.assertEqual(attempt.request(self.directory, "show")["state"], "interrupted")
        attempt.store(self.path / "manifest.json", self.manifest)
        with patch.object(attempt.signal, "signal"), self.assertRaisesRegex(ValueError, "no longer queued"):
            attempt.run(self.root, self.directory, self.path)
        self.assertFalse((self.path / "started").exists())
        self.assertEqual(attempt.status_for(self.path)["state"], "interrupted")

    def test_report_reconciles_a_supervisor_lost_during_setup(self):
        attempt.set_status(self.path, self.manifest, "queued")
        (self.path / "started").touch()
        self.assertEqual(attempt.request(self.directory, "show")["state"], "interrupted")

    def test_claim_and_report_are_bound_to_current_attempt_and_exact_evidence(self):
        edits = {VALUE: protocol.entry("100644", b"4\n")}
        report = b"Task report\n"
        evidence = b"Independent verifier\n"
        attempt.set_status(self.path, self.manifest, "complete", report_sha256=protocol.digest(report),
                           verification=dict(evidence_sha256=protocol.digest(evidence),
                                             changes_sha256=protocol.digest(protocol.encoded(edits))))
        attempt.store(self.path / "changes.json", edits)
        (self.path / "report.txt").write_bytes(report)
        (self.path / "verification.txt").write_bytes(evidence)
        with self.assertRaisesRegex(ValueError, "changed"):
            attempt.request(self.directory, "claim", expected_attempt=SECOND)
        self.assertEqual(attempt.request(self.directory, "claim")["changes"], edits)
        head = "a" * 40
        attempt.request(self.directory, "published", FIRST, head)
        status = attempt.request(self.directory, "show")
        self.assertEqual(status["published"], {"attempt": FIRST, "sha": head})
        self.assertEqual(status["report"], report.decode())
        self.assertEqual(status["evidence"], evidence.decode())
        with self.assertRaisesRegex(ValueError, "different SHA"):
            attempt.request(self.directory, "published", FIRST, "b" * 40)
        (self.path / "report.txt").write_bytes(b"changed claim\n")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            attempt.request(self.directory, "show")

    def supervise(self, provider_name, bundle, edit=None):
        import provider
        brief, content = b"brief\n", protocol.encoded(bundle)
        manifest = dict(self.manifest, provider=provider_name, brief_sha256=protocol.digest(brief),
                        snapshot_sha256=protocol.digest(content))
        attempt.store(self.path / "manifest.json", manifest)
        (self.path / "brief.txt").write_bytes(brief)
        (self.path / "snapshot.json").write_bytes(content)
        attempt.set_status(self.path, manifest, "queued")

        def run(_path, tree, _manifest, _prompt, verify, _cancelled):
            if edit:
                (tree / edit).write_text("changed\n")
            verify(b"report\n")
            return 0

        env = {"SLURM_JOB_ID": "42", "SLURM_RESTART_COUNT": "2", "SLURMD_NODENAME": "allowed-node"}
        with patch.object(attempt.signal, "signal"), patch.dict(os.environ, env), \
                patch.object(attempt, "binding", return_value=self.allocation), \
                patch.object(attempt, "run_verifier", return_value=b"ok"), patch.object(provider, "run", run):
            return attempt.run(self.root, self.directory, self.path)

    def test_attempt_refuses_grok_instruction_input(self):
        bundle = {VERIFY: protocol.entry("100644", b""), "src/agent.md": protocol.entry("100644", b"x")}
        with self.assertRaisesRegex(ValueError, "protected input"):
            self.supervise("grok", bundle)

    def test_attempt_refuses_grok_instruction_output(self):
        with self.assertRaisesRegex(ValueError, "protected file"):
            self.supervise("grok", {VERIFY: protocol.entry("100644", b"")}, edit="agent.md")

    def test_attempt_refuses_a_grok_plan_for_an_instruction_path(self):
        attempt.store(self.path / "manifest.json",
                      dict(self.manifest, provider="grok", plan=edit_plan(write=["src/agent.md"])))
        with self.assertRaisesRegex(ValueError, "protected path"):
            attempt.manifest_at(self.path, self.directory, self.root)

    def test_attempt_keeps_other_providers_unchanged(self):
        bundle = {VERIFY: protocol.entry("100644", b""), "src/agent.md": protocol.entry("100644", b"x")}
        self.assertEqual(self.supervise("codex", bundle, edit=VALUE), 0)

    def test_inspect_or_interrupted_attempt_cannot_claim_publication(self):
        inspect = dict(self.manifest, plan=edit_plan(mode="inspect", write=[]))
        for manifest, state in ((inspect, "complete"), (self.manifest, "interrupted")):
            attempt.set_status(self.path, manifest, state)
            with self.subTest(state=state), self.assertRaisesRegex(ValueError, "verified edit"):
                attempt.request(self.directory, "claim")
            self.assertFalse((self.path / "publication.json").exists())


if __name__ == "__main__":
    unittest.main()
