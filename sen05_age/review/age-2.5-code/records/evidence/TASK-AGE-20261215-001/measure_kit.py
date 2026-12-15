"""Measure the values of the white paper placeholders on the 2.5 candidate (TASK-AGE-20261215-001), in a temporary HOME.

Usage:  python3 -I -B records/evidence/TASK-AGE-20261215-001/measure_kit.py <package zip> <kit folder> <output json>
Installs the package with the kit helper into a temporary HOME (the Claude-process check replaced), starts sessions
for PA and PM in a workspace named sen05_age with a 1,500-character catchup `## Now`, measures the characters each
hook prints, counts the AGE hooks, then runs the kit's acceptance check twice: with the pre-install copy (the settings
line is PASS) and without it (INFO). `claude` is a stub on PATH that makes no network call and designates nothing, so
the nested-designation checks are measured with a stub (label INFERRED for those two lines, not VERIFIED).
The real HOME, ~/.claude, ~/.local/share/sen05_age and ~/sen05_age_audit are never touched; they are fingerprinted
before and after and the run stops on any difference. Standard library only.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
package, kit_dir, out_json = (Path(x).resolve() for x in sys.argv[1:4])
REAL = Path(os.path.expanduser("~"))


def fingerprint() -> dict:
    result = {}
    for path in (REAL / ".local" / "share" / "sen05_age", REAL / "sen05_age_audit"):
        if path.is_dir():
            for p in sorted(path.rglob("*")):
                if p.is_file() and "state" not in p.relative_to(path).parts[:1]:
                    result[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for f in (REAL / ".claude" / "settings.json", REAL / ".local" / "share" / "sen05_age" / "state" / "roles.jsonl"):
        result[str(f)] = hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else None
    return result


before = fingerprint()
tmp = Path(tempfile.mkdtemp(prefix="age_measure_")).resolve()
home = tmp / "home"
home.mkdir()
bin_dir = tmp / "bin"
bin_dir.mkdir()
(bin_dir / "claude").write_text(
    '#!/bin/sh\nprintf \'{"session_id": "00000000-0000-4000-8000-0000000000aa", "result": "stub: no network call"}\'\n')
(bin_dir / "claude").chmod(0o755)
env = {"HOME": str(home), "USERPROFILE": str(home), "LOCALAPPDATA": str(home / "AppData" / "Local"),
       "PATH": f"{bin_dir}:{os.environ['PATH']}"}
os.environ.update(env)
os.environ.pop("CLAUDE_PROJECT_DIR", None)

spec = importlib.util.spec_from_file_location("age_kit", kit_dir / "age_kit.py")
KIT = importlib.util.module_from_spec(spec)
spec.loader.exec_module(KIT)
assert str(KIT.base()).startswith(str(tmp)), KIT.base()
work_kit = tmp / "kit"
work_kit.mkdir()
shutil.copy2(package, work_kit / KIT.ZIP_NAME)
KIT.HERE = work_kit
KIT.no_claude = lambda: None
settings = home / ".claude" / "settings.json"
settings.parent.mkdir()
settings.write_text('{"theme": "dark"}\n', encoding="utf-8")
with mock.patch("builtins.input", lambda prompt="": "YES"), contextlib.redirect_stdout(io.StringIO()) as buf:
    KIT.install()
assert "INSTALL OK" in buf.getvalue(), buf.getvalue()[-800:]

hooks = [h for groups in json.loads(settings.read_text())["hooks"].values() for g in groups for h in g["hooks"]
         if f"{KIT.base().as_posix()}/current/age.py" in h["command"]]
tool = [sys.executable, "-I", str(KIT.base() / "current" / "age.py")]

workspace = tmp / "sen05_age"
workspace.mkdir()
labels = "Updated Scope Branch State Done Approved Pending Next".split()
now = "".join(f"- {x}: value\n" for x in labels)
(workspace / "catchup.md").write_text("## Now\n" + now + "y" * (1500 - len(now)) + "\n## Log\n- x\n", encoding="utf-8")
subprocess.run(["git", "-C", str(workspace), "init", "-q", "-b", "main"], check=True)
# second workspace: a clone of this repository (named sen05_age), `released` behind HEAD, catchup of 1,500 characters
clone_parent = tmp / "clone_parent"
clone_parent.mkdir()
repo_root = Path(__file__).resolve().parents[3]
clone = clone_parent / "sen05_age"
subprocess.run(["git", "clone", "-q", "--no-local", str(repo_root), str(clone)], check=True)
subprocess.run(["git", "-C", str(clone), "branch", "released", "HEAD~1"], check=True)
(clone / "catchup.md").write_text("## Now\n" + now + "y" * (1500 - len(now)) + "\n## Log\n- x\n", encoding="utf-8")
run_env = {**os.environ, "CLAUDE_PROJECT_DIR": str(workspace)}


def hook(*args: str, data: dict) -> str:
    r = subprocess.run([*tool, "hook", *args], input=json.dumps(data), capture_output=True, text=True, env=run_env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def start(sid: str, source: str = "startup") -> list[int]:
    return [len(hook("--part", str(n), data={"session_id": sid, "source": source}).rstrip("\n")) for n in range(1, 7)]


def designate(sid: str, role: str) -> None:
    assert "Run exactly this command" in hook("--update", data={"session_id": sid, "prompt": f"ROLE: {role}"})
    r = subprocess.run([*tool, "role", role, sid], capture_output=True, text=True, env=run_env)
    assert r.returncode == 0, r.stderr


sizes = {}
for role, sid in (("PA", "00000000-0000-4000-8000-000000000001"), ("PM", "00000000-0000-4000-8000-000000000002")):
    start(sid)
    designate(sid, role)
    sizes[role] = start(sid, "compact")                     # after the designation: the card is in part 6
scenarios = {"fresh workspace": {r: s_[5] for r, s_ in sizes.items()}}
run_env = {**os.environ, "CLAUDE_PROJECT_DIR": str(clone)}
scenarios["clone of the repository, released behind HEAD"] = {}
for role, sid in (("PA", "00000000-0000-4000-8000-000000000001"), ("PM", "00000000-0000-4000-8000-000000000002")):
    scenarios["clone of the repository, released behind HEAD"][role] = start(sid, "compact")[5]
we = tmp / "wisdom_engine"                                    # module WE: the largest module record of the registry
we.mkdir()
(we / "catchup.md").write_text("## Now\n" + now + "y" * (1500 - len(now)) + "\n## Log\n- x\n", encoding="utf-8")
for cmd in (["init", "-q", "-b", "main"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "we"]):
    subprocess.run(["git", "-C", str(we), *cmd], check=True, capture_output=True)
run_env = {**os.environ, "CLAUDE_PROJECT_DIR": str(we)}
scenarios["workspace of module WE (wisdom_engine)"] = {}
for role, sid in (("PA", "00000000-0000-4000-8000-000000000001"), ("PM", "00000000-0000-4000-8000-000000000002")):
    scenarios["workspace of module WE (wisdom_engine)"][role] = start(sid, "compact")[5]
run_env = {**os.environ, "CLAUDE_PROJECT_DIR": str(workspace)}
start("00000000-0000-4000-8000-000000000001", "compact")     # leave the first session loaded for the workspace of the checks
start("00000000-0000-4000-8000-000000000002", "compact")

gate_ok = subprocess.run([*tool, "hook", "--gate"], input=json.dumps({"session_id": "00000000-0000-4000-8000-000000000001",
                         "tool_name": "Read", "tool_input": {}}), capture_output=True, text=True, env=run_env).returncode


def acceptance(label: str) -> dict:
    os.environ["CLAUDE_PROJECT_DIR"] = str(workspace)
    os.chdir(workspace)
    KIT.RESULTS.clear()
    with contextlib.redirect_stdout(io.StringIO()) as b:
        code = KIT.check("00000000-0000-4000-8000-000000000001")
    os.environ.pop("CLAUDE_PROJECT_DIR", None)
    text = b.getvalue()
    m = re.search(r"ACCEPTANCE CHECKS: (\d+) PASS, (\d+) FAIL", text)
    lat = re.search(r"gate latency: p95 (\d+) ms, median (\d+) ms, (\d+) runs", text)
    (tmp / f"check_{label}.txt").write_text(text, encoding="utf-8")
    return {"label": label, "exit": code, "pass": int(m.group(1)), "fail": int(m.group(2)),
            "info": sum(1 for s, _, _ in KIT.RESULTS if s == "INFO"), "latency": lat.groups() if lat else None,
            "lines": [f"[{s}] {n}" for s, n, _ in KIT.RESULTS], "text": text}


with_baseline = acceptance("with_pre_install_copy")
for folder in (home / "sen05_age_audit").glob("install_*"):
    shutil.rmtree(folder)                                   # no pre-install copy from this kit: the settings line is INFO
without_baseline = acceptance("without_pre_install_copy")

after = fingerprint()
assert before == after, "REAL ENVIRONMENT CHANGED"
p95, median = with_baseline["latency"][0], with_baseline["latency"][1]
measured = {
    "ký tự phần 1": sizes["PA"][0], "ký tự phần 2": sizes["PA"][1], "ký tự phần 3": sizes["PA"][2],
    "ký tự phần 4": sizes["PA"][3], "ký tự phần 5": sizes["PA"][4],
    "ký tự phần 6, tối đa đo được": max(v for sc in scenarios.values() for v in sc.values()),
    "số hook AGE": len(hooks),
    "số PASS": with_baseline["pass"],
    "số PASS khi dòng cấu hình là INFO": without_baseline["pass"],
    "độ trễ gate": f"{median} ms (trung vị; p95 {p95} ms)",
}
out_json.write_text(json.dumps(measured, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
report = {"sizes": sizes, "part6_scenarios": scenarios, "hooks": len(hooks), "gate_allows_role_session": gate_ok == 0, "real_environment_unchanged": len(before),
          **{k: {x: v for x, v in r.items() if x != "text"} for k, r in (("with", with_baseline), ("without", without_baseline))}}
print(json.dumps(report, ensure_ascii=False, indent=1))
print("--- check output (with pre-install copy) ---")
print(with_baseline["text"])
shutil.rmtree(tmp, ignore_errors=True)
