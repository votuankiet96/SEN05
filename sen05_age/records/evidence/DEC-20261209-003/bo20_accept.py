"""AGE v1.4 on BO20 ([B], DEC-20261209-003): automated acceptance checks.

Run by the Claude Code session in the Robots workspace after the Owner has assigned its role, with the session id from
the role command it ran:
    py -3 -I bo20_accept.py <session_id>

The checks are read-only towards the user's files. They write only:
- the report in ~/sen05_age_audit/v14;
- the state files of synthetic sessions, removed at the end;
- one nested Claude session (the B2 refusal test).

They cover:
- verify;
- REALITY and CATCHUP in Robots;
- tokens;
- handoff in a scratch workspace;
- the gate: no role, role, interpreter that does not start, crash, hang before and after the watchdog, p95 latency;
- nested designation refused (Toolhelp32 on Windows);
- settings outside AGE identical;
- Robots project settings unchanged;
- SSH pilot remnants absent.

B1 (tool calls in the real Robots session), /compact and resume are done in the Claude panel (guide step 5).
Standard library only.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WINDOWS = sys.platform == "win32"
GIT_DIR = Path("C:/Program Files/Git")
WORKSPACE_REL = "Documents/cAlgo/Sources/Robots"
EXPECT_REALITY = ["hostname VM-BO20", "VM BO20", "AGE PRIMARY no", "workspace Robots", "module BO", "not a git repository"]
PILOT_FILES = ("age_bo20_pilot", "age_bo20_pilot.pub", "known_hosts_age_pilot")
SYNTH = "00000000-acce-4000-8000-0000000000"            # + two digits
LATENCY_RUNS = 20

RESULTS: list[tuple[str, str, str]] = []
CREATED: list[str] = []


def home() -> Path:
    return Path.home()


def base() -> Path:
    if WINDOWS:
        return Path(os.environ["LOCALAPPDATA"]) / "sen05_age"
    return home() / ".local" / "share" / "sen05_age"


def audit() -> Path:
    return home() / "sen05_age_audit" / "v14"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(name: str, ok: bool | None, detail: str) -> None:
    status = "INFO" if ok is None else ("PASS" if ok else "FAIL")
    RESULTS.append((status, name, detail))
    print(f"[{status}] {name}: {detail}", flush=True)


def clean_env() -> dict:
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)      # synthetic sessions must use the cwd they are given
    return env


def shell(command: str) -> list[str]:
    return [str(GIT_DIR / "bin" / "bash.exe"), "-c", command] if WINDOWS else ["bash", "-c", command]


def synth(n: int) -> str:
    sid = f"{SYNTH}{n:02d}"
    CREATED.append(sid)
    return sid


def age(*args: str, stdin: str | None = None, cwd: Path | None = None):
    return subprocess.run([sys.executable, "-I", str(base() / "current" / "age.py"), *args], input=stdin,
                          capture_output=True, text=True, cwd=cwd, env=clean_env(), timeout=60)


def context(sid: str, cwd: Path) -> str:
    """The text of SessionStart parts 1-4 for a synthetic session in cwd."""
    text = []
    for part in (1, 2, 3, 4):
        data = json.dumps({"session_id": sid, "cwd": str(cwd), "hook_event_name": "SessionStart", "source": "startup"})
        r = age("hook", "--part", str(part), stdin=data, cwd=cwd)
        try:
            j = json.loads(r.stdout)
            text.append(j.get("hookSpecificOutput", {}).get("additionalContext") or r.stdout)
        except ValueError:
            text.append(r.stdout)
    return "\n".join(text)


def gate_command() -> str:
    settings = json.loads((home() / ".claude" / "settings.json").read_text(encoding="utf-8"))
    for group in (settings.get("hooks") or {}).get("PreToolUse") or []:
        for h in group.get("hooks") or []:
            c = str(h.get("command", ""))
            if "--gate" in c and "sen05_age/current/age.py" in c.replace("\\", "/"):
                return c
    raise SystemExit("no AGE gate command in the user settings")


def run_gate(command: str, sid: str, cwd: Path, hang: bool = False) -> tuple[int, float, str]:
    data = json.dumps({"session_id": sid, "cwd": str(cwd), "hook_event_name": "PreToolUse",
                       "tool_name": "Bash", "tool_input": {"command": "echo acceptance"}})
    start = time.monotonic()
    p = subprocess.Popen(shell(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=clean_env(), cwd=cwd)
    if hang:                                  # stdin stays open and empty: the gate hangs after its watchdog started
        try:
            p.wait(timeout=25)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdin.close()
        out, err = p.stdout.read(), p.stderr.read()
    else:
        out, err = p.communicate(data, timeout=60)
    return p.returncode, time.monotonic() - start, (err or out).strip()


def roles_lines() -> int:
    path = base() / "state" / "roles.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0


def find_claude() -> str | None:
    if WINDOWS:
        found = sorted((home() / ".vscode-server" / "extensions").glob(
            "anthropic.claude-code-*-win32-x64/resources/native-binary/claude.exe"))
        if found:
            return str(found[-1])
    return shutil.which("claude")


def without_age(settings: dict) -> dict:
    result = {k: v for k, v in settings.items() if k != "hooks"}
    hooks = {}
    for event, groups in (settings.get("hooks") or {}).items():
        kept = [{**g, "hooks": [h for h in g.get("hooks") or []
                               if "/sen05_age/current/age.py" not in str(h.get("command", "")).replace("\\", "/")]}
                for g in groups or []]
        kept = [g for g in kept if g["hooks"]]
        if kept:
            hooks[event] = kept
    if hooks:
        result["hooks"] = hooks
    return result


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: py -3 -I bo20_accept.py <session_id of this Claude session>")
        return 2
    role_sid = argv[0]
    robots = home() / WORKSPACE_REL
    print(f"AGE [B] acceptance checks, {datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ}, "
          f"host {socket.gethostname()}")

    r = age("verify")
    record("verify", r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else "")

    designation = base() / "state" / f"{role_sid}.designation"
    record("role session", designation.is_file(), f"{role_sid}: designation file {'present' if designation.is_file() else 'absent'}")

    text = context(synth(1), robots)
    reality = next((line for line in text.splitlines() if line.startswith("REALITY")), "")
    missing = [s for s in EXPECT_REALITY if s not in reality]
    record("REALITY in Robots", not missing, reality if not missing else f"missing {missing}: {reality}")
    record("CATCHUP UNKNOWN with the creation hint", "CATCHUP UNKNOWN" in text and "To create it" in text,
           next((line for line in text.splitlines() if line.startswith("CATCHUP")), "no CATCHUP line"))
    record("tokens", None, f"{len(text)} characters in parts 1-4 (about {round(len(text) / 3.5)} tokens, estimate)")

    with tempfile.TemporaryDirectory(prefix="age_handoff_") as tmp:
        scratch = Path(tmp)
        labels = "Updated Scope Branch State Done Approved Pending Next".split()
        for n, token in ((2, "handoff-one"), (3, "handoff-two")):
            now = "\n".join(f"- {label}: {token}" for label in labels)
            (scratch / "catchup.md").write_text(f"## Now\n\n{now}\n\n## Log\n\n- test\n", encoding="utf-8")
            seen = context(synth(n), scratch)
            record(f"handoff: new session sees '{token}'", token in seen, "scratch workspace catchup.md ## Now")

    command = gate_command()
    m = re.search(r'"([^"]+)" -I "([^"]+)" hook --gate', command)
    if not m:
        record("gate command form", False, command)
        return finish()
    python, age_py = m.group(1), m.group(2)
    record("gate command form", " 10 " in command and command.endswith("|| exit 2"), command)

    norole = synth(4)
    context(norole, robots)                   # governance loaded, no role: the gate must deny for the missing role
    code, _, msg = run_gate(command, norole, robots)
    record("gate: session without role denied", code == 2 and "no confirmed role" in msg, f"exit {code}: {msg[:160]}")
    times = []
    for _ in range(LATENCY_RUNS):
        code, secs, msg = run_gate(command, role_sid, robots)
        times.append(secs)
        if code != 0:
            break
    record("gate: role session allowed", code == 0, f"exit {code} {msg[:120]}")
    if code == 0:
        p95 = statistics.quantiles(times, n=20)[18]
        record("gate latency", None, f"p95 {p95 * 1000:.0f} ms, median {statistics.median(times) * 1000:.0f} ms, "
               f"{len(times)} runs")
    missing_py = command.replace(f'"{python}"', f'"{str(Path(python).with_name("no_such_python"))}"'.replace("\\", "/"))
    for name, variant, hang in (
            ("interpreter does not start", missing_py, False),
            ("crash", command.replace(f'-I "{age_py}" hook --gate', '-I -c "import os; os.abort()"'), False),
            ("hang before the watchdog", command.replace(f'-I "{age_py}" hook --gate', '-I -c "import time; time.sleep(60)"'), False),
            ("hang after the watchdog started", command, True)):
        code, secs, msg = run_gate(variant, role_sid, robots, hang=hang)
        record(f"gate: {name} denied", code == 2 and secs < 20, f"exit {code} after {secs:.1f} s")

    claude = find_claude()
    if not claude:
        record("nested designation refused", False, "claude executable not found")
    else:
        before = roles_lines()
        with tempfile.TemporaryDirectory(prefix="age_nested_") as tmp:
            r = subprocess.run([claude, "-p", "ROLE: SA", "--model", "haiku", "--output-format", "json"],
                               cwd=tmp, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=240)
        try:
            j = json.loads(r.stdout)
        except ValueError:
            j = {}
        nsid = j.get("session_id", "")
        refused = bool(nsid) and not (base() / "state" / f"{nsid}.designation").exists() and roles_lines() == before
        record("nested designation refused (B2, Toolhelp32 on Windows)", refused,
               f"session {nsid or 'unknown'}; roles.jsonl {before} -> {roles_lines()}; "
               f"reply: {str(j.get('result', r.stderr))[:200]!r}")
        if nsid:
            code, _, msg = run_gate(command, nsid, robots)
            record("nested session: tools denied", code == 2, f"exit {code}: {msg[:120]}")

    pre_state = audit() / "pre_install_state.json"
    if pre_state.is_file():
        before = json.loads(pre_state.read_text(encoding="utf-8"))
        ps = robots / ".claude" / "settings.json"
        now = sha(ps) if ps.is_file() else None
        record("Robots project settings unchanged", now == before.get("project_settings_sha256"), f"{now}")
    pre = audit() / "settings.json.pre-install"
    if pre.is_file():
        a = without_age(json.loads(pre.read_text(encoding="utf-8")))
        b = without_age(json.loads((home() / ".claude" / "settings.json").read_text(encoding="utf-8")))
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        record("user settings outside AGE identical to before the install", not keys, ", ".join(keys) or "identical")
    present = [n for n in PILOT_FILES if (home() / ".ssh" / n).exists()]
    record("SSH pilot remnants removed", not present, ", ".join(present) or "none present")
    return finish()


def finish() -> int:
    for sid in CREATED:
        for suffix in (".json", ".load", ".designation", ".part1", ".part2", ".part3", ".part4"):
            p = base() / "state" / f"{sid}{suffix}"
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink()
    fails = sum(1 for s, _, _ in RESULTS if s == "FAIL")
    passes = sum(1 for s, _, _ in RESULTS if s == "PASS")
    summary = f"ACCEPTANCE CHECKS: {passes} PASS, {fails} FAIL"
    print(summary)
    audit().mkdir(parents=True, exist_ok=True)
    report = audit() / f"bo20_acceptance_{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%SZ}.txt"
    report.write_text("\n".join(f"[{s}] {n}: {d}" for s, n, d in RESULTS) + f"\n{summary}\n", encoding="utf-8")
    print(f"Report: {report}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
