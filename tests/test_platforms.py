#!/usr/bin/env python3
"""Offline tests for multi-platform support (stdlib only): python3 tests/test_platforms.py

Static checks of the agent entry points (AGENTS.md, CLAUDE.md), the shared skills, the reviewer
agents for Codex, Antigravity, Claude Code and Grok Build, and the platform documentation. The
documented start commands and the host AGENTS.md install run in throwaway directories with stub
`codex`, `agy` and `grok` programs. A file that parses here is not proof that a vendor runtime
loads it: the manual checks are in docs/OFFLINE-COMPATIBILITY-VALIDATION.md. Nothing here starts
an agent, reaches a network or touches a real workspace.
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
except ImportError:  # older Python: a strict reader for the two string forms these files use
    tomllib = None

SKILLS = {"ae-session", "ae-monitor", "ae-handover", "harness-maintenance"}
ROLES = {"research-reviewer", "harness-reviewer"}
CODEX_DOC_LIMIT = 32 * 1024        # Codex project_doc_max_bytes default
ANTIGRAVITY_RULE_LIMIT = 24000     # Antigravity bytes per rule file, after includes
# ae subcommands that change state on the laptop, the git remote or the cluster
STATE_CHANGING = ("init", "setup", "submit", "cancel", "pool", "slurm", "investigate", "tinker",
                  "launch", "accept", "harvest", "ack", "prune")
# Phrases that every AGENTS.md router must keep (role routing, intent, bootstrap, recovery).
ROUTER_RULES = (
    "COMPUTE-SIDE TINKERING AGENT", "delegated reviewer", "research orchestrator",
    "If its full text is not in", "after a compaction", "switch from another agent platform",
    "sections 4 and 11", "says whether to create or to resume", "Never choose, switch to or create",
    "bootstrap` (read-only, offline)", "STOP", "A skill never replaces a procedure",
    "one `ae-watch` per workspace", "attended mode", "Never poll", "Never try them inside the sandbox",
    "Start no research session", "`ae-topup`",
)
DOC_FILES = (["README.md", "AGENTS.md", "CLAUDE.md"] + [f"docs/{f}" for f in sorted(os.listdir(os.path.join(H, "docs")))]
             + [f"procedures/{f}" for f in sorted(os.listdir(os.path.join(H, "procedures")))]
             + [f".agents/skills/{d}/SKILL.md" for d in sorted(os.listdir(os.path.join(H, ".agents", "skills")))])


def read(rel):
    with open(os.path.join(H, rel), encoding="utf-8") as f:
        return f.read()


def frontmatter(text):
    """(dict, body) of a Markdown file with flat `key: value` YAML frontmatter.

    Strict on purpose: an unquoted value that real YAML would reject or cut (`: ` or ` #` in it)
    fails, and booleans keep their bare form, so a quoted "false" is not mistaken for false."""
    m = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", text, re.S)
    if not m:
        raise AssertionError("no YAML frontmatter")
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(":")
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", k) or not v.startswith(" "):
            raise AssertionError(f"not a flat key: value line: {line!r}")
        v = v.strip()
        if v.startswith('"'):
            if not (len(v) >= 2 and v.endswith('"')) or '"' in v[1:-1] or "\\" in v:
                raise AssertionError(f"bad double-quoted value: {line!r}")
            v = ("str", v[1:-1])
        elif v in ("true", "false"):
            v = ("bool", v == "true")
        else:
            if ": " in v or " #" in v or v[:1] in "[{&*!|>'%@`":
                raise AssertionError(f"unquoted value that YAML would misread: {line!r}")
            v = ("str", v)
        if k in meta:
            raise AssertionError(f"duplicate key {k}")
        meta[k] = v
    return meta, m.group(2)


def load_toml(path):
    with open(path, "rb") as f:
        data = f.read().decode("utf-8")
    if tomllib:
        return tomllib.loads(data)
    out = {}
    for m in re.finditer(r"^(\w+) = '''\n(.*?)'''\n", data, re.M | re.S):
        out[m.group(1)] = m.group(2)
    rest = re.sub(r"^(\w+) = '''\n.*?'''\n", "", data, flags=re.M | re.S)
    for line in rest.splitlines():
        m = re.fullmatch(r'(\w+) = "([^"\\]*)"', line)
        if not m:
            raise AssertionError(f"{path}: line the fallback reader does not accept: {line!r}")
        out[m.group(1)] = m.group(2)
    return out


BIN_AE = read("bin/ae")


def _dispatch():
    """The `ae` dispatch block: the line `case "${1:-help}" in` up to its `esac` (bin/ae, read-only).
    An earlier one-line `case "${1:-help}" in ... esac` selects the workspace; it is not matched."""
    m = re.search(r'^case "\$\{1:-help\}" in\n(.*?)^esac$', BIN_AE, re.M | re.S)
    return m.group(1)


def _functions():
    """{name: body} of every `cmd_*` function in bin/ae."""
    out, cur = {}, None
    for line in BIN_AE.splitlines():
        m = re.match(r"^cmd_([a-z_]+)\(\)", line)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif re.match(r"^([a-z_]+\(\)|\})", line):     # another function, or this one's closing brace
            cur = None
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


AE_COMMANDS = {n.split("|")[0] for n in re.findall(r"^\s+([a-z][a-z|-]*)\)\s", _dispatch(), re.M)}


def remote_commands():
    """`ae` commands that open the ssh link or run a remote command, directly or through other
    cmd_* functions (calls are followed to any depth). A static heuristic: a call through a
    helper that is not a cmd_* function is not followed."""
    funcs = _functions()
    direct = {n for n, body in funcs.items() if re.search(r"\b(ensure_link|rsh|rscp)\b", body)}
    calls = {n: set(re.findall(r"\bcmd_([a-z_]+)\b", body)) & set(funcs) for n, body in funcs.items()}
    remote, changed = set(direct), True
    while changed:
        changed = False
        for n, cs in calls.items():
            if n not in remote and cs & remote:
                remote.add(n)
                changed = True
    return remote & AE_COMMANDS


def referenced_paths(text):
    """Repository paths named in backquotes (placeholders, options and commands left out)."""
    out = set()
    for tok in re.findall(r"`([^`\s]+)`", text):
        tok = tok.rstrip(".,;:")
        if "<" in tok or "*" in tok or tok.startswith(("-", "$", "~", "http", "@")):
            continue
        if re.fullmatch(r"[\w./-]+\.(md|sh|py|json|toml)", tok) or re.fullmatch(r"[\w.-]+(/[\w.-]+)*/", tok):
            out.add(tok)
    return out


def platforms_section(title):
    doc = read("docs/PLATFORMS.md")
    i = doc.index(f"\n## {title}")
    j = doc.find("\n## ", i + 1)
    return doc[i:j if j > 0 else None]


class EntryPoints(unittest.TestCase):
    def test_files_and_no_duplicate_loaders(self):
        for rel in ("AGENTS.md", "CLAUDE.md", "agent.md", "templates/AGENTS.md", "templates/CLAUDE.md"):
            self.assertTrue(os.path.isfile(os.path.join(H, rel)), rel)
        # one router per platform: no GEMINI.md (Antigravity would add it), no override file (Codex)
        # Codex loads one AGENTS.md per directory from the git root down to the working directory
        found = [os.path.relpath(os.path.join(d, f), H) for d, ds, fs in os.walk(H)
                 for f in fs if f in ("AGENTS.md", "AGENTS.override.md", "GEMINI.md")
                 and ".git" not in d.split(os.sep)]
        self.assertEqual(sorted(found), ["AGENTS.md", "templates/AGENTS.md"])
        # Claude Code reads AGENTS.md only when no CLAUDE.md is in the working directory or above
        self.assertFalse(os.path.exists(os.path.join(H, "CLAUDE.local.md")))

    def test_router_rules_in_both(self):
        for rel in ("AGENTS.md", "templates/AGENTS.md"):
            text = " ".join(read(rel).split())
            for rule in ROUTER_RULES:
                self.assertIn(rule, text, f"{rel}: {rule}")
            for cmd in STATE_CHANGING:
                self.assertIn(f"`{cmd}`", text, f"{rel}: state-changing {cmd}")
                self.assertIn(cmd, AE_COMMANDS, f"{rel} names an ae command that does not exist: {cmd}")

    def test_harness_router_maintenance(self):
        text = read("AGENTS.md")
        sec = text[text.index("## Harness maintenance"):text.index("## Skills and reviewer agents")]
        for rule in ("only outside a study", "Start no research session", "tests/test-babel-integration.sh",
                     "bash tests/run-all.sh", "bash tests/check-offline-phase.sh", "procedures/harness.md",
                     "ae-watch", "whether a study uses this harness checkout", "A request to review approves no change",
                     '"offline, read-only"'):
            self.assertIn(rule, " ".join(sec.split()))
        self.assertIn('bin/ae -w "<workspace>" bootstrap', text)
        self.assertIn("follow `procedures/harness.md` in full", " ".join(text.split()))

    def test_live_qualification_is_separate(self):
        for rel in ("AGENTS.md", "CLAUDE.md", "docs/PLATFORMS.md",
                    ".agents/skills/harness-maintenance/SKILL.md"):
            self.assertIn('"Live qualification"', read(rel), rel)
        procedure = read("procedures/harness.md").split("\n## Live qualification\n", 1)[1]
        for phrase in ("Ordinary harness maintenance uses the offline suites",
                       "explicit\nowner approval", "outside all study workspaces",
                       "before submission", "Limit cleanup to resources created by this run"):
            self.assertIn(" ".join(phrase.split()), " ".join(procedure.split()))
        self.assertNotIn("test-babel-integration.sh",
                         "\n".join(line for line in read("tests/run-all.sh").splitlines()
                                   if not line.startswith("#")))

    def test_integration_refuses_missing_or_ambiguous_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "unexpected-ssh")
            ssh = os.path.join(tmp, "ssh")
            with open(ssh, "w") as f:
                f.write('#!/bin/sh\nprintf called > "$AE_TEST_SSH_MARKER"\nexit 91\n')
            os.chmod(ssh, 0o700)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"],
                       AE_TEST_SSH_MARKER=marker, IT_LIVE="1", AE_IT_DEADLINE="9999999999")
            for args in ([], ["--help"], ["--live", "--extra"], ["--live-child"]):
                with self.subTest(args=args):
                    result = subprocess.run(["bash", os.path.join(H, "tests/test-babel-integration.sh"),
                                             *args], env=env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("requires --live", result.stderr)
                    self.assertFalse(os.path.lexists(marker))

    def test_routers_agree(self):
        # the "Research orchestration" steps of both routers are one text with two path prefixes
        def steps(rel):
            text = read(rel)
            sec = text[text.index("## Research orchestration"):]
            sec = sec[:re.search(r"\n\n(?!\d)", sec[sec.index("\n1. "):]).start() + sec.index("\n1. ")]
            sec = sec.replace("./slurm-agentic-engineering/", "").replace("slurm-agentic-engineering/", "")
            return " ".join(sec.split())
        self.assertEqual(steps("AGENTS.md"), steps("templates/AGENTS.md"))

    def test_host_router(self):
        text = read("templates/AGENTS.md")
        self.assertIn('./slurm-agentic-engineering/bin/ae -w "<workspace>" bootstrap', text)
        self.assertIn("keep it out of git", text)
        sec = " ".join(text[text.index("## Ordinary project work"):text.index("## Skills")].split())
        for rule in ("Start no research session", "Run no `ae` command", "A change to code that a study runs is study work",
                     "next `ae submit` pins the new code"):
            self.assertIn(rule, sec)

    def test_sizes(self):
        agent = os.path.getsize(os.path.join(H, "agent.md"))
        for rel in ("AGENTS.md", "templates/AGENTS.md"):
            size = os.path.getsize(os.path.join(H, rel))
            self.assertLess(size, CODEX_DOC_LIMIT, rel)
            self.assertLess(size + agent, ANTIGRAVITY_RULE_LIMIT, f"{rel} with its agent.md include")
            self.assertLess(size, 7000, f"{rel} must stay a thin router")

    def test_antigravity_include_last(self):
        # the include goes last, so the inlined contract's sections never interleave with the router's
        for rel, want in (("AGENTS.md", "agent.md"), ("templates/AGENTS.md", "slurm-agentic-engineering/agent.md")):
            text = read(rel)
            incs = re.findall(r"@\[[^\]]*\]\(([^)]+)\)", text)
            self.assertEqual(incs, [want], rel)
            self.assertTrue(text.rstrip().endswith(f"@[{want}]({want})"), f"{rel}: include is not last")

    def test_paths_named_in_entry_points_exist(self):
        for rel, strip in (("AGENTS.md", ""), ("templates/AGENTS.md", "slurm-agentic-engineering/"),
                           ("CLAUDE.md", "")):
            for p in referenced_paths(read(rel)):
                q = p[len(strip):] if strip and p.startswith(strip) else p
                if q.startswith("research/") or q in ("slurm-agentic-engineering/", ""):
                    continue          # host-side examples, not harness paths
                self.assertTrue(os.path.exists(os.path.join(H, q)), f"{rel} names a missing path: {p}")
        for name in SKILLS | ROLES:
            self.assertIn(name, read("AGENTS.md"))


class ClaudeCompatibility(unittest.TestCase):
    def test_claude_md_keeps_import_and_rules(self):
        text = read("CLAUDE.md")
        self.assertEqual(re.findall(r"@[^\s]+", text), ["@agent.md"])
        for kept in ("Read and follow @agent.md", "read those only when its section 11 says so",
                     "never choose one\nyourself", "Start every session with `bin/ae -w <workspace> bootstrap` (read-only)."):
            self.assertIn(kept, text)
        flat = " ".join(text.split())
        self.assertIn('outside a study, start no research session: follow "Harness maintenance" in `AGENTS.md`', flat)
        self.assertIn("\n## Harness maintenance\n", read("AGENTS.md"))

    def test_host_claude_template_unchanged(self):
        text = read("templates/CLAUDE.md")
        self.assertIn("@slurm-agentic-engineering/agent.md", text)
        self.assertIn("`./slurm-agentic-engineering/bin/ae -w <workspace> bootstrap` (read-only).", text)
        self.assertNotIn("AGENTS.md", text)

    def test_claude_preapproves_only_named_offline_test_paths(self):
        commands = set(re.findall(r'"((?:bash|python3) tests/[\w.-]+)"', read("tests/run-all.sh")))
        commands.update(("bash tests/run-all.sh", "bash tests/check-offline-phase.sh"))
        for rel in (".claude/settings.json", "templates/host-settings.local.json"):
            allow = json.loads(read(rel))["permissions"]["allow"]
            prefixes = ("", "slurm-agentic-engineering/") if rel.startswith(".claude/") else ("slurm-agentic-engineering/",)
            expected = {f"Bash({cli} {prefix}{path})"
                        for cmd in commands for cli, path in [cmd.split()] for prefix in prefixes}
            self.assertEqual({rule for rule in allow if "tests/" in rule}, expected, rel)

    def test_claude_settings_untouched_shape(self):
        for rel in (".claude/settings.json", "templates/host-settings.local.json"):
            data = json.loads(read(rel))
            self.assertEqual(set(data), {"permissions"}, f"{rel}: no hooks or other keys added")
            self.assertEqual(set(data["permissions"]), {"allow"}, rel)


class GrokCompatibility(unittest.TestCase):
    def test_claude_entry_point_unchanged_for_grok(self):
        text = read("CLAUDE.md")
        self.assertEqual(re.findall(r"@[^\s]+", text), ["@agent.md"])
        self.assertNotIn("Grok", text)
        # The owner asked for project ask rules. .grok holds those and no second contract.
        found = [os.path.relpath(os.path.join(d, f), H) for d, _ds, fs in os.walk(os.path.join(H, ".grok")) for f in fs]
        self.assertEqual(found, [os.path.join(".grok", "config.toml")])

    def grok_rules(self):
        body = [line.strip() for line in read(".grok/config.toml").splitlines()
                if line.strip() and not line.strip().startswith("#")]
        self.assertEqual((body[:2], body[-1]), (["[permission]", "ask = ["], "]"))
        rules = [re.fullmatch(r'"(Bash\([^"\\]+\))",', line).group(1) for line in body[2:-1]]
        self.assertEqual(len(rules), len(set(rules)))
        if tomllib:
            self.assertEqual(tomllib.loads(read(".grok/config.toml")), {"permission": {"ask": rules}})
        return rules

    def test_grok_ask_rules_cover_every_cluster_command(self):
        rules = self.grok_rules()
        tools = sorted(os.listdir(os.path.join(H, "bin")))
        self.assertIn("ae", tools)
        for tool in tools + ["ssh", "scp", "sftp", "rsync", "sbatch", "srun", "scancel", "scontrol", "salloc"]:
            self.assertIn(f"Bash({tool}:*)", rules)
        self.assertIn("Bash(*test-babel-integration.sh*)", rules)
        for shell in ("bash", "sh", "zsh", "exec", "eval", "command", "source", "caffeinate"):
            for form in ("*bin*ae*", "ae*", "*/ae*", "* ae*"):
                self.assertIn(f"Bash({shell} {form})", rules)

    def test_grok_ask_rules_override_claude_allow_rules_only_for_cluster_commands(self):
        import fnmatch
        rules = [rule[5:-1] for rule in self.grok_rules()]

        def asks(command):
            program = os.path.basename(command.split()[0])
            return any(program == r[:-2] if r.endswith(":*") else fnmatch.fnmatchcase(command, r) for r in rules)
        for rel in (".claude/settings.json", "templates/host-settings.local.json"):
            for rule in json.loads(read(rel))["permissions"]["allow"]:
                command = rule[5:-1].replace("*", "-w x submit y")
                cluster = os.path.basename(command.split()[0]).startswith("ae")
                self.assertEqual(asks(command), cluster, rule)
        for command in ("bash bin//ae -w x", "bash -n +n bin/./ae", "bash -n +n ae", "bash ./ae", "sh /h/bin/ae"):
            self.assertTrue(asks(command), command)
        self.assertFalse(asks("bash -n lib/preamble.sh"))
        for launcher in ("eval", "caffeinate -i", "watch -n 5"):
            for rule in rules:
                if rule.endswith(":*") and not rule.startswith("ae"):
                    self.assertTrue(asks(f"{launcher} {rule[:-2]}"), (launcher, rule))
                    self.assertTrue(asks(f"{launcher} '{rule[:-2]} x'"), (launcher, rule))

    def test_grok_host_copy_install(self):
        doc = read("docs/PLATFORMS.md")
        snippet = re.search(r"```bash\n(.*?)```", doc[doc.index("<!-- host-grok-install"):], re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            host = os.path.join(tmp, "host dir")
            os.makedirs(os.path.join(host, "slurm-agentic-engineering", ".grok"))
            shutil.copy(os.path.join(H, ".grok/config.toml"), os.path.join(host, "slurm-agentic-engineering/.grok/"))

            def git(*args):
                return subprocess.run(["git", *args], cwd=host, capture_output=True, text=True, check=True).stdout

            def run(cwd=host):
                return subprocess.run(["bash", "-c", snippet], cwd=cwd, capture_output=True, text=True)
            git("init", "-q")
            with open(os.path.join(host, ".git/info/exclude"), "a") as f:
                f.write("/slurm-agentic-engineering\n")
            inner = os.path.join(host, "inner")
            os.makedirs(os.path.join(inner, "slurm-agentic-engineering", ".grok"))
            shutil.copy(os.path.join(H, ".grok/config.toml"), os.path.join(inner, "slurm-agentic-engineering/.grok/"))
            self.assertIn("run from the host Git root", run(inner).stderr)
            shutil.rmtree(inner)
            target = os.path.join(host, ".grok")
            os.symlink(tmp, target)
            self.assertNotEqual(run().returncode, 0)
            os.unlink(target)
            self.assertIn("installed .grok/config.toml", run().stdout)
            self.assertEqual(git("status", "--porcelain"), "")
            with open(os.path.join(target, "config.toml")) as f:
                self.assertEqual(f.read(), read(".grok/config.toml"))
            with open(os.path.join(target, "config.toml"), "w") as f:
                f.write("# mine\n")
            self.assertIn("left unchanged", run().stdout)
            with open(os.path.join(target, "config.toml")) as f:
                self.assertEqual(f.read(), "# mine\n")

    def test_grok_route_keeps_one_contract(self):
        text = " ".join(read("AGENTS.md").split())
        for phrase in ("Grok Build", "Follow this file for the role", "`@agent.md` does not expand",
                       "If the full text of `agent.md` is not in your context, read it"):
            self.assertIn(phrase, text)
        host = " ".join(read("templates/AGENTS.md").split())
        self.assertIn("Grok Build", host)
        plat = " ".join(read("docs/PLATFORMS.md").split())
        for phrase in ("grok --permission-mode default", ".claude/settings.json", "66 allow rules",
                       "attended mode", "did not load lowercase `agent.md`",
                       "Do not add a `.grok/` copy of the contract"):
            self.assertIn(phrase, plat)
        self.assertIn("Grok Build", read("procedures/monitoring.md"))

    def test_grok_approvals_and_reviewers(self):
        grok = " ".join(platforms_section("Grok Build").split())
        for tool in ("ae", "ae-watch", "ae-capacity", "ae-topup"):
            self.assertIn(f'"Bash({tool}:*)"', grok)
        self.assertIn("It does not read `.agents/agents/`", grok)
        self.assertIn("MCP tools", grok)
        self.assertIn("read `agent.md` if its full text is missing. Then run `ae bootstrap`", grok)
        plat = read("docs/PLATFORMS.md")
        self.assertIn("(Codex, Antigravity App) |", plat)
        self.assertNotIn("Grok `--permission-mode default` |", plat)

    def test_grok_wake_and_host_router(self):
        mon = " ".join(read("procedures/monitoring.md").split())
        self.assertIn("does not wake you (Codex; see", mon)
        self.assertIn("Grok Build wakes you when a background command exits, after your turn ends", mon)
        self.assertIn("| Grok Build | `ae-watch`: background task", read("docs/PLATFORMS.md"))
        self.assertIn("Codex or Grok Build at the host root", read("procedures/first-run.md"))

    def test_no_false_default_tinker(self):
        for rel in ("README.md", "docs/PLATFORMS.md", "docs/OPERATOR.md", "docs/REFERENCE.md"):
            self.assertNotRegex(" ".join(read(rel).split()), r"default (tinker )?remains Claude Code", rel)

    def test_grok_worker_docs(self):
        tinkers = " ".join(read("procedures/tinkers.md").split())
        for phrase in ("Grok never uses `AE_WORKER_AUTH_FILE`", "has not passed the worker canary test",
                       "tests/integration/grok_canary.py"):
            self.assertIn(phrase, tinkers)
        self.assertTrue(os.path.isfile(os.path.join(H, "tests/integration/grok_canary.py")))
        plan = " ".join(read("docs/DEFERRED-CLUSTER-IMPLEMENTATION.md").split())
        for phrase in ("## D24. Grok 5", "`POST /v1/responses`", '`api_backend = "responses"`'):
            self.assertIn(phrase, plan)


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

    def test_contract_scope_and_routing(self):
        text = read("agent.md")
        flat = " ".join(text.split())
        self.assertIn("Other roles follow `AGENTS.md`.", flat)
        self.assertIn("an `ae:` or sandbox error", flat)
        # the session-start check of harness.md step 6 is routed by the contract, read on every platform
        self.assertIn("| `procedures/harness.md` | session start (step 6); before you change any harness file", flat)
        self.assertNotIn("always loaded", text.split("## 1.")[0])

    def test_platform_rules_in_procedures(self):
        mon = " ".join(read("procedures/monitoring.md").split())
        for rule in ("Claude Code does this (unchanged)", "attended mode", "Codex, Grok Build",
                     "exactly **one** `ae-watch` per workspace",
                     "is agent polling", "& disown", "To re-arm your own watcher after it exited, do not ask",
                     "Set `--max-hours` below the time to the nearest standby renewal",
                     "ps -eo pid,args | grep '[a]e-watch'", "The list can omit processes outside a sandbox",
                     "arm none and ask the owner"):
            self.assertIn(rule, mon)
        self.assertNotIn("pgrep", mon)
        sub = " ".join(read("procedures/submission.md").split())
        for rule in ("Use an attended terminal and monitor its output", "pauses for reconciliation if a submission returns no job ID",
                     "Run at most one per workspace", "Both modes use the workspace lease and record intent",
                     "Brief status omits jobs missing from the ledger"):
            self.assertIn(rule, sub)
        self.assertNotIn("can revisit an entry if submission returned no job ID", sub)
        mem = " ".join(read("procedures/memory.md").split())
        self.assertIn("A switch to another agent platform (Codex, Claude Code, Antigravity, Grok Build) ends the session", mem)
        self.assertIn("chat history or memory is never a source", mem)
        tr = " ".join(read("procedures/troubleshooting.md").split())
        self.assertIn("A command blocked by the sandbox", tr)
        self.assertIn("usually did not reach the cluster", tr)
        tinkers = read("procedures/tinkers.md")
        self.assertIn("Select Codex or Claude Code", tinkers)
        self.assertIn("ae checkpoint <id> --attempt <ID>", tinkers)
        self.assertIn("ae accept <id> --expected-head <SHA>", tinkers)
        self.assertNotIn("Claude Code asks each time", read("procedures/migration.md"))
        self.assertIn("Babel-self-tests: due", read("procedures/harness.md"))

    def test_engine_list_has_one_home(self):
        # procedures/harness.md step 4 defines the engine; the offline-phase guard covers all of it
        hm = " ".join(read("procedures/harness.md").split())
        step = hm[hm.index("4. The engine is"):hm.index("After a change to the engine")]
        engine = {p.rstrip("/") for p in re.findall(r"`([^`]+)`", step)}
        guard = read("tests/check-offline-phase.sh")
        guarded = set(re.search(r"GUARDED=\((.*?)\)", guard, re.S).group(1).split())
        self.assertTrue(engine)
        self.assertEqual(engine - guarded, set(), "an engine path is not guarded")
        for rel in ([f".agents/skills/{s}/SKILL.md" for s in SKILLS] + [f".agents/agents/{r}.md" for r in ROLES]
                    + ["docs/REFERENCE.md", "docs/DEFERRED-CLUSTER-IMPLEMENTATION.md"]):
            text = " ".join(read(rel).split())
            self.assertNotIn("templates/previous", text, f"{rel} copies the engine list; point to step 4")
            self.assertNotRegex(text, r"changes? (to )?`bin/` or `lib/`", f"{rel} states the old engine scope")


class Skills(unittest.TestCase):
    def test_skill_set_and_metadata(self):
        root = os.path.join(H, ".agents", "skills")
        self.assertEqual(set(os.listdir(root)) - {".DS_Store"}, SKILLS)
        for name in SKILLS:
            meta, body = frontmatter(read(f".agents/skills/{name}/SKILL.md"))
            self.assertEqual(set(meta), {"name", "description"}, name)
            self.assertEqual(meta["name"], ("str", name))      # Codex requires it; Antigravity defaults to the folder
            self.assertRegex(name, r"^[a-z0-9-]{1,64}$")
            kind, desc = meta["description"]
            self.assertEqual(kind, "str")
            self.assertTrue(40 <= len(desc) <= 1024, name)
            self.assertIn("Not ", desc, f"{name}: say when not to use it")
            self.assertLessEqual(len(body.split()), 300, f"{name}: a skill routes, it does not copy procedures")
            self.assertRegex(body, r"stays? mandatory", f"{name}: says what stays mandatory")

    def test_skill_references_exist(self):
        for name in SKILLS:
            body = read(f".agents/skills/{name}/SKILL.md")
            refs = referenced_paths(body)
            self.assertTrue(any(r.startswith("procedures/") or r in ("agent.md", "AGENTS.md") for r in refs), name)
            for p in refs:
                if p.startswith(("handover/", "slurm-agentic-engineering/")):
                    continue
                self.assertTrue(os.path.exists(os.path.join(H, p)), f"{name} names a missing path: {p}")

    def test_skills_start_no_cluster_mutation(self):
        # an ae invocation with a job-control subcommand, inline or in a fenced block
        cmd = re.compile(r"(?:^|[`\s])(?:\./)?(?:[\w-]+/)*(?:bin/)?ae\b[^`\n]*?\b(submit|cancel|pool|tinker|launch|accept|"
                         r"prune|slurm (?:cancel|hold|update|release|requeue))\b|(?:^|[`\s])(?:[\w./-]+/)?ae-topup\s+-")
        raw = re.compile(r"\b(sbatch|scancel|scontrol)\b")
        for name in SKILLS:
            body = frontmatter(read(f".agents/skills/{name}/SKILL.md"))[1]
            in_fence = False
            for line in body.splitlines():
                if line.strip().startswith("```"):
                    in_fence = not in_fence
                    continue
                spans = [line] if in_fence else re.findall(r"`([^`]+)`", line)
                for span in spans:
                    if cmd.search(" " + span):
                        self.fail(f"{name}: a skill must not run a job-control command: {line}")
                for clause in re.split(r"[.;:,]\s", line):         # a negation exempts its own clause only
                    if raw.search(clause) and not re.search(r"\b(no|never|not)\b", clause, re.I):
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

    def test_antigravity_md(self):
        for role in ROLES:
            _, (meta, _), _ = self.bodies(role)
            self.assertEqual(set(meta), {"name", "description", "mainAgent", "subagent", "commandExecutionPolicy"})
            self.assertEqual(meta["name"], ("str", role))
            self.assertEqual(meta["mainAgent"], ("bool", False))
            self.assertEqual(meta["subagent"], ("bool", True))
            self.assertEqual(meta["commandExecutionPolicy"], ("str", "off"))
            # no `tools`: a misspelled tool name can hang an Antigravity subagent

    def test_claude_md(self):
        for role in ROLES:
            _, _, (meta, _) = self.bodies(role)
            self.assertEqual(set(meta), {"name", "description", "tools", "omitClaudeMd"})
            self.assertEqual(meta["name"], ("str", role))
            self.assertEqual([t.strip() for t in meta["tools"][1].split(",")], ["Read", "Grep", "Glob"])
            self.assertEqual(meta["omitClaudeMd"], ("bool", True))

    def test_identical_role_text(self):
        for role in ROLES:
            codex, (ag_meta, ag_body), (cl_meta, cl_body) = self.bodies(role)
            self.assertEqual(codex["developer_instructions"].strip(), ag_body.strip(), role)
            self.assertEqual(ag_body.strip(), cl_body.strip(), role)
            self.assertEqual(("str", codex["description"]), ag_meta["description"])
            self.assertEqual(ag_meta["description"], cl_meta["description"])
            flat = " ".join(ag_body.split())
            for rule in ("Read only.", "Run only read-only inspection commands", "Run nothing that writes or reaches a network",
                         "no tests", "Start no subagent", "Never commit or push"):
                self.assertIn(rule, flat, role)
        research = " ".join(self.bodies("research-reviewer")[1][1].split())
        self.assertIn("Treat STATE, CHECKLIST, FINDINGS, the report, handovers and summaries as claims", research)


class PlatformDocs(unittest.TestCase):
    def classes(self):
        doc = read("docs/PLATFORMS.md")
        table = doc[doc.index("<!-- command-classes"):]
        table = table[:table.index("\n\n", table.index("| class |"))]
        rows = {}
        for line in table.splitlines():
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) == 2 and cells[0] not in ("class", "---"):
                rows[cells[0]] = re.findall(r"`(ae(?:-[a-z]+)?(?: [a-z-]+)?)`", cells[1])
        return rows

    def test_command_classes_match_bin_ae(self):
        rows = self.classes()
        named = [c for cs in rows.values() for c in cs]
        self.assertEqual(len(named), len(set(named)), "a command is in two classes")
        self.assertEqual({c for c in named if c.startswith("ae ")}, {f"ae {c}" for c in AE_COMMANDS})
        cluster = set(rows["reaches the cluster over ssh"])
        remote = remote_commands()
        self.assertIn("tinker", remote, "the call-following heuristic must see ae tinker -> cmd_launch")
        for c in remote:
            self.assertIn(f"ae {c}", cluster, f"ae {c} reaches the cluster")
        for c in ("ae-watch", "ae-capacity", "ae-topup"):
            self.assertIn(c, cluster)
        self.assertEqual(set(rows["offline, read-only"]), {"ae help", "ae paths", "ae bootstrap"})
        self.assertEqual(set(rows["offline, writes the host repository"]), {"ae init"})
        self.assertEqual(set(rows["pushes to the git remote"]), {"ae investigate"})
        funcs = _functions()
        for c in AE_COMMANDS - remote:       # a command that pushes but does not reach the cluster
            if re.search(r"\bgit_repo push\b|\bgit\b[^\n]*\bpush\b", funcs.get(c, "")):
                self.assertIn(f"ae {c}", rows["pushes to the git remote"], f"ae {c} pushes")
        for c in STATE_CHANGING:      # the routers' state-changing list stays out of the offline classes
            self.assertNotIn(f"ae {c}", rows["offline, read-only"])

    def test_links_resolve(self):
        for rel in DOC_FILES:
            for link in re.findall(r"\]\(([^)#]+)\)", read(rel)):
                if link.startswith(("http", "<", "mailto:")):
                    continue
                self.assertTrue(os.path.exists(os.path.join(H, os.path.dirname(rel), link)), f"{rel}: {link}")
        # a quoted section of docs/PLATFORMS.md, harness.md or monitoring.md exists there
        heads = {}
        for doc in ("docs/PLATFORMS.md", "procedures/monitoring.md", "procedures/harness.md"):
            heads[doc] = set(re.findall(r"^#+ (.+)$", read(doc), re.M))
        for rel in DOC_FILES + ["templates/AGENTS.md"]:
            flat = " ".join(read(rel).split())
            for doc, title in re.findall(r"`(?:slurm-agentic-engineering/)?(docs/PLATFORMS\.md|procedures/monitoring\.md|"
                                         r"procedures/harness\.md)`, \"([^\"]+)\"", flat):
                self.assertIn(title, heads[doc], f"{rel} cites a missing section: {doc}, {title!r}")
        for title in re.findall(r'\bsee "([^"]+)"', " ".join(read("docs/PLATFORMS.md").split())):
            self.assertIn(title, heads["docs/PLATFORMS.md"], f"docs/PLATFORMS.md cites a missing section {title!r}")
        for rel in DOC_FILES:     # backquoted test files that the docs name exist (the deferred plan proposes new ones)
            if rel == "docs/DEFERRED-CLUSTER-IMPLEMENTATION.md":
                continue
            for t in re.findall(r"(?:`|\b(?:bash|python3) )(tests/[\w.-]+\.(?:sh|py))", read(rel)):
                self.assertTrue(os.path.isfile(os.path.join(H, t)), f"{rel} names a missing test {t}")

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
        refs = set()
        for doc in DOC_FILES:
            if doc != "docs/DEFERRED-CLUSTER-IMPLEMENTATION.md":
                refs |= set(re.findall(r"\b(D\d+)\b", read(doc)))
        self.assertTrue(refs)
        self.assertEqual(refs - set(ids), set())

    def test_engine_reads_no_platform_file(self):
        # the offline phase must not change what the engine reads or runs
        for rel in ("bin/ae", "bin/ae-watch", "bin/ae-capacity", "bin/ae-topup", "lib/preamble.sh",
                    "lib/standby.sh", "lib/tinker-launch.sh", "lib/workspace.sh", "scripts/reset_project.py"):
            text = read(rel)
            for name in ("AGENTS.md", ".agents", ".codex", ".claude/agents", "PLATFORMS.md", "test_platforms"):
                if rel == "scripts/reset_project.py" and name == "AGENTS.md":
                    # The explicit init modes may render the host router. Cluster commands above
                    # still cannot read it, and the default and protective behavior have CLI tests.
                    continue
                self.assertNotIn(name, text, f"{rel} reads {name}")

    def test_config_example(self):
        blocks = re.findall(r"```toml\n(.*?)```", read("docs/PLATFORMS.md"), re.S)
        self.assertEqual(len(blocks), 1)
        src = "\n".join(line[2:] if line.startswith("  ") else line for line in blocks[0].splitlines())
        for bad in ("danger-full-access", 'approval_policy = "never"', "network_access = true", "auto_review"):
            self.assertNotIn(bad, src)
        if not tomllib:
            self.skipTest("tomllib unavailable (Python < 3.11): TOML example not parsed")
        cfg = tomllib.loads(src)
        self.assertEqual(cfg["sandbox_mode"], "workspace-write")
        self.assertEqual(cfg["approval_policy"], "on-request")
        self.assertEqual(cfg["approvals_reviewer"], "user")
        self.assertIs(cfg["sandbox_workspace_write"]["network_access"], False)

    def test_start_line_flags(self):
        lines = [c for _, c in start_commands()]
        codex = [c for c in lines if c.startswith("codex ")]
        agy = [c for c in lines if c.startswith("agy ")]
        grok = [c for c in lines if c.startswith("grok ")]
        opt_in = "codex --sandbox danger-full-access --ask-for-approval never"
        self.assertEqual(codex.count(opt_in), 1)
        self.assertIn(("PLATFORMS.md", opt_in), start_commands())
        codex.remove(opt_in)  # Only the dedicated opt-in may differ from supervised defaults.
        self.assertEqual(len(agy), 2)
        self.assertEqual(len(grok), 3)
        base = 'codex --sandbox workspace-write --ask-for-approval on-request -c approvals_reviewer=user -c sandbox_workspace_write.network_access=false'
        host_dir = ' --add-dir "$(dirname "$PWD")"'
        grok_base = "grok --permission-mode default"
        self.assertCountEqual(codex, [base, base + host_dir, base + host_dir])
        self.assertCountEqual(agy, ["agy" + host_dir] * 2)
        # Grok 2.0.31 refuses --add-dir for the host or a sibling folder.
        self.assertCountEqual(grok, [grok_base] * 3)
        for c in codex + agy:
            for bad in ("--yolo", "--dangerously", "danger-full-access", "never", "--full-auto", "--mode", "auto_review"):
                self.assertNotIn(bad, c)
            self.assertNotRegex(c, r"\$\([^)]*\bcd\b", "fish runs a cd inside $( ) in the calling shell")
        for c in grok:
            for bad in ("--yolo", "--always-approve", "bypassPermissions", "--sandbox", "auto", "--add-dir"):
                self.assertNotIn(bad, c)
            self.assertIn("--permission-mode default", c)
            self.assertNotRegex(c, r"\$\([^)]*\bcd\b", "fish runs a cd inside $( ) in the calling shell")

    def test_full_access_is_scoped(self):
        title = "Full access for one study"
        section = platforms_section("Codex (primary)").split("### " + title + "\n", 1)[1].split("\n### ", 1)[0]
        for phrase in ("--sandbox danger-full-access --ask-for-approval never",
                       "explicitly authorize full access", "named workspace", "resource limits",
                       "without per-command approval", "Compute workers receive no extra authority"):
            self.assertIn(phrase, " ".join(section.split()))
        for path in ("AGENTS.md", "templates/AGENTS.md"):
            self.assertIn(title, read(path))
        for skill in ("ae-session", "ae-handover"):
            self.assertIn("session approval mode", read(f".agents/skills/{skill}/SKILL.md"))

    def test_no_unsafe_start_flags(self):
        for rel in ("README.md", "docs/PLATFORMS.md", "docs/OPERATOR.md", "AGENTS.md"):
            text = read(rel)
            self.assertNotIn("--mode default", text, rel)      # not a documented agy --mode value
            self.assertNotIn("--full-auto", text, rel)
            for line in text.splitlines():
                if "$(cd .. && pwd)" in line:
                    self.assertRegex(line, r"Do not write|in fish", f"{rel}: fish-unsafe command: {line}")


def start_commands():
    """The documented agent start lines: (source, command) from PLATFORMS.md "Start" and README."""
    out = []
    for title in ("Codex (primary)", "Antigravity (secondary)", "Grok Build"):
        for block in re.findall(r"```bash\n(.*?)```", platforms_section(title), re.S):
            for line in block.splitlines():
                line = line.strip()
                if line.startswith(("codex ", "agy ", "grok ")):
                    out.append(("PLATFORMS.md", line))
    assert len(out) >= 3, "no start lines found in docs/PLATFORMS.md"
    readme = read("README.md")
    qs = readme[readme.index("## Quick start"):]
    for line in re.search(r"```bash\n(.*?)```", qs, re.S).group(1).splitlines():
        if line.startswith(("codex ", "agy ", "grok ")):
            out.append(("README.md", line.split("  #")[0].strip()))
    return out


class StartCommands(unittest.TestCase):
    """Runs every documented start line with stub agents in bash, zsh and fish (when installed)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.host = os.path.join(self.tmp, "my host ü")
        self.harness = os.path.join(self.host, "slurm-agentic-engineering")
        os.makedirs(self.harness)
        self.stubs = os.path.join(self.tmp, "stubs")
        os.makedirs(self.stubs)
        for name in ("codex", "agy", "grok"):
            path = os.path.join(self.stubs, name)
            with open(path, "w") as f:
                f.write('#!/bin/sh\nprintf "cwd=%s\\n" "$PWD"; for a in "$@"; do printf "arg=%s\\n" "$a"; done\n')
            os.chmod(path, 0o755)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_copies_agree(self):
        cmds = start_commands()
        plat = {c for s, c in cmds if s == "PLATFORMS.md"}
        readme = [c for s, c in cmds if s == "README.md"]
        self.assertEqual(len(readme), 3)
        for c in readme:
            self.assertIn(c, plat, f"README start line differs from docs/PLATFORMS.md: {c}")
        self.assertIn("approvals_reviewer=user", " ".join(c for c in plat if c.startswith("codex")))

    def test_start_lines_keep_the_harness_as_working_directory(self):
        cmds = [c for s, c in start_commands() if s == "PLATFORMS.md"]
        self.assertEqual(len(cmds), 6)
        env = dict(os.environ, PATH=self.stubs + os.pathsep + os.environ.get("PATH", ""))
        env.pop("BASH_ENV", None)
        argv = {"bash": ["bash", "-c"], "zsh": ["zsh", "-f", "-c"], "fish": ["fish", "--no-config", "-c"]}
        self.assertTrue(shutil.which("bash"))
        for sh in ("bash", "zsh", "fish"):
            with self.subTest(shell=sh):
                if not shutil.which(sh):
                    self.skipTest(f"{sh} not installed: start lines not run under {sh}")
                for cmd in cmds:
                    r = subprocess.run(argv[sh] + [cmd], cwd=self.harness, env=env, capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, f"{sh}: {cmd}: {r.stderr}")
                    lines = r.stdout.splitlines()
                    cwd = [x[4:] for x in lines if x.startswith("cwd=")][0]
                    self.assertTrue(os.path.samefile(cwd, self.harness), f"{sh}: {cmd} started in {cwd}")
                    args = [x[4:] for x in lines if x.startswith("arg=")]
                    if cmd.startswith("codex "):
                        expected = ["--sandbox", "workspace-write", "--ask-for-approval", "on-request",
                                    "-c", "approvals_reviewer=user", "-c", "sandbox_workspace_write.network_access=false"]
                    elif cmd.startswith("grok "):
                        expected = ["--permission-mode", "default"]
                    else:
                        expected = []
                    if "--sandbox danger-full-access" in cmd:
                        expected = ["--sandbox", "danger-full-access", "--ask-for-approval", "never"]
                    if "--add-dir" in cmd:
                        expected += ["--add-dir", os.path.realpath(self.host)]
                    self.assertEqual(args, expected, f"{sh}: {cmd}")


