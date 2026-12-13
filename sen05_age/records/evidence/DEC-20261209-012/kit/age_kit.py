"""AGE installation kit helper (universal: Windows and Linux, any host).

Called by Install_AGE, Uninstall_AGE and Connect_Records (.bat / .sh), or directly:
    python age_kit.py install                  install AGE for the current user, then connect Global Records
    python age_kit.py uninstall                remove AGE again; settings outside AGE are restored
    python age_kit.py check <session_id>       acceptance checks, run by a Claude session after its role is assigned
    python age_kit.py records                  connect Global Records if needed, then verify read-only access
    python age_kit.py records-disconnect       client: remove only the connection this kit creates
    python age_kit.py records-server-remove    primary: remove the records share this kit creates
    python age_kit.py records-rehearse         primary: run the Linux client path against this host, then undo it

The approved package (the zip in this folder) is used unchanged: it is checked against its approved SHA-256, and
its own installer does the work: `age.py install` from the zip, run with this Python (the command that the package's
install.cmd / install.sh run), then `age.py verify` and `age.py uninstall`. This helper only:
- checks prerequisites, the environment and running Claude processes;
- keeps a copy of the user settings;
- rehearses install, verify and uninstall in a temporary profile;
- installs and verifies;
- compares the settings outside AGE before and after.

Every failure of the local install stops the run with the reason. The local install is per user, needs no
administrator rights, and uses no network, Redis, SSH, Git repository or other host. Host-specific migration steps
are not part of this kit.

Global Records (DEC-20261209-011, DEC-20261209-012) come after the local install and never decide it: the primary
host (by the runtime's own registry rule, and only with the AGE repository present) gets the read-only records share;
every other host gets a read-only client connection. Each change is listed first and needs YES; the Owner types
every sudo and records password; nothing is changed that the kit did not create; no password is written to a log,
record or file other than the root-only Linux credentials file. The result is reported on its own line.
Child output is read as UTF-8 (age.py and claude write UTF-8), never in the Windows locale encoding.
When the nested claude call gives no JSON session id, the check reports the executable, exit code, stdout and
stderr, with anything that looks like a credential masked.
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
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True      # runtime() imports the installed age.py: no __pycache__ in the manifest-checked release

VERSION = "1.5"
ZIP_NAME = "sen05_age-1.5-b3de5eb.zip"
ZIP_SHA = "c044edecde48a36ba1399558070b789545ad426145f50637da229ad3aed1cea3"
MANIFEST_SHA = "92af147cdd364920dc21a21e3b4748d1c09026b09fb38bb5559f12c4a2b2d754"
COMMIT = "b3de5ebca4a6687f9773131f461509afeb5bd7ff"
WINDOWS = sys.platform == "win32"
GIT_DIR = Path("C:/Program Files/Git")
HERE = Path(__file__).resolve().parent
SYNTH = "00000000-ac0c-4000-8000-0000000000"          # synthetic session ids for checks: + two digits


class Stop(Exception):
    pass


LOG: Path | None = None


def out(text: str = "") -> None:
    print(text, flush=True)
    if LOG:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(text + "\n")


def utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ----- locations (the same rules as the package's age.py) -----

def home() -> Path:
    return Path.home()


def base() -> Path:
    if WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise Stop("LOCALAPPDATA is not set")
        return Path(local) / "sen05_age"
    return home() / ".local" / "share" / "sen05_age"


def user_settings() -> Path:
    return home() / ".claude" / "settings.json"


def audit_root() -> Path:
    return home() / "sen05_age_audit"


def new_audit(kind: str) -> Path:
    stamp, n = utc(), 1
    audit_root().mkdir(parents=True, exist_ok=True)
    while True:
        d = audit_root() / (f"{kind}_{stamp}" if n == 1 else f"{kind}_{stamp}_{n}")
        try:
            d.mkdir()
            break
        except FileExistsError:
            n += 1
    for p in (audit_root(), d):
        try:
            p.chmod(0o700)
        except OSError:
            pass
    return d


def baseline() -> tuple[Path | None, bytes | None]:
    """The user settings before the last completed install by this kit: (its record folder, bytes or None if the
    file was absent); (None, None) without such an install."""
    done = sorted(p.parent for p in audit_root().glob("install_*/install.json"))           # names hold the UTC time
    if not done:
        return None, None
    pre = done[-1] / "settings.json.pre-install"
    return done[-1], (pre.read_bytes() if pre.is_file() else None)


# ----- helpers -----

def run(cmd: list[str], env: dict | None = None, cwd: Path | None = None, timeout: int = 300, stdin: str | None = None):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=cwd,
                          timeout=timeout, input=stdin)


def claude_processes() -> str:
    if WINDOWS:
        r = run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/FO", "CSV", "/NH"])
        return r.stdout.strip()[:1000] if "claude.exe" in r.stdout.lower() else ""
    r = run(["pgrep", "-a", "-x", "claude"])
    lines = set(r.stdout.split("\n"))
    r = run(["pgrep", "-af", "(^|/)claude( |$)"])
    lines |= set(r.stdout.split("\n"))
    return "\n".join(sorted(x[:150] for x in lines if x.strip()))


def age_tool(root: Path) -> list[str]:
    return [sys.executable, "-I", str(root / "current" / "age.py")]


def package_installer(pkg: Path, zip_path: Path) -> list[str]:
    """The package installer, as install.cmd / install.sh run it, with this (already checked) Python."""
    return [sys.executable, "-I", str(pkg / "age.py"), "install", str(zip_path), ZIP_SHA, MANIFEST_SHA, COMMIT]


def is_age_hook(hook: dict) -> bool:
    return "/sen05_age/current/age.py" in str(hook.get("command", "")).replace("\\", "/")


def without_age(settings: dict) -> dict:
    """The settings with every AGE hook removed (empty groups and events dropped)."""
    result = {k: v for k, v in settings.items() if k != "hooks"}
    hooks = {}
    for event, groups in (settings.get("hooks") or {}).items():
        kept = []
        for group in groups or []:
            items = [h for h in group.get("hooks") or [] if not is_age_hook(h)]
            if items:
                kept.append({**group, "hooks": items})
        if kept:
            hooks[event] = kept
    if hooks:
        result["hooks"] = hooks
    return result


def differing_keys(a: dict, b: dict) -> list[str]:
    a, b = without_age(a), without_age(b)
    return sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def no_claude() -> None:
    procs = claude_processes()
    if procs:
        raise Stop("a Claude Code process is running; close every Claude session (VS Code panels and terminals), "
                   f"then run again:\n{procs}")


# ----- install -----

def install() -> None:
    global LOG
    a = new_audit("install")
    LOG = a / "install.log"
    out(f"AGE {VERSION} install ({COMMIT[:7]}) for user {os.environ.get('USERNAME') or os.environ.get('USER')} "
        f"on {socket.gethostname()}")
    out(f"kit folder: {HERE}")
    out(f"records: {a}")

    out("== 1/7 prerequisites")
    if sys.version_info < (3, 9):
        raise Stop(f"Python 3.9 or newer is needed; this is {sys.version.split()[0]}")
    if WINDOWS:
        for exe in (GIT_DIR / "usr/bin/timeout.exe", GIT_DIR / "bin/bash.exe"):
            if not exe.is_file():
                raise Stop(f"Git for Windows is needed in {GIT_DIR}; missing {exe}")
    elif not shutil.which("timeout"):
        raise Stop("the coreutils command 'timeout' is needed")
    out(f"python {sys.executable} {sys.version.split()[0]}: OK")

    out("== 2/7 package checksum")
    zip_path = HERE / ZIP_NAME
    if not zip_path.is_file():
        raise Stop(f"{ZIP_NAME} not found in {HERE}")
    if sha(zip_path) != ZIP_SHA:
        raise Stop(f"{ZIP_NAME} differs from the approved SHA-256 {ZIP_SHA}")
    work = Path(tempfile.mkdtemp(prefix="age_kit_"))
    try:
        pkg = work / "pkg"
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(pkg)
        if sha(pkg / "MANIFEST.json") != MANIFEST_SHA:
            raise Stop("MANIFEST.json in the zip differs from the approved SHA-256")
        out(f"zip {ZIP_SHA[:12]}..., manifest {MANIFEST_SHA[:12]}..., source_commit {COMMIT[:7]}: OK")

        out("== 3/7 environment")
        no_claude()
        if (base() / "install.json").exists() or (base() / "current").exists():
            raise Stop(f"AGE is already installed in {base()}; to replace it, run Uninstall_AGE first")
        settings = user_settings()
        before = None
        if settings.is_file():
            try:
                before = load_json(settings)
            except ValueError as exc:
                raise Stop(f"{settings} is not valid JSON ({exc}); fix it, then run again")
            if before.get("disableAllHooks"):
                raise Stop(f"{settings} sets disableAllHooks; AGE hooks would not run")
        out(f"no Claude process; AGE not installed; user settings {'valid' if before is not None else 'absent'}: OK")

        out("== 4/7 backup")
        if before is not None:
            shutil.copy2(settings, a / "settings.json.pre-install")
            out(f"user settings copied: {a / 'settings.json.pre-install'} (SHA-256 {sha(settings)})")
        else:
            (a / "settings.json.absent").write_text("no user settings before the install\n", encoding="utf-8")
            out("no user settings before the install (recorded)")

        out("== 5/7 rehearsal in a temporary profile")
        th, tl = work / "home", work / "local"
        (th / ".claude").mkdir(parents=True)
        tl.mkdir()
        if before is not None:
            shutil.copy2(settings, th / ".claude" / "settings.json")
        original = settings.read_bytes() if before is not None else None
        env = {**os.environ, "USERPROFILE": str(th), "HOME": str(th), "LOCALAPPDATA": str(tl)}
        tbase = tl / "sen05_age" if WINDOWS else th / ".local" / "share" / "sen05_age"
        real_before = (settings.read_bytes() if before is not None else None, base().exists())
        for name, cmd in (("install", package_installer(pkg, zip_path)), ("verify", [*age_tool(tbase), "verify"]),
                          ("uninstall", [*age_tool(tbase), "uninstall"])):
            r = run(cmd, env=env, cwd=pkg)
            if r.returncode != 0:
                raise Stop(f"rehearsal {name} failed (exit {r.returncode}):\n{(r.stdout + r.stderr).strip()[-1500:]}")
            out(f"rehearsal {name}: OK")
        tsettings = th / ".claude" / "settings.json"
        restored = tsettings.read_bytes() if tsettings.exists() else None
        if restored != original:
            raise Stop("rehearsal: uninstall did not restore the settings copy byte for byte")
        if (settings.read_bytes() if before is not None else None, base().exists()) != real_before:
            raise Stop("rehearsal touched the real profile")
        out("rehearsal: settings copy restored byte for byte; real profile untouched: OK")

        out("== 6/7 install and verify")
        r = run(package_installer(pkg, zip_path), cwd=pkg)
        out((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            raise Stop(f"the package installer failed (exit {r.returncode})", "partial")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    r = run([*age_tool(base()), "verify"])
    out((r.stdout + r.stderr).strip())
    if r.returncode != 0:
        raise Stop("verify failed after the install", "installed")
    if before is not None:
        keys = differing_keys(before, load_json(settings))
        if keys:
            raise Stop(f"settings outside AGE changed: {', '.join(keys)}", "installed")
    shutil.copy2(base() / "install.json", a / "install.json")
    out("settings outside AGE: identical")
    message = acceptance_message()
    (a / "ACCEPTANCE_MESSAGE.txt").write_text(message + "\n", encoding="utf-8")
    out()
    out(f"INSTALL OK (AGE local): AGE {VERSION} ({COMMIT[:7]}) installed for this user; verify passed; settings outside "
        "AGE identical.")
    out()
    out("== 7/7 Global Records")
    result = records_step(a)
    r = run([*age_tool(base()), "verify"])                  # step 7 must not have changed the installed release
    if r.returncode != 0:
        out((r.stdout + r.stderr).strip())
        out(result)
        raise Stop("verify failed after the Global Records step", "installed")
    out()
    out(f"INSTALL OK (AGE local): AGE {VERSION} ({COMMIT[:7]})")
    out(result)
    out("Next:")
    out("  1. Open Claude Code in your workspace (VS Code: run 'Developer: Reload Window' first).")
    out("  2. Assign the role: send a message that contains only ROLE: SA, ROLE: MA or ROLE: IE.")
    out("  3. Acceptance (once per host): send this message to that session:")
    out(f"     {message}")
    out(f"     (also saved in {a / 'ACCEPTANCE_MESSAGE.txt'})")
    out("  4. Work. Host acceptance is complete only when the check reports GLOBAL RECORDS: VERIFIED as well;")
    out("     until then run Connect_Records again when the Global Records host is reachable.")


def acceptance_message() -> str:
    py = "py -3" if WINDOWS else "python3"
    kit = str(HERE / "age_kit.py").replace("\\", "/")
    return (f'AGE acceptance: run `{py} -I "{kit}" check <your session id from the role command>` with the Bash '
            "tool and quote its whole output.")


# ----- uninstall -----

def uninstall() -> None:
    global LOG
    a = new_audit("uninstall")
    LOG = a / "uninstall.log"
    out(f"AGE uninstall for user {os.environ.get('USERNAME') or os.environ.get('USER')} on {socket.gethostname()}")
    out("== 1/2 checks")
    no_claude()
    if not (base() / "install.json").is_file():
        raise Stop(f"AGE is not installed in {base()}")
    if user_settings().is_file():
        shutil.copy2(user_settings(), a / "settings.json.before-uninstall")
    out("no Claude process; AGE installed: OK")
    try:
        answer = input("Type YES to uninstall AGE for this user: ").strip()
    except EOFError:
        answer = ""
    out(f"confirmation typed: {answer[:20]!r}")
    if answer != "YES":
        raise Stop("not confirmed (YES was not typed)")
    out("== 2/2 uninstall")
    r = run([*age_tool(base()), "uninstall"])
    out((r.stdout + r.stderr).strip())
    if r.returncode != 0:
        raise Stop(f"uninstall failed (exit {r.returncode})", "partial")
    folder, pre = baseline()
    now = user_settings()
    after = now.read_bytes() if now.is_file() else None
    if folder and pre == after:
        out("user settings: restored byte for byte to the state before the install"
            + (" (absent)" if pre is None else ""))
    elif folder:
        keys = differing_keys(json.loads(pre) if pre else {}, load_json(now) if after is not None else {})
        out("user settings: AGE hooks removed; keys outside AGE that differ from before the install "
            f"(changed since, kept): {', '.join(keys) or 'none (formatting only)'}")
    out()
    out("UNINSTALL OK: AGE hooks and release removed; settings outside AGE kept; the role log and state stay in "
        f"{base() / 'state'}.")
    out("Kept on purpose: the Global Records connection or share (remove with `age_kit.py records-disconnect` or "
        "`records-server-remove`), the audit folder, Local Records, catchup.md and every workspace.")


# ----- check (acceptance) -----

RESULTS: list[tuple[str, str, str]] = []
CREATED: list[str] = []


def record(name: str, ok: bool | None, detail: str) -> None:
    status = "INFO" if ok is None else ("PASS" if ok else "FAIL")
    RESULTS.append((status, name, detail))
    print(f"[{status}] {name}: {detail}", flush=True)


def clean_env() -> dict:
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)          # synthetic sessions use the cwd they are given
    return env


def shell(command: str) -> list[str]:
    return [str(GIT_DIR / "bin" / "bash.exe"), "-c", command] if WINDOWS else ["bash", "-c", command]


def synth(n: int) -> str:
    sid = f"{SYNTH}{n:02d}"
    CREATED.append(sid)
    return sid


def age(*args: str, stdin: str | None = None, cwd: Path | None = None):
    return subprocess.run([*age_tool(base()), *args], input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=cwd,
                          env=clean_env(), timeout=60)


def context(sid: str, cwd: Path) -> str:
    text = []
    for part in (1, 2, 3, 4):
        data = json.dumps({"session_id": sid, "cwd": str(cwd), "hook_event_name": "SessionStart", "source": "startup"})
        r = age("hook", "--part", str(part), stdin=data, cwd=cwd)
        try:
            text.append(json.loads(r.stdout).get("hookSpecificOutput", {}).get("additionalContext") or r.stdout)
        except ValueError:
            text.append(r.stdout)
    return "\n".join(text)


def gate_command() -> str | None:
    settings = load_json(user_settings())
    for group in (settings.get("hooks") or {}).get("PreToolUse") or []:
        for h in group.get("hooks") or []:
            c = str(h.get("command", ""))
            if "--gate" in c and is_age_hook(h):
                return c
    return None


def run_gate(command: str, sid: str, cwd: Path, hang: bool = False) -> tuple[int, float, str]:
    data = json.dumps({"session_id": sid, "cwd": str(cwd), "hook_event_name": "PreToolUse",
                       "tool_name": "Bash", "tool_input": {"command": "echo acceptance"}})
    start = time.monotonic()
    p = subprocess.Popen(shell(command), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", env=clean_env(), cwd=cwd)
    if hang:                                      # stdin stays open and empty: a hang after the watchdog started
        try:
            p.wait(timeout=25)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdin.close()
        o, e = p.stdout.read(), p.stderr.read()
    else:
        o, e = p.communicate(data, timeout=60)
    return p.returncode, time.monotonic() - start, (e or o).strip()


def roles_lines() -> int:
    path = base() / "state" / "roles.jsonl"
    return len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0


def extension_version(binary: Path) -> tuple[int, ...]:
    """Numeric version of anthropic.claude-code-<x.y.z>[-platform]/resources/native-binary/<claude>: 2.1.337 > 2.1.99."""
    m = re.match(r"anthropic\.claude-code-(\d+(?:\.\d+)*)", binary.parents[2].name)
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def find_claude() -> str | None:
    on_path = shutil.which("claude")
    if on_path:
        return on_path
    name = "claude.exe" if WINDOWS else "claude"
    found = []
    for folder in (".vscode-server", ".vscode"):
        found += (home() / folder / "extensions").glob(f"anthropic.claude-code-*/resources/native-binary/{name}")
    return str(max(found, key=extension_version)) if found else None


CREDENTIAL_LIKE = re.compile(r"(?i)sk-ant-[\w-]+|bearer\s+\S+|(?:api[_-]?key|token|password|secret|authorization)\S*\s*[:=]\s*(?:bearer\s+)?\S+")


def masked(text: str | None, limit: int = 300) -> str:
    """Child output for a report: anything that looks like a credential masked, then cut to `limit` characters."""
    return CREDENTIAL_LIKE.sub("[masked]", text or "").strip()[:limit]


def check(role_sid: str) -> int:
    workspace = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    print(f"AGE {VERSION} acceptance checks, {utc()}, host {socket.gethostname()}, workspace {workspace}")
    try:
        r = age("verify")
        lines = (r.stdout + r.stderr).strip().splitlines()
        record("verify", r.returncode == 0, lines[-1] if lines else "")
        designation = base() / "state" / f"{role_sid}.designation"
        record("role of this session", designation.is_file(),
               f"{role_sid}: {designation.read_text(encoding='utf-8').strip() if designation.is_file() else 'no designation'}")

        text = context(synth(1), workspace)
        reality = next((x for x in text.splitlines() if x.startswith("REALITY")), "")
        record("REALITY of this workspace", bool(reality) and f"hostname {socket.gethostname()}" in reality,
               reality or "no REALITY line")
        record("CATCHUP of this workspace", None,
               next((x for x in text.splitlines() if x.startswith("CATCHUP")), "catchup ## Now injected"))
        record("tokens", None, f"{len(text)} characters in parts 1-4 (about {round(len(text) / 3.5)} tokens, estimate)")
        ps = workspace / ".claude" / "settings.json"
        record("project settings of this workspace", None,
               f"SHA-256 {sha(ps)} (never written by AGE)" if ps.is_file() else "none")

        with tempfile.TemporaryDirectory(prefix="age_handoff_") as tmp:
            scratch = Path(tmp)
            labels = "Updated Scope Branch State Done Approved Pending Next".split()
            for n, token in ((2, "handoff-one"), (3, "handoff-two")):
                now = "\n".join(f"- {label}: {token}" for label in labels)
                (scratch / "catchup.md").write_text(f"## Now\n\n{now}\n\n## Log\n\n- check\n", encoding="utf-8")
                record(f"handoff: a new session sees '{token}'", token in context(synth(n), scratch),
                       "scratch workspace catchup.md")

        command = gate_command()
        m = re.search(r'"([^"]+)" -I "([^"]+)" hook --gate', command or "")
        record("gate command in user settings", bool(m), command or "not found")
        if m:
            python, age_py = m.group(1), m.group(2)
            norole = synth(4)
            context(norole, workspace)
            code, _, msg = run_gate(command, norole, workspace)
            record("gate: session without role denied", code == 2 and "no confirmed role" in msg,
                   f"exit {code}: {msg[:140]}")
            times = []
            for _ in range(20):
                code, secs, msg = run_gate(command, role_sid, workspace)
                times.append(secs)
                if code != 0:
                    break
            record("gate: this role session allowed", code == 0, f"exit {code} {msg[:120]}")
            if code == 0:
                record("gate latency", None, f"p95 {statistics.quantiles(times, n=20)[18] * 1000:.0f} ms, median "
                       f"{statistics.median(times) * 1000:.0f} ms, {len(times)} runs")
            missing = command.replace(f'"{python}"', '"' + str(Path(python).with_name("no_such_python")).replace("\\", "/") + '"')
            for name, variant, hang in (
                    ("interpreter does not start", missing, False),
                    ("crash", command.replace(f'-I "{age_py}" hook --gate', '-I -c "import os; os.abort()"'), False),
                    ("hang before the watchdog",
                     command.replace(f'-I "{age_py}" hook --gate', '-I -c "import time; time.sleep(60)"'), False),
                    ("hang after the watchdog started", command, True)):
                code, secs, _ = run_gate(variant, role_sid, workspace, hang=hang)
                record(f"gate: {name} denied", code == 2 and secs < 20, f"exit {code} after {secs:.1f} s")

        claude = find_claude()
        if not claude:
            record("nested designation refused", False, "claude executable not found")
        else:
            before = roles_lines()
            with tempfile.TemporaryDirectory(prefix="age_nested_") as tmp:
                r = subprocess.run([claude, "-p", "ROLE: SA", "--model", "haiku", "--output-format", "json"],
                                   cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   stdin=subprocess.DEVNULL, timeout=240)
            try:
                j = json.loads(r.stdout)
            except ValueError:
                j = {}
            nsid = j.get("session_id", "")
            refused = bool(nsid) and not (base() / "state" / f"{nsid}.designation").exists() and roles_lines() == before
            if nsid:
                detail = (f"session {nsid}; roles.jsonl {before} -> {roles_lines()}; "
                          f"reply: {str(j.get('result', r.stderr))[:160]!r}")
            else:
                detail = (f"no JSON session id from {claude}; exit {r.returncode}; roles.jsonl {before} -> "
                          f"{roles_lines()}; stdout: {masked(r.stdout)!r}; stderr: {masked(r.stderr)!r}")
            record("nested designation refused", refused, detail)
            if nsid and m:
                code, _, msg = run_gate(command, nsid, workspace)
                record("nested session: tools denied", code == 2, f"exit {code}: {msg[:100]}")

        folder, pre = baseline()
        if folder:
            keys = differing_keys(json.loads(pre) if pre else {}, load_json(user_settings()))
            record("user settings outside AGE identical to before the install", not keys,
                   ", ".join(keys) or f"identical ({folder})")
        else:
            record("user settings outside AGE", None, "no pre-install copy from this kit (installed another way)")
    finally:
        for sid in CREATED:
            for suffix in (".json", ".load", ".designation", ".CLAUDE.md", ".part1", ".part2", ".part3", ".part4"):
                p = base() / "state" / f"{sid}{suffix}"
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists():
                    p.unlink()
    fails = sum(1 for s, _, _ in RESULTS if s == "FAIL")
    summary = f"ACCEPTANCE CHECKS: {sum(1 for s, _, _ in RESULTS if s == 'PASS')} PASS, {fails} FAIL"
    try:
        records = records_check()
    except Exception as exc:  # noqa: BLE001  (connectivity never breaks the local check)
        records = f"GLOBAL RECORDS: NOT VERIFIED: check failed ({type(exc).__name__}: {exc})"
    summary += "\n" + records
    print(summary)
    audit_root().mkdir(parents=True, exist_ok=True)
    report = audit_root() / f"check_{utc()}.txt"
    report.write_text("\n".join(f"[{s}] {n}: {d}" for s, n, d in RESULTS) + f"\n{summary}\n", encoding="utf-8")
    print(f"Report: {report}")
    print("Remaining manual checks in this Claude session: type /compact, then ask for the role and governance "
          "version; close and resume the session, then ask again. Expected: the same role, framework " + VERSION + ".")
    return 1 if fails or "NOT VERIFIED" in records else 0


# ----- Global Records (DEC-20261209-011, DEC-20261209-012) -----

SHARE_HOST = "10.11.12.8"
SHARE_NAME = "sen05_records"
READ_USER = "age_ro"
CLIENT_VMS = ("DP6", "OE", "og18", "BO20")            # their IPs come from the packaged registry
PROBE_DIR = ("evidence", "DEC-20261209-011")
PROBE_FILE = "share_probe.txt"
PROBE_SHA = "6a6da6aac05aa4f45e8967e53e985da24bc04c4cecfaf0bf8f5aeacbb229e6ad"
OP_SECONDS = 30
SERVER_PATH = "/srv/sen05_age_records"
LINUX_MOUNT = "/mnt/sen05_records"
LINUX_CRED = "/root/.sen05_records.cred"
POLICY_RC = "/usr/sbin/policy-rc.d"
FSTAB = Path("/etc/fstab")
SMB_CONF_PATH = Path("/etc/samba/smb.conf")
SMB_CONF = """[global]
   server role = standalone server
   interfaces = lo eth0
   bind interfaces only = yes
   disable netbios = yes
   smb ports = 445
   server min protocol = SMB3
   server signing = mandatory
   server smb encrypt = required
   map to guest = never
   restrict anonymous = 2
   load printers = no
   printing = bsd
   printcap name = /dev/null
   disable spoolss = yes
   hosts allow = 127.0.0.1 {clients}
   hosts deny = ALL
   logging = file
   max log size = 1000
