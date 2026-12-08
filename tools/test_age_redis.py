#!/usr/bin/env python3
"""Unit tests for tools/age_redis.py (stdlib unittest), TASK-20261208-003 criteria AC01-AC13 [U].

Every test works on its own independent git repository built in a temporary directory from the files of this one,
with HOME set to a temporary directory. No ref of this repository is read for writing, no Redis, no network.

Usage:  python3 -I tools/test_age_redis.py
"""
from __future__ import annotations

import hashlib
import importlib.util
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SID = "11111111-2222-3333-4444-555555555555"
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
NOW = "".join(f"- {x}: value\n" for x in ("Updated", "Scope", "Branch", "State", "Done", "Approved", "Pending", "Next"))


def sh(cwd: Path, *args: str) -> str:
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ID}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=env).stdout.strip()


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (path, old)
    path.write_text(text.replace(old, new), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.repo = self.tmp / "sen05_age"
        shutil.copytree(ROOT, self.repo, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        (self.repo / "catchup.md").write_text(f"# catchup\n\n## Now\n{NOW}\n## Log\n- x\n", encoding="utf-8")
        sh(self.repo, "init", "-q", "-b", "main")
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "fixture")
        sh(self.repo, "branch", "released")
        self.tool = self.repo / "tools" / "age_redis.py"
        self.project = self.repo
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("AGE_", "GIT_", "CLAUDE"))}
        clean["HOME"] = str(self.home)
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location(f"age_{id(self)}", self.tool)
        self.age = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.age)
        self.state = self.home / ".local" / "state" / "sen05_age" / "sessions"
        self.assertTrue(str(self.age.STATE).startswith(str(self.tmp)))

    # ---- helpers
    def run_tool(self, *args: str, data: dict | str | None = None, env: dict | None = None, tool: Path | None = None):
        stdin = data if isinstance(data, str) else json.dumps(data or {})
        full = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project), **(env or {})}
        return subprocess.run([sys.executable, "-I", str(tool or self.tool), *args], input=stdin, capture_output=True,
                              text=True, env=full)

    def start(self, sid: str = SID, source: str = "startup", extra: tuple = ()) -> list[str]:
        out = []
        for n in (1, 2, 3, 4):
            run = self.run_tool("hook", "--part", str(n), *extra, data={"session_id": sid, "source": source})
            self.assertEqual(run.returncode, 0, run.stderr)
            out.append(run.stdout)
        return out

    def update(self, prompt: str = "hello", sid: str = SID, nested: bool = False) -> str:
        with mock.patch.object(self.age, "nested_claude", lambda: nested), \
                mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.project)}):
            return self.age.hook_update({"session_id": sid, "prompt": prompt})

    def role(self, role: str, sid: str = SID):
        return self.run_tool("role", role, env={"AGE_SESSION_ID": sid})

    def confirm(self, role: str = "IE") -> None:
        self.start()
        self.update(f"ROLE: {role}")
        run = self.role(role)
        self.assertEqual(run.returncode, 0, run.stderr)

    def gate(self, tool_name: str = "Read", tool_input: dict | None = None, sid: str = SID):
        return self.run_tool("hook", "--gate", data={"session_id": sid, "tool_name": tool_name, "tool_input": tool_input or {}})

    def command(self, role: str = "IE", sid: str = SID) -> str:
        return f'AGE_SESSION_ID={sid} python3 -I "{self.tool}" role {role}'

    def release(self, mutate) -> str:
        """Commit a change in the test repository and move its `released` to it."""
        mutate(self.repo)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "change")
        sh(self.repo, "branch", "-f", "released", "HEAD")
        return sh(self.repo, "rev-parse", "released")

    def complete(self) -> bool:
        return self.age.load_complete(SID, sh(self.repo, "rev-parse", "released"))


def grow(key: str, size: int):
    return lambda repo: (repo / "governance" / "levels" / f"{key}.md").write_text(
        (repo / "governance" / "levels" / f"{key}.md").read_text() + "x" * size + "\n")


