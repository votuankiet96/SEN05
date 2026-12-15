"""AGE installation kit helper (universal: Windows and Linux, any host).

Called by Install_AGE and Uninstall_AGE (.bat / .sh), or directly:
    python age_kit.py install                  install AGE for the current user
    python age_kit.py uninstall                remove AGE again; settings outside AGE are restored
    python age_kit.py check <session_id>       acceptance checks, run by a Claude session after its role is assigned

The approved package (the zip in this folder) is used unchanged: it is checked against its approved SHA-256, and
its own installer does the work: `age.py install` from the zip, run with this Python (the command that the package's
install.cmd / install.sh run), then `age.py verify` and `age.py uninstall`. This helper only:
- checks prerequisites, the environment and running Claude processes;
- keeps a copy of the user settings;
- rehearses install, verify and uninstall in a temporary profile;
- installs and verifies;
- compares the settings outside AGE before and after.

Every failure stops the run with the reason. The install is per user, needs no administrator rights or sudo, and
uses no network, Redis, SSH, Git repository or other host. Host-specific migration steps are not part of this kit.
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

sys.dont_write_bytecode = True      # no __pycache__ next to this helper or in the manifest-checked release

VERSION = "2.5"
ZIP_NAME = "sen05_age-2.5-e504ac7.zip"
ZIP_SHA = "5fea078621838f6c27768e2e37e29041e4c3be664421b5b5e08018dc2f8a230a"
MANIFEST_SHA = "1080378e995bab7329813e66a52f41c5945d206d26a91b8dffe333d0a3157d3e"
COMMIT = "e504ac77e7f7f5bce975c576ff89dca861924369"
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

    out("== 1/6 prerequisites")
    if sys.version_info < (3, 9):
        raise Stop(f"Python 3.9 or newer is needed; this is {sys.version.split()[0]}")
    if WINDOWS:
        for exe in (GIT_DIR / "usr/bin/timeout.exe", GIT_DIR / "bin/bash.exe"):
            if not exe.is_file():
                raise Stop(f"Git for Windows is needed in {GIT_DIR}; missing {exe}")
    elif not shutil.which("timeout"):
        raise Stop("the coreutils command 'timeout' is needed")
    out(f"python {sys.executable} {sys.version.split()[0]}: OK")

    out("== 2/6 package checksum")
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

        out("== 3/6 environment")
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

        out("== 4/6 backup")
        if before is not None:
            shutil.copy2(settings, a / "settings.json.pre-install")
            out(f"user settings copied: {a / 'settings.json.pre-install'} (SHA-256 {sha(settings)})")
        else:
            (a / "settings.json.absent").write_text("no user settings before the install\n", encoding="utf-8")
            out("no user settings before the install (recorded)")

        out("== 5/6 rehearsal in a temporary profile")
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

        out("== 6/6 install and verify")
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
    out(f"INSTALL OK: AGE {VERSION} ({COMMIT[:7]}) installed for this user; verify passed; settings outside AGE "
        "identical.")
    out("Next:")
    out("  1. Open Claude Code in your workspace (VS Code: run 'Developer: Reload Window' first).")
    out("  2. Assign the role: send a message that contains only ROLE: PA or ROLE: PM.")
    out("  3. Acceptance (once per host): send this message to that session:")
    out(f"     {message}")
    out(f"     (also saved in {a / 'ACCEPTANCE_MESSAGE.txt'})")
    out("  4. Work.")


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
    out("Kept on purpose: the audit folder, Local Records, catchup.md and every workspace.")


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
    for part in (1, 2, 3, 4, 5, 6):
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
        record("tokens", None, f"{len(text)} characters in parts 1-6 (about {round(len(text) / 3.5)} tokens, estimate)")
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
                r = subprocess.run([claude, "-p", "ROLE: PA", "--model", "haiku", "--output-format", "json"],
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
            for suffix in (".json", ".load", ".designation", ".CLAUDE.md", ".part1", ".part2", ".part3", ".part4", ".part5", ".part6"):
                p = base() / "state" / f"{sid}{suffix}"
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists():
                    p.unlink()
    fails = sum(1 for s, _, _ in RESULTS if s == "FAIL")
    summary = f"ACCEPTANCE CHECKS: {sum(1 for s, _, _ in RESULTS if s == 'PASS')} PASS, {fails} FAIL"
    print(summary)
    audit_root().mkdir(parents=True, exist_ok=True)
    report = audit_root() / f"check_{utc()}.txt"
    report.write_text("\n".join(f"[{s}] {n}: {d}" for s, n, d in RESULTS) + f"\n{summary}\n", encoding="utf-8")
    print(f"Report: {report}")
    print("Remaining manual checks in this Claude session: type /compact, then ask for the role and governance "
          "version; close and resume the session, then ask again. Expected: the same role, framework " + VERSION + ".")
    return 1 if fails else 0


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
        print("usage: age_kit.py install | uninstall | check <session_id>")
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