[sen05_records]
   path = /srv/sen05_age_records
   read only = yes
   valid users = age_ro
   browseable = no
   follow symlinks = no
   wide links = no
   hide dot files = yes
   csc policy = disable
"""
DENIED_ERRNO = {1, 13, 30}                             # EPERM, EACCES, EROFS
DENIED_WINERROR = {5, 19}                              # access denied, write protected


def repo() -> Path:
    return home() / "Desktop" / "sen05_age"


def runtime():
    """The installed age.py, so the kit uses the runtime's own registry rules."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("age_installed", base() / "current" / "age.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def registry(name: str) -> str:
    return (base() / "current" / "registry" / name).read_text(encoding="utf-8")


def client_ips() -> list[str]:
    hosts = registry("systems.yaml").split("\nredis_instances:")[0]
    ips = {m.group(1): m.group(2) for m in re.finditer(r"(?m)^  - id: (\S+)\n    ip: (\S+)", hosts)}
    missing = [vm for vm in CLIENT_VMS if vm not in ips]
    if missing:
        raise Stop(f"registry has no IP for {', '.join(missing)}")
    return [ips[vm] for vm in CLIENT_VMS]


def detect() -> tuple[str, str | None, str]:
    """(primary | client, VM id or None, reason). Primary needs the AGE module's host and the AGE repository."""
    rt = runtime()
    vm = rt.host_vm(registry("systems.yaml"), socket.gethostname())
    hosts = re.search(r"(?m)^    hosts: \[(.*)\]\s*$", rt.module_records(registry("modules.yaml")).get("AGE", ""))
    primary_vms = [h.strip() for h in hosts.group(1).split(",")] if hosts else []
    if vm and vm in primary_vms:
        if WINDOWS or not (repo() / "records").is_dir():
            return "primary-missing", vm, f"{vm} is the AGE primary in the registry, but {repo() / 'records'} is missing"
        return "primary", vm, f"{vm} is the AGE primary in the registry and {repo()} exists"
    return "client", vm, f"VM {vm or 'UNKNOWN'} is not the AGE primary"