def note(repo: Path) -> None:
    with open(repo / "governance" / "levels" / "L4_roles.md", "a") as fh:
        fh.write("\nCHANGED-L4-LINE\n")


class AC01Source(Base):
    def assert_not_loaded(self, env: dict | None = None) -> None:
        for n in (1, 2, 3, 4):
            run = self.run_tool("hook", "--part", str(n), data={"session_id": SID, "source": "startup"}, env=env)
            self.assertEqual(run.returncode, 0)
            self.assertIn("AGE GOVERNANCE NOT LOADED", run.stdout)
        self.assertFalse(list(self.state.glob("*.load/part*")))

    def test_no_local_branch_no_dwim(self):
        commit = sh(self.repo, "rev-parse", "released")
        sh(self.repo, "branch", "-D", "released")
        sh(self.repo, "update-ref", "refs/remotes/origin/released", commit)
        sh(self.repo, "tag", "released", commit)
        self.assert_not_loaded()

    def test_broken_ref(self):
        (self.repo / ".git" / "refs" / "heads" / "released").write_text("garbage\n")
        self.assert_not_loaded()

    def test_git_missing(self):
        self.assert_not_loaded(env={"PATH": str(self.tmp / "nothing")})

    def test_without_redis_output_equals_released(self):
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "git").symlink_to(shutil.which("git"))
        env = {"PATH": str(bin_dir)}
        run = self.run_tool("get", "constitution", "card:IE", env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        level = sh(self.repo, "show", "released:governance/levels/L1_constitution.md")
        body = level[level.index("\n---\n", 4) + 5:].rstrip()
        card = sh(self.repo, "show", "released:roles/cards/IE.md").rstrip()
        commit = sh(self.repo, "rev-parse", "released")
        self.assertEqual(run.stdout, f"SOURCE released {commit}\n\n----- constitution -----\n{body}\n\n----- card:IE -----\n{card}\n")
        out = self.run_tool("hook", "--part", "1", data={"session_id": SID}, env=env).stdout
        self.assertIn(f"SOURCE released {commit}", out)
        self.assertIn(body, out)

    def test_session_paths_never_call_redis(self):
        def boom(*a, **k):
            raise AssertionError("Redis called")
        with mock.patch.object(self.age, "cli", boom), mock.patch.object(self.age, "read", boom), \
                redirect_stdout(io.StringIO()), mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.repo)}):
            for n in (1, 2, 3, 4):
                self.age.hook_part(n, {"session_id": SID, "source": "startup"})
            self.age.get(["system"])
            self.release(note)
            self.assertIn("AGE UPDATE", self.age.hook_update({"session_id": SID, "prompt": "hi"}))


class AC02Load(Base):
    def test_complete_after_four_parts(self):
        self.assertFalse(self.complete())
        self.start()
        self.assertTrue(self.complete())

    def test_missing_part(self):
        self.start()
        self.age.marker_path(SID, 3).unlink()
        self.assertFalse(self.complete())
        self.assertEqual(self.gate().returncode, 2)

    def test_failed_part_removes_its_marker(self):
        self.start()
        with mock.patch.object(self.age, "load", side_effect=SystemExit("boom")), self.assertRaises(SystemExit):
            self.age.hook_part(2, {"session_id": SID})
        self.assertFalse(self.age.marker_path(SID, 2).exists())
        self.assertFalse(self.complete())

    def test_replaced_part(self):
        self.release(grow("L3_system", 9500))
        out = self.start()
        self.assertIn("run: get system", out[1])
        self.assertFalse(self.complete())
        self.assertEqual(self.gate().returncode, 2)

    def test_mixed_commits(self):
        for n in (1, 2):
            self.run_tool("hook", "--part", str(n), data={"session_id": SID, "source": "startup"})
        self.release(note)
        for n in (3, 4):
            self.run_tool("hook", "--part", str(n), data={"session_id": SID, "source": "startup"})
        self.assertFalse(self.complete())
        self.assertEqual(self.gate().returncode, 2)
        self.update()                                    # an incomplete load never becomes complete by an update
        self.assertFalse(self.complete())

    def test_stale_marker(self):
        self.start()
        path = self.age.marker_path(SID, 1)
        value = json.loads(path.read_text())
        path.write_text(json.dumps({**value, "at": value["at"] - 121}))
        self.assertFalse(self.complete())

    def test_update_that_cannot_inject_in_full(self):
        self.confirm()
        self.release(grow("L3_system", 9500))
        out = self.update()
        self.assertIn("LOAD INCOMPLETE", out)
        self.assertIn("/compact", out)
        self.assertLess(len(out), 9500)
        self.assertFalse(self.complete())
        self.assertEqual(self.gate().returncode, 2)

    def test_conventions_absent(self):
        self.release(lambda r: (r / "roles" / "conventions.md").unlink())
        self.start()
        self.assertFalse(self.complete())


