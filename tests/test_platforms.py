#!/usr/bin/env python3
"""Offline tests for multi-platform support (stdlib only): python3 tests/test_platforms.py

Static checks of the agent entry points (AGENTS.md, CLAUDE.md), the shared skills, the reviewer
agents for Codex, Antigravity and Claude Code, the platform documentation, and the documented
host AGENTS.md install (run in throwaway git repositories). A file that parses here is not proof
that a vendor runtime loads it: docs/OFFLINE-COMPATIBILITY-VALIDATION.md lists the manual checks.
Nothing here starts an agent, reaches a network or touches a real workspace.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True   # importing scripts/ must not write __pycache__ into the harness

HERE = os.path.dirname(os.path.abspath(__file__))
H = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(H, "scripts"))
import migrate_workspace as MW  # noqa: E402

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - older Python: a minimal reader for these simple files
    tomllib = None

SKILLS = {"ae-session", "ae-monitor", "ae-handover", "harness-maintenance"}
ROLES = {"research-reviewer", "harness-reviewer"}
CODEX_DOC_LIMIT = 32 * 1024        # Codex project_doc_max_bytes default
ANTIGRAVITY_RULE_LIMIT = 24000     # Antigravity bytes per rule file, after includes
STATE_CHANGING = ("init", "submit", "cancel", "pool", "slurm", "investigate", "tinker", "launch",
                  "accept", "harvest", "ack", "prune")
# Phrases that every AGENTS.md router must keep (role routing, intent, bootstrap, recovery).
ROUTER_RULES = (
    "COMPUTE-SIDE TINKERING AGENT", "delegated reviewer", "research orchestrator",
    "If its full text is not in", "after a compaction", "switch from another agent platform",
    "sections 4 and 11", "says whether to create or to resume", "Never choose, switch to or create",
    "bootstrap` (read-only, offline)", "STOP", "A skill never replaces a procedure",
    "one `ae-watch` per workspace", "attended mode", "Never poll", "Never try them inside the sandbox",
    "Start no research session",
)


def read(rel):
    with open(os.path.join(H, rel), encoding="utf-8") as f:
        return f.read()


def frontmatter(text):
    """(dict, body) of a Markdown file with simple `key: value` YAML frontmatter."""
    m = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", text, re.S)
    if not m:
        raise AssertionError("no YAML frontmatter")
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", k):
            raise AssertionError(f"not a simple key: value line: {line!r}")
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] == '"':
            v = v[1:-1]
        meta[k] = v
    return meta, m.group(2)


def load_toml(path):
    with open(path, "rb") as f:
        data = f.read()
    if tomllib:
        return tomllib.loads(data.decode("utf-8"))
    out = {}   # fallback: key = "..." and key = '''...''' only
    for k, v in re.findall(r'^(\w+) = "(.*)"$', data.decode(), re.M):
        out[k] = v
    for k, v in re.findall(r"^(\w+) = '''\n(.*?)'''", data.decode(), re.M | re.S):
        out[k] = v
    return out


def ae_commands():
    """Command names of the `ae` dispatch (bin/ae, read-only)."""
    src = read("bin/ae")
    block = src[src.rindex('case "$1" in'):]
    names = re.findall(r"^\s{4}([a-z][a-z|-]*)\)", block, re.M)
    return {n.split("|")[0] for n in names if n.split("|")[0] != "help"} | {"help"}


def remote_commands():
    """`ae` commands whose function opens the ssh link or runs a remote command."""
    src = read("bin/ae")
    out, cur = set(), None
    for line in src.splitlines():
        m = re.match(r"^cmd_([a-z_]+)\(\)", line)
        if m:
            cur = m.group(1)
        elif cur and re.search(r"\bensure_link\b|\brsh\b|\brscp\b", line):
            out.add(cur)
    return out


def referenced_paths(text):
    """Repository paths named in backquotes (placeholders and commands left out)."""
    out = set()
    for tok in re.findall(r"`([^`\s]+)`", text):
        tok = tok.rstrip(".,;:")
        if "<" in tok or "*" in tok or tok.startswith(("-", "$", "~", "http")):
            continue
        if re.fullmatch(r"[\w./-]+\.(md|sh|py|json|toml)|[\w.-]+(/[\w.-]+)*/", tok) and "/" in tok + "/":
            out.add(tok)
    return out


class EntryPoints(unittest.TestCase):
    def test_files_and_no_duplicate_loaders(self):
        for rel in ("AGENTS.md", "CLAUDE.md", "agent.md", "templates/AGENTS.md", "templates/CLAUDE.md"):
            self.assertTrue(os.path.isfile(os.path.join(H, rel)), rel)
        # one router per platform: no GEMINI.md (Antigravity would add it), no override file (Codex)
        for rel in ("GEMINI.md", "AGENTS.override.md", ".agents/AGENTS.md", ".agents/GEMINI.md",
                    "templates/GEMINI.md", "templates/AGENTS.override.md"):
            self.assertFalse(os.path.exists(os.path.join(H, rel)), rel)
        # Codex loads one AGENTS.md per directory from the git root down to the working directory:
        # the harness has exactly one outside templates/
        found = [os.path.relpath(os.path.join(d, f), H) for d, ds, fs in os.walk(H)
                 for f in fs if f in ("AGENTS.md", "AGENTS.override.md", "GEMINI.md")
                 and ".git" not in d.split(os.sep)]
        self.assertEqual(sorted(found), ["AGENTS.md", "templates/AGENTS.md"])

    def test_router_rules_in_both(self):
        for rel in ("AGENTS.md", "templates/AGENTS.md"):
            text = " ".join(read(rel).split())
            for rule in ROUTER_RULES:
                self.assertIn(rule, text, f"{rel}: {rule}")
            for cmd in STATE_CHANGING:
                self.assertIn(f"`{cmd}`", text, f"{rel}: state-changing {cmd}")
                self.assertIn(cmd, ae_commands(), f"{rel} names an ae command that does not exist: {cmd}")

    def test_harness_router_maintenance(self):
        text = read("AGENTS.md")
        sec = text[text.index("## 3. Harness maintenance"):text.index("## 4.")]
        for rule in ("Start no research session", "tests/test-babel-integration.sh",
                     "bash tests/run-all.sh", "procedures/harness.md", "ae-watch"):
            self.assertIn(rule, sec)
        self.assertIn("bin/ae -w \"<workspace>\" bootstrap", text)

    def test_host_router(self):
        text = read("templates/AGENTS.md")
        self.assertIn('./slurm-agentic-engineering/bin/ae -w "<workspace>" bootstrap', text)
        self.assertIn("keep it out of git", text)
        sec = text[text.index("## 3."):text.index("## 4.")]
        self.assertIn("Start no research session", sec)
        self.assertIn("Run no `ae` command", sec)

    def test_sizes(self):
        agent = os.path.getsize(os.path.join(H, "agent.md"))
        for rel in ("AGENTS.md", "templates/AGENTS.md"):
            size = os.path.getsize(os.path.join(H, rel))
            self.assertLess(size, CODEX_DOC_LIMIT, rel)
            self.assertLess(size + agent, ANTIGRAVITY_RULE_LIMIT, f"{rel} with its agent.md include")
            self.assertLess(size, 6000, f"{rel} must stay a thin router")

    def test_antigravity_include_resolves(self):
        for rel, base in (("AGENTS.md", H), ("templates/AGENTS.md", os.path.dirname(H))):
            incs = re.findall(r"@\[[^\]]*\]\(([^)]+)\)", read(rel))
            self.assertEqual(len(incs), 1, rel)
            target = os.path.join(base, incs[0])
            if rel.startswith("templates/"):   # rendered at the host root: <host>/slurm-agentic-engineering/agent.md
                self.assertEqual(incs[0], "slurm-agentic-engineering/agent.md")
            else:
                self.assertTrue(os.path.samefile(target, os.path.join(H, "agent.md")))

    def test_paths_named_in_entry_points_exist(self):
        for rel, strip in (("AGENTS.md", ""), ("templates/AGENTS.md", "slurm-agentic-engineering/"),
                           ("CLAUDE.md", "")):
            for p in referenced_paths(read(rel)):
                q = p[len(strip):] if strip and p.startswith(strip) else p
                if q.startswith("research/") or q == "slurm-agentic-engineering/":
                    continue          # host-side examples, not harness paths
                self.assertTrue(os.path.exists(os.path.join(H, q)), f"{rel} names a missing path: {p}")
        for s in SKILLS:
            self.assertIn(s, read("AGENTS.md"))
        for r in ROLES:
            self.assertIn(r, read("AGENTS.md"))


class ClaudeCompatibility(unittest.TestCase):
    def test_claude_md_keeps_import_and_rules(self):
        text = read("CLAUDE.md")
        self.assertEqual(re.findall(r"@[^\s]+", text), ["@agent.md"])
        for kept in ("Read and follow @agent.md", "read those only when its section 11 says so",
                     "never choose one\nyourself", "Start every session with `bin/ae -w <workspace> bootstrap` (read-only)."):
            self.assertIn(kept, text)
        self.assertIn('"Harness maintenance" in `AGENTS.md`', text)
        self.assertIn("## 3. Harness maintenance", read("AGENTS.md"))

    def test_host_claude_template_unchanged(self):
        text = read("templates/CLAUDE.md")
        self.assertIn("@slurm-agentic-engineering/agent.md", text)
        self.assertIn("`./slurm-agentic-engineering/bin/ae -w <workspace> bootstrap` (read-only).", text)
        self.assertNotIn("AGENTS.md", text)

    def test_claude_settings_untouched_shape(self):
        for rel in (".claude/settings.json", "templates/host-settings.local.json"):
            data = json.loads(read(rel))
            self.assertEqual(set(data), {"permissions"}, f"{rel}: no hooks or other keys added")
            self.assertEqual(set(data["permissions"]), {"allow"}, rel)

    def test_claude_reads_claude_md_not_agents_md(self):
        # Claude Code reads AGENTS.md only when no CLAUDE.md is in the working directory or above.
        self.assertTrue(os.path.isfile(os.path.join(H, "CLAUDE.md")))
        self.assertFalse(os.path.exists(os.path.join(H, "CLAUDE.local.md")))


class Contract(unittest.TestCase):
    TITLES = ["Role", "Workspace selection and isolation", "Owner authority and sources of truth",
              "Invariants", "Scientific integrity", "Session start and recovery", "The research loop",
              "Research memory: one home for each fact", "Completion", "Writing standard",
              "Procedures: when you must read them"]

    def test_section_numbers_unchanged(self):
        # ae bootstrap (protected) names agent.md sections 3, 6 and 11 by number
        heads = re.findall(r"^## (\d+)\. (.+)$", read("agent.md"), re.M)
        self.assertEqual(heads, [(str(i + 1), t) for i, t in enumerate(self.TITLES)])

    def test_first_run_steps_unchanged(self):
        # ae bootstrap names first-run steps 2-12 and "step-3 answers" by number
        steps = re.findall(r"^ ?(\d+)\. \*\*", read("procedures/first-run.md"), re.M)
        self.assertEqual(steps, [str(i) for i in range(1, 13)])
        self.assertIn("## Workspace documents", read("procedures/troubleshooting.md"))

    def test_contract_names_the_router_and_monitoring(self):
        text = read("agent.md")
        self.assertIn("(`AGENTS.md`)", text)
        self.assertIn("watch with `ae-watch` (`procedures/monitoring.md`)", text)
        self.assertNotIn("always loaded", text.split("## 1.")[0])

    def test_platform_rules_in_procedures(self):
        mon = " ".join(read("procedures/monitoring.md").split())
        for rule in ("Claude Code does this (unchanged)", "attended mode", "exactly **one** `ae-watch` per workspace",
                     "is agent polling", "& disown"):
            self.assertIn(rule, mon)
        self.assertIn("Never leave it running detached or unwatched", " ".join(read("procedures/submission.md").split()))
        mem = " ".join(read("procedures/memory.md").split())
        self.assertIn("A switch to another agent platform (Codex, Claude Code, Antigravity) ends the session", mem)
        self.assertIn("chat history or memory is never a source", mem)
        self.assertIn("A command blocked by the sandbox", read("procedures/troubleshooting.md"))
        self.assertIn("The tinker is Claude Code", read("procedures/tinkers.md"))
        self.assertNotIn("Claude Code asks each time", read("procedures/migration.md"))


class Skills(unittest.TestCase):
    def test_skill_set_and_metadata(self):
        root = os.path.join(H, ".agents", "skills")
        self.assertEqual(set(os.listdir(root)) - {".DS_Store"}, SKILLS)
        for name in SKILLS:
            path = os.path.join(root, name, "SKILL.md")
            meta, body = frontmatter(read(os.path.relpath(path, H)))
            self.assertEqual(set(meta), {"name", "description"}, name)
            self.assertEqual(meta["name"], name)                     # Codex requires it; Antigravity defaults to the folder
            self.assertRegex(name, r"^[a-z0-9-]{1,64}$")
            self.assertTrue(10 <= len(meta["description"]) <= 1024, name)
            self.assertLessEqual(len(body.split()), 300, f"{name}: a skill routes, it does not copy procedures")
            self.assertTrue(re.search(r"stays? mandatory|`AGENTS\.md` section 3", body), f"{name}: says what stays mandatory")

    def test_skill_references_exist(self):
        for name in SKILLS:
            body = read(f".agents/skills/{name}/SKILL.md")
            refs = referenced_paths(body)
            self.assertTrue(any(r.startswith(("procedures/", "agent.md")) or r == "AGENTS.md" for r in refs), name)
            for p in refs:
                if p.startswith(("handover/", "slurm-agentic-engineering/")):
                    continue
                self.assertTrue(os.path.exists(os.path.join(H, p)), f"{name} names a missing path: {p}")

    def test_skills_start_no_cluster_mutation(self):
        bad = re.compile(r"`(?:bin/)?ae[^`]*\b(submit|cancel|pool|slurm (?:cancel|hold|update|release|requeue)|tinker|launch|accept|prune)\b")
        for name in SKILLS:
            for line in read(f".agents/skills/{name}/SKILL.md").splitlines():
                if bad.search(line):
                    self.fail(f"{name}: a skill must not run a job-control command: {line}")
                if re.search(r"\b(sbatch|scancel|scontrol)\b", line) and not re.search(r"\b(no|never|not)\b", line, re.I):
                    self.fail(f"{name}: raw Slurm command: {line}")


class ReviewerAgents(unittest.TestCase):
    def bodies(self, role):
        codex = load_toml(os.path.join(H, ".codex", "agents", f"{role}.toml"))
        ag_meta, ag_body = frontmatter(read(f".agents/agents/{role}.md"))
        cl_meta, cl_body = frontmatter(read(f".claude/agents/{role}.md"))
        return codex, (ag_meta, ag_body), (cl_meta, cl_body)

    def test_role_set(self):
        for d, ext in ((".codex/agents", ".toml"), (".agents/agents", ".md"), (".claude/agents", ".md")):
            names = {f[:-len(ext)] for f in os.listdir(os.path.join(H, d)) if f.endswith(ext)}
            self.assertEqual(names, ROLES, d)

    def test_codex_toml(self):
        for role in ROLES:
            codex, _, _ = self.bodies(role)
            self.assertEqual(set(codex), {"name", "description", "developer_instructions"}, role)
            self.assertEqual(codex["name"], role)
            # sandbox, approval and MCP keys cannot override the parent in Codex; model stays the parent's
            for k in ("sandbox_mode", "approval_policy", "mcp_servers", "model"):
                self.assertNotIn(k, codex)

    def test_antigravity_md(self):
        for role in ROLES:
            _, (meta, _), _ = self.bodies(role)
            self.assertEqual(meta["name"], role)
            self.assertEqual(meta.get("mainAgent"), "false")
            self.assertEqual(meta.get("subagent"), "true")
            self.assertEqual(meta.get("commandExecutionPolicy"), "off")
            self.assertNotIn("tools", meta)          # a misspelled tool name can hang an Antigravity subagent

    def test_claude_md(self):
        for role in ROLES:
            _, _, (meta, _) = self.bodies(role)
            self.assertEqual(meta["name"], role)
            self.assertEqual([t.strip() for t in meta["tools"].split(",")], ["Read", "Grep", "Glob"])
            self.assertEqual(meta.get("omitClaudeMd"), "true")
            self.assertNotIn("permissionMode", meta)

    def test_identical_role_text(self):
        for role in ROLES:
            codex, (ag_meta, ag_body), (cl_meta, cl_body) = self.bodies(role)
            self.assertEqual(codex["developer_instructions"].strip(), ag_body.strip(), role)
            self.assertEqual(ag_body.strip(), cl_body.strip(), role)
            self.assertEqual(codex["description"], ag_meta["description"])
            self.assertEqual(ag_meta["description"], cl_meta["description"])
            for rule in ("Read only.", "Run no command", "Start no subagent", "Never commit or push"):
                self.assertIn(rule, ag_body, role)


class PlatformDocs(unittest.TestCase):
    def test_command_classes_match_bin_ae(self):
        doc = read("docs/PLATFORMS.md")
        table = doc[doc.index("<!-- command-classes"):]
        table = table[:table.index("\n\n", table.index("| class |"))]
        rows = {}
        for line in table.splitlines():
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) == 2 and cells[0] not in ("class", "---"):
                rows[cells[0]] = re.findall(r"`(ae(?:-[a-z]+)?(?: [a-z]+)?)`", cells[1])
        named = [c for cs in rows.values() for c in cs]
        self.assertEqual(len(named), len(set(named)), "a command is in two classes")
        cmds = {f"ae {c}" for c in ae_commands()}
        self.assertEqual({c for c in named if c.startswith("ae ")}, cmds)
        cluster = set(rows["reaches the cluster over ssh"])
        for c in remote_commands():
            if c in ae_commands():
                self.assertIn(f"ae {c}", cluster, f"ae {c} reaches the cluster")
        for c in ("ae-watch", "ae-capacity", "ae-topup"):
            self.assertIn(c, cluster)
        self.assertEqual(set(rows["offline, read-only"]), {"ae help", "ae paths", "ae bootstrap"})

    def test_links_resolve(self):
        files = ["AGENTS.md", "docs/PLATFORMS.md", "docs/DEFERRED-CLUSTER-IMPLEMENTATION.md",
                 "docs/OFFLINE-COMPATIBILITY-VALIDATION.md", "README.md"]
        for rel in files:
            for link in re.findall(r"\]\(([^)#]+)\)", read(rel)):
                if link.startswith(("http", "<", "mailto:")):
                    continue
                self.assertTrue(os.path.exists(os.path.join(H, os.path.dirname(rel), link)), f"{rel}: {link}")

    def test_deferred_items_complete(self):
        text = read("docs/DEFERRED-CLUSTER-IMPLEMENTATION.md")
        items = re.split(r"^## (D\d+)\. ", text, flags=re.M)[1:]
        ids = items[0::2]
        self.assertEqual(ids, [f"D{i}" for i in range(1, len(ids) + 1)])
        fields = ("Current behaviour", "Desired behaviour", "Reason for deferral", "Affected files and symbols",
                  "Proposed implementation", "Dependencies", "Risks", "Required local tests",
                  "Required real-cluster tests", "Acceptance criteria", "Rollback", "Priority and order")
        for did, body in zip(ids, items[1::2]):
            for i, f in enumerate(fields, 1):
                self.assertRegex(body, rf"(?m)^{i}\. \*\*{re.escape(f)}\.\*\*", f"{did}: {f}")
            self.assertIn(f"| {did} |", text, f"{did} is in the order table")
        for doc in ("docs/PLATFORMS.md", "docs/OFFLINE-COMPATIBILITY-VALIDATION.md"):
            for ref in set(re.findall(r"\b(D\d+)\b", read(doc))):
                self.assertIn(ref, ids, f"{doc} names {ref}")

    def test_engine_reads_no_platform_file(self):
        # the offline phase must not change what the engine reads or runs
        for rel in ("bin/ae", "bin/ae-watch", "bin/ae-capacity", "bin/ae-topup", "lib/preamble.sh",
                    "lib/standby.sh", "lib/tinker-launch.sh", "lib/workspace.sh"):
            text = read(rel)
            for name in ("AGENTS.md", ".agents", ".codex", ".claude/agents", "PLATFORMS.md", "test_platforms"):
                self.assertNotIn(name, text, f"{rel} reads {name}")

    def test_config_examples_parse(self):
        text = read("docs/PLATFORMS.md")
        blocks = re.findall(r"```toml\n(.*?)```", text, re.S)
        self.assertTrue(blocks)
        for b in blocks:
            src = "\n".join(line[2:] if line.startswith("  ") else line for line in b.splitlines())
            if tomllib:
                cfg = tomllib.loads(src)
                self.assertEqual(cfg["sandbox_mode"], "workspace-write")
                self.assertEqual(cfg["approval_policy"], "on-request")
                self.assertIs(cfg["sandbox_workspace_write"]["network_access"], False)
        for bad in ("--full-auto", "danger-full-access\"", "approval_policy = \"never\"", "network_access = true"):
            self.assertNotIn(bad, "\n".join(blocks))


class HostInstall(unittest.TestCase):
    """Runs the documented host AGENTS.md install in throwaway repositories."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.snippet = self.extract()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def extract():
        doc = read("docs/PLATFORMS.md")
        i = doc.index("<!-- host-agents-install")
        return re.search(r"```bash\n(.*?)```", doc[i:], re.S).group(1)

    def git(self, cwd, *args):
        return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd,
                              capture_output=True, text=True, check=True).stdout

    def host(self, name="host ü dir", harness_link=False):
        """A host repository with one commit and the harness files that the router names."""
        host = os.path.join(self.tmp, name)
        os.makedirs(host)
        self.git(host, "init", "-q")
        with open(os.path.join(host, "main.py"), "w") as f:
            f.write("print(1)\n")
        self.git(host, "add", "-A")
        self.git(host, "commit", "-q", "-m", "init")
        hdir = os.path.join(self.tmp, "harness copy") if harness_link else os.path.join(host, "slurm-agentic-engineering")
        for rel in ("templates/AGENTS.md", "agent.md", "docs/PLATFORMS.md", "procedures/monitoring.md",
                    "bin/ae", ".agents/skills/ae-session/SKILL.md"):
            os.makedirs(os.path.dirname(os.path.join(hdir, rel)), exist_ok=True)
            shutil.copy2(os.path.join(H, rel), os.path.join(hdir, rel))
        if harness_link:
            os.symlink(hdir, os.path.join(host, "slurm-agentic-engineering"))
        with open(os.path.join(host, ".git", "info", "exclude"), "a") as f:
            f.write("/slurm-agentic-engineering\n")
        return host

    def run_snippet(self, cwd):
        return subprocess.run(["bash", "-c", self.snippet], cwd=cwd, capture_output=True, text=True)

    def exclude_lines(self, host):
        path = self.git(host, "rev-parse", "--git-path", "info/exclude").strip()
        with open(os.path.join(host, path)) as f:
            return f.read().splitlines()

    def test_fresh_install_is_clean_and_idempotent(self):
        host = self.host()
        r = self.run_snippet(host)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("installed AGENTS.md", r.stdout)
        with open(os.path.join(host, "AGENTS.md"), "rb") as a, open(os.path.join(H, "templates/AGENTS.md"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        self.assertEqual(self.git(host, "status", "--porcelain"), "")    # never dirties the tree for ae submit
        r2 = self.run_snippet(host)
        self.assertIn("exists: left unchanged", r2.stdout)
        self.assertEqual(self.exclude_lines(host).count("/AGENTS.md"), 1)
        self.assertEqual(self.git(host, "status", "--porcelain"), "")
        # the harness files the installed router names resolve from the host root
        text = open(os.path.join(host, "AGENTS.md"), encoding="utf-8").read()
        for p in ("slurm-agentic-engineering/agent.md", "./slurm-agentic-engineering/bin/ae",
                  "slurm-agentic-engineering/docs/PLATFORMS.md",
                  "slurm-agentic-engineering/procedures/monitoring.md"):
            self.assertIn(p, text)
            self.assertTrue(os.path.isfile(os.path.join(host, p)), p)
        inc = re.search(r"@\[[^\]]*\]\(([^)]+)\)", text).group(1)
        self.assertTrue(os.path.samefile(os.path.join(host, inc),
                                         os.path.join(host, "slurm-agentic-engineering", "agent.md")))

    def test_existing_owner_file_untouched(self):
        host = self.host()
        for kind in ("file", "symlink"):
            dst = os.path.join(host, "AGENTS.md")
            if os.path.lexists(dst):
                os.remove(dst)
            if kind == "file":
                with open(dst, "w") as f:
                    f.write("# the owner's own instructions\n")
            else:
                os.symlink("elsewhere.md", dst)
            before = self.exclude_lines(host)
            r = self.run_snippet(host)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("left unchanged", r.stdout)
            if kind == "file":
                self.assertEqual(open(dst).read(), "# the owner's own instructions\n")
                self.assertIn("?? AGENTS.md", self.git(host, "status", "--porcelain"))   # not hidden from the owner
            else:
                self.assertEqual(os.readlink(dst), "elsewhere.md")
            self.assertEqual(self.exclude_lines(host), before)

    def test_symlinked_harness_and_linked_worktree(self):
        host = self.host(name="host link", harness_link=True)
        r = self.run_snippet(host)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(host, "slurm-agentic-engineering", "agent.md")))
        self.assertEqual(self.git(host, "status", "--porcelain"), "")
        wt = os.path.join(self.tmp, "wt ü")
        self.git(host, "worktree", "add", "-q", "-b", "side", wt)
        os.symlink(os.path.join(host, "slurm-agentic-engineering"), os.path.join(wt, "slurm-agentic-engineering"))
        r = self.run_snippet(wt)          # .git is a file here: the exclude goes to the common dir
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")

    def test_paths_in_installed_router_resolve(self):
        text = read("templates/AGENTS.md")
        for p in referenced_paths(text):
            if p.startswith(("slurm-agentic-engineering/", "./slurm-agentic-engineering/")):
                q = p.split("slurm-agentic-engineering/", 1)[1]
                if q == "" or "<" in q:
                    continue
                self.assertTrue(os.path.exists(os.path.join(H, q)), f"templates/AGENTS.md names {p}")


class Migration(unittest.TestCase):
    def test_harness_entries_cover_the_harness(self):
        for n in ("AGENTS.md", ".agents", ".codex", ".claude", "CLAUDE.md", "agent.md"):
            self.assertIn(n, MW.HARNESS_ENTRIES)
        if not os.path.isdir(os.path.join(H, ".git")):
            self.skipTest("not a git checkout")
        tracked = subprocess.run(["git", "-C", H, "ls-files"], capture_output=True, text=True, check=True).stdout
        top = {line.split("/")[0] for line in tracked.splitlines() if line}
        self.assertEqual(top - MW.HARNESS_ENTRIES, set(),
                         "a tracked harness entry would be listed as 'not migrated' when migrating from the harness")


if __name__ == "__main__":
    unittest.main(verbosity=2)