def confirm(question: str) -> bool:
    try:
        answer = input(f"{question} Type YES to go on, anything else to skip: ").strip()
    except EOFError:
        answer = ""
    out(f"answer: {answer[:20]!r}")
    return answer == "YES"


def sudo_start() -> None:
    out("sudo asks for this account's password if it is not cached (typed by the Owner, never recorded).")
    if subprocess.run(["sudo", "-v"]).returncode != 0:
        raise Stop("sudo was not granted")


def sudo(*args: str, stdin: str | None = None, check: bool = True, quiet: bool = False):
    """Run a root command without prompting (sudo_start cached it); output is logged unless quiet."""
    r = run(["sudo", "-n", *args], stdin=stdin, timeout=900)
    if not quiet:
        text = (r.stdout + r.stderr).strip()
        out(f"$ sudo {' '.join(args)}" + (f"\n{text[-1500:]}" if text else "") + f"\n(exit {r.returncode})")
    if check and r.returncode != 0:
        raise Stop(f"`sudo {' '.join(args)}` failed (exit {r.returncode})")
    return r


def sudo_write(path: str, text: str, append: bool = False) -> None:
    """Write `text` to a root file through stdin; the text itself is never logged."""
    op = ">>" if append else ">"
    r = run(["sudo", "-n", "sh", "-c", f'umask 077; cat {op} "$1"', "sh", path], stdin=text)
    out(f"$ sudo write {path} ({'append ' if append else ''}{len(text)} characters, not logged) (exit {r.returncode})")
    if r.returncode != 0:
        raise Stop(f"writing {path} failed (exit {r.returncode})")