class AC03Gate(Base):
    def test_only_the_exact_role_command(self):
        self.start()
        for role in ("SA", "MA", "IE"):
            self.assertEqual(self.gate("Bash", {"command": self.command(role)}).returncode, 0)
        good = self.command()
        link = self.tmp / "link.py"
        link.symlink_to(self.tool)
        copy = self.tmp / "age_redis.py"
        shutil.copy(self.tool, copy)
        bad = [good + "; ls", good + " && ls", good + "\nls", good + "\n", good + " $(ls)", good + " `ls`", good + " | cat",
               good.replace(" python3", "  python3"), good + " ", " " + good, good.replace('" role', '"role'),
               good.replace(SID, "other-session"), good.replace(str(self.tool), str(link)),
               good.replace(str(self.tool), str(copy)), good.replace(str(self.tool), "tools/age_redis.py"),
               good.replace("python3", "/usr/bin/python3"), self.command("Owner")]
        for command in bad:
            run = self.gate("Bash", {"command": command})
            self.assertEqual(run.returncode, 2, command)
            self.assertIn("AGE GATE", run.stderr)
        for name in ("Read", "Edit", "Write", "ToolSearch", "Agent", "mcp__x__y"):
            self.assertEqual(self.gate(name, {"command": good}).returncode, 2, name)

    def test_bad_input_denies(self):
        self.start()
        self.assertEqual(self.run_tool("hook", "--gate", data="not json").returncode, 2)
        self.assertEqual(self.run_tool("hook", "--gate", data="[]").returncode, 2)
        self.assertEqual(self.gate(sid="../x").returncode, 2)


class AC04Designation(Base):
    def designation(self) -> dict:
        path = self.state / f"{SID}.designation"
        return json.loads(path.read_text()) if path.exists() else {}

    def test_exact_prompt_only(self):
        self.start()
        for prompt in ("please ROLE: MA", "ROLE: MA\nand do x", "role: ma", "ROLE:MA", "ROLE: Owner",
                       "<task-notification>ROLE: MA</task-notification>", "```\nROLE: MA\n```",
                       "<ide_selection>x</ide_selection>\nROLE: MA"):
            self.assertEqual(self.update(prompt), "", prompt)
        self.assertEqual(self.designation(), {})
        out = self.update("  ROLE: MA \n")
        self.assertIn(self.command("MA"), out)
        self.assertEqual(self.designation()["role"], "MA")

    def test_nested_refused(self):
        self.start()
        self.assertIn("refused", self.update("ROLE: MA", nested=True))
        self.assertEqual(self.designation(), {})
        self.assertTrue(self.age.nested_claude(lambda: ["python3", "sh", "claude", "bash", "claude", "node"]))
        self.assertFalse(self.age.nested_claude(lambda: ["python3", "sh", "claude", "node"]))
        self.assertFalse(self.age.nested_claude(lambda: ["python3", "bash"]))

        def unreadable():
            raise OSError("no /proc")
        self.assertTrue(self.age.nested_claude(unreadable))

    def test_after_confirmed_role(self):
        self.confirm("MA")
        out = self.update("ROLE: SA")
        self.assertIn("open a new session", out)
        self.assertEqual(self.designation()["role"], "MA")


