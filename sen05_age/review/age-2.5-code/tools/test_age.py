#!/usr/bin/env python3
"""Unit tests for tools/age.py (stdlib unittest), TASK-20261208-004 criteria AC01-AC10 [U], updated for governance 2.0
(six injected parts, roles PA and PM) by TASK-20261213-001.

A package is built once from a temporary copy of this repository. Every test installs it with HOME (and LOCALAPPDATA)
in its own temporary directory and runs the installed age.py. No ref of this repository is written, no network.

Usage:  python3 -I tools/test_age.py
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
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True              # a __pycache__ in the install folder would be an unlisted file
ROOT = Path(__file__).resolve().parents[1]
SID = "11111111-2222-3333-4444-555555555555"
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
          "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
LABELS = ("Updated", "Scope", "Branch", "State", "Done", "Approved", "Pending", "Next")
NOW = "".join(f"- {x}: value\n" for x in LABELS)
BO_SETTINGS = (b'{\r\n  "model": "opus",\r\n  "effortLevel": "high",\r\n  "modelSettings": {\r\n    "claude-opus-5-5": {'
               b'\r\n      "effortLevel": "high"\r\n    }\r\n  },\r\n  "switchModelsOnFlag": true\r\n}\r\n')
PARTS = 6                                   # five levels (preamble with Level 1) and the dynamic part
SHARED: Path
PACKAGES: dict = {}


def sh(cwd: Path, *args: str) -> str:
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **GIT_ID}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True, env=env).stdout.strip()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def import_file(path: Path):
    spec = importlib.util.spec_from_file_location(f"age_{len(sys.modules)}_{time.time_ns()}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def append(rel: str, text: str):
    def mutate(repo: Path) -> None:
        with open(repo / rel, "a", encoding="utf-8") as fh:
            fh.write(text)
    return mutate


def level_change(name: str, text: str):
    """A new governance source: `text` added at the end of a level, slices regenerated (the validator must pass)."""
    def mutate(repo: Path) -> None:
        version = (repo / "VERSION").read_text()
        source = repo / [x for x in version.splitlines() if x.startswith("source:")][0].split()[1]
        old = digest(source)
        level = (repo / "governance" / "levels" / f"{name}.md").read_bytes()
        body = level[level.index(b"\n---\n", 4) + 5:]
        data = source.read_bytes()
        source.write_bytes(data.replace(body, body + text.encode() + b"\n"))
        new = digest(source)
        for rel in ("VERSION", "governance/source/SOURCES.md"):
            (repo / rel).write_text((repo / rel).read_text().replace(old, new))
        subprocess.run([sys.executable, "-I", str(repo / "tools" / "age_split.py")], check=True, capture_output=True)
    return mutate


def package(name: str = "base", mutate=None) -> dict:
    """Build (once) a package from the fixture repository, optionally with one more commit."""
    if name not in PACKAGES:
        repo = SHARED / "src"
        if mutate:
            repo = SHARED / f"src-{name}"
            sh(SHARED, "clone", "-q", "--no-local", str(SHARED / "src"), str(repo))
            mutate(repo)
            sh(repo, "add", "-A")
            sh(repo, "commit", "-qm", name)
        commit = sh(repo, "rev-parse", "HEAD")
        run = subprocess.run([sys.executable, "-I", str(repo / "tools" / "age.py"), "build", "--commit", commit,
                              "--out", str(SHARED / "dist" / name)], capture_output=True, text=True)
        assert run.returncode == 0, run.stdout + run.stderr
        path = next((SHARED / "dist" / name).glob("*.zip"))
        with zipfile.ZipFile(path) as archive:
            manifest = archive.read("MANIFEST.json")
        PACKAGES[name] = {"zip": path, "commit": commit, "repo": repo, "zip_sha": digest(path),
                          "manifest_sha": hashlib.sha256(manifest).hexdigest(), "manifest": json.loads(manifest)}
    return PACKAGES[name]


def setUpModule() -> None:
    global SHARED
    SHARED = Path(tempfile.mkdtemp(prefix="age-test-")).resolve()
    src = SHARED / "src"
    shutil.copytree(ROOT, src, ignore=shutil.ignore_patterns(".git", "__pycache__", "dist"))
    for path in (src / "records").glob("*/*.md"):
        if path.parent.name != "templates":
            path.unlink()                                   # real records bind commits the fixture does not have
    sh(src, "init", "-q", "-b", "main")
    sh(src, "add", "-A")
    sh(src, "commit", "-qm", "fixture")
    sh(src, "branch", "released")


def tearDownModule() -> None:
    shutil.rmtree(SHARED, ignore_errors=True)


class Base(unittest.TestCase):
    installed = True

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("AGE_", "GIT_", "CLAUDE"))}
        clean["HOME"] = str(self.home)
        clean["LOCALAPPDATA"] = str(self.home / "AppData" / "Local")
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.base = self.home / ".local" / "share" / "sen05_age"
        self.settings = self.home / ".claude" / "settings.json"
        self.state = self.base / "state"
        self.tool = self.base / "current" / "age.py"
        self.pkg = package()
        self.workspace = self.tmp / "sen05_age"
        self.workspace.mkdir()
        (self.workspace / "catchup.md").write_text(f"# catchup\n\n## Now\n{NOW}\n## Log\n- x\n", encoding="utf-8")
        self.project = self.workspace
        if self.installed:
            run = self.install(self.pkg)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.age = import_file(self.tool)

    # ---- helpers
    def unzip(self, pkg: dict) -> Path:
        target = self.tmp / f"unzip-{pkg['zip_sha'][:8]}"
        if not target.exists():
            with zipfile.ZipFile(pkg["zip"]) as archive:
                archive.extractall(target)
        return target

    def install(self, pkg: dict, zip_sha=None, manifest_sha=None, commit=None, tool: Path | None = None, env=None):
        return subprocess.run([sys.executable, "-I", str(tool or self.unzip(pkg) / "age.py"), "install", str(pkg["zip"]),
                               zip_sha or pkg["zip_sha"], manifest_sha or pkg["manifest_sha"], commit or pkg["commit"]],
                              capture_output=True, text=True, env={**os.environ, **(env or {})})

    def run_tool(self, *args: str, data: dict | str | None = None, env: dict | None = None):
        stdin = data if isinstance(data, str) else json.dumps(data or {})
        full = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.project), **(env or {})}
        return subprocess.run([sys.executable, "-I", str(self.tool), *args], input=stdin, capture_output=True,
                              text=True, env=full)

    def start(self, sid: str = SID, source: str = "startup", env: dict | None = None) -> list[str]:
        out = []
        for n in range(1, PARTS + 1):
            run = self.run_tool("hook", "--part", str(n), data={"session_id": sid, "source": source}, env=env)
            self.assertEqual(run.returncode, 0, run.stderr)
            out.append(run.stdout)
        return out

    def update(self, prompt: str = "hello", sid: str = SID, nested: bool = False) -> str:
        with mock.patch.object(self.age, "nested_claude", lambda: nested), \
                mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.project)}):
            return self.age.hook_update({"session_id": sid, "prompt": prompt})

    def role(self, role: str, sid: str = SID, env=None):
        return self.run_tool("role", role, sid, env=env)

    def confirm(self, role: str = "PM", sid: str = SID) -> None:
        self.start(sid)
        self.update(f"ROLE: {role}", sid=sid)
        run = self.role(role, sid)
        self.assertEqual(run.returncode, 0, run.stderr)

    def gate(self, tool_name: str = "Read", tool_input: dict | None = None, sid: str = SID, env=None):
        return self.run_tool("hook", "--gate", data={"session_id": sid, "tool_name": tool_name,
                                                     "tool_input": tool_input or {}}, env=env)

    def command(self, role: str = "PM", sid: str = SID) -> str:
        return f'"{sys.executable}" -I "{self.tool}" role {role} {sid}'

    def complete(self, sid: str = SID) -> bool:
        return self.age.load_complete(sid, self.age.installed_release())

    def markers(self) -> list[Path]:
        return list(self.state.glob("*.load/part*"))


class AC01Source(Base):
    def test_no_git_no_repository(self):
        env = {"PATH": str(self.tmp / "nothing")}
        out = self.start(env=env)
        self.assertTrue(self.complete())
        layout = {1: ["00_preamble", "L1_constitution"], 2: ["L2_domain"], 3: ["L3_system"], 4: ["L4_roles"], 5: ["L5_protocol"]}
        for n, keys in layout.items():
            for name in keys:
                raw = (ROOT / "governance" / "levels" / f"{name}.md").read_text(encoding="utf-8")
                body = raw[raw.index("\n---\n", 4) + 5:].rstrip()
                self.assertIn(body, out[n - 1])
                self.assertEqual(sum(part.count(body) for part in out), 1, name)      # each level exactly once
        self.assertEqual(sorted(x for keys in layout.values() for x in keys),
                         sorted(["00_preamble"] + [f"L{i}_{k}" for i, k in zip(range(1, 6), ("constitution", "domain", "system", "roles", "protocol"))]))
        run = self.run_tool("get", "card:PM", "conventions", env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        card = (ROOT / "roles/cards/PM.md").read_text(encoding="utf-8").rstrip()
        self.assertIn(f"----- card:PM -----\n{card}\n", run.stdout)
        self.update("ROLE: PM")
        self.assertEqual(self.role("PM", env=env).returncode, 0)
        self.assertEqual(self.gate(env=env).returncode, 0)

    def test_no_legacy_transport_in_the_tool(self):
        text = (ROOT / "tools" / "age.py").read_text(encoding="utf-8").lower()
        for word in ("redis-cli", "rediscli", "6381", "ssh", "age_remote", ".config", ".pass", "git show"):
            self.assertNotIn(word, text)
        self.assertEqual(text.count("age_redis"), 1)                 # only the recognition of the v1.3 hooks


class AC02Integrity(Base):
    def broken(self) -> None:
        out = self.start(sid="broken")
        for text in out:
            self.assertIn("AGE GOVERNANCE NOT LOADED", text)
        self.assertFalse(list(self.state.glob("broken.load/part*")))
        self.assertEqual(self.gate(sid="broken").returncode, 2)

    def test_changed_file(self):
        append("current/registry/roles.yaml", "# x\n")(self.base)
        self.broken()

    def test_missing_file(self):
        (self.base / "current/governance/levels/00_preamble.md").unlink()
        self.broken()

    def test_unlisted_file(self):
        (self.base / "current" / "extra.md").write_text("x")
        self.broken()

    def test_manifest_differs_from_record(self):
        self.confirm()
        append("current/MANIFEST.json", "\n")(self.base)
        self.assertEqual(self.gate().returncode, 2)
        self.broken()

    def test_missing_install_record(self):
        (self.base / "install.json").unlink()
        self.broken()


class AC03Install(Base):
    installed = False
    FOREIGN = {"model": "opus", "permissions": {"allow": ["Bash(ls:*)"]},
               "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "other.sh"}]}],
                         "Stop": [{"hooks": [{"type": "command", "command": "stop.sh"}]}]}}

    def write_settings(self, value: dict) -> bytes:
        self.settings.parent.mkdir(exist_ok=True)
        data = (json.dumps(value, indent=4) + "\n\n").encode()
        self.settings.write_bytes(data)
        return data

    def snapshot(self) -> dict:
        return {str(p.relative_to(self.home)): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

    def test_refusals_write_nothing(self):
        self.write_settings(self.FOREIGN)
        before = self.snapshot()
        other = self.tmp / "age.py"
        other.write_bytes((self.unzip(self.pkg) / "age.py").read_bytes() + b"\n")
        for run in (self.install(self.pkg, zip_sha="0" * 64), self.install(self.pkg, manifest_sha="0" * 64),
                    self.install(self.pkg, commit="0" * 40), self.install(self.pkg, tool=other)):
            self.assertEqual(run.returncode, 1, run.stdout)
            self.assertIn("refused", run.stderr)
            self.assertEqual(self.snapshot(), before)
            self.assertFalse(self.base.exists())
        for bad in (b"{bad", b"[1]", b'{"hooks": []}'):
            self.settings.write_bytes(bad)
            self.assertEqual(self.install(self.pkg).returncode, 1, bad)
            self.assertEqual(self.settings.read_bytes(), bad)
            self.assertFalse(self.base.exists())

    def test_merge_backup_idempotent_and_project_settings(self):
        legacy = {"hooks": [{"type": "command", "command": 'python3 -I "/r/tools/age_redis.py" hook --part 1 --global'},
                            {"type": "command", "command": 'python3 -I "/r/tools/age_redis.py" hook --update'}]}
        value = json.loads(json.dumps(self.FOREIGN))
        value["hooks"]["SessionStart"] = [legacy]
        original = self.write_settings(value)
        project = self.workspace / ".claude" / "settings.json"
        project.parent.mkdir()
        project.write_text('{"hooks": {"Stop": []}}')
        before = digest(project)
        run = self.install(self.pkg)
        self.assertEqual(run.returncode, 0, run.stderr)
        backup = next(self.settings.parent.glob("settings.json.age-bak-*"))
        self.assertEqual(backup.read_bytes(), original)
        new = json.loads(self.settings.read_text())
        self.assertNotIn("age_redis", self.settings.read_text())
        self.assertEqual({k: v for k, v in new.items() if k != "hooks"}, {k: v for k, v in value.items() if k != "hooks"})
        self.assertEqual(new["hooks"]["Stop"], self.FOREIGN["hooks"]["Stop"])
        self.assertEqual(new["hooks"]["PreToolUse"][0], self.FOREIGN["hooks"]["PreToolUse"][0])
        self.assertEqual([len(g["hooks"]) for g in new["hooks"]["SessionStart"]], [6])
        self.assertEqual([len(g["hooks"]) for g in new["hooks"]["UserPromptSubmit"]], [7])
        tool = f'"{sys.executable}" -I "{self.base}/current/age.py" hook'
        self.assertEqual(new["hooks"]["PreToolUse"][1]["hooks"][0]["command"],
                         f"{shutil.which('timeout')} 10 {tool} --gate || exit 2")
        self.assertEqual(new["hooks"]["SessionStart"][0]["hooks"][0]["command"], f"{tool} --part 1")
        record = json.loads((self.base / "install.json").read_text())
        self.assertEqual((record["source_commit"], record["manifest_sha256"], record["zip_sha256"]),
                         (self.pkg["commit"], self.pkg["manifest_sha"], self.pkg["zip_sha"]))
        self.assertEqual(record["first_transition_backup"], str(backup))
        snapshot = self.snapshot()
        again = self.install(self.pkg)
        self.assertIn("nothing changed", again.stdout)
        self.assertEqual(self.snapshot(), snapshot)
        tool_path = self.base / "current" / "age.py"
        for command in ("rollback", "uninstall"):
            subprocess.run([sys.executable, "-I", str(tool_path), command], capture_output=True)
        self.assertEqual(digest(project), before)

    def test_generated_commands(self):
        age = import_file(self.unzip(self.pkg) / "age.py")
        py = r"C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe"
        base = r"C:\Users\Administrator\AppData\Local\sen05_age"
        run = ('"C:/Users/Administrator/AppData/Local/Programs/Python/Python312/python.exe" -I '
               '"C:/Users/Administrator/AppData/Local/sen05_age/current/age.py" hook')
        entries = age.age_entries(base, py, "win32")
        self.assertEqual(entries[2][2][0]["command"],
                         f'"C:/Program Files/Git/usr/bin/timeout.exe" 10 {run} --gate || exit 2')
        self.assertEqual(entries[0][2][0]["command"], f"{run} --part 1")
        self.assertEqual(entries[1][2][6]["command"], f"{run} --update")          # designation: never under timeout.exe
        self.assertEqual([len(e[2]) for e in entries], [6, 7, 1])
        self.assertEqual([h["command"].rsplit(" ", 1)[-1] for h in entries[0][2]], ["1", "2", "3", "4", "5", "6"])
        self.assertRaises(age.Refused, age.age_entries, base, py, "darwin")
        self.assertRaises(age.Refused, age.age_entries, "/a$b", "/usr/bin/python3", "linux")
        linux = age.age_entries("/h/.local/share/sen05_age", "/usr/bin/python3", "linux")
        for _, _, hooks in linux:
            for h in hooks:
                self.assertRegex(h["command"], r'^(/usr/bin/timeout 10 )?"/usr/bin/python3" -I "/h/')
        self.assertEqual([e[2][0]["timeout"] for e in linux], [20, 20, 30])

    def test_windows_install(self):
        age = import_file(self.unzip(self.pkg) / "age.py")
        args = (str(self.pkg["zip"]), self.pkg["zip_sha"], self.pkg["manifest_sha"], self.pkg["commit"])
        base = self.home / "AppData" / "Local" / "sen05_age"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(age.install(*args, platform="win32", python="C:/Python312/python.exe"), 0)
        self.assertTrue((base / "current" / "MANIFEST.json").is_file())
        settings = json.loads(self.settings.read_text())
        self.assertEqual(len(age.hooks_of(settings, lambda h: True)), 14)
        self.assertEqual(settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"],
                         f'"C:/Program Files/Git/usr/bin/timeout.exe" 10 "C:/Python312/python.exe" -I "{base}/current/age.py" '
                         "hook --gate || exit 2")

    def test_install_scripts(self):
        folder = self.unzip(self.pkg)
        run = subprocess.run(["sh", str(folder / "install.sh"), str(self.pkg["zip"]), self.pkg["zip_sha"],
                              self.pkg["manifest_sha"], self.pkg["commit"]], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        cmd = (folder / "install.cmd").read_bytes()
        self.assertEqual(cmd.count(b"\r\n"), cmd.count(b"\n"))
        self.assertLess(cmd.index(b"py -3"), cmd.index(b"\npython "))


class AC04Lifecycle(Base):
    def run_age(self, *args: str):
        return subprocess.run([sys.executable, "-I", str(self.unzip(self.pkg) / "age.py"), *args], capture_output=True, text=True)

    def record(self) -> dict:
        return json.loads((self.base / "install.json").read_text())

    def test_rollback_swaps_and_digests_follow(self):
        before = digest(self.settings)
        run = self.run_age("rollback")
        self.assertEqual(run.returncode, 1)
        self.assertIn("nothing changed", run.stdout)
        self.assertIn("age_deploy.sh rollback", run.stdout)
        self.assertEqual(digest(self.settings), before)
        new = package("l4", level_change("L4_roles", "CHANGED-L4-LINE"))
        self.assertEqual(self.install(new).returncode, 0)
        self.assertEqual(self.record()["previous"]["manifest_sha256"], self.pkg["manifest_sha"])
        for want, other in ((self.pkg, new), (new, self.pkg)):
            self.assertEqual(self.run_age("rollback").returncode, 0)
            self.assertEqual(self.record()["zip_sha256"], want["zip_sha"])
            self.assertEqual(self.record()["previous"]["zip_sha256"], other["zip_sha"])
            self.assertEqual(digest(self.base / "current" / "MANIFEST.json"), want["manifest_sha"])
            self.assertEqual(self.run_age("verify").returncode, 0)

    def test_uninstall_restores_bytes(self):
        self.run_age("uninstall")                       # setUp installed into an empty HOME
        self.assertFalse(self.settings.exists())
        self.assertEqual(len(BO_SETTINGS) > 100, True)
        self.settings.write_bytes(BO_SETTINGS)
        self.assertEqual(self.install(self.pkg).returncode, 0)
        self.confirm()
        run = self.run_age("uninstall")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.settings.read_bytes(), BO_SETTINGS)
        self.assertTrue((self.state / "roles.jsonl").is_file())
        self.assertTrue((self.state / f"{SID}.json").is_file())
        self.assertFalse((self.base / "current").exists())
        self.assertTrue(list(self.settings.parent.glob("*.age-bak-*")))
        run = self.run_age("verify")
        self.assertEqual(run.returncode, 1)
        self.assertIn("not installed", run.stdout)

    def test_uninstall_keeps_later_changes(self):
        value = json.loads(self.settings.read_text())
        value["added"] = 1
        value["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "stop.sh"}]}]
        self.settings.write_text(json.dumps(value))
        self.assertEqual(self.run_age("uninstall").returncode, 0)
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"added": 1, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "stop.sh"}]}]}})

    def test_verify(self):
        run = self.run_age("verify")
        self.assertEqual(run.returncode, 0, run.stdout)
        good = self.settings.read_bytes()

        def fails(text: str) -> None:
            run = self.run_age("verify")
            self.assertEqual(run.returncode, 1, run.stdout)
            self.assertIn(text, run.stdout)
        value = json.loads(good)
        self.settings.write_text(json.dumps({**value, "disableAllHooks": True}))
        fails("disableAllHooks")
        value["hooks"].pop("PreToolUse")
        self.settings.write_text(json.dumps(value))
        fails("hooks in the user settings")
        self.settings.write_bytes(good)
        record = self.record()
        (self.base / "install.json").write_text(json.dumps({**record, "interpreter": "/no/python"}))
        fails("interpreter not usable")
        (self.base / "install.json").write_text(json.dumps(record))
        append("current/VERSION", "x")(self.base)
        fails("installed files changed")

    def test_verify_repo(self):
        repo = self.tmp / "repo"
        sh(self.tmp, "clone", "-q", "--no-local", str(self.pkg["repo"]), str(repo))
        sh(repo, "branch", "released", "origin/released")
        run = self.run_age("verify", "--repo", str(repo))
        self.assertEqual(run.returncode, 0, run.stdout)
        append("registry/roles.yaml", "# x\n")(repo)
        (repo / "roles" / "cards" / "PA.md").unlink()
        sh(repo, "add", "-A")
        sh(repo, "commit", "-qm", "x")
        sh(repo, "branch", "-f", "released", "HEAD")
        run = self.run_age("verify", "--repo", str(repo))
        self.assertEqual(run.returncode, 1)
        self.assertIn("released differs from the installed release: registry/roles.yaml", run.stdout)
        self.assertIn("released has no roles/cards/PA.md", run.stdout)


class AC05Kept(Base):
    def test_load_completeness(self):
        self.assertFalse(self.complete())
        self.start()
        self.assertTrue(self.complete())
        self.age.marker_path(SID, 3).unlink()
        self.assertEqual(self.gate().returncode, 2)
        self.start()
        path = self.age.marker_path(SID, 1)
        value = json.loads(path.read_text())
        path.write_text(json.dumps({**value, "at": value["at"] - 121}))
        self.assertFalse(self.complete())
        self.start()
        with mock.patch.object(self.age, "load", side_effect=SystemExit("boom")), self.assertRaises(SystemExit):
            self.age.hook_part(2, {"session_id": SID})
        self.assertFalse(self.age.marker_path(SID, 2).exists())

    def test_only_the_exact_role_command(self):
        self.start()
        for role in ("PA", "PM"):
            self.assertEqual(self.gate("Bash", {"command": self.command(role)}).returncode, 0)
        for role in ("SA", "MA", "IE"):
            self.assertEqual(self.gate("Bash", {"command": self.command(role)}).returncode, 2, role)
        good = self.command()
        link = self.tmp / "link.py"
        link.symlink_to(self.tool)
        copy = self.tmp / "age.py"
        shutil.copy(self.tool, copy)
        bad = [good + "; ls", good + " && ls", good + "\nls", good + "\n", good + " $(ls)", good + " `ls`", good + " | cat",
               good.replace(" -I", "  -I"), good + " ", " " + good, good.replace('" role', '"role'),
               good.replace(SID, "other-session"), good.replace(str(self.tool), str(link)),
               good.replace(str(self.tool), str(copy)), good.replace(str(self.tool), "current/age.py"),
               good.replace(f'"{sys.executable}"', "python3"), f"AGE_SESSION_ID={SID} {good}", self.command("Owner")]
        for command in bad:
            run = self.gate("Bash", {"command": command})
            self.assertEqual(run.returncode, 2, command)
            self.assertIn("AGE GATE", run.stderr)
        for name in ("Read", "Edit", "Write", "ToolSearch", "Agent", "PowerShell", "mcp__x__y"):
            run = self.gate(name, {"command": good})
            self.assertEqual(run.returncode, 2, name)
            self.assertIn("with the Bash tool", run.stderr)
        self.assertEqual(self.run_tool("hook", "--gate", data="not json").returncode, 2)
        self.assertEqual(self.run_tool("hook", "--gate", data="[]").returncode, 2)
        self.assertEqual(self.gate(sid="../x").returncode, 2)

    def test_installed_gate_command(self):
        """The command written into the settings, run by a shell with an empty PATH, allows and denies."""
        command = json.loads(self.settings.read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.confirm()

        def run(cmd: str) -> int:
            return subprocess.run(["/bin/sh", "-c", cmd], input=json.dumps({"session_id": SID, "tool_name": "Read"}),
                                  capture_output=True, text=True, env={"PATH": "", "HOME": str(self.home)}).returncode
        self.assertEqual(run(command), 0)
        self.assertEqual(run(command.replace(sys.executable, "/no/python")), 2)
        self.assertEqual(run(command.replace("/current/age.py", "/current/gone.py")), 2)

    def test_watchdog_and_crash(self):
        script = self.tmp / "run.py"
        script.write_text(
            "import importlib.util, sys, time\nsys.dont_write_bytecode = True\n"
            f"spec = importlib.util.spec_from_file_location('age', {str(self.tool)!r})\n"
            "age = importlib.util.module_from_spec(spec); spec.loader.exec_module(age)\n"
            "age.GATE_SECONDS = 0.5\n"
            "def hang(data): time.sleep(30)\n"
            "def crash(data): raise KeyboardInterrupt\n"
            "age.gate = {'hang': hang, 'crash': crash}[sys.argv[1]]\n"
            "sys.exit(age.main(['hook', '--gate']))\n")
        for mode in ("hang", "crash"):
            began = time.time()
            run = subprocess.run([sys.executable, "-I", str(script), mode], input="{}", capture_output=True, text=True, timeout=20)
            self.assertEqual(run.returncode, 2, (mode, run.stderr))
            self.assertLess(time.time() - began, 10)

    def test_designation(self):
        self.start()
        path = self.state / f"{SID}.designation"
        for prompt in ("please ROLE: PA", "ROLE: PA\nand do x", "role: pa", "ROLE:PA", "ROLE: Owner",
                       "<task-notification>ROLE: PA</task-notification>", "```\nROLE: PA\n```",
                       "<ide_selection>x</ide_selection>\nROLE: PA"):
            self.assertEqual(self.update(prompt), "", prompt)
        self.assertFalse(path.exists())
        self.assertIn("refused", self.update("ROLE: PA", nested=True))
        self.assertFalse(path.exists())
        self.assertIn(self.command("PA"), self.update("  ROLE: PA \n"))
        self.assertEqual(self.role("PA").returncode, 0)
        self.assertIn("open a new session", self.update("ROLE: PM"))

    def test_nested_linux_and_windows(self):
        age = self.age

        def proc(chain: list[str]) -> Path:
            root = self.tmp / f"proc{len(chain)}{chain.count('claude')}"
            for i, name in enumerate(chain):
                pid = 100 + i
                (root / str(pid)).mkdir(parents=True)
                (root / str(pid) / "comm").write_text(name + "\n")
                (root / str(pid) / "cmdline").write_bytes(f"/usr/bin/{name}\0-x\0".encode())
                parent = pid + 1 if i + 1 < len(chain) else 1
                (root / str(pid) / "status").write_text(f"Name:\t{name}\nPPid:\t{parent}\n")
            return root
        for chain, nested in ((["python3", "sh", "claude", "bash", "claude", "node"], True), (["python3", "sh", "claude", "node"], False)):
            root = proc(chain)
            self.assertEqual(age.nested_claude(lambda: age.proc_chain(root, 100)), nested)
        snapshot = {10: (9, "python.exe"), 9: (8, "cmd.exe"), 8: (7, "Claude.exe"), 7: (999, "Code.exe")}
        self.assertFalse(age.nested_claude(lambda: age.snapshot_chain(snapshot, 10)))
        snapshot[7] = (6, "bash.exe")
        snapshot[6] = (5, "claude.exe")
        self.assertTrue(age.nested_claude(lambda: age.snapshot_chain(snapshot, 10)))
        self.assertTrue(age.nested_claude(lambda: age.snapshot_chain({}, 10)))
        self.assertTrue(age.nested_claude(lambda: age.proc_chain(self.tmp / "noproc", 100)))
        with mock.patch.object(age.sys, "platform", "win32"), mock.patch.object(age, "windows_snapshot", lambda: {}):
            self.assertRaises(OSError, age.process_chain)

    def test_role_refusals_and_compact(self):
        self.assertEqual(self.role("PM", sid="../x").returncode, 1)
        self.start()
        self.assertIn("has not designated", self.role("PM").stderr)
        self.update("ROLE: PM")
        self.assertIn("designated PM, not PA", self.role("PA").stderr)
        self.age.marker_path(SID, 2).unlink()
        self.assertIn("not completely loaded", self.role("PM").stderr)
        self.start()
        run = self.role("PM")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn((ROOT / "roles/cards/PM.md").read_text(encoding="utf-8").rstrip(), run.stdout)
        self.assertIn("already has the role", self.role("PM").stderr)
        self.assertEqual(self.gate().returncode, 0)
        self.assertIn("----- card:PM -----", self.start(source="compact")[5])
        self.assertEqual(self.gate().returncode, 0)

    def test_legacy_and_corrupt_state(self):
        self.start()
        path = self.state / f"{SID}.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "role": "IE"}))
        run = self.gate()
        self.assertEqual(run.returncode, 2)
        self.assertIn("holds the role IE", run.stderr)
        self.assertNotIn("`ROLE: PA`", run.stderr)
        part6 = self.run_tool("hook", "--part", "6", data={"session_id": SID}).stdout
        self.assertIn("ROLE NOT SET: this session holds the role IE", part6)
        self.assertIn("opens a new session", part6)
        self.assertNotIn("`ROLE: PA`", part6)
        for bad in ("{broken", "[1]"):
            path.write_text(bad)
            self.assertEqual(self.gate().returncode, 2)
            self.assertEqual(self.role("PM").returncode, 1)

    def test_prompt_fallback(self):
        data = {"session_id": SID, "prompt": "hi"}
        for n in range(1, PARTS + 1):
            self.assertIn(f"part {n}/{PARTS}", self.run_tool("hook", "--part", str(n), "--fallback", data=data).stdout)
        self.assertTrue(self.complete())
        self.assertIn("ROLE NOT SET", (self.run_tool("hook", "--part", "6", data=data).stdout))
        self.assertEqual(self.run_tool("hook", "--part", "1", "--fallback", data=data).stdout, "")

    def test_new_release_gives_update(self):
        self.confirm()
        new = package("l4", level_change("L4_roles", "CHANGED-L4-LINE"))
        self.assertEqual(self.install(new).returncode, 0)
        run = self.gate()
        self.assertEqual(run.returncode, 2)
        self.assertIn(f"governance changed {self.pkg['commit'][:7]}→{new['commit'][:7]}", run.stderr)
        out = self.update()
        self.assertIn("AGE UPDATE", out)
        self.assertIn("CHANGED-L4-LINE", out)
        self.assertNotIn("INCOMPLETE", out)
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.update(), "")

    def test_update_too_large(self):
        self.confirm()
        self.assertEqual(self.install(package("big", level_change("L3_system", "x" * 9500))).returncode, 0)
        out = self.update()
        self.assertIn("LOAD INCOMPLETE", out)
        self.assertLess(len(out), 9500)
        self.assertEqual(self.gate().returncode, 2)
        self.assertIn("run: get system", self.start()[2])
        self.assertFalse(self.complete())

    def test_unreadable_release_warns_once(self):
        self.confirm()
        (self.base / "install.json").write_text("{bad")
        self.assertEqual(self.gate().returncode, 2)
        self.assertIn("AGE WARNING", self.update())
        self.assertEqual(self.update(), "")

    def test_every_output_under_limit(self):
        projects = {"AGE": self.workspace}
        sh(self.workspace, "init", "-q", "-b", "main")
        we = self.tmp / "wisdom_engine"
        we.mkdir()
        sh(we, "init", "-q", "-b", "main")
        (we / "catchup.md").write_text("## Now\n" + NOW + "y" * (1500 - len(NOW)) + "\n")
        sh(we, "add", "-A")
        sh(we, "commit", "-qm", "we")
        sh(we, "worktree", "add", "-q", str(self.tmp / "we_wt"), "-b", "wt")
        (self.workspace / "catchup.md").write_text("## Now\n" + NOW + "y" * (1500 - len(NOW)) + "\n")
        sh(self.workspace, "add", "-A")
        sh(self.workspace, "commit", "-qm", "age")
        (self.tmp / "other").mkdir()
        projects.update(WE=we, WT=self.tmp / "we_wt", OTHER=self.tmp / "other")
        sizes = {}
        for label, project in projects.items():
            for role in (None, "PA", "PM"):
                sid = f"{label}-{role}"
                self.project = project
                self.start(sid)
                if role:
                    self.update(f"ROLE: {role}", sid=sid)
                    self.assertEqual(self.role(role, sid).returncode, 0)
                out = self.start(sid, source="compact")
                for n, text in enumerate(out, 1):
                    sizes[(label, role, n)] = len(text)
                self.assertTrue(self.complete(sid), (label, role))
                if label != "OTHER":
                    self.assertIn("## Now", out[5], (label, role))
                if label in ("WE", "WT"):
                    self.assertIn("module WE", out[5])
        self.assertLess(max(sizes.values()), 9500, sizes)
        print("\nmax characters per part:", {n: max(v for k, v in sizes.items() if k[2] == n) for n in range(1, PARTS + 1)})


class AC06Reality(Base):
    def part4(self, env=None) -> str:                       # the dynamic part (part 6 of 6)
        return self.run_tool("hook", "--part", "6", data={"session_id": SID}, env=env).stdout

    def line(self, hostname: str) -> str:
        values = self.age.load(["registry:modules", "registry:systems"])[1]
        with mock.patch.object(self.age.socket, "gethostname", lambda: hostname), \
                mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.project)}):
            return self.age.reality({}, values, None)[0]

    def test_hostname_any_case(self):
        self.assertIn("VM OG8, AGE PRIMARY yes", self.line("vm-og"))
        self.assertIn("VM OG8, AGE PRIMARY yes", self.line("VM-OG"))
        self.assertIn("VM BO20, AGE PRIMARY no", self.line("VM-BO20"))
        self.assertIn("VM BO20", self.line("vm-bo20"))
        self.assertIn("VM UNKNOWN, AGE PRIMARY no", self.line("somewhere"))

    def test_git_missing(self):
        out = self.part4(env={"PATH": str(self.tmp / "nothing")})
        self.assertIn("branch UNKNOWN, HEAD UNKNOWN, changed files UNKNOWN", out)

    def test_bo_workspace_without_git(self):
        self.project = self.tmp / "Robots"
        self.project.mkdir()
        self.confirm("PA")
        out = self.part4()
        self.assertIn("workspace Robots, module BO, not a git repository, role PA", out)
        self.assertNotIn("UNKNOWN, HEAD", out)
        self.assertIn("CATCHUP UNKNOWN", out)
        self.assertIn("with the Owner's consent", out)
        self.assertIn("never overwrite an existing file", out)
        self.assertFalse((self.project / "catchup.md").exists())
        self.assertEqual(self.gate().returncode, 0)

    def test_repository_and_worktree(self):
        sh(self.workspace, "init", "-q", "-b", "main")
        sh(self.workspace, "add", "-A")
        sh(self.workspace, "commit", "-qm", "w")
        out = self.part4()
        self.assertIn(f"workspace sen05_age, module AGE, branch main, HEAD {sh(self.workspace, 'rev-parse', '--short', 'HEAD')}, changed files 0", out)
        self.project = self.tmp / "wt"
        sh(self.workspace, "worktree", "add", "-q", str(self.project), "-b", "wt")
        (self.workspace / "catchup.md").write_text(f"## Now\n{NOW}- Extra: MAIN-ONLY\n")
        out = self.part4()
        self.assertIn("MAIN-ONLY", out)
        self.assertIn("branch wt", out)

    def test_catchup_labels_and_length_and_utf8(self):
        path = self.workspace / "catchup.md"
        path.write_text("## Now\n- Updated: đã xong — ✓\n- Scope: y\n", encoding="utf-8")
        out = self.part4()
        self.assertIn("đã xong — ✓", out)
        self.assertIn("missing labels in ## Now: Branch, State, Done, Approved, Pending, Next", out)
        path.write_text("## Now\n" + NOW + "z" * 1500 + "\n")
        out = self.part4()
        self.assertIn("limit 1500", out)
        self.assertNotIn("zzzz", out)

    def test_unregistered_workspace(self):
        self.project = self.tmp / "elsewhere"
        self.project.mkdir()
        self.assertIn("WORKSPACE UNKNOWN", self.part4())


class AC07Unreleased(Base):
    def test_information_only(self):
        repo = self.tmp / "repos" / "sen05_age"
        sh(self.tmp, "clone", "-q", "--no-local", str(self.pkg["repo"]), str(repo))
        sh(repo, "branch", "released", "origin/released")
        self.project = repo
        self.assertIn("UNRELEASED: none", self.start()[5])
        append("registry/roles.yaml", "# CHANGED-IN-REPO\n")(repo)
        sh(repo, "commit", "-qam", "x")
        sh(repo, "branch", "-f", "released", "HEAD")
        out = self.start()
        self.assertIn(f"refs/heads/released is {sh(repo, 'rev-parse', 'released')[:7]}, the installed release was built from "
                      f"{self.pkg['commit'][:7]}", out[5])
        self.assertIn("working tree differs from the installed release: registry/roles.yaml", out[5])
        self.assertNotIn("CHANGED-IN-REPO", "".join(out))
        self.assertTrue(self.complete())


class AC08State(Base):
    def test_touch_prune_and_role_log(self):
        legacy = self.home / ".local" / "state" / "sen05_age" / "sessions"
        legacy.mkdir(parents=True)
        (legacy / "old.json").write_text("{}")
        os.utime(legacy / "old.json", (0, 0))
        self.confirm("PA", sid="active")
        self.confirm("PM", sid="idle")
        self.assertTrue(str(self.age.STATE).startswith(str(self.base)))
        old, recent = time.time() - 31 * 86400, time.time() - 29 * 86400
        files = [p for p in self.state.rglob("*") if p.is_file()]
        for path in files:
            os.utime(path, (old, old))
        self.update("hello", sid="active")
        for path in self.age.session_files("active"):
            if path.exists():
                self.assertGreater(path.stat().st_mtime, time.time() - 60, path)
        keep = self.state / "recent.json"
        keep.write_text("{}")
        os.utime(keep, (recent, recent))
        self.start(sid="new")
        self.assertFalse(list(self.state.glob("idle*")))
        self.assertTrue(keep.is_file())
        self.assertTrue(self.complete("active"))
        lines = [json.loads(x) for x in (self.state / "roles.jsonl").read_text().splitlines()]
        self.assertEqual([(x["session_id"], x["role"]) for x in lines], [("active", "PA"), ("idle", "PM")])
        self.assertEqual(set(lines[0]), {"session_id", "role", "designated_at", "confirmed_at", "hostname", "workspace",
                                         "module", "source_commit", "manifest_sha256"})
        self.assertEqual((lines[0]["workspace"], lines[0]["module"], lines[0]["source_commit"]),
                         ("sen05_age", "AGE", self.pkg["commit"]))
        self.assertEqual([p.name for p in legacy.iterdir()], ["old.json"])


class AC09Build(Base):
    installed = False

    def test_deterministic_whitelist_and_manifest(self):
        out = self.tmp / "again"
        run = subprocess.run([sys.executable, "-I", str(self.pkg["repo"] / "tools" / "age.py"), "build", "--commit",
                              self.pkg["commit"], "--out", str(out)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(next(out.glob("*.zip")).read_bytes(), self.pkg["zip"].read_bytes())
        self.assertEqual(self.pkg["zip"].name, f"sen05_age-2.5-{self.pkg['commit'][:7]}.zip")
        levels = ["00_preamble", "L1_constitution", "L2_domain", "L3_system", "L4_roles", "L5_protocol"]
        want = {"age.py", "install.sh", "install.cmd", "README.md", "VERSION", "MANIFEST.json", "roles/conventions.md",
                "roles/cards/PA.md", "roles/cards/PM.md", "registry/systems.yaml",
                "registry/modules.yaml", "registry/roles.yaml", *[f"governance/levels/{n}.md" for n in levels]}
        with zipfile.ZipFile(self.pkg["zip"]) as archive:
            self.assertEqual(set(archive.namelist()), want)
        self.assertEqual(self.pkg["manifest"]["source_commit"], self.pkg["commit"])
        self.assertEqual(self.pkg["manifest"]["files"]["age.py"][0], "tools/age.py")

    def test_validator_failure_refuses(self):
        repo = self.tmp / "bad"
        sh(self.tmp, "clone", "-q", "--no-local", str(self.pkg["repo"]), str(repo))
        append("governance/levels/L1_constitution.md", "x\n")(repo)
        sh(repo, "commit", "-qam", "bad")
        run = subprocess.run([sys.executable, "-I", str(repo / "tools" / "age.py"), "build", "--commit",
                              sh(repo, "rev-parse", "HEAD"), "--out", str(self.tmp / "no")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("validator failed", run.stderr)
        self.assertFalse((self.tmp / "no").exists())

    def test_governance_source_and_levels(self):
        source = (ROOT / "governance/source/SEN05_AGE_Governance_v2.5.md").read_bytes()
        old = ROOT / "governance/source/history/SEN05_AGE_Governance_v2.0.md"
        self.assertEqual(digest(old), "fa6eab47affa52aadbe78142672443e9d517c2cc6741023ffc1a36bf6f0538d5")
        differ = [(a, b) for a, b in zip(old.read_bytes().split(b"\n"), source.split(b"\n")) if a != b]
        self.assertEqual(len(old.read_bytes().split(b"\n")), len(source.split(b"\n")))
        self.assertEqual(len(differ), 4)       # title, Status, Revision scope and the Concurrency paragraph of Level 5 only
        self.assertTrue(differ[0][1].startswith(b"# SEN05 \xe2\x80\x94 AI Governance Framework v2.5"))
        self.assertTrue(differ[1][1].startswith(b"Status: Governance text approved by the System Owner (DEC-AGE-20261215-001"))
        self.assertTrue(differ[2][1].startswith(b"Revision scope: Level 5 (Concurrency) only"))
        self.assertTrue(differ[3][1].startswith(b"Implement in isolated worktrees where feasible;"))
        self.assertNotIn(b"Preserve original `CLAUDE.md` and memory", source)
        now = b""
        for name in ("00_preamble", "L1_constitution", "L2_domain", "L3_system", "L4_roles", "L5_protocol"):
            raw = (ROOT / "governance" / "levels" / f"{name}.md").read_bytes()
            now += raw[raw.index(b"\n---\n", 4) + 5:]
        self.assertEqual(now, source)


class AC11SixParts(Base):
    """TASK-20261213-001: six injected parts, the gate over all six, roles PA and PM, refusal of roles of 1.x."""

    def body(self, name: str) -> str:
        raw = (ROOT / "governance" / "levels" / f"{name}.md").read_text(encoding="utf-8")
        return raw[raw.index("\n---\n", 4) + 5:].rstrip()

    def test_load_layout_heads_and_card_once(self):
        self.confirm("PA")
        out = self.start(source="compact")
        self.assertEqual(len(out), PARTS)
        for n, text in enumerate(out, 1):
            self.assertTrue(text.startswith(f"AGE CONTEXT part {n}/{PARTS} — framework 2.5, commit "), (n, text[:80]))
        layout = {1: ["00_preamble", "L1_constitution"], 2: ["L2_domain"], 3: ["L3_system"], 4: ["L4_roles"], 5: ["L5_protocol"]}
        for n, names in layout.items():
            for name in names:
                self.assertIn(self.body(name), out[n - 1])
                self.assertEqual(sum(part.count(self.body(name)) for part in out), 1, name)       # exactly once in one load
        card = (ROOT / "roles/cards/PA.md").read_text(encoding="utf-8").rstrip()
        self.assertIn(card, out[5])
        self.assertEqual(sum(part.count(card) for part in out), 1)
        self.assertEqual(len(self.markers()), PARTS)

    def test_gate_needs_every_part_marker(self):
        self.confirm("PM")
        self.assertEqual(self.gate().returncode, 0)
        release = self.age.installed_release()
        for n in range(1, PARTS + 1):
            path = self.age.marker_path(SID, n)
            good = path.read_text()
            value = json.loads(good)
            for label, bad in (("missing", None), ("stale", {**value, "at": value["at"] - 121}),
                               ("other release", {**value, "release": "0" * 64}), ("not full", {**value, "mandatory_full": False})):
                if bad is None:
                    path.unlink()
                else:
                    path.write_text(json.dumps(bad))
                run = self.gate()
                self.assertEqual(run.returncode, 2, (n, label))
                self.assertIn("AGE GATE", run.stderr)
                path.write_text(good)
            self.assertEqual(self.gate().returncode, 0, n)
        self.assertTrue(self.age.load_complete(SID, release))

    def test_roles_pa_pm_only(self):
        self.start()
        self.assertEqual(self.gate().returncode, 2)
        for role in ("SA", "MA", "IE"):
            out = self.update(f"ROLE: {role}")
            self.assertIn("refused", out)
            self.assertIn("ROLE: PA", out)
            self.assertFalse((self.state / f"{SID}.designation").exists(), role)
            self.assertNotEqual(self.run_tool("role", role, SID).returncode, 0)
        self.assertIn("ROLE NOT SET", self.start()[5])
        self.assertIn("`ROLE: PA` or `ROLE: PM`", self.start()[5])
        self.assertIn(self.command("PA"), self.update("ROLE: PA"))
        self.assertEqual(self.role("PA").returncode, 0)
        self.assertEqual(self.gate().returncode, 0)

    def test_session_holding_a_role_of_1x_is_not_designated_again(self):
        for sid, extra in (("legacy-a", {"role": "SA", "designated_at": 1.0, "confirmed_at": 2.0}), ("legacy-b", {"role": "MA"}),
                           ("legacy-c", {"role": "IE", "designated_at": 5.0})):
            self.start(sid)
            path = self.state / f"{sid}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), **extra}))
            self.assertEqual(self.gate(sid=sid).returncode, 2, sid)
            for prompt in ("ROLE: PA", "ROLE: PM"):
                self.assertIn("already has the role", self.update(prompt, sid=sid), (sid, prompt))
                self.assertFalse((self.state / f"{sid}.designation").exists(), sid)
            run = self.role("PA", sid)
            self.assertEqual(run.returncode, 1)
            self.assertIn("already has the role", run.stderr)
            self.start(sid, source="compact")                              # a reload keeps the old role in the state
            self.assertEqual(json.loads(path.read_text())["role"], extra["role"], sid)
            self.assertIn("already has the role", self.update("ROLE: PA", sid=sid), sid)
            self.assertEqual(self.gate(sid=sid).returncode, 2, sid)          # the exact `role` command passes the gate, role_cmd refuses it (above)

    def test_state_left_by_1_6_is_denied_until_six_parts_are_loaded(self):
        self.confirm("PM")
        for n in (5, 6):
            self.age.marker_path(SID, n).unlink()                           # what 1.6 leaves: markers part1-part4 only
        self.assertEqual(len(self.markers()), 4)
        run = self.gate()
        self.assertEqual(run.returncode, 2)
        self.assertIn("not completely loaded", run.stderr)
        for n in (5, 6):
            self.run_tool("hook", "--part", str(n), data={"session_id": SID, "source": "startup"})
        self.assertEqual(self.gate().returncode, 0)

    def test_release_update_rewrites_six_markers_or_none(self):
        self.confirm("PM")
        new = package("l4", level_change("L4_roles", "CHANGED-L4-LINE"))
        self.assertEqual(self.install(new).returncode, 0)
        self.assertIn("AGE UPDATE", self.update())
        marks = [json.loads(self.age.marker_path(SID, n).read_text()) for n in range(1, PARTS + 1)]
        self.assertEqual({m["release"] for m in marks}, {new["manifest_sha"]})
        self.assertEqual(len({m["at"] for m in marks}), 1)
        self.assertEqual(self.gate().returncode, 0)
        self.assertEqual(self.install(package("big", level_change("L3_system", "x" * 9500))).returncode, 0)
        self.assertIn("LOAD INCOMPLETE", self.update())
        self.assertEqual(self.markers(), [])                               # none
        self.assertEqual(self.gate().returncode, 2)

    def test_part_sizes_with_real_headers_and_windows_paths(self):
        project = self.tmp / "Users" / "Administrator" / "Desktop" / "sen05_age"
        project.mkdir(parents=True)
        (project / "catchup.md").write_text("## Now\n" + NOW + "y" * (1500 - len(NOW)) + "\n", encoding="utf-8")
        sh(project, "init", "-q", "-b", "main")
        self.project = project
        windows = ('"C:/Users/Administrator/AppData/Local/Programs/Python/Python312/python.exe" -I '
                   '"C:/Users/Administrator/AppData/Local/sen05_age/current/age.py"')
        for role in (None, "PA", "PM"):
            sid = f"size-{role}"
            self.start(sid)
            if role:
                self.update(f"ROLE: {role}", sid=sid)
                self.assertEqual(self.role(role, sid).returncode, 0)
            for label, patch in (("linux", None), ("windows", windows)):
                with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(project)}):
                    ctx = mock.patch.object(self.age, "tool_command", lambda: patch) if patch else mock.patch.dict(os.environ)
                    with ctx:
                        parts = [self.age.hook_part(n, {"session_id": sid, "source": "compact"}) for n in range(1, PARTS + 1)]
                self.assertLessEqual(max(len(x) for x in parts), self.age.HOOK_LIMIT, (role, label, [len(x) for x in parts]))
                self.assertTrue(self.complete(sid), (role, label))            # no mandatory block replaced by its fallback
                self.assertNotIn("too large to inject", "".join(parts[:5]))
                self.assertIn("## Now", parts[5])

    def test_reload_after_compact_clear_and_resume_needs_all_six_markers(self):
        self.confirm("PM")
        for source in ("compact", "clear", "resume"):
            self.age.drop_markers(SID)
            self.assertEqual(self.gate().returncode, 2, source)
            for n in range(1, PARTS):
                self.run_tool("hook", "--part", str(n), data={"session_id": SID, "source": source})
                self.assertEqual(self.gate().returncode, 2, (source, n))          # five of six markers: still denied
            self.run_tool("hook", "--part", str(PARTS), data={"session_id": SID, "source": source})
            self.assertEqual(self.gate().returncode, 0, source)
            self.assertEqual(len(self.markers()), PARTS)

    def test_install_registers_only_the_six_part_update_and_gate_hooks(self):
        settings = json.loads(self.settings.read_text())
        self.assertEqual(set(settings["hooks"]), {"SessionStart", "UserPromptSubmit", "PreToolUse"})
        commands = [h["command"] for groups in settings["hooks"].values() for g in groups for h in g["hooks"]]
        self.assertEqual(len(commands), 14)
        self.assertEqual(sorted(c.rsplit(" ", 1)[-1] for c in commands if "--part" in c and "--fallback" not in c), list("123456"))
        self.assertEqual(sum("--fallback" in c for c in commands), 6)
        self.assertEqual(sum(c.endswith("--update") for c in commands), 1)
        self.assertEqual(sum("--gate" in c for c in commands), 1)

    def test_uninstall_removes_hooks_of_1x_and_keeps_everything_else(self):
        run = f'"{sys.executable}" -I "{self.base}/current/age.py" hook'
        old = {"hooks": {"SessionStart": [{"matcher": "startup|clear|compact", "hooks": [
                   {"type": "command", "command": f"{run} --part {n}", "timeout": 20} for n in (1, 2, 3, 4)]}],
               "UserPromptSubmit": [{"hooks": [{"type": "command", "command": f"{run} --part {n} --fallback", "timeout": 20}
                                               for n in (1, 2, 3, 4)] + [{"type": "command", "command": f"{run} --update", "timeout": 5}]}],
               "PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": f"/usr/bin/timeout 10 {run} --gate || exit 2", "timeout": 30}]}],
               "Stop": [{"hooks": [{"type": "command", "command": "stop.sh"}]}]}, "theme": "dark"}
        self.settings.write_text(json.dumps(old))
        kept = {"records/DEC-X.md": "record", "catchup.md": "catchup", ".claude/projects/p/memory/m.md": "memory"}
        for rel, text in kept.items():
            (self.home / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.home / rel).write_text(text)
        before = {rel: digest(self.home / rel) for rel in kept}
        run_ = subprocess.run([sys.executable, "-I", str(self.base / "current" / "age.py"), "uninstall"], capture_output=True, text=True)
        self.assertEqual(run_.returncode, 0, run_.stderr)
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "stop.sh"}]}]}, "theme": "dark"})
        self.assertEqual({rel: digest(self.home / rel) for rel in kept}, before)
        self.assertFalse((self.base / "current").exists())


class AC10Export(Base):
    installed = False

    def test_metadata_only(self):
        legacy = self.tmp / "sessions"
        legacy.mkdir()
        full = {"session_id": "a", "role": "IE", "designated_at": 1.0, "confirmed_at": 2.0, "source": "startup",
                "version": {"framework_version": "1.3", "commit": "c" * 40, "keys": {"x": "DIGEST-SECRET"}},
                "module": "AGE", "recorded_at": "t", "modules": {"AGE": "DIGEST-SECRET"}, "context": "CONTEXT-SECRET"}
        (legacy / "a.json").write_text(json.dumps(full))
        (legacy / "a.designation").write_text(json.dumps({"role": "IE", "at": 1.0}))
        (legacy / "a.CLAUDE.md").write_text("CLAUDE-SECRET")
        (legacy / "a.part1").write_text("")
        (legacy / "a.load").mkdir()
        for n in (1, 2, 3, 4):
            (legacy / "a.load" / f"part{n}").write_text("{}")
        (legacy / "b.json").write_text("{bad")
        out = self.tmp / "roles.jsonl"
        run = subprocess.run([sys.executable, "-I", str(ROOT / "tools" / "age.py"), "export-evidence", str(legacy), str(out)],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        text = out.read_text()
        for word in ("SECRET", "context", "keys", "modules"):
            self.assertNotIn(word, text)
        a, b, summary = [json.loads(x) for x in text.splitlines()]
        self.assertEqual(a["files"], {"json": 1, "designation": 1, "CLAUDE.md": 1, "part": 1, "load": 4})
        self.assertEqual((a["role"], a["designated_at"], a["confirmed_at"], a["load_source"], a["framework"],
                          a["loaded_commit"], a["module"], a["recorded_at"], a["designation"]),
                         ("IE", 1.0, 2.0, "startup", "1.3", "c" * 40, "AGE", "t", {"role": "IE", "at": 1.0}))
        self.assertEqual(b["role"], None)
        self.assertEqual(summary["summary"], {"sessions": 2, "files": {"json": 2, "designation": 1, "CLAUDE.md": 1, "part": 1, "load": 4}})


if __name__ == "__main__":
    unittest.main()