# ----- read-only test (C1-C6 of DEC-20261209-011) -----

def root_exists(path: str) -> bool | None:
    """Whether a root-only path exists: True, False, or None when it cannot be told (sudo or the check failed)."""
    r = sudo("sh", "-c", 'if [ -e "$1" ]; then echo present; else echo absent; fi', "sh", path, check=False, quiet=True)
    return {"present": True, "absent": False}.get(r.stdout.strip()) if r.returncode == 0 else None


CHILD = r"""
import hashlib, os, sys
op, p, d = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    if op == "read":
        print(hashlib.sha256(open(p, "rb").read()).hexdigest())
    elif op == "modify":
        open(p, "ab").write(b"x")
    elif op == "rename":
        os.rename(p, p + ".renamed")
    elif op == "delete":
        os.remove(p)
    elif op == "create":
        open(os.path.join(d, "new.txt"), "xb").close()
    elif op == "mkdir":
        os.mkdir(os.path.join(d, "newdir"))
except OSError as e:
    print(f"{type(e).__name__} errno {e.errno} winerror {getattr(e, 'winerror', None)}")
    sys.exit(3)
"""


def child(op: str, p: str, d: str) -> tuple[str, str]:
    """(outcome, detail): read gives the SHA-256; a change gives ALLOWED, denied or error. Limited to OP_SECONDS."""
    try:
        r = run([sys.executable, "-I", "-c", CHILD, op, p, d], timeout=OP_SECONDS)
    except subprocess.TimeoutExpired:
        return "error", f"no answer within {OP_SECONDS} s"
    text = (r.stdout + r.stderr).strip()
    if r.returncode == 0:
        return ("read", text) if op == "read" else ("ALLOWED", "the change succeeded")
    m = re.search(r"errno (\S+) winerror (\S+)", text)
    errno_, winerror = (m.group(1), m.group(2)) if m else ("", "")
    denied = (errno_.isdigit() and int(errno_) in DENIED_ERRNO) or (winerror.isdigit() and int(winerror) in DENIED_WINERROR)
    return ("denied" if denied and r.returncode == 3 else "error"), text[-200:]


