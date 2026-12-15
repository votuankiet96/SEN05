#!/usr/bin/env python3
"""AGE: session governance from an installed release package, Claude Code hooks, build and install.
Python stdlib only (git: `build`, `verify --repo` and the facts of REALITY).

A release package is built from one commit of the AGE repository and approved by three values: source_commit,
SHA-256 of MANIFEST.json and SHA-256 of the zip. Sessions read governance only from <install dir>/current and
verify it against the manifest digest recorded at install. Install dir: ~/.local/share/sen05_age (Linux),
%LOCALAPPDATA%\\sen05_age (Windows).

Usage:
  age.py hook --part N [--fallback] | --update | --gate         # Claude Code hooks
  age.py role <PA|PM> <session_id>                              # confirm the role the Owner designated
  age.py get <key>...                                           # print keys of the installed release
  age.py build --commit <sha> [--out DIR]                       # in the AGE repository only
  age.py install <zip> <zip_sha256> <manifest_sha256> <source_commit>
  age.py verify [--repo PATH] | rollback | uninstall
  age.py export-evidence <legacy state dir> <out file>
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent                      # runtime commands run from <base>/current/age.py
RELEASE = BASE / "current"
STATE = BASE / "state"
LEVELS = {"preamble": "00_preamble", "constitution": "L1_constitution", "domain": "L2_domain", "system": "L3_system",
          "roles": "L4_roles", "protocol": "L5_protocol"}
DOCS = {k: f"governance/levels/{v}.md" for k, v in LEVELS.items()}          # level bodies (front matter removed)
DOCS.update({f"registry:{n}": f"registry/{n}.yaml" for n in ("systems", "modules", "roles")})
DOCS.update({f"card:{r}": f"roles/cards/{r}.md" for r in ("PA", "PM")})
DOCS["conventions"] = "roles/conventions.md"
MANDATORY = list(LEVELS)                                                      # plus conventions and the role card
ROLES = ("PA", "PM")
LEGACY_ROLES = ("SA", "MA", "IE")                                            # roles of governance 1.x: refused in 2.0
# path in the package -> path in the repository (the whitelist)
PACKAGE = {"age.py": "tools/age.py", "install.sh": "package/install.sh", "install.cmd": "package/install.cmd",
           "README.md": "package/README.md", "VERSION": "VERSION",
           **{p: p for p in DOCS.values()}}
MANIFEST = "MANIFEST.json"
MANIFEST_SCHEMA = "age.manifest/1"
# Claude Code on Windows runs hooks in Git Bash, and a hook over its Claude timeout lets the tool run (W0 on BO20):
# the gate therefore runs under the timeout.exe of Git for Windows.
GIT_TIMEOUT_EXE = "C:/Program Files/Git/usr/bin/timeout.exe"
GATE_SECONDS = 10          # outer limit (coreutils timeout) and the watchdog inside Python
HOOK_LIMIT = 9500          # Claude Code keeps at most 10,000 characters of one hook output
DIFF_LIMIT = 6000          # characters of a CLAUDE.md diff injected; longer: changed headings only
DIFF_MAX_FILE = 100_000    # bigger files are not diffed line by line
PARTS = {1: ["preamble", "constitution"], 2: ["domain"], 3: ["system"], 4: ["roles"], 5: ["protocol"]}   # one level per part (Option A), each under HOOK_LIMIT
DYNAMIC = len(PARTS) + 1                                                      # the last part: role card, conventions, facts, catchup, module records
ALL_PARTS = tuple(range(1, DYNAMIC + 1))
LOAD_SPREAD = 120          # seconds between the oldest and newest of the part markers of one load
KEEP_STATE = 30 * 86400    # session files untouched this long are pruned at SessionStart
ROLE_LOG = "roles.jsonl"
DESIGNATIONS = {f"ROLE: {r}": r for r in ROLES}
NOW_LABELS = ("Updated", "Scope", "Branch", "State", "Done", "Approved", "Pending", "Next")
NOW_LIMIT = 1500
CATCHUP_HINT = ("with the Owner's consent, the session of the module's role creates catchup.md in the main checkout with "
                "`## Now` (Updated, Scope, Branch, State, Done, Approved, Pending, Next) and `## Log`; never overwrite an "
                "existing file")


class Refused(Exception):
    """A check failed; nothing (more) is written."""


def sha(data: str | bytes) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def posix(path: str | Path) -> str:
    return str(path).replace("\\", "/")


def git_env() -> dict[str, str]:
    """Environment without GIT_*: no variable may point git at another repository or ref store."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}


def git_run(repo: Path, *args: str) -> subprocess.CompletedProcess | None:
    """None if git is not available."""
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=git_env(), timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None


def git_bytes(repo: Path, *args: str) -> bytes:
    run = git_run(repo, *args)
    if run is None or run.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed: {run.stderr.decode('utf-8', 'replace').strip() if run else 'git not available'}")
    return run.stdout


# ---- the installed release ---------------------------------------------------------------------------------

def verify_release(directory: Path, digest: str) -> dict:
    """The manifest of `directory`, after checking its digest, the file list and every file; else Refused."""
    raw = (directory / MANIFEST).read_bytes()
    if sha(raw) != digest:
        raise Refused(f"{MANIFEST} differs from the digest recorded at install")
    manifest = json.loads(raw)
    files = manifest["files"]
    have = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if not p.is_dir()}
    extra, missing = sorted(have - set(files) - {MANIFEST}), sorted(set(files) - have)
    if extra or missing:
        raise Refused(f"installed files differ from the manifest: not listed {extra}, missing {missing}")
    changed = [p for p, (_, want) in files.items() if sha((directory / p).read_bytes()) != want]
    if changed:
        raise Refused(f"installed files changed: {sorted(changed)}")
    return manifest


def install_record(base: Path) -> dict:
    record = read_json(base / "install.json")
    if not record or not record.get("manifest_sha256"):
        raise Refused(f"no readable install record in {base}")
    return record


def installed_release() -> str:
    """The manifest digest of the installed release (what the gate compares with the session's load)."""
    digest = install_record(BASE)["manifest_sha256"]
    if sha((RELEASE / MANIFEST).read_bytes()) != digest:
        raise Refused(f"{MANIFEST} differs from the digest recorded at install")
    return digest


def released() -> tuple[dict, dict[str, str]]:
    """({framework_version, commit, release, keys}, {key: text}) of the verified installed release."""
    digest = install_record(BASE)["manifest_sha256"]
    manifest = verify_release(RELEASE, digest)
    docs = {}
    for key, path in DOCS.items():
        raw = (RELEASE / path).read_bytes()
        if sha(raw) != manifest["files"][path][1]:
            raise Refused(f"installed file changed: {path}")
        if key in LEVELS:
            raw = raw[raw.index(b"\n---\n", 4) + 5:]
        docs[key] = raw.decode("utf-8")
    version = {"framework_version": manifest["framework"], "commit": manifest["source_commit"], "release": digest,
               "keys": {k: sha(v) for k, v in docs.items()}}
    return version, docs