class HostInstall(unittest.TestCase):
    """Runs the documented host AGENTS.md install in throwaway repositories."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        doc = read("docs/PLATFORMS.md")
        i = doc.index("<!-- host-agents-install")
        self.snippet = re.search(r"```bash\n(.*?)```", doc[i:], re.S).group(1)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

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
                    "procedures/harness.md", "bin/ae", ".agents/skills/ae-session/SKILL.md"):
            os.makedirs(os.path.dirname(os.path.join(hdir, rel)), exist_ok=True)
            shutil.copy2(os.path.join(H, rel), os.path.join(hdir, rel))
        if harness_link:
            os.symlink(hdir, os.path.join(host, "slurm-agentic-engineering"))
        with open(os.path.join(host, ".git", "info", "exclude"), "a") as f:
            f.write("/slurm-agentic-engineering\n")
        return host

    def run_snippet(self, cwd, env=None):
        return subprocess.run(["bash", "-c", self.snippet], cwd=cwd, env=env, capture_output=True, text=True)

    def exclude_lines(self, repo):
        path = self.git(repo, "rev-parse", "--git-path", "info/exclude").strip()
        with open(os.path.join(repo, path)) as f:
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
        with open(os.path.join(host, "AGENTS.md"), encoding="utf-8") as f:
            text = f.read()
        for p in ("slurm-agentic-engineering/agent.md", "./slurm-agentic-engineering/bin/ae",
                  "slurm-agentic-engineering/docs/PLATFORMS.md", "slurm-agentic-engineering/procedures/monitoring.md"):
            self.assertIn(p, text)
            self.assertTrue(os.path.isfile(os.path.join(host, p)), p)
        inc = re.search(r"@\[[^\]]*\]\(([^)]+)\)", text).group(1)
        self.assertTrue(os.path.samefile(os.path.join(host, inc), os.path.join(host, "slurm-agentic-engineering", "agent.md")))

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
                with open(dst) as f:
                    self.assertEqual(f.read(), "# the owner's own instructions\n")
                self.assertIn("?? AGENTS.md", self.git(host, "status", "--porcelain"))   # not hidden from the owner
            else:
                self.assertEqual(os.readlink(dst), "elsewhere.md")
            self.assertEqual(self.exclude_lines(host), before)

    def test_missing_template_installs_nothing(self):
        host = self.host(name="host renamed")
        os.rename(os.path.join(host, "slurm-agentic-engineering"), os.path.join(host, "sae"))
        r = self.run_snippet(host)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("not installed", r.stderr)
        self.assertNotIn("installed AGENTS.md", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(host, "AGENTS.md")))
        self.assertNotIn("/AGENTS.md", self.exclude_lines(host))

    def test_unwritable_exclude_installs_nothing(self):
        host = self.host()
        exclude = os.path.join(host, ".git", "info", "exclude")
        os.unlink(exclude)
        os.mkdir(exclude)
        self.assertNotEqual(self.run_snippet(host).returncode, 0)
        self.assertFalse(os.path.lexists(os.path.join(host, "AGENTS.md")))

    def test_install_uses_selected_host_even_with_inherited_git_selectors(self):
        host = self.host("selected")
        other = self.host("other")
        other_git = os.path.join(other, ".git")
        before = self.exclude_lines(other)
        r = self.run_snippet(host, env=dict(os.environ, GIT_DIR=other_git, GIT_COMMON_DIR=other_git,
                                          GIT_WORK_TREE=host))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("/AGENTS.md", self.exclude_lines(host))
        self.assertEqual(self.exclude_lines(other), before)

    def test_symlinked_exclude_preserves_external_file(self):
        host = self.host()
        external = os.path.join(self.tmp, "external-ignores")
        with open(external, "w") as f:
            f.write("# preserve these bytes\n")
        exclude = os.path.join(host, ".git", "info", "exclude")
        os.unlink(exclude)
        os.symlink(external, exclude)
        self.assertNotEqual(self.run_snippet(host).returncode, 0)
        self.assertFalse(os.path.lexists(os.path.join(host, "AGENTS.md")))
        with open(external) as f:
            self.assertEqual(f.read(), "# preserve these bytes\n")

    def test_owner_ignore_exception_installs_nothing(self):
        host = self.host()
        ignore = os.path.join(host, ".gitignore")
        with open(ignore, "w") as f:
            f.write("!/AGENTS.md\n")
        self.assertNotEqual(self.run_snippet(host).returncode, 0)
        self.assertFalse(os.path.lexists(os.path.join(host, "AGENTS.md")))

    def test_symlinked_harness(self):
        host = self.host(name="host link", harness_link=True)
        r = self.run_snippet(host)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(host, "slurm-agentic-engineering", "agent.md")))
        self.assertEqual(self.git(host, "status", "--porcelain"), "")

    def test_linked_worktree_on_a_fresh_host(self):
        # .git is a file in a linked worktree: the exclude must go to the common git directory
        host = self.host(name="host wt")
        wt = os.path.join(self.tmp, "wt ü")
        self.git(host, "worktree", "add", "-q", "-b", "side", wt)
        os.symlink(os.path.join(host, "slurm-agentic-engineering"), os.path.join(wt, "slurm-agentic-engineering"))
        self.assertNotIn("/AGENTS.md", self.exclude_lines(host))
        r = self.run_snippet(wt)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("installed AGENTS.md", r.stdout)
        self.assertEqual(self.git(wt, "status", "--porcelain"), "")
        self.assertEqual(self.exclude_lines(host).count("/AGENTS.md"), 1)
        self.assertFalse(os.path.exists(os.path.join(host, "AGENTS.md")))


class SelfTestCheck(unittest.TestCase):
    """The session-start check of procedures/harness.md step 6 finds only real trailer lines."""

    def log(self, repo, last=""):
        doc = read("procedures/harness.md")
        i = doc.index("<!-- babel-self-test-check")
        code = re.search(r"```bash\n(.*?)```", doc[i:], re.S).group(1)
        return subprocess.run(["bash", "-c", code], env=dict(os.environ, harness=repo, last=last),
                              capture_output=True, text=True, check=True).stdout

    def test_only_parsed_trailers_and_valid_clearing_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-C", tmp, "-c", "user.email=t@t", "-c", "user.name=t"]
            subprocess.run(git + ["init", "-q"], check=True)

            def commit(message):
                subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", message], check=True)
                return subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()

            def due(last=""):
                return [line.split()[0] for line in self.log(tmp, last).splitlines()]

            first = commit("Change lib/x.sh\n\nBabel-self-tests: due")
            tested = commit("Fixture qualifying first change")
            commit("Docs: quote the line\n\nBabel-self-tests: due\n\nRun the check before use.")
            commit("Docs: mention Babel-self-tests: due inline")
            commit("Docs: unrelated trailer value\n\nBabel-self-tests: due later")
            later = commit("Change bin/ae\n\nBabel-self-tests: due\nReviewed-by: Test")
            self.assertEqual(due(), [later, first])
            self.assertEqual(due(tested), [later])
            self.assertEqual(due(later), [])
            self.assertEqual(due("f" * 40), [later, first])
            self.assertEqual(due("HEAD"), [later, first])
            subprocess.run(git + ["checkout", "-q", "--detach", tested], check=True)
            other = commit("Qualification on unrelated history after fork")
            subprocess.run(git + ["checkout", "-q", "--detach", later], check=True)
            self.assertEqual(due(other), [later, first])

    def test_no_false_alarm_in_this_history(self):
        if not os.path.exists(os.path.join(H, ".git")):
            self.skipTest("not a git checkout")
        engine = re.compile(r"^(bin/|lib/|config\.example\.sh|templates/(exp\.sh|inv\.md|workspace/|previous/|CLAUDE\.md)|"
                            r"scripts/reset_project\.py|selftest/)")
        for line in self.log(H).splitlines():
            sha = line.split()[0]
            files = subprocess.run(["git", "-C", H, "show", "--name-only", "--format=", sha],
                                   capture_output=True, text=True, check=True).stdout.split()
            self.assertTrue(any(engine.match(f) for f in files), f"{sha} is flagged but changed no engine file")


class OfflinePhaseGuard(unittest.TestCase):
    def test_index_changes_and_inspection_errors_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-C", tmp, "-c", "user.email=t@t", "-c", "user.name=t"]
            subprocess.run(git + ["init", "-q"], check=True)
            os.mkdir(os.path.join(tmp, "bin"))
            os.mkdir(os.path.join(tmp, "tests"))
            resource = os.path.join(tmp, "bin", "ae")
            script = os.path.join(tmp, "tests", "check-offline-phase.sh")
            shutil.copyfile(os.path.join(H, "tests", "check-offline-phase.sh"), script)
            with open(resource, "w") as f:
                f.write("base")
            subprocess.run(git + ["add", "--", "bin/ae"], check=True)
            subprocess.run(git + ["commit", "-qm", "base"], check=True)

            def guard():
                return subprocess.run(["bash", script, "HEAD"], cwd=tmp, capture_output=True, text=True)

            self.assertEqual(guard().returncode, 0)
            with open(resource, "w") as f:
                f.write("different staged blob")
            subprocess.run(git + ["add", "--", "bin/ae"], check=True)
            with open(resource, "w") as f:
                f.write("base")
            changed = guard()
            self.assertEqual(changed.returncode, 1)
            self.assertIn("index content or mode: bin/ae", changed.stdout)
            with open(os.path.join(tmp, ".git", "index"), "wb") as f:
                f.write(b"deliberately unreadable index")
            unknown = guard()
            self.assertEqual(unknown.returncode, 2, unknown.stdout + unknown.stderr)
            self.assertIn("git ls-files could not inspect", unknown.stderr)
            self.assertNotIn("OK", unknown.stdout)


class Migration(unittest.TestCase):
    def test_harness_entries_cover_the_harness(self):
        for n in ("AGENTS.md", ".agents", ".codex", ".grok", ".claude", "CLAUDE.md", "agent.md"):
            self.assertIn(n, MW.HARNESS_ENTRIES)
        if not os.path.exists(os.path.join(H, ".git")):
            self.skipTest("not a git checkout")
        tracked = subprocess.run(["git", "-C", H, "ls-files"], capture_output=True, text=True, check=True).stdout
        top = {line.split("/")[0] for line in tracked.splitlines() if line}
        self.assertEqual(top - MW.HARNESS_ENTRIES, set(),
                         "a tracked harness entry would be listed as 'not migrated' when migrating from the harness")


if __name__ == "__main__":
    unittest.main(verbosity=2)