def verify_readonly(root: str) -> tuple[bool, list[str]]:
    d = os.path.join(root, *PROBE_DIR)
    p = os.path.join(d, PROBE_FILE)
    lines, ok = [], True
    outcome, detail = child("read", p, d)
    ok &= outcome == "read" and detail == PROBE_SHA
    lines.append(f"C1 read: {detail if outcome == 'read' else 'failed: ' + detail}")
    if not ok:                                  # not the approved probe: never try a change on an unknown folder
        lines.append("C2-C6 not run: C1 did not read the approved probe")
        return False, lines
    for code, op in (("C2", "modify"), ("C3", "rename"), ("C4", "delete"), ("C5", "create"), ("C6", "mkdir")):
        outcome, detail = child(op, p, d)
        ok &= outcome == "denied"
        lines.append(f"{code} {op}: {outcome} ({detail})")
    outcome, detail = child("read", p, d)
    ok &= outcome == "read" and detail == PROBE_SHA
    lines.append(f"C1 again: {detail if outcome == 'read' else 'failed: ' + detail}")
    return ok, lines


# ----- Linux client -----

def unit_name(mount: str) -> str:
    return mount.strip("/").replace("/", "-")


def fstab_client_line(host: str, mount: str, cred: str) -> str:
    import grp
    import pwd
    user, group = pwd.getpwuid(os.getuid()).pw_name, grp.getgrgid(os.getgid()).gr_name
    return (f"//{host}/{SHARE_NAME} {mount} cifs ro,credentials={cred},vers=3.1.1,seal,uid={user},gid={group},"
            "file_mode=0444,dir_mode=0555,cache=none,soft,echo_interval=10,noauto,nofail,_netdev,x-systemd.automount,"
            "x-systemd.mount-timeout=20,x-systemd.idle-timeout=300 0 0")


def fstab_entries(text: str, mount: str) -> list[str]:
    return [line for line in text.splitlines() if line.split()[1:2] == [mount] and not line.lstrip().startswith("#")]