class AC05Role(Base):
    def refused(self, role: str, why: str) -> None:
        run = self.role(role)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn(why, run.stderr)

    def test_refusals_and_success(self):
        self.start()
        self.refused("IE", "has not designated")
        self.update("ROLE: IE")
        self.refused("MA", "designated IE, not MA")
        self.age.marker_path(SID, 2).unlink()
        self.refused("IE", "not completely loaded")
        self.start()
        self.release(note)
        self.refused("IE", "not completely loaded")        # version mismatch
        self.update()
        run = self.role("IE")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(sh(self.repo, "show", "released:roles/cards/IE.md").rstrip(), run.stdout)
        state = json.loads((self.state / f"{SID}.json").read_text())
        self.assertEqual(state["role"], "IE")
        self.assertTrue(state["designated_at"] and state["confirmed_at"])
        self.refused("IE", "already has the role")
        self.assertEqual(self.gate().returncode, 0)
        out = self.start(source="compact")[3]              # compaction keeps the role and reloads the card
        self.assertIn("----- card:IE -----", out)
        self.assertTrue(self.complete())
        self.assertEqual(self.gate().returncode, 0)

    def test_no_session_id_and_env_role_ignored(self):
        self.assertEqual(self.run_tool("role", "IE").returncode, 1)
        self.start()
        self.assertIn("ROLE NOT SET", self.run_tool("hook", "--part", "4", data={"session_id": SID}, env={"AGE_ROLE": "IE"}).stdout)
        self.assertEqual(self.gate().returncode, 2)


class AC06State(Base):
    def test_legacy_role_without_evidence(self):
        self.start()
        path = self.state / f"{SID}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "role": "IE"}))
        self.assertEqual(self.gate().returncode, 2)
        self.assertIn("ROLE NOT SET", self.run_tool("hook", "--part", "4", data={"session_id": SID}).stdout)

    def test_corrupt_state(self):
        self.confirm()
        for bad in ("{broken", "[1]"):
            (self.state / f"{SID}.json").write_text(bad)
            self.assertFalse(self.complete())
            self.assertEqual(self.gate().returncode, 2)
            self.assertEqual(self.role("IE").returncode, 1)


class AC07Changed(Base):
    def test_gate_denies_then_update_reloads(self):
        self.confirm()
        old = sh(self.repo, "rev-parse", "released")
        new = self.release(note)
        run = self.gate()
        self.assertEqual(run.returncode, 2)
        self.assertIn(f"governance changed {old[:7]}→{new[:7]}", run.stderr)
        out = self.update()
        self.assertIn("AGE UPDATE", out)
        self.assertIn("CHANGED-L4-LINE", out)
        self.assertNotIn("INCOMPLETE", out)
        self.assertTrue(self.complete())
        self.assertEqual(self.gate().returncode, 0)

    def test_unreadable_release_denies(self):
        self.confirm()
        sh(self.repo, "branch", "-D", "released")
        self.assertEqual(self.gate().returncode, 2)
        self.assertIn("AGE WARNING", self.update())