def load(keys: list[str]) -> tuple[dict, dict[str, str], str]:
    version, docs = released()
    return version, {k: docs[k] for k in keys}, f"installed release {version['release'][:12]}"


def interpreter() -> str:
    return posix((read_json(BASE / "install.json") or {}).get("interpreter") or sys.executable)


def tool_command() -> str:
    return f'"{interpreter()}" -I "{posix(RELEASE / "age.py")}"'


def module_records(text: str) -> dict[str, str]:
    """{module id: record text} from the text of registry/modules.yaml."""
    return {m.group(1): m.group(0).rstrip() for m in re.finditer(r"(?ms)^  - id: (\S+)\n.*?(?=^  - id: |\Z)", text)}


def dependencies(record: str) -> list[str]:
    m = re.search(r"(?m)^    dependencies: \[(.*)\]\s*$", record)
    return [d.strip() for d in m.group(1).split(",") if d.strip()] if m else []


def get(keys: list[str]) -> int:
    bad = [k for k in keys if k not in DOCS]
    if bad:
        print(f"unknown key {bad}; valid: {sorted(DOCS)}", file=sys.stderr)
        return 2
    _, values, source = load(keys)
    print(f"SOURCE {source}\n\n" + "\n\n".join(f"----- {k} -----\n{values[k].rstrip()}" for k in keys))
    return 0


# ---- session state and hooks -------------------------------------------------------------------------------

def state_path(session_id: str) -> Path | None:
    return STATE / f"{session_id}.json" if re.fullmatch(r"[A-Za-z0-9_-]+", session_id or "") else None


def write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".age-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def read_json(path: Path) -> dict | None:
    """{} if the file is absent, None if it exists but is not a JSON object."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_state(session_id: str) -> dict:
    path = state_path(session_id)
    return (read_json(path) or {}) if path else {}


def write_state(session_id: str, state: dict) -> None:
    path = state_path(session_id)
    if path:
        write_atomic(path, json.dumps(state).encode("utf-8"))


def valid_role(state: dict) -> str | None:
    """A role counts only with the evidence of the Owner's designation (state of an older tool has none)."""
    return state["role"] if state.get("role") in ROLES and state.get("designated_at") else None


def marker_path(session_id: str, n: int) -> Path:
    return STATE / f"{session_id}.load" / f"part{n}"


def write_marker(session_id: str, n: int, release: str, full: bool, at: float | None = None) -> None:
    value = {"release": release, "at": time.time() if at is None else at, "mandatory_full": full}
    write_atomic(marker_path(session_id, n), json.dumps(value).encode("utf-8"))


def drop_markers(session_id: str, parts=ALL_PARTS) -> None:
    for n in parts:
        marker_path(session_id, n).unlink(missing_ok=True)


def load_complete(session_id: str, release: str) -> bool:
    """All parts of one load, from the release with manifest digest `release`, with the mandatory text in full."""
    if not state_path(session_id) or read_json(state_path(session_id)) is None:
        return False
    marks = [read_json(marker_path(session_id, n)) for n in ALL_PARTS]
    if not all(m and m.get("release") == release and m.get("mandatory_full") is True
               and isinstance(m.get("at"), (int, float)) for m in marks):
        return False
    times = [m["at"] for m in marks]
    return max(times) - min(times) <= LOAD_SPREAD


def fit(blocks: list[tuple[str, str, str]], limit: int = HOOK_LIMIT, replaced: set[str] | None = None) -> str:
    """Join (name, text, fallback) blocks under `limit`; a block that does not fit is replaced, never cut."""
    out = ""
    for name, text, fallback in blocks:
        block = text
        if len(out) + len(text) + 2 > limit:
            block = fallback
            if replaced is not None:
                replaced.add(name)
        if block:
            out += ("\n\n" if out else "") + block
    return out


def session_files(session_id: str) -> list[Path]:
    names = [f"{session_id}.{x}" for x in ("json", "designation", "CLAUDE.md", *(f"part{n}" for n in ALL_PARTS))]
    return [STATE / n for n in names] + [marker_path(session_id, n) for n in ALL_PARTS]


def touch_session(session_id: str) -> None:
    for path in session_files(session_id):
        try:
            os.utime(path)
        except OSError:
            pass


def prune_state(keep: str = "", now: float | None = None) -> None:
    """Remove session files not touched for KEEP_STATE seconds. The role log and session `keep` are never removed."""
    limit = (time.time() if now is None else now) - KEEP_STATE
    mine = set(session_files(keep)) if keep else set()
    emptied = set()
    for path in sorted(STATE.rglob("*")):
        try:
            if not path.is_dir() and path != STATE / ROLE_LOG and path not in mine and path.stat().st_mtime < limit:
                path.unlink()
                emptied.add(path.parent)
        except OSError:
            pass
    for folder in emptied - {STATE}:
        try:
            folder.rmdir()                                       # only when nothing is left in it
        except OSError:
            pass


def proc_chain(root: Path = Path("/proc"), pid: int | None = None) -> list[str]:
    """Names of a process and its ancestors, from /proc."""
    names, pid = [], os.getpid() if pid is None else pid
    while pid > 1:
        base = root / str(pid)
        comm = (base / "comm").read_text().strip()
        argv0 = (base / "cmdline").read_bytes().split(b"\0")[0].decode("utf-8", "replace").rsplit("/", 1)[-1]
        names.append("claude" if "claude" in (comm, argv0) else comm)
        pid = int(re.search(r"(?m)^PPid:\s*(\d+)", (base / "status").read_text()).group(1))
    return names