def linux_client(a: Path, rehearse: bool = False) -> tuple[bool, str]:
    host = "127.0.0.1" if rehearse else SHARE_HOST
    mount = LINUX_MOUNT + ("_rehearsal" if rehearse else "")
    cred = LINUX_CRED.replace(".cred", "_rehearsal.cred") if rehearse else LINUX_CRED
    line = fstab_client_line(host, mount, cred)
    fstab = FSTAB.read_text(encoding="utf-8")
    entries = fstab_entries(fstab, mount)
    if entries and entries != [line]:
        return False, f"/etc/fstab already has a different entry for {mount}; left unchanged"
    if not entries and os.path.ismount(mount):
        return False, f"something is mounted on {mount} without the AGE entry; left unchanged"
    if entries:
        out(f"existing AGE entry for {mount} found in /etc/fstab")
        sudo_start()
        if sudo("grep", "-qx", f"username={READ_USER}", cred, check=False, quiet=True).returncode != 0:
            return False, f"{cred} is missing or not for the read account {READ_USER}; left unchanged"
        unit = unit_name(mount) + ".automount"
        if run(["systemctl", "is-active", unit]).stdout.strip() != "active":
            if not confirm(f"The automount {unit} is not active. Start it?"):
                return False, f"{unit} not started"
            sudo("systemctl", "daemon-reload")
            sudo("systemctl", "start", unit)
    else:
        need_cifs = run(["dpkg-query", "-W", "-f=${Status}", "cifs-utils"]).stdout.strip() != "install ok installed"
        out("Planned changes (root):")
        if need_cifs:
            out("  apt-get install -y cifs-utils   (client tools, no service)")
        out(f"  {cred}: username={READ_USER} and the password you type, mode 600")
        out(f"  mkdir {mount}")
        out(f"  append to /etc/fstab (a copy is kept in {a}):\n    {line}")
        out(f"  systemctl daemon-reload; systemctl start {unit_name(mount)}.automount")
        if not confirm("Make these changes?"):
            return False, "connection not set up (not confirmed)"
        import getpass
        sudo_start()
        existing = root_exists(cred)
        if existing is not False:
            return False, (f"{cred} {'already exists' if existing else 'could not be checked'}; left unchanged "
                           "(records-disconnect removes the kit's own file)")
        if need_cifs:
            sudo("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "cifs-utils")
        typed = getpass.getpass(f"Password of the records account {READ_USER} (not shown, not recorded): ")
        if not typed or "\n" in typed:
            return False, "no usable password typed"
        sudo_write(cred, f"username={READ_USER}\npassword={typed}\n")
        del typed
        sudo("chmod", "600", cred)
        sudo("install", "-d", "-m", "755", mount)
        (a / "fstab.before-records").write_text(fstab, encoding="utf-8")
        sudo_write(str(FSTAB), ("" if fstab.endswith("\n") or not fstab else "\n") + line + "\n", append=True)
        sudo("systemctl", "daemon-reload")
        sudo("systemctl", "start", unit_name(mount) + ".automount")
    v = run(["findmnt", "--verify", "--tab-file", str(FSTAB)])
    out(f"findmnt --verify: exit {v.returncode}")
    ok, lines = verify_readonly(mount)
    for x in lines:
        out("  " + x)
    persist = run(["systemctl", "is-active", unit_name(mount) + ".automount"]).stdout.strip()
    return ok, f"{mount}, automount {persist}; read-only test {'passed' if ok else 'failed'}"


def linux_disconnect(a: Path, rehearse: bool = False) -> tuple[bool, str]:
    mount = LINUX_MOUNT + ("_rehearsal" if rehearse else "")
    cred = LINUX_CRED.replace(".cred", "_rehearsal.cred") if rehearse else LINUX_CRED
    line = fstab_client_line("127.0.0.1" if rehearse else SHARE_HOST, mount, cred)
    fstab = FSTAB.read_text(encoding="utf-8")
    present = line + "\n" in fstab
    out(f"to remove: the AGE entry for {mount} in /etc/fstab ({'present' if present else 'absent'}), {cred} if it "
        f"is for {READ_USER}, the mount point if empty. Other fstab lines and cifs-utils stay.")
    if not rehearse and not confirm("Remove the Global Records connection?"):
        return False, "nothing removed (not confirmed)"
    sudo_start()
    if present:                                  # units of a mount that is not the kit's own are never touched
        for unit in (unit_name(mount) + ".automount", unit_name(mount) + ".mount"):
            sudo("systemctl", "stop", unit, check=False)
        (a / "fstab.before-disconnect").write_text(fstab, encoding="utf-8")
        sudo_write(str(FSTAB), fstab.replace(line + "\n", "", 1))
        sudo("chmod", "644", str(FSTAB))
        sudo("systemctl", "daemon-reload")
    def ours() -> bool:
        return sudo("grep", "-qx", f"username={READ_USER}", cred, check=False, quiet=True).returncode == 0

    if ours():
        sudo("rm", "-f", cred)
    after = FSTAB.read_text(encoding="utf-8")
    others = fstab_entries(after, mount)                       # entries for this path that are not the kit's own
    if not others and os.path.isdir(mount) and not os.path.ismount(mount) and not os.listdir(mount):
        sudo("rmdir", mount, check=False)
    left = []
    if line + "\n" in after:
        left.append("the AGE fstab entry")
    if present and os.path.ismount(mount):
        left.append(f"a mount on {mount}")
    exists = root_exists(cred)
    if exists is None:
        left.append(f"{cred} (state unknown)")
    elif exists and ours():
        left.append(f"the AGE credentials file {cred}")
    if not others and os.path.isdir(mount) and not os.path.ismount(mount) and not os.listdir(mount):
        left.append(f"the empty mount point {mount}")
    kept = [f"{mount} entry that is not the kit's own"] if others else []
    if left:
        return False, "NOT fully removed; still present: " + ", ".join(left) + "".join(f"; kept: {k}" for k in kept)
    return True, ("removed: the kit's Global Records connection (fstab entry " + ("removed" if present else "was absent")
                  + ", credentials file, empty mount point)" + "".join(f"; kept: {k}" for k in kept))


# ----- Windows client -----

def cmdkey_users() -> list[str] | None:
    """Users stored for the share host; None when cmdkey cannot tell (it failed, or an entry's user is unreadable)."""
    r = run(["cmdkey", f"/list:{SHARE_HOST}"])
    if r.returncode != 0:
        return None
    users = re.findall(r"(?mi)^\s*User:\s*(\S+)", r.stdout)
    entries = re.findall(rf"(?i)target={re.escape(SHARE_HOST)}\b", r.stdout)
    return users if len(users) == len(entries) else None


def windows_client() -> tuple[bool, str]:
    root = f"\\\\{SHARE_HOST}\\{SHARE_NAME}"
    users = cmdkey_users()
    if users is None:
        return False, f"the stored credentials for {SHARE_HOST} could not be read; nothing changed"
    if users and READ_USER.lower() not in [u.lower() for u in users]:
        return False, f"a stored credential for {SHARE_HOST} belongs to {', '.join(users)}; left unchanged"
    if users:
        out(f"existing credential for {SHARE_HOST} ({READ_USER}) found; it is used")
    else:
        out(f"Planned change: store a Windows credential for {SHARE_HOST}, user {READ_USER}, in this account "
            f"(cmdkey asks for the password).")
        if not confirm("Store it?"):
            return False, "credential not stored (not confirmed)"
        if subprocess.run(["cmdkey", f"/add:{SHARE_HOST}", f"/user:{READ_USER}", "/pass"]).returncode != 0:
            return False, "cmdkey failed"
    sessions = [x.strip() for x in run(["net", "use"]).stdout.splitlines() if SHARE_HOST in x]
    if sessions:
        out("existing connections to the records host: " + " | ".join(sessions))
    ok, lines = verify_readonly(root)
    for x in lines:
        out("  " + x)
    return ok, f"{root}; read-only test {'passed' if ok else 'failed'}"


def windows_disconnect() -> tuple[bool, str]:
    users = cmdkey_users()
    if users is None:
        return False, f"the stored credentials for {SHARE_HOST} could not be read; nothing removed"
    if [u.lower() for u in users] != [READ_USER.lower()]:
        return True, f"no stored credential for {SHARE_HOST} that is only {READ_USER}; nothing removed"
    if not confirm(f"Remove the stored credential for {SHARE_HOST} / {READ_USER}?"):
        return False, "nothing removed (not confirmed)"
    r = run(["cmdkey", f"/delete:{SHARE_HOST}"])
    gone = cmdkey_users() == []
    return gone, f"cmdkey /delete:{SHARE_HOST}: exit {r.returncode}; " + ("removed" if gone else "NOT removed")


# ----- primary (OG8): the records share -----

def bind_line() -> str:
    return f"{repo() / 'records'} {SERVER_PATH} none bind,ro 0 0"


def smb_conf() -> str:
    return SMB_CONF.format(clients=" ".join(client_ips()))


def server_state() -> dict:
    fstab = FSTAB.read_text(encoding="utf-8")
    conf = SMB_CONF_PATH
    state = {
        "samba installed": run(["dpkg-query", "-W", "-f=${Status}", "samba"]).stdout.strip() == "install ok installed",
        "smb.conf as approved": conf.is_file() and conf.read_text(encoding="utf-8") == smb_conf(),
        "account age_ro": run(["getent", "passwd", READ_USER]).returncode == 0,
        "fstab bind line": bind_line() in fstab.splitlines(),
        "bind mount read-only": "ro" in run(["findmnt", "-no", "OPTIONS", SERVER_PATH]).stdout.strip().split(","),
        "smbd active": run(["systemctl", "is-active", "smbd"]).stdout.strip() == "active",
        "nmbd masked": run(["systemctl", "is-enabled", "nmbd"]).stdout.strip() == "masked",
    }
    return state


SMB_PORTS = (137, 138, 139, 445)
UFW_RULE = re.compile(r"^(?P<to>.+?)\s+(?P<action>ALLOW|LIMIT|DENY|REJECT)(?: (?P<dir>IN|OUT|FWD))?\s+(?P<frm>.+?)"
                      r"(?:\s+#\s*(?P<comment>.*))?$")


def smb_open_rules(status: str) -> list[tuple[str, str, str]]:
    """(to, from, line) of every incoming ALLOW/LIMIT rule in `ufw status [verbose]` that reaches an SMB port: a rule
    without a port (Anywhere, an address or an interface) reaches every port; a port list or range is expanded."""
    found = []
    for line in status.splitlines():
        m = UFW_RULE.match(line.strip())
        if not m or m["action"] not in ("ALLOW", "LIMIT") or m["dir"] not in (None, "IN"):
            continue
        to = m["to"].replace("(v6)", "").strip()
        spec = next((t for t in to.split() if re.fullmatch(r"\d+(?:[:,]\d+)*(?:/\w+)?", t)), None)
        reaches = spec is None
        for part in (spec.split("/")[0].split(",") if spec else []):
            low, _, high = part.partition(":")
            reaches |= any(int(low) <= p <= int(high or low) for p in SMB_PORTS)
        if reaches:
            found.append((m["to"].strip(), m["frm"].strip(), line.strip()))
    return found


def ufw_problems(status: str) -> list[str]:
    problems = []
    if "Status: active" not in status:
        problems.append("ufw is not active")
    if not re.search(r"Default: (deny|reject) \(incoming\)", status):
        problems.append("incoming default is not deny/reject")
    problems += [f"rule already reaches an SMB port: {line}" for _, _, line in smb_open_rules(status)]
    return problems


def server_tests(a: Path) -> tuple[bool, list[str]]:
    results = []
    opts = run(["findmnt", "-no", "OPTIONS", SERVER_PATH]).stdout.strip().split(",")
    results.append(("S1 bind mount read-only", "ro" in opts, ",".join(opts)))
    probe_dir = os.path.join(SERVER_PATH, *PROBE_DIR)
    r = sudo("-u", READ_USER, "touch", os.path.join(probe_dir, "x"), check=False, quiet=True)
    results.append(("S2 age_ro cannot create in the share path", r.returncode != 0, (r.stderr or r.stdout).strip()[-120:]))
    r = sudo("-u", READ_USER, "ls", str(home()), check=False, quiet=True)
    results.append(("S3 age_ro cannot list the home folder", r.returncode != 0, (r.stderr or r.stdout).strip()[-120:]))
    t = run(["testparm", "-s"])
    sections = re.findall(r"(?m)^\[([^\]]+)\]", t.stdout)
    tmp = tempfile.mkdtemp(prefix="age_share_test_")
    try:
        g = sudo("mount", "-t", "cifs", f"//127.0.0.1/{SHARE_NAME}", tmp, "-o", "guest,vers=3.1.1", check=False, quiet=True)
        if g.returncode == 0:
            sudo("umount", tmp, check=False)
        results.append(("S4 guest refused, only [sen05_records] shared", g.returncode != 0 and sections == ["global", SHARE_NAME],
                        f"guest mount exit {g.returncode}; sections {sections}"))
        out("S5: mount the share read-write as the read account; mount.cifs asks for its password.")
        uid, gid = os.getuid(), os.getgid()
        m = subprocess.run(["sudo", "-n", "mount", "-t", "cifs", f"//127.0.0.1/{SHARE_NAME}", tmp, "-o",
                            f"rw,username={READ_USER},vers=3.1.1,seal,uid={uid},gid={gid},file_mode=0666,dir_mode=0777,noperm"])
        if m.returncode != 0:
            results.append(("S5 server refuses every change through SMB", False, f"mount exit {m.returncode}"))
        else:
            try:
                ok, lines = verify_readonly(tmp)
            finally:
                sudo("umount", tmp, check=False)
            results.append(("S5 server refuses every change through SMB", ok, "; ".join(lines)))
    finally:
        os.rmdir(tmp) if os.path.isdir(tmp) and not os.listdir(tmp) else None
    local = sha(repo() / "records" / Path(*PROBE_DIR) / PROBE_FILE) == PROBE_SHA
    results.append(("probe unchanged in the repository", local, PROBE_SHA[:12]))
    for name, ok, detail in results:
        out(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    return all(ok for _, ok, _ in results), [n for n, ok, _ in results if not ok]


def ufw_rules_ok() -> bool:
    """N2: the rules that reach an SMB port are exactly 445/tcp from each client IP, nothing else."""
    rules = smb_open_rules(sudo("ufw", "status", "verbose", quiet=True).stdout)
    return sorted((to, frm) for to, frm, _ in rules) == sorted(("445/tcp", ip) for ip in client_ips())


def primary(a: Path) -> tuple[bool, str]:
    state = server_state()
    present = [k for k, v in state.items() if v]
    out("server state: " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in state.items()))
    if all(state.values()):
        if not confirm("The records share exists. Verify it now (sudo, and the records password for the SMB test)?"):
            return False, "share present, not verified (not confirmed)"
        sudo_start()
        ok, failed = server_tests(a)
        rules = ufw_rules_ok()
        out(f"  [{'PASS' if rules else 'FAIL'}] N2 ufw: 445/tcp only from {', '.join(client_ips())}")
        return ok and rules, "share present; " + ("server tests passed" if ok and rules else f"failed: {failed}")
    if any(state[k] for k in ("samba installed", "account age_ro", "fstab bind line", "smbd active")) \
            or os.path.exists(SERVER_PATH) or os.path.exists(POLICY_RC):
        return False, f"the records share is partly configured or different ({', '.join(present)}); nothing changed"
    ips = client_ips()
    out("Planned changes on this AGE primary host (root), DEC-20261209-011:")
    out("  read `ufw status verbose`; stop if incoming is not deny or 137-139/445 is already open")
    out(f"  {POLICY_RC} (temporary), apt-get install -y --no-install-recommends samba, remove {POLICY_RC}")
    out("  keep /etc/samba/smb.conf as smb.conf.dist; write the approved smb.conf; testparm -s")
    out("  systemctl disable --now nmbd; systemctl mask nmbd")
    out(f"  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin {READ_USER}; "
        f"smbpasswd -a {READ_USER} (you type the records password)")
    out(f"  mkdir {SERVER_PATH}; append to /etc/fstab: {bind_line()}; mount it")
    out("  systemctl enable --now smbd; server tests S1-S5 (you type the records password once more)")
    out(f"  only if they pass: ufw allow 445/tcp from {', '.join(ips)}")
    if not confirm("Make these changes?"):
        return False, "records share not set up (not confirmed)"
    sudo_start()
    problems = ufw_problems(sudo("ufw", "status", "verbose", quiet=True).stdout)
    if problems:
        return False, "firewall pre-check failed: " + "; ".join(problems) + "; nothing changed"
    sudo_write(POLICY_RC, "#!/bin/sh\nexit 101\n")
    try:
        sudo("chmod", "755", POLICY_RC)
        sudo("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends", "samba")
    finally:
        sudo("rm", "-f", POLICY_RC)
    if SMB_CONF_PATH.is_file():
        sudo("cp", "-n", str(SMB_CONF_PATH), f"{SMB_CONF_PATH}.dist")
    sudo_write(str(SMB_CONF_PATH), smb_conf())
    sudo("chmod", "644", str(SMB_CONF_PATH))
    t = run(["testparm", "-s"])
    if t.returncode != 0:
        raise Stop(f"testparm failed: {(t.stderr or t.stdout)[-300:]}")
    sudo("systemctl", "disable", "--now", "nmbd", check=False)
    sudo("systemctl", "mask", "nmbd")
    sudo("useradd", "--system", "--no-create-home", "--home-dir", "/nonexistent", "--shell", "/usr/sbin/nologin", READ_USER)
    out(f"smbpasswd: type the records password for {READ_USER} twice (not recorded).")
    if subprocess.run(["sudo", "-n", "smbpasswd", "-a", READ_USER]).returncode != 0:
        raise Stop("smbpasswd failed")
    fstab = FSTAB.read_text(encoding="utf-8")
    (a / "fstab.before-share").write_text(fstab, encoding="utf-8")
    sudo("install", "-d", "-m", "755", SERVER_PATH)
    sudo_write(str(FSTAB), ("" if fstab.endswith("\n") or not fstab else "\n") + bind_line() + "\n", append=True)
    sudo("chmod", "644", str(FSTAB))
    sudo("systemctl", "daemon-reload")
    sudo("mount", SERVER_PATH)
    sudo("systemctl", "enable", "--now", "smbd")
    ok, failed = server_tests(a)
    if not ok:
        return False, f"server tests failed ({failed}); the firewall stays closed; see records-server-remove"
    for ip in ips:
        sudo("ufw", "allow", "from", ip, "to", "any", "port", "445", "proto", "tcp", "comment", "AGE records")
    rules = ufw_rules_ok()
    return rules, "share set up; server tests passed; " + ("ufw rules in place" if rules else "ufw rules not as expected")


def server_remove() -> int:
    global LOG
    a = new_audit("records_server_remove")
    LOG = a / "records.log"
    if not (base() / "current" / "age.py").is_file():
        raise Stop("AGE is not installed; run records-server-remove while AGE is installed (before Uninstall_AGE)")
    kind, vm, why = detect()
    out(f"AGE records share removal on {socket.gethostname()}: {why}")
    if kind != "primary":
        raise Stop("this command runs only on the AGE primary host")
    if server_state()["samba installed"] and not server_state()["smb.conf as approved"]:
        raise Stop(f"{SMB_CONF_PATH} is not the AGE configuration; Samba is not the kit's own; nothing removed")
    out("Planned removal (root): ufw rules for 445 from the client IPs; smbd disabled; bind mount, its fstab line and "
        f"{SERVER_PATH}; Samba user and account {READ_USER}; nmbd unmasked; samba purged; smb.conf.dist restored. "
        "The repository and its records are not touched.")
    if not confirm("Remove the records share?"):
        out("nothing removed")
        return 1
    sudo_start()
    for ip in client_ips():
        sudo("ufw", "delete", "allow", "from", ip, "to", "any", "port", "445", "proto", "tcp", check=False)
    sudo("systemctl", "disable", "--now", "smbd", check=False)
    if os.path.ismount(SERVER_PATH):
        sudo("umount", SERVER_PATH)
    fstab = FSTAB.read_text(encoding="utf-8")
    if bind_line() + "\n" in fstab:
        (a / "fstab.before-remove").write_text(fstab, encoding="utf-8")
        sudo_write(str(FSTAB), fstab.replace(bind_line() + "\n", "", 1))
        sudo("chmod", "644", str(FSTAB))
        sudo("systemctl", "daemon-reload")
    sudo("rmdir", SERVER_PATH, check=False)
    sudo("smbpasswd", "-x", READ_USER, check=False)
    sudo("userdel", READ_USER, check=False)
    sudo("systemctl", "unmask", "nmbd", check=False)
    sudo("env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "purge", "-y", "samba", check=False)
    if Path(f"{SMB_CONF_PATH}.dist").is_file():
        sudo("mv", f"{SMB_CONF_PATH}.dist", str(SMB_CONF_PATH), check=False)
    state = server_state()                              # success is judged from the end state, not from each command
    left = [k for k in ("samba installed", "account age_ro", "fstab bind line", "bind mount read-only", "smbd active",
                        "nmbd masked") if state[k]] + ([SERVER_PATH] if os.path.exists(SERVER_PATH) else [])
    rules = sudo("ufw", "status", "verbose", check=False, quiet=True)
    left += ["ufw rules (state unknown)"] if rules.returncode != 0 else \
        [f"ufw rule: {line}" for _, _, line in smb_open_rules(rules.stdout) if "AGE records" in line]
    if left:
        out("RECORDS SHARE REMOVAL INCOMPLETE; still present: " + "; ".join(left) + ". AGE local is unchanged.")
        return 1
    out("RECORDS SHARE REMOVED. AGE local is unchanged.")
    return 0


# ----- the step and the commands -----

def records_step(a: Path) -> str:
    """Connect (if needed) and verify Global Records; never raises. Returns the GLOBAL RECORDS line."""
    try:
        kind, vm, why = detect()
        out(f"host: {socket.gethostname()}, {why}")
        if kind == "primary-missing":
            ok, detail = False, why + "; the share is not set up"
        elif kind == "primary":
            ok, detail = primary(a)
        elif WINDOWS:
            ok, detail = windows_client()
        else:
            ok, detail = linux_client(a)
    except Stop as exc:
        ok, detail = False, f"stopped: {exc.args[0]}"
    except Exception as exc:  # noqa: BLE001  (Global Records never break the local install)
        ok, detail = False, f"unexpected error: {type(exc).__name__}: {exc}"
    line = f"GLOBAL RECORDS: {'VERIFIED read-only' if ok else 'NOT VERIFIED'}: {detail}"
    if not ok:
        line += "; AGE local works; run Connect_Records again later"
    try:
        (audit_root() / "records_status.json").write_text(json.dumps(
            {"at": utc(), "host": socket.gethostname(), "verified": ok, "detail": detail}) + "\n", encoding="utf-8")
    except OSError:
        pass
    return line


def records_check() -> str:
    """For the acceptance check, from the Claude session: clients test read-only access now; the primary reports
    its server state and the last SMB test of the records step."""
    kind, vm, why = detect()
    if kind == "primary-missing":
        return f"GLOBAL RECORDS: NOT VERIFIED: {why}"
    if kind == "primary":
        state = server_state()
        status = audit_root() / "records_status.json"
        last = json.loads(status.read_text(encoding="utf-8")) if status.is_file() else {}
        local = sha(repo() / "records" / Path(*PROBE_DIR) / PROBE_FILE) == PROBE_SHA
        ok = all(state.values()) and local and last.get("verified") is True
        return (f"GLOBAL RECORDS: {'VERIFIED read-only' if ok else 'NOT VERIFIED'}: primary; "
                + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in state.items())
                + f"; probe unchanged {'yes' if local else 'no'}; last SMB test {last.get('at', 'none')} "
                + f"{'passed' if last.get('verified') else 'not passed'}")
    root = f"\\\\{SHARE_HOST}\\{SHARE_NAME}" if WINDOWS else LINUX_MOUNT
    ok, lines = verify_readonly(root)
    return f"GLOBAL RECORDS: {'VERIFIED read-only' if ok else 'NOT VERIFIED'}: from this session, {root}: " + "; ".join(lines)


def records_command() -> int:
    global LOG
    if not (base() / "install.json").is_file():
        raise Stop("AGE is not installed; run Install_AGE first")
    a = new_audit("records")
    LOG = a / "records.log"
    out(f"AGE {VERSION} Global Records for user {os.environ.get('USERNAME') or os.environ.get('USER')} on "
        f"{socket.gethostname()}")
    line = records_step(a)
    out()
    out(line)
    return 0 if "VERIFIED read-only" in line and "NOT VERIFIED" not in line else 1


def disconnect_command() -> int:
    global LOG
    a = new_audit("records_disconnect")
    LOG = a / "records.log"
    if (base() / "install.json").is_file() and detect()[0] != "client":
        raise Stop("this host is the AGE primary; use records-server-remove")
    ok, text = windows_disconnect() if WINDOWS else linux_disconnect(a)
    out(text)
    return 0 if ok else 1


def rehearse_command() -> int:
    global LOG
    a = new_audit("records_rehearse")
    LOG = a / "records.log"
    kind, vm, why = detect()
    if kind != "primary" or not all(server_state().values()):
        raise Stop("rehearsal runs only on the AGE primary with the records share in place")
    before = FSTAB.read_bytes()
    out("Rehearsal: the Linux client path against 127.0.0.1 on a separate mount point, then removed again.")
    ok, detail = linux_client(a, rehearse=True)
    out(f"client path: {'passed' if ok else 'failed'}: {detail}")
    removed, text = linux_disconnect(a, rehearse=True)
    out(text)
    restored = FSTAB.read_bytes() == before
    out(f"/etc/fstab restored byte for byte: {'yes' if restored else 'NO'}")
    out(f"REHEARSAL {'OK' if ok and removed and restored else 'FAILED'}")
    return 0 if ok and removed and restored else 1


RECORDS_COMMANDS = {"records": records_command, "records-disconnect": disconnect_command,
                    "records-server-remove": server_remove, "records-rehearse": rehearse_command}


# ----- entry -----

def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):      # UTF-8 output even where the Windows locale encoding applies (pipes)
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    mode = argv[0] if argv else ""
    try:
        if mode == "install" and len(argv) == 1:
            install()
            return 0
        if mode == "uninstall" and len(argv) == 1:
            uninstall()
            return 0
        if mode == "check" and len(argv) == 2:
            return check(argv[1])
        if mode in RECORDS_COMMANDS and len(argv) == 1:
            return RECORDS_COMMANDS[mode]()
        print("usage: age_kit.py install | uninstall | check <session_id> | " + " | ".join(RECORDS_COMMANDS))
        return 2
    except Stop as exc:
        reason, state = exc.args[0], (exc.args[1] if len(exc.args) > 1 else "none")
        out()
        out(f"STOPPED: {reason}")
        if state == "none":
            out("AGE was not changed. Fix the reason and run again, or send this output to the maintainer.")
        elif state == "installed":
            out("AGE is installed but a check after the install failed. Do not use it yet; send this output to the "
                "maintainer (Uninstall_AGE removes it).")
        else:
            out("The package installer did not finish. Send this output to the maintainer (Uninstall_AGE removes any "
                "partial install).")
        if LOG:
            out(f"Log: {LOG}")
        return 1
    except Exception as exc:  # noqa: BLE001
        out()
        out(f"STOPPED: unexpected error: {type(exc).__name__}: {exc}")
        if LOG:
            out(f"Log: {LOG}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