class AC08Catchup(Base):
    def part4(self) -> str:
        return self.run_tool("hook", "--part", "4", data={"session_id": SID}).stdout

    def test_now_and_live_facts(self):
        out = self.part4()
        self.assertIn("## Now", out)
        self.assertIn("- Next: value", out)
        for fact in ("hostname ", "VM ", "workspace sen05_age", "module AGE", "branch main",
                     f"HEAD {sh(self.repo, 'rev-parse', '--short', 'HEAD')}", "changed files 0", "role NOT SET"):
            self.assertIn(fact, out)

    def test_worktree_reads_main_checkout(self):
        self.project = self.tmp / "wt"
        sh(self.repo, "worktree", "add", "-q", str(self.project), "-b", "wt")
        (self.repo / "catchup.md").write_text(f"## Now\n{NOW}- Extra: MAIN-ONLY\n")
        out = self.part4()
        self.assertIn("MAIN-ONLY", out)
        self.assertIn("workspace sen05_age", out)
        self.assertIn("branch wt", out)

    def test_missing_file_labels_and_length(self):
        (self.repo / "catchup.md").unlink()
        self.assertIn("CATCHUP UNKNOWN", self.part4())
        (self.repo / "catchup.md").write_text("## Now\n- Updated: x\n- Scope: y\n")
        self.assertIn("missing labels in ## Now: Branch, State, Done, Approved, Pending, Next", self.part4())
        (self.repo / "catchup.md").write_text("## Now\n" + NOW + "z" * 1500 + "\n")
        out = self.part4()
        self.assertIn("limit 1500", out)
        self.assertNotIn("zzzz", out)

    def test_unregistered_workspace(self):
        self.project = self.tmp / "elsewhere"
        self.project.mkdir()
        out = self.part4()
        self.assertIn("WORKSPACE UNKNOWN", out)
        self.assertIn("branch none", out)


class AC09VM(Base):
    def line(self, hostname: str) -> str:
        values = self.age.load(["registry:modules", "registry:systems"])[1]
        with mock.patch.object(self.age.socket, "gethostname", lambda: hostname), \
                mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.repo)}):
            return self.age.reality({}, values, None, None)[0]

    def test_vm(self):
        self.assertIn("VM OG8, AGE PRIMARY yes", self.line("vm-og"))
        self.assertIn("VM UNKNOWN, AGE PRIMARY no", self.line("somewhere"))
        self.assertIn("VM og18, AGE PRIMARY no", self.line("og18"))


