"""AGE v1.4 on BO20 ([B], DEC-20261209-003): install in one run, or uninstall.

Run in PowerShell on BO20 after every Claude Code session is closed, from the folder that holds this file and the
approved zip:
    py -3 -I bo20_install.py              install AGE v1.4 for this Windows user
    py -3 -I bo20_install.py uninstall    remove AGE again (rollback); the role log and state stay

The approved package is used unchanged: the zip is checked against its SHA-256, and install.cmd and age.py come from
it. Every condition is checked first; the first failure stops the run and prints the reason. Before the real install
the script rehearses install, verify and uninstall in a temporary profile on this machine, using a byte copy of the
user settings, and checks that the copy comes back byte for byte.
Standard library only. No network, no Redis, no SSH, nothing installed besides AGE.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ZIP_NAME = "sen05_age-1.4-69618a9.zip"
ZIP_SHA = "a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888"
MANIFEST_SHA = "319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446"
COMMIT = "69618a9a180bf8ae5baf5bf70e40c826e14c18c4"
HOST = "VM-BO20"
WORKSPACE_REL = "Documents/cAlgo/Sources/Robots"            # under the user profile
SURVEY_USER_SETTINGS_SHA = "b98a4b0d96fdd609655462172804e246bbb5ca2782f743ed6f360ba242daed19"     # 2026-12-08
BASELINE_PROJECT_SETTINGS_SHA = "e9909636146cda387b5c85d7e9b94289583c8c7065a28d8fdd4d3141ee2577a4"  # W0 2026-12-08
PILOT_FILES = ("age_bo20_pilot", "age_bo20_pilot.pub", "known_hosts_age_pilot")
GIT_DIR = Path("C:/Program Files/Git")
WINDOWS = sys.platform == "win32"
HERE = Path(__file__).resolve().parent

STEP = "start"
CHANGED = False
LOG: Path | None = None


class Stop(Exception):
    pass


def out(text: str = "") -> None:
    print(text, flush=True)
    if LOG:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(text + "\n")


def step(name: str) -> None:
    global STEP
    STEP = name
    out(f"== {name}")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def home() -> Path:
    return Path.home()


def base() -> Path:
    if WINDOWS:
        return Path(os.environ["LOCALAPPDATA"]) / "sen05_age"
    return home() / ".local" / "share" / "sen05_age"


def user_settings() -> Path:
    return home() / ".claude" / "settings.json"


def project_settings() -> Path:
    return home() / WORKSPACE_REL / ".claude" / "settings.json"


def audit() -> Path:
    return home() / "sen05_age_audit" / "v14"


def run(cmd: list[str], env: dict | None = None, cwd: Path | None = None, timeout: int = 300):
    return subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout)


def claude_running() -> str:
    if WINDOWS:
        r = run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/FO", "CSV", "/NH"])
        return r.stdout.strip() if "claude.exe" in r.stdout.lower() else ""
    r = run(["pgrep", "-a", "-x", "claude"])
    return r.stdout.strip()


def age_tool(root: Path) -> list[str]:
    return [sys.executable, "-I", str(root / "current" / "age.py")]


def installer(pkg: Path, zip_path: Path) -> list[str]:
    args = [str(zip_path), ZIP_SHA, MANIFEST_SHA, COMMIT]
    if WINDOWS:
        return ["cmd", "/c", str(pkg / "install.cmd"), *args]
    return ["sh", str(pkg / "install.sh"), *args]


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


def stop_message(reason: str) -> None:
    out()
    out(f"STOPPED at step: {STEP}")
    out(f"Reason: {reason}")
    if not CHANGED:
        out("AGE was not installed and nothing else was changed (only this log and the records in "
            f"{audit()} were written). Send this output to MA.")
    elif (base() / "install.json").exists():
        out("AGE files are present (install.json exists). Do not run anything else; send this output to MA.")
    else:
        out("install.json is absent: the installer did not finish. Send this output to MA.")
    if LOG:
        out(f"Log: {LOG}")


def check_environment() -> None:
    step("1/5 environment")
    if WINDOWS and socket.gethostname().upper() != HOST:
        raise Stop(f"this machine is {socket.gethostname()}, not {HOST}")
    procs = claude_running()
    if procs:
        raise Stop("a Claude Code process is running; close every Claude session (VS Code panels and terminals), "
                   f"then run again:\n{procs}")
    if (base() / "install.json").exists() or (base() / "current").exists():
        raise Stop(f"AGE is already installed in {base()}; this script installs only once (uninstall first if MA asks)")
    if sys.version_info < (3, 9):
        raise Stop(f"Python 3.9 or newer is needed; this is {sys.version.split()[0]}")
    if WINDOWS:
        for exe in (GIT_DIR / "usr/bin/timeout.exe", GIT_DIR / "bin/bash.exe"):
            if not exe.is_file():
                raise Stop(f"Git for Windows file missing: {exe}")
    if not user_settings().is_file():
        raise Stop(f"user settings not found: {user_settings()}")
    for path in (user_settings(), project_settings()):
        if path.is_file():
            try:
                data = load_json(path)
            except ValueError as exc:
                raise Stop(f"{path} is not valid JSON ({exc})")
            if data.get("disableAllHooks"):
                raise Stop(f"{path} sets disableAllHooks; AGE hooks would not run")
    out(f"host {socket.gethostname()}, user {os.environ.get('USERNAME') or os.environ.get('USER')}, "
        f"python {sys.executable} {sys.version.split()[0]}: OK")


def check_package(work: Path) -> tuple[Path, Path]:
    step("2/5 package")
    zip_path = HERE / ZIP_NAME
    if not zip_path.is_file():
        raise Stop(f"{ZIP_NAME} not found next to this script in {HERE}")
    if sha(zip_path) != ZIP_SHA:
        raise Stop(f"{ZIP_NAME} differs from the approved SHA-256 {ZIP_SHA}")
    pkg = work / "pkg"
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(pkg)
    if sha(pkg / "MANIFEST.json") != MANIFEST_SHA:
        raise Stop("MANIFEST.json in the zip differs from the approved SHA-256")
    out(f"zip {ZIP_SHA[:12]}..., manifest {MANIFEST_SHA[:12]}..., source_commit {COMMIT[:7]}: OK")
    return zip_path, pkg


def record_before() -> dict:
    step("3/5 record the state before")
    a = audit()
    a.mkdir(parents=True, exist_ok=True)
    state = {"recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
             "host": socket.gethostname(), "user_settings_sha256": sha(user_settings())}
    state["user_settings_equals_survey"] = state["user_settings_sha256"] == SURVEY_USER_SETTINGS_SHA
    ps = project_settings()
    state["project_settings_sha256"] = sha(ps) if ps.is_file() else None
    state["project_settings_equals_w0_baseline"] = state["project_settings_sha256"] == BASELINE_PROJECT_SETTINGS_SHA
    graphify = shutil.which("graphify")
    state["graphify"] = (run([graphify, "--version"]).stdout.strip() or "no output") if graphify else "not found"
    ssh_dir = home() / ".ssh"
    pub = ssh_dir / "age_bo20_pilot.pub"
    keygen = shutil.which("ssh-keygen") or (str(GIT_DIR / "usr/bin/ssh-keygen.exe") if WINDOWS else None)
    if pub.is_file() and keygen:
        state["pilot_public_key_fingerprint"] = run([keygen, "-lf", str(pub)]).stdout.strip()
    else:
        state["pilot_public_key_fingerprint"] = "public key absent" if not pub.is_file() else "ssh-keygen not found"
    state["pilot_files_present"] = [n for n in PILOT_FILES if (ssh_dir / n).exists()]
    shutil.copy2(user_settings(), a / "settings.json.pre-install")
    (a / "pre_install_state.json").write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    for k, v in state.items():
        out(f"{k}: {v}")
    return state


def rehearse(work: Path, zip_path: Path, pkg: Path) -> None:
    step("4/5 rehearsal in a temporary profile")
    th, tl = work / "home", work / "local"
    (th / ".claude").mkdir(parents=True)
    tl.mkdir()
    shutil.copy2(user_settings(), th / ".claude" / "settings.json")
    original = (th / ".claude" / "settings.json").read_bytes()
    env = {**os.environ, "USERPROFILE": str(th), "HOME": str(th), "LOCALAPPDATA": str(tl)}
    tbase = tl / "sen05_age" if WINDOWS else th / ".local" / "share" / "sen05_age"
    real_before = (user_settings().read_bytes(), base().exists())
    for name, cmd in (("install", installer(pkg, zip_path)), ("verify", [*age_tool(tbase), "verify"]),
                      ("uninstall", [*age_tool(tbase), "uninstall"])):
        r = run(cmd, env=env, cwd=pkg)
        if r.returncode != 0:
            raise Stop(f"rehearsal {name} failed (exit {r.returncode}):\n{(r.stdout + r.stderr).strip()[-1500:]}")
        out(f"rehearsal {name}: OK")
    if (th / ".claude" / "settings.json").read_bytes() != original:
        raise Stop("rehearsal: uninstall did not restore the settings copy byte for byte")
    if (user_settings().read_bytes(), base().exists()) != real_before:
        raise Stop("rehearsal touched the real profile")
    out("rehearsal: settings copy restored byte for byte; real profile untouched: OK")


def install_real(zip_path: Path, pkg: Path, before: dict) -> None:
    global CHANGED
    step("5/5 install")
    pre = load_json(user_settings())
    CHANGED = True
    r = run(installer(pkg, zip_path), cwd=pkg)
    out((r.stdout + r.stderr).strip())
    if r.returncode != 0:
        raise Stop(f"install.cmd failed (exit {r.returncode})")
    r = run([*age_tool(base()), "verify"])
    out((r.stdout + r.stderr).strip())
    if r.returncode != 0:
        raise Stop("verify failed after the install")
    keys = differing_keys(pre, load_json(user_settings()))
    if keys:
        raise Stop(f"settings outside AGE changed: {', '.join(keys)}")
    ps = project_settings()
    if (sha(ps) if ps.is_file() else None) != before["project_settings_sha256"]:
        raise Stop("the Robots project settings changed")
    a = audit()
    record = load_json(base() / "install.json")
    shutil.copy2(base() / "install.json", a / "install.json.at-install")
    backup = record.get("pre_install_backup")
    if backup and Path(backup).is_file():
        shutil.copy2(backup, a / Path(backup).name)
    removed = []
    for name in PILOT_FILES:                     # SSH pilot remnants: fingerprint recorded in step 3
        p = home() / ".ssh" / name
        if p.exists():
            p.unlink()
            removed.append(name)
    after = {"user_settings_sha256": sha(user_settings()), "project_settings_sha256": before["project_settings_sha256"],
             "non_age_settings": "identical", "pilot_files_removed": removed, "install": str(base())}
    (a / "post_install_state.json").write_text(json.dumps(after, indent=1) + "\n", encoding="utf-8")
    for k, v in after.items():
        out(f"{k}: {v}")
    out()
    out(f"INSTALL OK: AGE v1.4 ({COMMIT[:7]}) installed on {socket.gethostname()}; verify passed; "
        "settings outside AGE identical; Robots project settings unchanged.")
    out(f"Next: in VS Code run 'Developer: Reload Window', open Claude Code in {home() / WORKSPACE_REL}, "
        "and follow step 3 of the guide.")
    sums = [f"{sha(p)}  {p.name}" for p in sorted(a.iterdir()) if p.is_file() and p.name != "SHA256SUMS"]
    (a / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")


def uninstall() -> None:
    global CHANGED
    step("1/2 checks")
    procs = claude_running()
    if procs:
        raise Stop(f"a Claude Code process is running; close every Claude session, then run again:\n{procs}")
    if not (base() / "install.json").is_file():
        raise Stop(f"AGE is not installed in {base()}")
    step("2/2 uninstall")
    CHANGED = True
    r = run([*age_tool(base()), "uninstall"])
    out((r.stdout + r.stderr).strip())
    if r.returncode != 0:
        raise Stop(f"uninstall failed (exit {r.returncode})")
    pre = audit() / "settings.json.pre-install"
    if pre.is_file():
        if pre.read_bytes() == user_settings().read_bytes():
            out("user settings: restored byte for byte to the state before the install")
        else:
            keys = differing_keys(load_json(pre), load_json(user_settings()))
            out("user settings: not byte-identical to the state before the install; keys outside AGE that differ: "
                f"{', '.join(keys) or 'none (formatting only)'}")
    out()
    out("UNINSTALL OK: AGE hooks and release removed; the role log and state stay.")


def main(argv: list[str]) -> int:
    global LOG
    mode = argv[0] if argv else "install"
    if mode not in ("install", "uninstall"):
        print("usage: py -3 -I bo20_install.py [install|uninstall]")
        return 2
    audit().mkdir(parents=True, exist_ok=True)
    LOG = audit() / f"bo20_{mode}_{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%SZ}.log"
    try:
        if mode == "uninstall":
            uninstall()
            return 0
        check_environment()
        with tempfile.TemporaryDirectory(dir=HERE, prefix="work_") as tmp:
            work = Path(tmp)
            zip_path, pkg = check_package(work)
            before = record_before()
            rehearse(work / "rehearsal", zip_path, pkg)
            install_real(zip_path, pkg, before)
        return 0
    except Stop as exc:
        stop_message(str(exc))
        return 1
    except Exception as exc:  # noqa: BLE001
        stop_message(f"unexpected error: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