def windows_snapshot() -> dict[int, tuple[int, str]]:
    """{pid: (parent pid, exe name)} from a Toolhelp32 snapshot."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateToolhelp32Snapshot(0x2, 0)                       # TH32CS_SNAPPROCESS
    if handle in (None, wintypes.HANDLE(-1).value):
        raise OSError("CreateToolhelp32Snapshot failed")
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        found = {}
        ok = kernel.Process32FirstW(handle, ctypes.byref(entry))
        while ok:
            found[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            ok = kernel.Process32NextW(handle, ctypes.byref(entry))
        return found
    finally:
        kernel.CloseHandle(handle)


def snapshot_chain(snapshot: dict[int, tuple[int, str]], pid: int) -> list[str]:
    """Names of `pid` and its ancestors in a Windows snapshot; the chain ends at a parent that no longer exists."""
    if pid not in snapshot:
        raise OSError("own process not in the snapshot")
    names, seen = [], set()
    while pid in snapshot and pid not in seen and pid:
        seen.add(pid)
        parent, exe = snapshot[pid]
        names.append("claude" if exe.lower() in ("claude", "claude.exe") else exe.lower())
        pid = parent
    return names


def process_chain() -> list[str]:
    if sys.platform == "win32":
        return snapshot_chain(windows_snapshot(), os.getpid())
    return proc_chain()


def nested_claude(chain=process_chain) -> bool:
    """True if the Claude process of this hook has another Claude process above it; unreadable counts as nested."""
    try:
        return chain().count("claude") >= 2
    except (OSError, AttributeError, ValueError):
        return True


def role_command(session_id: str, role: str) -> str:
    return f"{tool_command()} role {role} {session_id}"


def host_vm(systems: str, hostname: str) -> str | None:
    """The host id of `hostname` (any letter case) in the text of registry/systems.yaml."""
    hosts = systems.split("\nredis_instances:")[0]
    for m in re.finditer(r"(?ms)^  - id: (\S+)\n(.*?)(?=^  - id: |\Z)", hosts):
        if re.search(rf"(?mi)^    hostname: {re.escape(hostname)}\s*$", m.group(2)):
            return m.group(1)
    return None


def project_dir(data: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()).resolve()


def project_git(project: Path, *args: str) -> str | None:
    run = git_run(project, *args)
    return run.stdout.decode("utf-8", "replace").rstrip("\n") if run and run.returncode == 0 else None


def main_checkout(project: Path) -> Path:
    common = project_git(project, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).parent if common else project


def workspace_module(records: dict[str, str], workspace: str) -> str | None:
    for mid, record in records.items():
        if re.search(rf"(?m)^    workspace: {re.escape(workspace)}\s*$", record):
            return mid
    return None


def catchup_block(checkout: Path) -> str:
    """`## Now` of catchup.md in the main checkout, with what is missing from it."""
    path = checkout / "catchup.md"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return (f"CATCHUP UNKNOWN: {path} does not exist; report UNKNOWN and stop the affected work until the Owner "
                f"clarifies.\nTo create it: {CATCHUP_HINT}.")
    except (OSError, ValueError):
        return f"CATCHUP UNKNOWN: {path} cannot be read; report UNKNOWN and stop the affected work until the Owner clarifies."
    m = re.search(r"(?ms)^## Now[ \t]*\n(.*?)(?=^## |\Z)", text)
    now = m.group(1).strip() if m else ""
    missing = [x for x in NOW_LABELS if not re.search(rf"(?m)^\s*(?:-\s*)?{x}\s*:", now)]
    note = f"\nCATCHUP UNKNOWN: missing labels in ## Now: {', '.join(missing)}" if missing else ""
    if len(now) > NOW_LIMIT:
        return f"CATCHUP: ## Now of {path} is {len(now)} characters (limit {NOW_LIMIT}); read the file.{note}"
    return f"----- catchup ## Now ({path}) -----\n{now}{note}"


def git_facts(project: Path) -> str:
    inside = git_run(project, "rev-parse", "--is-inside-work-tree")
    if inside is not None and inside.returncode != 0 and b"not a git repository" in inside.stderr:
        return "not a git repository"
    branch = project_git(project, "rev-parse", "--abbrev-ref", "HEAD")
    head = project_git(project, "rev-parse", "--short", "HEAD")
    status = project_git(project, "status", "--porcelain")
    return (f"branch {branch or 'UNKNOWN'}, HEAD {head or 'UNKNOWN'}, "
            f"changed files {len(status.splitlines()) if status is not None else 'UNKNOWN'}")


def reality(data: dict, values: dict[str, str], role: str | None) -> tuple[str, str | None, Path]:
    """(line of facts measured now, module of this session, main checkout)."""
    project = project_dir(data)
    checkout = main_checkout(project)
    records = module_records(values["registry:modules"])
    module = workspace_module(records, checkout.name)
    hostname = socket.gethostname()
    vm = host_vm(values["registry:systems"], hostname)
    hosts = re.search(r"(?m)^    hosts: \[(.*)\]\s*$", records.get("AGE", ""))
    primary = bool(vm and hosts and vm in [h.strip() for h in hosts.group(1).split(",")])
    line = (f"REALITY (measured now, local): hostname {hostname}, VM {vm or 'UNKNOWN'}, AGE PRIMARY {'yes' if primary else 'no'}, "
            f"workspace {checkout.name}{'' if module else ' (WORKSPACE UNKNOWN: not in registry:modules)'}, "
            f"module {module or 'UNKNOWN'}, {git_facts(project)}, role {role or 'NOT SET'}")
    return line, module, checkout


def unreleased_note(checkout: Path, version: dict) -> str:
    """In the AGE repository only, information: how the repository differs from the installed release."""
    notes = []
    ref = project_git(checkout, "rev-parse", "--verify", "refs/heads/released^{commit}")
    if ref != version["commit"]:
        notes.append(f"refs/heads/released is {ref[:7] if ref else 'UNKNOWN'}, the installed release was built from "
                     f"{version['commit'][:7]}")
    manifest = read_json(RELEASE / MANIFEST) or {}
    diff = [src for src, digest in (manifest.get("files") or {}).values()
            if not (checkout / src).is_file() or sha((checkout / src).read_bytes()) != digest]
    if diff:
        notes.append(f"working tree differs from the installed release: {', '.join(sorted(diff))}")
    return f"UNRELEASED (information only, not loaded): {'; '.join(notes)}" if notes else "UNRELEASED: none"


def claude_md_path() -> Path | None:
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(project) / "CLAUDE.md" if project else None


def remember_claude_md(session_id: str) -> bool:
    """Keep a copy of the project CLAUDE.md as this session loads it; True if the file exists."""
    src, copy = claude_md_path(), STATE / f"{session_id}.CLAUDE.md"
    try:
        if src and src.is_file():
            STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
            copy.write_bytes(src.read_bytes())
            return True
        copy.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def hook_part(n: int, data: dict) -> str:
    session_id = data.get("session_id", "")
    known = bool(state_path(session_id))
    if known:
        drop_markers(session_id, (n,))                       # this part counts only if this run succeeds
    replaced: set[str] = set()
    if n in PARTS:
        version, values, source = load(PARTS[n])
        head = f"AGE CONTEXT part {n}/{DYNAMIC} — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
        out = fit([("head", head, head)] + [(k, f"----- {k} -----\n{values[k].rstrip()}",
                                             f"----- {k} -----\nrun: get {k}  (too large to inject here)") for k in PARTS[n]],
                  replaced=replaced)
        if known:
            write_marker(session_id, n, version["release"], not replaced.intersection(PARTS[n]))
        return out
    if data.get("source") in ("startup", "resume", "clear", "compact"):
        if known:
            touch_session(session_id)
        prune_state(session_id if known else "")
    state = read_state(session_id)
    role = valid_role(state)
    keys = ["conventions", "registry:modules", "registry:systems"] + ([f"card:{role}"] if role else [])
    version, values, source = load(keys)
    head = f"AGE CONTEXT part {DYNAMIC}/{DYNAMIC} — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
    tool = tool_command()
    if role:
        role_line = (f"ROLE: {role} (designated by the Owner). It holds for the life of this session; do not ask again, "
                     "change it or infer one from the model.")
    elif state.get("role"):                                       # a role of governance 1.x, or one without a valid designation
        role_line = (f"ROLE NOT SET: this session holds the role {state['role']}, which is not valid in this governance, and it "
                     "cannot be designated again. Every tool is denied; the Owner opens a new session.")
    else:
        role_line = ("ROLE NOT SET: every tool is denied until the System Owner sends a message that contains only "
                     "`ROLE: PA` or `ROLE: PM`. Never choose or infer a role. After that message, run exactly the "
                     "command the hook prints.")
    line, module, checkout = reality(data, values, role)
    records = module_records(values["registry:modules"])
    conventions = f"----- conventions -----\n{values['conventions'].rstrip()}"
    blocks = [("head", head, head), ("role", role_line, role_line), ("reality", line, line),
              ("conventions", conventions, "run: get conventions")]
    if role:
        blocks.append(("card", f"----- card:{role} -----\n{values[f'card:{role}'].rstrip()}", f"run: get card:{role}"))
    blocks.append(("catchup", catchup_block(checkout), f"CATCHUP: read {checkout / 'catchup.md'}"))
    if module and module in records:
        record = records[module]
        blocks += [("module", f"----- module {module} (registry:modules, released) -----\n{record}", f"MODULE {module}: record too large to inject; run: get registry:modules"),
                   ("deps", f"DEPENDENCIES of {module}: {dependencies(record) or 'none'} (their records: `{tool} get registry:modules`)", "")]
    guide = (f"RETRIEVAL (on demand; do not reload what is above):\n- `{tool} get registry:systems registry:modules registry:roles card:<ROLE>`\n"
             "- records: Local Records in records/ beside catchup.md (Level 5)\n"
             "- A new installed release is announced by an \"AGE UPDATE\" message that includes the changed text.")
    if known:
        write_state(session_id, {**state, "session_id": session_id, "role": role or state.get("role"), "source": data.get("source") or "prompt",
                                 "version": version, "module": module, "workspace": checkout.name,
                                 "modules": {i: sha(r) for i, r in records.items()},
                                 "claude_md": remember_claude_md(session_id), "recorded_at": utc_now()})
    if module == "AGE":
        note = unreleased_note(checkout, version)
        blocks.append(("unreleased", note, "UNRELEASED: too long to list"))
    out = fit(blocks + [("guide", guide, f"RETRIEVAL: `{tool} get <key>`")], replaced=replaced)
    if known:
        mandatory = ["conventions"] + (["card"] if role else [])
        write_marker(session_id, DYNAMIC, version["release"], not replaced.intersection(mandatory))
    return out


def claude_md_notice(session_id: str) -> str:
    """The project CLAUDE.md differs from the copy kept at session start: say so once, then keep the new copy."""
    state, src = read_state(session_id), claude_md_path()
    copy = STATE / f"{session_id}.CLAUDE.md"
    if not src or "claude_md" not in state:                       # no session start was recorded: nothing to compare
        return ""
    old = copy.read_bytes() if state["claude_md"] and copy.is_file() else b""
    new = src.read_bytes() if src.is_file() else b""
    if new == old:
        return ""
    old_t, new_t = old.decode("utf-8", "replace"), new.decode("utf-8", "replace")
    head = "PROJECT CLAUDE.md CHANGED since your session loaded it; the diff below replaces the earlier text."
    diff = "".join(difflib.unified_diff(old_t.splitlines(True), new_t.splitlines(True), "CLAUDE.md (loaded)", "CLAUDE.md (now)")) \
        if len(old) + len(new) <= DIFF_MAX_FILE else ""
    if diff and len(diff) <= DIFF_LIMIT:
        out = f"{head}\n{diff.rstrip()}"
    else:
        heads = lambda t: {x for x in t.splitlines() if x.startswith("#")}      # noqa: E731
        changed = sorted(heads(old_t) ^ heads(new_t))
        out = (f"PROJECT CLAUDE.md CHANGED since your session loaded it (diff too long to inject). Headings added or removed: "
               f"{changed or 'none, the changes are inside sections'}. Re-read CLAUDE.md before relying on it.")
    if src.is_file():
        copy.write_bytes(new)
    else:
        copy.unlink(missing_ok=True)
    write_state(session_id, {**read_state(session_id), "claude_md": src.is_file()})
    return out


def module_updates(old: dict[str, str], text: str, module: str | None) -> tuple[list[tuple[str, str, str]], dict[str, str]]:
    """Blocks about module records that differ from the digests kept at session start, and the new digests."""
    records = module_records(text)
    now = {i: sha(r) for i, r in records.items()}
    added, removed = [i for i in now if i not in old], [i for i in old if i not in now]
    modified = [i for i in now if i in old and old[i] != now[i]]
    mine = ({module, *dependencies(records.get(module, ""))}) if module else set()
    summary = f"Module records changed in registry:modules: modified {modified}, added {added}, removed {removed}."
    if module in removed:
        summary += f" WARNING: the record of your module {module} was removed."
    blocks = [("modules", summary, summary)]
    blocks += [(i, f"----- module {i} (new{', yours' if i == module else ', a dependency of ' + str(module)}) -----\n{records[i]}",
                f"run: get registry:modules  (record {i} too large to inject here)") for i in modified + added if i in mine]
    return blocks, now


def release_update(session_id: str, limit: int = HOOK_LIMIT) -> str:
    """If the installed release changed since this session loaded it, the changed text that concerns it. The load stays complete
    only if the earlier load was complete and every changed mandatory key is injected here in full."""
    state = read_state(session_id)
    old = state.get("version")
    if not old:                                       # nothing was loaded for this session
        return ""
    release = installed_release()
    if state.get("update_warned"):                    # the check works again
        state = {k: v for k, v in state.items() if k != "update_warned"}
        write_state(session_id, state)
    if release == old.get("release"):
        return ""
    was_complete = load_complete(session_id, old.get("release"))
    drop = not was_complete
    version, docs = released()
    role = valid_role(state)
    mandatory = MANDATORY + ["conventions"] + ([f"card:{role}"] if role else [])
    changed = [k for k in {**old["keys"], **version["keys"]} if old["keys"].get(k) != version["keys"].get(k)]
    texts = [k for k in changed if k in mandatory and k in docs]
    by_record = "registry:modules" in changed and bool(state.get("modules"))
    others = [k for k in changed if k not in texts and not (by_record and k == "registry:modules")]
    head = (f"AGE UPDATE: installed release {old['commit'][:7]} → {version['commit'][:7]} (framework {version['framework_version']}); "
            f"changed keys: {changed or 'none'}. Your role stays {role or 'NOT SET'}. The text below replaces what you loaded earlier.")
    incomplete = ("\nLOAD INCOMPLETE: the governance of this session is not loaded in full; tools are denied. Tell the Owner "
                  "to type /compact or to open a new session.")
    blocks = [(k, f"----- {k} (new) -----\n{docs[k].rstrip()}", f"run: get {k}  (too large to inject here)") for k in texts]
    fresh = {}
    if by_record:
        more, fresh = module_updates(state["modules"], docs["registry:modules"], state.get("module"))
        blocks += more
    if others:
        tail = f"Changed but not injected (read when needed with `get`): {others}"
        blocks.append(("tail", tail, tail))
    replaced: set[str] = set()
    body = fit(blocks, limit - len(head) - len(incomplete) - 2, replaced)
    drop = drop or bool(replaced.intersection(texts))
    if drop:
        drop_markers(session_id)
    else:
        now = time.time()
        for n in ALL_PARTS:
            write_marker(session_id, n, version["release"], True, now)
    write_state(session_id, {**state, "version": version, **({"modules": fresh} if by_record else {})})
    return head + (incomplete if drop else "") + (f"\n\n{body}" if body else "")


def designate(data: dict) -> str:
    """The Owner designates a role with a prompt that is exactly `ROLE: PA|PM`; a role of governance 1.x is refused."""
    session_id, prompt = data.get("session_id", ""), data.get("prompt")
    role = DESIGNATIONS.get(prompt.strip()) if isinstance(prompt, str) else None
    if not role:
        if isinstance(prompt, str) and prompt.strip() in [f"ROLE: {r}" for r in LEGACY_ROLES]:
            return ("AGE: designation refused: the roles SA, MA and IE belong to governance 1.x; this governance knows "
                    "only `ROLE: PA` and `ROLE: PM`, designated in a new session.")
        return ""
    if not state_path(session_id):
        return "AGE: designation refused: no usable session id."
    if nested_claude():
        return "AGE: designation refused: this Claude process runs under another Claude process."
    current = read_state(session_id).get("role")                 # any role, a role of governance 1.x included
    if current:
        return f"AGE: designation refused: this session already has the role {current}; to change the role, open a new session."
    write_atomic(STATE / f"{session_id}.designation", json.dumps({"role": role, "at": time.time()}).encode("utf-8"))
    return (f"AGE: the Owner designated the role {role} for this session. Run exactly this command with the Bash tool and nothing else:\n"
            f"{role_command(session_id, role)}")


def hook_update(data: dict) -> str:
    """UserPromptSubmit: role designation, the CLAUDE.md notice and the release update. A failing CLAUDE.md check stays
    silent; a failing release check says so once, because the AI can then no longer tell whether what it loaded is valid."""
    session_id = data.get("session_id", "")
    out = []
    if state_path(session_id):
        touch_session(session_id)
    try:
        out.append(designate(data))
    except Exception as exc:  # noqa: BLE001
        out.append(f"AGE: designation failed ({type(exc).__name__}: {str(exc)[:80]}).")
    try:
        out.append(claude_md_notice(session_id))
    except Exception:  # noqa: BLE001
        pass
    try:                                              # one hook output: the update gets what is left of the limit
        out.append(release_update(session_id, HOOK_LIMIT - sum(len(x) + 2 for x in out if x)))
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        state = read_state(session_id)
        if state.get("version") and not state.get("update_warned"):
            write_state(session_id, {**state, "update_warned": True})
            out.append(f"AGE WARNING: the check of the installed release failed ({type(exc).__name__}: {str(exc)[:80]}); "
                       "tools are denied until the installed governance can be read and verified. Not repeated until a check succeeds.")
    return "\n\n".join(x for x in out if x)


def fallback_due(n: int, data: dict) -> bool:
    """UserPromptSubmit fallback for a session whose SessionStart hooks never ran (e.g. the VS Code panel process was
    started before the hooks were installed). True once per part and session; never when SessionStart ran."""
    session_id = data.get("session_id", "")
    if not state_path(session_id) or read_state(session_id).get("source") in ("startup", "resume", "clear", "compact"):
        return False
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.close(os.open(STATE / f"{session_id}.part{n}", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))   # atomic claim
    except FileExistsError:
        return False
    return True


def gate(data: dict) -> str | None:
    """PreToolUse: None to allow, else why the tool is denied."""
    session_id = data.get("session_id", "")
    release = installed_release()
    path = state_path(session_id)
    if not path:
        return "no usable session id"
    state = read_json(path)
    if state is None:
        return "the session state is unreadable; open a new session"
    if not load_complete(session_id, release):
        old = state.get("version") or {}
        if old.get("release") and old["release"] != release:
            new = install_record(BASE).get("source_commit", "")
            return f"governance changed {old.get('commit', '')[:7]}→{new[:7]}; stop and tell the Owner; the next message reloads"
        return "governance is not completely loaded from the installed release; tell the Owner to type /compact or open a new session"
    if valid_role(state):
        return None
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if data.get("tool_name") == "Bash" and command in [role_command(session_id, r) for r in ROLES]:
        return None
    if state.get("role"):
        return (f"this session holds the role {state['role']}, which is not valid in this governance, and cannot be designated "
                "again. Do no work: tell the Owner to open a new session")
    return ("no confirmed role. Do no work: ask the Owner to send a message containing only `ROLE: PA` or "
            "`ROLE: PM`, then run exactly the command the hook prints, with the Bash tool")


def read_stdin() -> str:
    return sys.stdin.buffer.read().decode("utf-8")


def run_gate() -> int:
    """Exit 2 denies. A watchdog exits 2 if the check does not finish; every failure exits 2."""
    watchdog = threading.Timer(GATE_SECONDS, os._exit, (2,))
    watchdog.daemon = True
    watchdog.start()
    try:
        reason = gate(json.loads(read_stdin()))
    except BaseException as exc:  # noqa: BLE001  (any failure denies)
        reason = f"the check failed ({type(exc).__name__}: {str(exc)[:120]})"
    if reason is None:
        watchdog.cancel()
        return 0
    try:
        print(f"AGE GATE: {reason}.", file=sys.stderr, flush=True)
    finally:
        watchdog.cancel()
    return 2


def hook(args: argparse.Namespace) -> int:
    """--gate exits 2 to deny. Every other hook exits 0 and prints one line on error."""
    if args.gate:
        return run_gate()
    try:
        data = json.loads(read_stdin()) if not sys.stdin.isatty() else {}
    except ValueError:
        data = {}
    try:
        if args.update:
            out = hook_update(data)
        else:
            out = hook_part(args.part, data) if not args.fallback or fallback_due(args.part, data) else ""
        if out:
            print(out)
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        if not args.update:                      # hook_update reports its own failures
            print(f"AGE GOVERNANCE NOT LOADED: {type(exc).__name__}: {str(exc)[:300]}")
    return 0


def role_cmd(role: str, session_id: str) -> int:
    def refuse(why: str) -> int:
        print(f"role refused: {why}", file=sys.stderr)
        return 1

    if not state_path(session_id):
        return refuse("no usable session id")
    state = read_json(state_path(session_id))
    if state is None:
        return refuse("the session state is unreadable; open a new session")
    if state.get("role"):                                        # any role, a role of governance 1.x included
        return refuse(f"this session already has the role {state['role']}; open a new session to change roles")
    designation = read_json(STATE / f"{session_id}.designation") or {}
    if not designation.get("at"):
        return refuse("the Owner has not designated a role for this session (a message containing only `ROLE: <PA|PM>`)")
    if designation.get("role") != role:
        return refuse(f"the Owner designated {designation.get('role')}, not {role}")
    if not load_complete(session_id, installed_release()):
        return refuse("governance is not completely loaded from the installed release; type /compact or open a new session")
    version, values, _ = load([f"card:{role}"])              # read before recording: no role without its card
    confirmed = time.time()
    entry = {"session_id": session_id, "role": role, "designated_at": designation["at"], "confirmed_at": confirmed,
             "hostname": socket.gethostname(), "workspace": state.get("workspace"), "module": state.get("module"),
             "source_commit": version["commit"], "manifest_sha256": version["release"]}
    with open(STATE / ROLE_LOG, "a", encoding="utf-8", newline="\n") as fh:       # no role without its evidence line
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    write_state(session_id, {**state, "session_id": session_id, "role": role, "designated_at": designation["at"],
                             "confirmed_at": confirmed})
    print(f"role {role} confirmed for this session\n\n----- card:{role} -----\n{values[f'card:{role}'].rstrip()}")
    return 0


# ---- build, install, verify, rollback, uninstall -----------------------------------------------------------

def build(commit: str, out: Path | None) -> int:
    repo = HERE.parent
    full = git_bytes(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").decode().strip()
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "repo"
        git_bytes(repo, "clone", "-q", "--no-local", "--no-checkout", str(repo), str(clone))
        git_bytes(clone, "-c", "core.autocrlf=false", "checkout", "-q", "--detach", full)
        check = subprocess.run([sys.executable, "-I", str(clone / "tools" / "age_check.py"), str(clone)],
                               capture_output=True, text=True)
        if check.returncode != 0:
            print(check.stdout + check.stderr, file=sys.stderr)
            raise Refused(f"the validator failed on a clean clone of {full}")
        content = {name: git_bytes(clone, "cat-file", "blob", f"{full}:{src}") for name, src in PACKAGE.items()}
    text = content["VERSION"].decode("utf-8")
    framework = re.search(r'(?m)^version:\s*"([^"]+)"', text).group(1)
    manifest = {"schema": MANIFEST_SCHEMA, "framework": framework,
                "source_sha256": re.search(r"(?m)^source_sha256:\s*([0-9a-f]{64})", text).group(1),
                "source_commit": full, "files": {name: [PACKAGE[name], sha(data)] for name, data in content.items()}}
    raw = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:               # stored, fixed order and time: same commit, same bytes
        for name, data in sorted({**content, MANIFEST: raw}.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, 0o100644 << 16
            archive.writestr(info, data)
    target = (out or repo / "dist") / f"sen05_age-{framework}-{full[:7]}.zip"
    write_atomic(target, buffer.getvalue(), 0o644)
    print(f"built {target}\nsource_commit:   {full}\nmanifest_sha256: {sha(raw)}\nzip_sha256:      {sha(buffer.getvalue())}")
    return 0


def read_package(path: Path, zip_sha: str, manifest_sha: str, commit: str) -> dict[str, bytes]:
    """{member: bytes} of the approved zip, after every check; else Refused."""
    data = path.read_bytes()
    if sha(data) != zip_sha:
        raise Refused(f"zip SHA-256 is {sha(data)}, not the value given")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or set(names) != {*PACKAGE, MANIFEST}:
            raise Refused("the zip members are not exactly the package whitelist")
        members = {n: archive.read(n) for n in names}
    if sha(members[MANIFEST]) != manifest_sha:
        raise Refused(f"manifest SHA-256 is {sha(members[MANIFEST])}, not the value given")
    manifest = json.loads(members[MANIFEST])
    if manifest.get("source_commit") != commit:
        raise Refused(f"source_commit of the manifest is {manifest.get('source_commit')}, not the value given")
    if manifest.get("schema") != MANIFEST_SCHEMA or set(manifest["files"]) != set(PACKAGE):
        raise Refused("unexpected manifest schema or file list")
    wrong = [n for n, (_, want) in manifest["files"].items() if sha(members[n]) != want]
    if wrong:
        raise Refused(f"members differ from the manifest: {wrong}")
    return members


def default_base(platform: str) -> Path:
    if platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise Refused("LOCALAPPDATA is not set")
        return Path(local) / "sen05_age"
    return Path.home() / ".local" / "share" / "sen05_age"


def user_settings() -> Path:
    return Path.home() / ".claude" / "settings.json"


def age_entries(base: str | Path, python: str, platform: str,
                timeout: str = "/usr/bin/timeout") -> list[tuple[str, str, list[dict]]]:
    """(event, matcher, hooks) that `install` puts into the user settings. `timeout` is used on Linux only."""
    if platform not in ("linux", "win32"):
        raise Refused(f"platform {platform} is not supported")
    python, age = posix(python), f"{posix(base)}/current/age.py"
    if any(c in python + age for c in '"$`%\n'):
        raise Refused("the interpreter or install path holds a character that cannot be quoted in a hook command")
    run = f'"{python}" -I "{age}" hook'
    limit = posix(timeout) if platform == "linux" else f'"{GIT_TIMEOUT_EXE}"'
    gate_command = f"{limit} {GATE_SECONDS} {run} --gate || exit 2"

    def h(command: str, seconds: int) -> dict:
        return {"type": "command", "command": command, "timeout": seconds}

    return [("SessionStart", "startup|clear|compact", [h(f"{run} --part {n}", 20) for n in ALL_PARTS]),
            ("UserPromptSubmit", "", [h(f"{run} --part {n} --fallback", 20) for n in ALL_PARTS]
             + [h(f"{run} --update", 5)]),
            ("PreToolUse", "*", [h(gate_command, 30)])]


def is_package_hook(hook_: dict, base: Path) -> bool:
    return f"{posix(base)}/current/age.py" in posix(str(hook_.get("command", "")))


def is_legacy_hook(hook_: dict) -> bool:
    return "tools/age_redis.py" in posix(str(hook_.get("command", "")))


def hooks_of(settings: dict, pred) -> list[tuple[str, str, dict]]:
    return [(event, group.get("matcher", ""), h) for event, groups in (settings.get("hooks") or {}).items()
            for group in groups or [] for h in group.get("hooks") or [] if pred(h)]


def without_hooks(settings: dict, pred) -> dict:
    """`settings` without the hooks `pred` selects; groups and events emptied by that are removed."""
    hooks = {}
    removed = False
    for event, groups in (settings.get("hooks") or {}).items():
        kept = []
        for group in groups or []:
            rest = [h for h in group.get("hooks") or [] if not pred(h)]
            removed = removed or len(rest) != len(group.get("hooks") or [])
            if rest or not group.get("hooks"):
                kept.append({**group, "hooks": rest} if "hooks" in group else group)
        if kept or not groups:
            hooks[event] = kept
    if not removed:
        return settings
    out = {**settings, "hooks": hooks}
    if not hooks:
        del out["hooks"]
    return out


def read_settings(path: Path) -> dict:
    settings = read_json(path)
    hooks = settings.get("hooks") if settings is not None else None
    ok = settings is not None and (hooks is None or isinstance(hooks, dict) and all(
        groups is None or isinstance(groups, list) and all(
            isinstance(g, dict) and all(isinstance(h, dict) for h in g.get("hooks") or []) for g in groups)
        for groups in hooks.values()))
    if not ok:
        raise Refused(f"{path} is not a JSON object with a readable hooks section")
    return settings


def settings_bytes(settings: dict) -> bytes:
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def backup_settings(path: Path) -> Path:
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(f"{path.name}.age-bak-{stamp}")
    shutil.copy2(path.resolve(), backup)
    return backup


def write_settings(path: Path, data: bytes) -> None:
    target = path.resolve()
    write_atomic(target, data, target.stat().st_mode & 0o777 if target.exists() else 0o600)


def expected_entries(base: Path, record: dict) -> list[str]:
    entries = age_entries(base, record["interpreter"], record["platform"], record.get("timeout") or "")
    return sorted(json.dumps((e, m, h), sort_keys=True) for e, m, hooks in entries for h in hooks)


def release_ok(directory: Path, digest: str) -> bool:
    try:
        verify_release(directory, digest)
        return True
    except (Refused, OSError, ValueError, KeyError, TypeError):
        return False


def install(zip_path: str, zip_sha: str, manifest_sha: str, commit: str, platform: str = sys.platform,
            python: str | None = None) -> int:
    # every check first: nothing is written when one fails
    if sys.version_info < (3, 9):
        raise Refused("Python 3.9 or newer is needed")
    members = read_package(Path(zip_path), zip_sha, manifest_sha, commit)
    if Path(__file__).read_bytes() != members["age.py"]:
        raise Refused("the running age.py differs from age.py of the zip: unzip the approved zip and run its installer")
    path = user_settings()
    settings = read_settings(path)
    base = default_base(platform)
    python = python or sys.executable
    timeout = None
    if platform == "linux":
        timeout = shutil.which("timeout")
        if not timeout or not os.path.isabs(timeout):
            raise Refused("coreutils `timeout` was not found")
    elif platform == "win32" and sys.platform == "win32" and not Path(GIT_TIMEOUT_EXE).is_file():
        raise Refused(f"{GIT_TIMEOUT_EXE} does not exist")
    entries = age_entries(base, python, platform, timeout or "")
    old = read_json(base / "install.json")
    if old is None:
        raise Refused(f"{base / 'install.json'} is unreadable")
    triple = {"source_commit": commit, "manifest_sha256": manifest_sha, "zip_sha256": zip_sha}
    framework = json.loads(members[MANIFEST])["framework"]
    record = {**triple, "schema": "age.install/1", "framework": framework, "interpreter": posix(python),
              "platform": platform, "timeout": timeout}
    same_release = all(old.get(k) == v for k, v in triple.items()) and release_ok(base / "current", manifest_sha)
    package = lambda h: is_package_hook(h, base)                                                   # noqa: E731
    wanted = sorted(json.dumps((e, m, h), sort_keys=True) for e, m, hooks in entries for h in hooks)
    have = sorted(json.dumps(x, sort_keys=True) for x in hooks_of(settings, lambda h: package(h) or is_legacy_hook(h)))
    if same_release and have == wanted and all(old.get(k) == record[k] for k in record):
        print(f"already installed in {base}; nothing changed")
        return 0

    if not same_release:
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=base))
        try:
            for name, data in members.items():
                (staging / name).parent.mkdir(parents=True, exist_ok=True)
                (staging / name).write_bytes(data)
            verify_release(staging, manifest_sha)
            if (base / "current").exists() and old.get("manifest_sha256") == manifest_sha:
                shutil.rmtree(base / "current")                 # repair of the same release: keep `previous`
            elif (base / "current").exists():
                shutil.rmtree(base / "previous", ignore_errors=True)
                os.replace(base / "current", base / "previous")
                record["previous"] = {k: old.get(k) for k in (*triple, "framework")}
            os.replace(staging, base / "current")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    (base / "state").mkdir(parents=True, exist_ok=True, mode=0o700)
    record.setdefault("previous", old.get("previous"))

    merged = without_hooks(settings, lambda h: package(h) or is_legacy_hook(h))
    hooks = dict(merged.get("hooks") or {})
    for event, matcher, items in entries:
        hooks[event] = [*(hooks.get(event) or []), {**({"matcher": matcher} if matcher else {}), "hooks": items}]
    new = settings_bytes({**merged, "hooks": hooks})
    before = path.read_bytes() if path.is_file() else None
    backup = None
    if before is not None and have != wanted:
        backup = backup_settings(path)
    record.update({"installed_at": utc_now(), "settings_backup": str(backup) if backup else old.get("settings_backup"),
                   "pre_install_backup": old.get("pre_install_backup") if old else (str(backup) if backup else None),
                   "pre_install_absent": old.get("pre_install_absent") if old else before is None,
                   "first_transition_backup": old.get("first_transition_backup")
                   or (str(backup) if backup and hooks_of(settings, is_legacy_hook) else None)})
    # the record is written before the hooks that need it
    write_atomic(base / "install.json", (json.dumps(record, indent=1) + "\n").encode("utf-8"))
    if have != wanted:
        write_settings(path, new)
    print(f"installed {framework} ({commit[:7]}) into {base}")
    if backup:
        print(f"settings backup: {backup}")
    print(f"sha256 of {path}: before {sha(before) if before is not None else 'no file'}, after {sha(path.read_bytes())}")
    return 0


def verify(repo: str | None, platform: str = sys.platform) -> int:
    base = default_base(platform)
    problems = []
    record = read_json(base / "install.json")
    if not record:
        print(f"not installed: no readable install record in {base}")
        return 1
    manifest = {}
    try:
        manifest = verify_release(base / "current", record["manifest_sha256"])
        if manifest["source_commit"] != record["source_commit"]:
            problems.append("source_commit of the manifest differs from the install record")
    except (Refused, OSError, ValueError, KeyError) as exc:
        problems.append(f"release: {exc}")
    settings = read_json(user_settings())
    if settings is None:
        problems.append(f"{user_settings()} is not a JSON object")
    else:
        have = sorted(json.dumps(x, sort_keys=True)
                      for x in hooks_of(settings, lambda h: is_package_hook(h, base) or is_legacy_hook(h)))
        if have != expected_entries(base, record):
            problems.append("AGE hooks in the user settings are missing or differ from the installed ones")
        if settings.get("disableAllHooks"):
            problems.append("user settings set disableAllHooks: no AGE hook runs and there is no gate")
    for label, program in [("interpreter", record.get("interpreter")), ("timeout", record.get("timeout"))]:
        if (program or label == "interpreter") and not (program and os.path.isfile(program) and os.access(program, os.X_OK)):
            problems.append(f"{label} not usable: {program}")
    if repo:
        for name, (src, digest) in sorted((manifest.get("files") or {}).items()):
            run = git_run(Path(repo), "cat-file", "blob", f"refs/heads/released:{src}")
            if run is None or run.returncode != 0:
                problems.append(f"released has no {src}")
            elif sha(run.stdout) != digest:
                problems.append(f"released differs from the installed release: {src}")
        if not manifest:
            problems.append("no installed manifest to compare with released")
    print(f"installed in {base}: framework {record.get('framework')}, source_commit {record.get('source_commit')}\n"
          f"manifest_sha256 {record.get('manifest_sha256')}\nzip_sha256      {record.get('zip_sha256')}")
    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("OK" + (f": released of {repo} equals the installed release" if repo else ""))
    return 1 if problems else 0


def rollback(platform: str = sys.platform) -> int:
    base = default_base(platform)
    record = install_record(base)
    previous = record.get("previous")
    if not previous or not (base / "previous").is_dir():
        print("no previous release: nothing changed. The first switch is undone by `uninstall`, then restoring the "
              f"settings of before it ({record.get('first_transition_backup') or record.get('pre_install_backup') or 'no backup: the file did not exist'}); "
              "before the OG8 acceptance run `tools/age_deploy.sh rollback`.")
        return 1
    verify_release(base / "previous", previous["manifest_sha256"])
    holding = base / ".swap"
    shutil.rmtree(holding, ignore_errors=True)
    os.replace(base / "current", holding)
    os.replace(base / "previous", base / "current")
    os.replace(holding, base / "previous")
    new = {**record, **previous, "previous": {k: record.get(k) for k in previous}, "installed_at": utc_now()}
    write_atomic(base / "install.json", (json.dumps(new, indent=1) + "\n").encode("utf-8"))
    print(f"rolled back to {previous['source_commit']} (manifest {previous['manifest_sha256']})")
    return 0


def uninstall(platform: str = sys.platform) -> int:
    base = default_base(platform)
    record = read_json(base / "install.json") or {}
    path = user_settings()
    settings = read_settings(path)
    package = lambda h: is_package_hook(h, base)                                                   # noqa: E731
    stripped = without_hooks(settings, package)

    def values(s: dict) -> dict:
        return {k: v for k, v in s.items() if not (k == "hooks" and not v)}

    if hooks_of(settings, package):
        saved = backup_settings(path)
        print(f"settings backup: {saved}")
        original = Path(record["pre_install_backup"]) if record.get("pre_install_backup") else None
        before = read_json(original) if original and original.is_file() else None
        if before is not None and values(before) == values(stripped):
            write_settings(path, original.read_bytes())
            print(f"restored the pre-install bytes of {path}")
        elif record.get("pre_install_absent") and not values(stripped):
            path.unlink()
            print(f"removed {path} (it did not exist before the install)")
        else:
            write_settings(path, settings_bytes(stripped))
            print(f"removed the AGE hooks from {path}")
    else:
        print(f"no AGE hooks in {path}")
    for name in ("current", "previous"):
        shutil.rmtree(base / name, ignore_errors=True)
    (base / "install.json").unlink(missing_ok=True)
    print(f"uninstalled; session state and role log kept in {base / 'state'}")
    return 0


def export_evidence(source: str, out: str) -> int:
    """One-time (C1): role evidence of the legacy state directory as metadata only, one JSON line per session."""
    directory = Path(source)
    if not directory.is_dir():
        raise Refused(f"{directory} is not a directory")
    sessions: dict[str, dict] = {}
    totals: dict[str, int] = {}
    for path in sorted(directory.iterdir()):
        m = re.fullmatch(r"(.+?)\.(json|designation|CLAUDE\.md|load|part[1-4])", path.name)
        sid, kind = (m.group(1), re.sub(r"part\d", "part", m.group(2))) if m else (None, "other")
        count = sum(1 for p in path.iterdir()) if path.is_dir() else 1
        totals[kind] = totals.get(kind, 0) + count
        if sid:
            entry = sessions.setdefault(sid, {"session_id": sid, "files": {}})
            entry["files"][kind] = entry["files"].get(kind, 0) + count
    for sid, entry in sessions.items():
        state = read_json(directory / f"{sid}.json") or {}
        version = state.get("version") or {}
        designation = read_json(directory / f"{sid}.designation") or {}
        entry.update({"role": state.get("role"), "designated_at": state.get("designated_at"),
                      "confirmed_at": state.get("confirmed_at"), "load_source": state.get("source"),
                      "framework": version.get("framework_version"), "loaded_commit": version.get("commit"),
                      "module": state.get("module"), "recorded_at": state.get("recorded_at"),
                      "designation": {"role": designation.get("role"), "at": designation.get("at")} if designation else None})
    lines = [json.dumps(sessions[s], sort_keys=True) for s in sorted(sessions)]
    lines.append(json.dumps({"summary": {"sessions": len(sessions), "files": totals}}, sort_keys=True))
    write_atomic(Path(out).resolve(), ("\n".join(lines) + "\n").encode("utf-8"), 0o644)
    print(f"exported {len(sessions)} sessions to {out}; files by type: {totals}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("get").add_argument("keys", nargs="+")
    role = sub.add_parser("role")
    role.add_argument("role", choices=ROLES)
    role.add_argument("session_id")
    hk = sub.add_parser("hook")
    group = hk.add_mutually_exclusive_group(required=True)
    group.add_argument("--part", type=int, choices=list(ALL_PARTS))
    group.add_argument("--update", action="store_true")
    group.add_argument("--gate", action="store_true", help="PreToolUse: deny unless governance and role are in order")
    hk.add_argument("--fallback", action="store_true", help="with --part: load only if SessionStart did not run")
    bd = sub.add_parser("build")
    bd.add_argument("--commit", required=True)
    bd.add_argument("--out", type=Path)
    ins = sub.add_parser("install")
    for name in ("zip", "zip_sha256", "manifest_sha256", "source_commit"):
        ins.add_argument(name)
    sub.add_parser("verify").add_argument("--repo")
    sub.add_parser("rollback")
    sub.add_parser("uninstall")
    ex = sub.add_parser("export-evidence")
    ex.add_argument("state_dir")
    ex.add_argument("out")
    args = parser.parse_args(argv)
    try:
        return {"get": lambda: get(args.keys), "role": lambda: role_cmd(args.role, args.session_id),
                "hook": lambda: hook(args), "build": lambda: build(args.commit, args.out),
                "install": lambda: install(args.zip, args.zip_sha256, args.manifest_sha256, args.source_commit),
                "verify": lambda: verify(args.repo), "rollback": rollback, "uninstall": uninstall,
                "export-evidence": lambda: export_evidence(args.state_dir, args.out)}[args.cmd]()
    except Refused as exc:
        print(f"AGE {args.cmd} refused: {exc}", file=sys.stderr)
        return 1
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        print(f"AGE {args.cmd} failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