class AC10Install(Base):
    FOREIGN = {"model": "opus", "permissions": {"allow": ["Bash(ls:*)"]},
               "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other.sh"}]}],
                         "Stop": [{"hooks": [{"type": "command", "command": "stop.sh"}]}]}}

    def setUp(self):
        super().setUp()
        self.settings = self.home / ".claude" / "settings.json"
        self.settings.parent.mkdir()
        self.original = (json.dumps(self.FOREIGN, indent=4) + "\n\n").encode()
        self.settings.write_bytes(self.original)

    def test_non_linux(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(self.age.install(False, platform="win32"), 1)
        self.assertIn("Linux only", err.getvalue())
        self.assertEqual(self.settings.read_bytes(), self.original)
        self.assertEqual(list(self.settings.parent.iterdir()), [self.settings])

    def test_install_check_idempotent_restore(self):
        check = self.run_tool("install", "--check")
        self.assertEqual(check.returncode, 1)
        self.assertIn("not installed", check.stdout)
        self.assertEqual(self.settings.read_bytes(), self.original)
        run = self.run_tool("install")
        self.assertEqual(run.returncode, 0, run.stderr)
        backup = next(self.settings.parent.glob("settings.json.age-bak-*"))
        self.assertEqual(backup.read_bytes(), self.original)
        new = json.loads(self.settings.read_text())
        self.assertEqual(new["model"], "opus")
        self.assertEqual(new["permissions"], self.FOREIGN["permissions"])
        self.assertEqual(new["hooks"]["Stop"], self.FOREIGN["hooks"]["Stop"])
        self.assertEqual(new["hooks"]["PreToolUse"][0], self.FOREIGN["hooks"]["PreToolUse"][0])
        self.assertEqual(new["hooks"]["PreToolUse"][1]["hooks"][0]["command"],
                         f'timeout 10 python3 -I "{self.tool}" hook --gate --global || exit 2')
        self.assertEqual([len(g["hooks"]) for g in new["hooks"]["SessionStart"]], [4])
        self.assertEqual([len(g["hooks"]) for g in new["hooks"]["UserPromptSubmit"]], [5])
        data = self.settings.read_bytes()
        again = self.run_tool("install")
        self.assertIn("nothing changed", again.stdout)
        self.assertEqual(self.settings.read_bytes(), data)
        self.assertEqual(len(list(self.settings.parent.glob("*.age-bak-*"))), 1)
        check = self.run_tool("install", "--check")
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertIn(": installed", check.stdout)
        subprocess.run(["cp", "-p", str(backup), str(self.settings)], check=True)
        self.assertEqual(hashlib.sha256(self.settings.read_bytes()).digest(), hashlib.sha256(self.original).digest())
        self.assertIn("not installed", self.run_tool("install", "--check").stdout)

    def test_wrong_path_and_reinstall(self):
        self.run_tool("install")
        self.settings.write_text(self.settings.read_text().replace(str(self.repo), "/old/place"))
        self.assertIn("wrong path", self.run_tool("install", "--check").stdout)
        self.run_tool("install")
        self.assertNotIn("/old/place", self.settings.read_text())
        self.assertIn("other.sh", self.settings.read_text())

    def test_missing_file_and_bad_file(self):
        self.settings.unlink()
        self.assertEqual(self.run_tool("install").returncode, 0)
        self.assertEqual(self.run_tool("install", "--check").returncode, 0)
        self.settings.write_text("{bad")
        self.assertEqual(self.run_tool("install").returncode, 1)
        self.assertEqual(self.settings.read_text(), "{bad")

    def test_check_reports_missing_programs(self):
        self.run_tool("install")
        out = self.run_tool("install", "--check", env={"PATH": str(self.tmp / "nothing")})
        self.assertEqual(out.returncode, 1)
        for line in ("python3: MISSING", "git: MISSING", "timeout: MISSING", "released: MISSING"):
            self.assertIn(line, out.stdout)


class AC11ProjectLevel(Base):
    def test_project_hooks_stand_aside_when_global_installed(self):
        self.start()
        self.assertEqual(self.gate().returncode, 2)               # works as before, plus the gate
        self.assertEqual(self.run_tool("install").returncode, 0)
        for args in (("--part", "1"), ("--part", "4", "--module", "AGE"), ("--part", "1", "--fallback"), ("--update",), ("--gate",)):
            run = self.run_tool("hook", *args, data={"session_id": "other", "prompt": "ROLE: MA", "tool_name": "Read"})
            self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "", ""), args)
        self.assertEqual(self.run_tool("hook", "--gate", "--global", data={"session_id": SID, "tool_name": "Read"}).returncode, 2)
        self.assertIn("AGE CONTEXT", self.run_tool("hook", "--part", "1", "--global", data={"session_id": "g"}).stdout)


class AC12Validator(Base):
    def test_d2_approver(self):
        tmp = self.tmp / "clone"
        sh(self.tmp, "clone", "-q", "--no-local", str(self.repo), str(tmp))
        head = sh(tmp, "rev-parse", "HEAD")
        record = tmp / "records" / "decisions" / "DEC-20990101-001-x.md"

        def check(approver: str) -> int:
            record.write_text(f"---\nid: DEC-20990101-001\ntype: decision\nstatus: approved\nclass: D2\n"
                              f"approver: {{role: {approver}}}\nprovenance: {{level: P1, evidence: e}}\n"
                              f"subject_revision: {{kind: git-commit, value: {head}}}\n---\n")
            run = subprocess.run([sys.executable, "-I", str(tmp / "tools" / "age_check.py"), str(tmp)], capture_output=True, text=True)
            if run.returncode:
                self.assertIn("approver role SA not allowed for D2", run.stdout)
                self.assertIn("failures: 1\n", run.stdout)
            return run.returncode
        # the fixture repository has none of the real commits, so records of this repository are removed first
        for path in (tmp / "records").glob("*/*.md"):
            if path.parent.name != "templates":
                path.unlink()
        self.assertEqual(check("Owner"), 0)
        self.assertEqual(check("SA"), 1)


class ExistingInterfaces(Base):
    """Plan section 4: the earlier subcommands keep working. Redis is an in-memory stand-in, not a server."""

    def test_context(self):
        run = self.run_tool("context", "--role", "IE", "--module", "AGE")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(f"commit {sh(self.repo, 'rev-parse', 'released')}", run.stdout)

    def test_publish_and_check_with_fake_redis(self):
        def drop_records(repo):
            for path in (repo / "records").glob("*/*.md"):
                if path.parent.name != "templates":
                    path.unlink()                      # real records bind commits the fixture does not have
        self.release(drop_records)
        store: dict[str, str] = {}

        def fake(user, *args, as_json=False):
            if args[0] == "MSET":
                store.update(zip(args[1::2], args[2::2]))
                return "OK"
            return json.dumps([store.get(k) for k in args[1:]])
        with mock.patch.object(self.age, "cli", fake), redirect_stdout(io.StringIO()):
            self.assertEqual(self.age.publish(), 0)
            self.assertEqual(self.age.check(), 0)

    def test_age_remote_reads_and_cannot_confirm_a_role(self):
        sid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        remote = self.repo / "tools" / "age_remote.py"

        def call(command: str, data: dict | None = None):
            return self.run_tool(tool=remote, data=data, env={"SSH_ORIGINAL_COMMAND": command})
        for command in ("version", "get card:IE", "index"):
            self.assertEqual(call(command).returncode, 0, command)
        for n in "1234":
            self.assertIn("AGE CONTEXT", call(f"hook part {n}", {"session_id": sid}).stdout)
        run = call(f"role IE {sid}")
        self.assertEqual(run.returncode, 1)
        self.assertIn("has not designated", run.stderr)


class AC13Size(Base):
    def test_every_output_under_limit(self):
        edit(self.repo / "registry" / "modules.yaml", "    name: Wisdom Engine\n",
             "    name: Wisdom Engine\n    workspace: wisdom_engine\n") \
            if "workspace: wisdom_engine" not in (self.repo / "registry" / "modules.yaml").read_text() else None
        self.release(lambda r: None) if sh(self.repo, "status", "--porcelain") else None
        we = self.tmp / "wisdom_engine"
        we.mkdir()
        sh(we, "init", "-q", "-b", "main")
        filler = "y" * (1500 - len(NOW))
        (we / "catchup.md").write_text(f"## Now\n{NOW}{filler}\n")
        sh(we, "add", "-A")
        sh(we, "commit", "-qm", "we")
        sh(we, "worktree", "add", "-q", str(self.tmp / "we_wt"), "-b", "wt")
        other = self.tmp / "other"
        other.mkdir()
        sizes = {}
        for i, project in enumerate((self.repo, we, self.tmp / "we_wt", other)):
            for role in (None, "SA", "MA", "IE"):
                sid = f"s{i}{role}"
                self.project = project
                self.start(sid)
                if role:
                    self.update(f"ROLE: {role}", sid=sid)
                    self.assertEqual(self.role(role, sid).returncode, 0)
                out = self.start(sid, source="compact")
                for n, text in enumerate(out, 1):
                    sizes[(project.name, role, n)] = len(text)
                self.assertTrue(self.age.load_complete(sid, sh(self.repo, "rev-parse", "released")), (project.name, role))
                if project != other:
                    self.assertIn("## Now", out[3], (project.name, role))
                if "wisdom" in project.name or "we_wt" in project.name:
                    self.assertIn("module WE", out[3])
        self.assertLess(max(sizes.values()), 9500, sizes)
        print("\nmax characters per part:", {n: max(v for k, v in sizes.items() if k[2] == n) for n in (1, 2, 3, 4)})


if __name__ == "__main__":
    unittest.main()
