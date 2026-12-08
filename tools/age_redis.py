#!/usr/bin/env python3
"""AGE tool: session governance from the git branch `released`, Claude Code hooks, and the pilot Redis mirror.
Python stdlib + git (redis-cli only for publish and check).

Sessions read governance only from refs/heads/released of this repository (`git show`); no session path uses
Redis or the network. Redis (127.0.0.1:6381) is a pilot mirror written by `publish` and compared by `check`.
Credentials are read from ~/.config/sen05_age/{writer,reader}.pass and passed to redis-cli through the
environment variable REDISCLI_AUTH, never as an argument.

Usage:
  python3 -I tools/age_redis.py publish | check             # Redis mirror; check exit 0 = Redis equals `released`
  python3 -I tools/age_redis.py context --role IE --task TASK-20261207-002 [--module WE] [--doc registry:systems]
  python3 -I tools/age_redis.py get registry:systems card:IE         # only the keys asked for
  python3 -I tools/age_redis.py role SA                      # confirm the role the Owner designated (AGE_SESSION_ID)
  python3 -I tools/age_redis.py hook --part N [--module ID] [--fallback] | --update | --gate   [--global]
  python3 -I tools/age_redis.py install [--check]            # Linux: write the AGE hooks into ~/.claude/settings.json
Environment: AGE_REDIS_PORT (default 6381) points publish/check at a test instance; AGE_TASK as in the design notes.
"""
from __future__ import annotations

import argparse
import datetime
import difflib
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONF = Path.home() / ".config" / "sen05_age"
PREFIX = "sen05:age:"
MAX_VALUE = 100 * 1024
LEVELS = {"constitution": "L1_constitution", "domain": "L2_domain", "system": "L3_system",
          "roles": "L4_roles", "protocol": "L5_protocol"}
DOCS = {k: f"governance/levels/{v}.md" for k, v in LEVELS.items()}          # level bodies (front matter removed)
DOCS.update({f"registry:{n}": f"registry/{n}.yaml" for n in ("systems", "modules", "roles")})
DOCS.update({f"card:{r}": f"roles/cards/{r}.md" for r in ("SA", "MA", "IE")})
DOCS["conventions"] = "roles/conventions.md"
OPTIONAL = {"conventions"}          # may be absent from an older `released` (the tool can be newer than the release)
MANDATORY = list(LEVELS)                                                      # plus the role card
ROLES = ("SA", "MA", "IE")
STATE = Path.home() / ".local" / "state" / "sen05_age" / "sessions"
HOOK_LIMIT = 9500          # Claude Code keeps at most 10,000 characters of one hook output
TASK_LIMIT = 4000
DIFF_LIMIT = 6000          # characters of a CLAUDE.md diff injected; longer: changed headings only
DIFF_MAX_FILE = 100_000    # bigger files are not diffed line by line
PARTS = {1: ["constitution", "domain"], 2: ["system"], 3: ["roles", "protocol"]}
LOAD_SPREAD = 120          # seconds between the oldest and newest of the four part markers of one load
DESIGNATIONS = {f"ROLE: {r}": r for r in ROLES}
NOW_LABELS = ("Updated", "Scope", "Branch", "State", "Done", "Approved", "Pending", "Next")
NOW_LIMIT = 1500


class Unavailable(Exception):
    """Redis cannot be used: down, refused, incomplete or not matching its own digests."""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git_env() -> dict[str, str]:
    """Environment without GIT_*: no variable may point the tool at another repository or ref store."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_OPTIONAL_LOCKS": "0"}


def git(*args: str) -> bytes:
    run = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, env=git_env())
    if run.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {run.stderr.decode().strip()}")
    return run.stdout


def released_commit() -> str:
    """The commit of the local branch refs/heads/released: that exact ref, never a tag or a remote branch."""
    ref = git("show-ref", "--verify", "--hash", "refs/heads/released").decode().strip()
    return git("rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()


def released() -> tuple[str, str, dict[str, str]]:
    """(commit, framework_version, {key: text}) read from the branch `released`, never from the working tree."""
    commit = released_commit()
    version = re.search(r'(?m)^version:\s*"([^"]+)"', git("show", f"{commit}:VERSION").decode()).group(1)
    docs = {}
    for key, path in DOCS.items():
        run = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:{path}"], capture_output=True, env=git_env())
        if run.returncode != 0 and key in OPTIONAL:
            continue
        raw = git("show", f"{commit}:{path}") if run.returncode != 0 else run.stdout
        if key in LEVELS:
            raw = raw[raw.index(b"\n---\n", 4) + 5:]
        docs[key] = raw.decode("utf-8")
    return commit, version, docs


def cli(user: str, *args: str, as_json: bool = False) -> str:
    env = dict(os.environ, REDISCLI_AUTH=(CONF / f"{user}.pass").read_text().strip())
    cmd = ["redis-cli", "-h", "127.0.0.1", "-p", os.environ.get("AGE_REDIS_PORT", "6381"), "--user", f"age-{user}", *(["--json"] if as_json else []), *args]
    run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, timeout=10)
    if run.returncode != 0:
        raise Unavailable(run.stderr.strip() or "redis-cli failed")
    return run.stdout


def read(user: str, keys: list[str]) -> tuple[dict, dict[str, str]]:
    """One MGET of version + keys; every value must match the digest listed in version."""
    try:
        values = json.loads(cli(user, "MGET", PREFIX + "version", *[PREFIX + k for k in keys], as_json=True))
        if values[0] is None:
            raise Unavailable("version key missing")
        version = json.loads(values[0])
        out = {k: v for k, v in zip(keys, values[1:]) if not (v is None and k in OPTIONAL and k not in version["keys"])}
        for key, value in out.items():
            if value is None or sha(value) != version["keys"].get(key):
                raise Unavailable(f"{key}: missing or digest mismatch")
    except (ValueError, TypeError, KeyError, IndexError, OSError, subprocess.SubprocessError) as exc:
        raise Unavailable(f"{type(exc).__name__}: {exc}") from exc
    return version, out


def load(keys: list[str]) -> tuple[dict, dict[str, str], str]:
    """(version, {key: text}, source label) from the branch `released`."""
    commit, framework, docs = released()
    version = {"framework_version": framework, "commit": commit, "keys": {k: sha(v) for k, v in docs.items()}}
    return version, {k: docs[k] for k in keys if k in docs}, f"released {commit}"


def module_records(text: str) -> dict[str, str]:
    """{module id: record text} from the text of registry/modules.yaml."""
    return {m.group(1): m.group(0).rstrip() for m in re.finditer(r"(?ms)^  - id: (\S+)\n.*?(?=^  - id: |\Z)", text)}


def dependencies(record: str) -> list[str]:
    m = re.search(r"(?m)^    dependencies: \[(.*)\]\s*$", record)
    return [d.strip() for d in m.group(1).split(",") if d.strip()] if m else []


def module_record(module: str) -> str:
    return module_records((ROOT / "registry" / "modules.yaml").read_text(encoding="utf-8")).get(module, "no record found")


def task_summary(task_id: str, skip_module: str | None = None) -> str | None:
    """Front matter, the Handoff section and the module record of a task (working tree), at most TASK_LIMIT chars."""
    files = sorted((ROOT / "records" / "tasks").glob(f"{task_id}-*.md"))
    if not files:
        return None
    rel = files[0].relative_to(ROOT)
    text = files[0].read_text(encoding="utf-8")
    front = text[:text.index("\n---\n", 4) + 5].rstrip()
    handoffs = re.findall(r"(?ms)^## Handoff\n(.*?)(?=^## |\Z)", text)
    module = re.search(r"(?m)^module:\s*(\S+)", text).group(1)
    out = (f"task {task_id} (working tree). full file: {rel}\n{front}\n\n## Handoff\n{handoffs[-1].strip() if handoffs else '(none)'}")
    if module != skip_module:                      # the released record of the session's module is injected separately
        out += f"\n\nmodule {module} (registry/modules.yaml, working tree):\n{module_record(module)}"
    if len(out) > TASK_LIMIT:
        out = out[:TASK_LIMIT - 60].rstrip() + f"\n[truncated to {TASK_LIMIT} characters; full file: {rel}]"
    return out


def publish() -> int:
    commit, framework, docs = released()
    with tempfile.TemporaryDirectory() as tmp:                      # the validator needs a repository with .git
        clone = Path(tmp) / "repo"
        subprocess.run(["git", "clone", "-q", "--branch", "released", str(ROOT), str(clone)], check=True)
        check = subprocess.run([sys.executable, "-I", str(clone / "tools" / "age_check.py"), str(clone)],
                               capture_output=True, text=True)
    if check.returncode != 0:
        print(check.stdout + check.stderr, file=sys.stderr)
        print("publish aborted: the validator failed on `released`", file=sys.stderr)
        return 1
    big = [k for k, v in docs.items() if len(v.encode("utf-8")) >= MAX_VALUE]
    if big:
        print(f"publish aborted: value of 100 KB or more: {big}", file=sys.stderr)
        return 1
    version = {"framework_version": framework, "commit": commit,
               "published_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "keys": {k: sha(v) for k, v in docs.items()}}
    args = [x for k, v in docs.items() for x in (PREFIX + k, v)] + [PREFIX + "version", json.dumps(version)]
    if cli("writer", "MSET", *args).strip() != "OK":
        print("publish failed: MSET did not return OK", file=sys.stderr)
        return 1
    _, back = read("writer", list(docs))
    if back != docs:
        print("publish failed: read-back differs", file=sys.stderr)
        return 1
    print(f"published {len(docs)} keys + version: framework {framework}, commit {commit}")
    return 0


def check() -> int:
    commit, _, docs = released()
    try:
        version, values = read("reader", list(docs))
    except Unavailable as exc:
        print(f"FAIL: Redis not usable: {exc}")
        return 1
    if version["commit"] != commit or set(version["keys"]) != set(docs) or values != docs:
        print(f"FAIL: Redis differs from released {commit} (Redis commit {version['commit']})")
        return 1
    print(f"OK: Redis matches released {commit}")
    return 0


def context(args: argparse.Namespace) -> int:
    keys = MANDATORY + ["conventions", f"card:{args.role}"] + [d for d in args.doc if d not in MANDATORY]
    shown = list(keys)                                   # printed in full; registry:modules only for the module's record
    if args.module and "registry:modules" not in keys:
        keys.append("registry:modules")
    bad = [d for d in args.doc if d not in DOCS]
    if bad:
        print(f"unknown --doc {bad}; valid: {sorted(DOCS)}", file=sys.stderr)
        return 2
    version, values, source = load(keys)
    parts = [f"GOVERNANCE: framework {version['framework_version']}, commit {version['commit']}",
             f"ROLE: {args.role}" + (f", TASK: {args.task}" if args.task else "")]
    parts += [f"----- {key} -----\n{values[key].rstrip()}" for key in shown if key in values]
    if args.module:
        record = module_records(values["registry:modules"]).get(args.module)
        parts.append(f"----- module {args.module} (registry:modules, released) -----\n{record}\nDEPENDENCIES of {args.module}: {dependencies(record) or 'none'}"
                     if record else f"MODULE {args.module}: no record in registry:modules (released)")
    if args.task:
        summary = task_summary(args.task, args.module)
        if summary is None:
            print(f"task file not found: {args.task}", file=sys.stderr)
            return 2
        parts.append(summary)
    body = "\n\n".join(parts)
    print(f"SOURCE {source}\nCHARS: {len(body)} (after this header)\n\n{body}")
    return 0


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


def write_marker(session_id: str, n: int, commit: str, full: bool, at: float | None = None) -> None:
    value = {"commit": commit, "at": time.time() if at is None else at, "mandatory_full": full}
    write_atomic(marker_path(session_id, n), json.dumps(value).encode("utf-8"))


def drop_markers(session_id: str, parts=(1, 2, 3, 4)) -> None:
    for n in parts:
        marker_path(session_id, n).unlink(missing_ok=True)


def load_complete(session_id: str, commit: str) -> bool:
    """All four parts of one load, from `commit`, with the mandatory text in full."""
    if not state_path(session_id) or read_json(state_path(session_id)) is None:
        return False
    marks = [read_json(marker_path(session_id, n)) for n in (1, 2, 3, 4)]
    if not all(m and m.get("commit") == commit and m.get("mandatory_full") is True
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


def process_chain() -> list[str]:
    """Names of this process and its ancestors, from /proc."""
    names, pid = [], os.getpid()
    while pid > 1:
        base = Path(f"/proc/{pid}")
        comm = (base / "comm").read_text().strip()
        argv0 = (base / "cmdline").read_bytes().split(b"\0")[0].decode("utf-8", "replace").rsplit("/", 1)[-1]
        names.append("claude" if "claude" in (comm, argv0) else comm)
        pid = int(re.search(r"(?m)^PPid:\s*(\d+)", (base / "status").read_text()).group(1))
    return names


def nested_claude(chain=process_chain) -> bool:
    """True if the Claude process of this hook has another Claude process above it; unreadable counts as nested."""
    try:
        return chain().count("claude") >= 2
    except (OSError, AttributeError, ValueError):
        return True


def role_command(session_id: str, role: str) -> str:
    return f'AGE_SESSION_ID={session_id} python3 -I "{ROOT}/tools/age_redis.py" role {role}'


def user_settings() -> Path:
    return Path.home() / ".claude" / "settings.json"


def age_hooks(settings: dict) -> list[tuple[str, str, dict]]:
    """(event, matcher, hook) of every AGE --global hook in a settings object."""
    found = []
    for event, groups in (settings.get("hooks") or {}).items():
        for group in groups or []:
            for h in group.get("hooks") or []:
                command = str(h.get("command", ""))
                if "tools/age_redis.py" in command and re.search(r"\s--global\b", command):
                    found.append((event, group.get("matcher", ""), h))
    return found


def global_installed() -> bool:
    """User settings hold the AGE --global gate: the project-level hooks then stand aside."""
    try:
        return any(e == "PreToolUse" and "--gate" in h["command"] for e, _, h in age_hooks(read_json(user_settings()) or {}))
    except (AttributeError, TypeError):
        return False


def host_vm(systems: str, hostname: str) -> str | None:
    """The host id of `hostname` in the text of registry/systems.yaml."""
    hosts = systems.split("\nredis_instances:")[0]
    for m in re.finditer(r"(?ms)^  - id: (\S+)\n(.*?)(?=^  - id: |\Z)", hosts):
        if re.search(rf"(?m)^    hostname: {re.escape(hostname)}\s*$", m.group(2)):
            return m.group(1)
    return None


def project_dir(data: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()).resolve()


def project_git(project: Path, *args: str) -> str | None:
    run = subprocess.run(["git", "-C", str(project), *args], capture_output=True, text=True, env=git_env())
    return run.stdout.rstrip("\n") if run.returncode == 0 else None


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
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return f"CATCHUP UNKNOWN: {path} cannot be read; report UNKNOWN and stop the affected work until the Owner clarifies."
    m = re.search(r"(?ms)^## Now[ \t]*\n(.*?)(?=^## |\Z)", text)
    now = m.group(1).strip() if m else ""
    missing = [x for x in NOW_LABELS if not re.search(rf"(?m)^\s*(?:-\s*)?{x}\s*:", now)]
    note = f"\nCATCHUP UNKNOWN: missing labels in ## Now: {', '.join(missing)}" if missing else ""
    if len(now) > NOW_LIMIT:
        return f"CATCHUP: ## Now of {path} is {len(now)} characters (limit {NOW_LIMIT}); read the file.{note}"
    return f"----- catchup ## Now ({path}) -----\n{now}{note}"


def reality(data: dict, values: dict[str, str], module: str | None, role: str | None) -> tuple[str, str | None, Path]:
    """(line of facts measured now, module of this session, main checkout)."""
    project = project_dir(data)
    checkout = main_checkout(project)
    records = module_records(values["registry:modules"])
    registered = workspace_module(records, checkout.name)
    module = module or registered
    hostname = socket.gethostname()
    vm = host_vm(values["registry:systems"], hostname)
    hosts = re.search(r"(?m)^    hosts: \[(.*)\]\s*$", records.get("AGE", ""))
    primary = bool(vm and hosts and vm in [h.strip() for h in hosts.group(1).split(",")])
    branch = project_git(project, "rev-parse", "--abbrev-ref", "HEAD")
    head = project_git(project, "rev-parse", "--short", "HEAD")
    status = project_git(project, "status", "--porcelain")
    line = (f"REALITY (measured now, local): hostname {hostname}, VM {vm or 'UNKNOWN'}, AGE PRIMARY {'yes' if primary else 'no'}, "
            f"workspace {checkout.name}{'' if registered else ' (WORKSPACE UNKNOWN: not in registry:modules)'}, "
            f"module {module or 'UNKNOWN'}, branch {branch or 'none'}, HEAD {head or 'none'}, "
            f"changed files {len(status.splitlines()) if status is not None else 'UNKNOWN'}, role {role or 'NOT SET'}")
    return line, module, checkout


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


def hook_part(n: int, data: dict, module: str | None = None) -> str:
    session_id = data.get("session_id", "")
    known = bool(state_path(session_id))
    if known:
        drop_markers(session_id, (n,))                       # this part counts only if this run succeeds
    replaced: set[str] = set()
    if n in PARTS:
        version, values, source = load(PARTS[n])
        head = f"AGE CONTEXT part {n}/4 — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
        out = fit([("head", head, head)] + [(k, f"----- {k} -----\n{values[k].rstrip()}",
                                             f"----- {k} -----\nrun: get {k}  (too large to inject here)") for k in PARTS[n]],
                  replaced=replaced)
        if known:
            write_marker(session_id, n, version["commit"], not replaced.intersection(PARTS[n]))
        return out
    state = read_state(session_id)
    role = valid_role(state)
    keys = ["conventions", "registry:modules", "registry:systems"] + ([f"card:{role}"] if role else [])
    version, values, source = load(keys)
    head = f"AGE CONTEXT part 4/4 — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
    tool = f'python3 -I "{ROOT}/tools/age_redis.py"'
    if role:
        role_line = (f"ROLE: {role} (designated by the Owner). It holds for the life of this session; do not ask again, "
                     "change it or infer one from the model.")
    else:
        role_line = ("ROLE NOT SET: every tool is denied until the System Owner sends a message that contains only "
                     "`ROLE: SA`, `ROLE: MA` or `ROLE: IE`. Never choose or infer a role. After that message, run exactly the "
                     "command the hook prints.")
    line, module, checkout = reality(data, values, module, role)
    records = module_records(values["registry:modules"])
    conventions = (f"----- conventions -----\n{values['conventions'].rstrip()}" if "conventions" in values
                   else "conventions: not in the released version loaded here")
    blocks = [("head", head, head), ("role", role_line, role_line), ("reality", line, line),
              ("conventions", conventions, "run: get conventions")]
    if role:
        blocks.append(("card", f"----- card:{role} -----\n{values[f'card:{role}'].rstrip()}", f"run: get card:{role}"))
    blocks.append(("catchup", catchup_block(checkout), f"CATCHUP: read {checkout / 'catchup.md'}"))
    if module and module in records:
        record = records[module]
        blocks += [("module", f"----- module {module} (registry:modules, released) -----\n{record}", f"MODULE {module}: record too large to inject; run: get registry:modules"),
                   ("deps", f"DEPENDENCIES of {module}: {dependencies(record) or 'none'} (their records: `{tool} get registry:modules`)", "")]
    elif module:
        blocks.append(("module", f"MODULE {module}: no record in registry:modules (released)", ""))
    task_id = os.environ.get("AGE_TASK") or state.get("task")
    summary = (task_summary(task_id, module) or f"TASK {task_id}: file not found") if task_id else None
    diff = git("diff", "--name-only", version["commit"], "--", *DOCS.values()).decode().split()
    unreleased = f"UNRELEASED (working tree differs from released, not loaded): {', '.join(diff)}" if diff else "UNRELEASED: none"
    guide = (f"RETRIEVAL (on demand; do not reload what is above):\n- `{tool} get registry:systems registry:modules registry:roles card:<ROLE>`\n"
             f"- {ROOT}/records/ (decisions, tasks, risks), {ROOT}/design/, {ROOT}/governance/levels/TD_technical_direction.md\n"
             "- A new released version is announced by an \"AGE UPDATE\" message that includes the changed text.")
    if known:
        write_state(session_id, {**state, "session_id": session_id, "role": role, "task": task_id, "source": data.get("source") or "prompt",
                                 "version": version, "module": module, "modules": {i: sha(r) for i, r in records.items()},
                                 "claude_md": remember_claude_md(session_id),
                                 "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    if summary:
        blocks.append(("task", summary, f"task {task_id}: too large to inject; read records/tasks/{task_id}-*.md"))
    out = fit(blocks + [("unreleased", unreleased, unreleased), ("guide", guide, f"RETRIEVAL: `{tool} get <key>`")], replaced=replaced)
    if known:
        mandatory = ["conventions"] + (["card"] if role else [])
        write_marker(session_id, 4, version["commit"], "conventions" in values and not replaced.intersection(mandatory))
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
    """If `released` moved since this session loaded it, the changed text that concerns it. The load stays complete
    only if the earlier load was complete and every changed mandatory key is injected here in full."""
    state = read_state(session_id)
    old = state.get("version")
    if not old:                                       # nothing was loaded for this session
        return ""
    commit = released_commit()
    if state.get("update_warned"):                    # the check works again
        state = {k: v for k, v in state.items() if k != "update_warned"}
        write_state(session_id, state)
    if commit == old["commit"]:
        return ""
    was_complete = load_complete(session_id, old["commit"])
    drop = not was_complete
    version, docs, _ = load(list(DOCS))
    role = valid_role(state)
    mandatory = MANDATORY + ["conventions"] + ([f"card:{role}"] if role else [])
    changed = [k for k in {**old["keys"], **version["keys"]} if old["keys"].get(k) != version["keys"].get(k)]
    texts = [k for k in changed if k in mandatory and k in docs]
    drop = drop or any(k not in docs for k in mandatory)
    by_record = "registry:modules" in changed and bool(state.get("modules"))
    others = [k for k in changed if k not in texts and not (by_record and k == "registry:modules")]
    head = (f"AGE UPDATE: released {old['commit'][:7]} → {version['commit'][:7]} (framework {version['framework_version']}); "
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
        for n in (1, 2, 3, 4):
            write_marker(session_id, n, version["commit"], True, now)
    write_state(session_id, {**state, "version": version, **({"modules": fresh} if by_record else {})})
    return head + (incomplete if drop else "") + (f"\n\n{body}" if body else "")


def designate(data: dict) -> str:
    """The Owner designates a role with a prompt that is exactly `ROLE: SA|MA|IE`."""
    session_id, prompt = data.get("session_id", ""), data.get("prompt")
    role = DESIGNATIONS.get(prompt.strip()) if isinstance(prompt, str) else None
    if not role:
        return ""
    if not state_path(session_id):
        return "AGE: designation refused: no usable session id."
    if nested_claude():
        return "AGE: designation refused: this Claude process runs under another Claude process."
    current = valid_role(read_state(session_id))
    if current:
        return f"AGE: designation refused: this session already has the role {current}; to change the role, open a new session."
    write_atomic(STATE / f"{session_id}.designation", json.dumps({"role": role, "at": time.time()}).encode("utf-8"))
    return (f"AGE: the Owner designated the role {role} for this session. Run exactly this command and nothing else:\n"
            f"{role_command(session_id, role)}")


def hook_update(data: dict) -> str:
    """UserPromptSubmit: role designation, the CLAUDE.md notice and the release update. A failing CLAUDE.md check stays
    silent; a failing release check says so once, because the AI can then no longer tell whether what it loaded is valid."""
    session_id = data.get("session_id", "")
    out = []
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
            out.append(f"AGE WARNING: the check for a newer released version failed ({type(exc).__name__}: {str(exc)[:80]}); "
                       "tools are denied until the released governance can be read. Not repeated until a check succeeds.")
    return "\n\n".join(x for x in out if x)


def fallback_due(n: int, data: dict) -> bool:
    """UserPromptSubmit fallback for a session whose SessionStart hooks never ran (e.g. the VS Code panel process was
    started before .claude/settings.json existed). True once per part and session; never when SessionStart ran."""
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
    commit = released_commit()
    path = state_path(session_id)
    if not path:
        return "no usable session id"
    state = read_json(path)
    if state is None:
        return "the session state is unreadable; open a new session"
    if not load_complete(session_id, commit):
        old = (state.get("version") or {}).get("commit")
        if old and old != commit:
            return f"governance changed {old[:7]}→{commit[:7]}; stop and tell the Owner; the next message reloads"
        return "governance is not completely loaded from `released`; tell the Owner to type /compact or open a new session"
    if valid_role(state):
        return None
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if data.get("tool_name") == "Bash" and command in [role_command(session_id, r) for r in ROLES]:
        return None
    return ("no confirmed role. Do no work: ask the Owner to send a message containing only `ROLE: SA`, `ROLE: MA` or "
            "`ROLE: IE`, then run exactly the command the hook prints")


def hook(args: argparse.Namespace) -> int:
    """--gate exits 2 to deny. Every other hook exits 0 and prints one line on error."""
    if not args.global_ and global_installed():
        return 0
    if args.gate:
        try:
            data = json.load(sys.stdin)
            reason = gate(data)
        except BaseException as exc:  # noqa: BLE001  (any failure denies)
            reason = f"the check failed ({type(exc).__name__}: {str(exc)[:120]})"
        if reason is None:
            return 0
        print(f"AGE GATE: {reason}.", file=sys.stderr)
        return 2
    try:
        data = json.load(sys.stdin) if not sys.stdin.isatty() else {}
    except ValueError:
        data = {}
    try:
        if args.update:
            out = hook_update(data)
        else:
            out = hook_part(args.part, data, args.module) if not args.fallback or fallback_due(args.part, data) else ""
        if out:
            print(out)
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        if not args.update:                      # hook_update reports its own failures
            print(f"AGE GOVERNANCE NOT LOADED: {type(exc).__name__}: {str(exc)[:300]}")
    return 0


def role_cmd(role: str) -> int:
    session_id = os.environ.get("AGE_SESSION_ID", "")

    def refuse(why: str) -> int:
        print(f"role refused: {why}", file=sys.stderr)
        return 1

    if not state_path(session_id):
        return refuse("no session id (AGE_SESSION_ID unset)")
    state = read_json(state_path(session_id))
    if state is None:
        return refuse("the session state is unreadable; open a new session")
    if valid_role(state):
        return refuse(f"this session already has the role {valid_role(state)}; open a new session to change roles")
    designation = read_json(STATE / f"{session_id}.designation") or {}
    if not designation.get("at"):
        return refuse("the Owner has not designated a role for this session (a message containing only `ROLE: <SA|MA|IE>`)")
    if designation.get("role") != role:
        return refuse(f"the Owner designated {designation.get('role')}, not {role}")
    if not load_complete(session_id, released_commit()):
        return refuse("governance is not completely loaded from the current `released`; type /compact or open a new session")
    card = load([f"card:{role}"])[1][f"card:{role}"]         # read before recording: no role without its card
    write_state(session_id, {**state, "session_id": session_id, "role": role, "designated_at": designation["at"],
                             "confirmed_at": time.time()})
    print(f"role {role} confirmed for this session\n\n----- card:{role} -----\n{card.rstrip()}")
    return 0


def age_entries() -> list[tuple[str, str, list[dict]]]:
    """(event, matcher, hooks) that `install` puts into the user settings."""
    tool = f'python3 -I "{ROOT}/tools/age_redis.py" hook'

    def h(command: str, timeout: int) -> dict:
        return {"type": "command", "command": command, "timeout": timeout}

    return [("SessionStart", "startup|clear|compact", [h(f"{tool} --part {n} --global", 20) for n in (1, 2, 3, 4)]),
            ("UserPromptSubmit", "", [h(f"{tool} --part {n} --global --fallback", 20) for n in (1, 2, 3, 4)]
             + [h(f"{tool} --update --global", 5)]),
            ("PreToolUse", "*", [h(f"timeout 10 {tool} --gate --global || exit 2", 30)])]


def install_state(settings: dict) -> str:
    """installed | not installed | wrong path (AGE entries that are not exactly those of this repository)."""
    have = sorted(json.dumps(x, sort_keys=True) for x in age_hooks(settings))
    want = sorted(json.dumps((e, m, h), sort_keys=True) for e, m, hooks in age_entries() for h in hooks)
    return "installed" if have == want else "wrong path" if have else "not installed"


def install(check_only: bool, platform: str = sys.platform) -> int:
    if platform != "linux":
        print(f"install refused: this revision supports Linux only (platform {platform}); nothing written", file=sys.stderr)
        return 1
    path = user_settings()
    settings = read_json(path)
    if settings is None:
        print(f"install refused: {path} is not a JSON object; nothing written", file=sys.stderr)
        return 1
    state = install_state(settings)
    if check_only:
        missing = [x for x in ("python3", "git", "timeout") if not shutil.which(x)]
        try:
            release = released_commit()
        except (Exception, SystemExit):  # noqa: BLE001
            release = None
        print(f"{path}: {state}" + (" (AGE --global entries differ from this repository's)" if state == "wrong path" else ""))
        for name in ("python3", "git", "timeout"):
            print(f"{name}: {'MISSING' if name in missing else 'ok'}")
        print(f"released: {release or 'MISSING'}")
        return 0 if state == "installed" and not missing and release else 1
    if state == "installed":
        print(f"already installed in {path}; nothing changed")
        return 0
    before = path.read_bytes() if path.is_file() else None
    hooks = {}
    for event, groups in (settings.get("hooks") or {}).items():
        ours = [h for e, _, h in age_hooks(settings) if e == event]
        kept = []
        for group in groups or []:
            rest = [h for h in group.get("hooks") or [] if h not in ours]
            if rest or not group.get("hooks"):
                kept.append({**group, "hooks": rest} if "hooks" in group else group)
        if kept or not groups:
            hooks[event] = kept
    for event, matcher, entries in age_entries():
        hooks.setdefault(event, []).append({**({"matcher": matcher} if matcher else {}), "hooks": entries})
    data = (json.dumps({**settings, "hooks": hooks}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    target = path.resolve()
    if before is not None:
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.age-bak-{stamp}")
        shutil.copy2(target, backup)
        print(f"backup: {backup}\nrestore: cp -p '{backup}' '{path}'")
    else:
        print(f"no earlier {path}: no backup; restore by deleting it")
    write_atomic(target, data, target.stat().st_mode & 0o777 if before is not None else 0o600)
    print(f"installed into {path}\nsha256 before: {hashlib.sha256(before).hexdigest() if before is not None else 'no file'}"
          f"\nsha256 after:  {hashlib.sha256(data).hexdigest()}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("publish")
    sub.add_parser("check")
    ctx = sub.add_parser("context")
    ctx.add_argument("--role", required=True, choices=["SA", "MA", "IE"])
    ctx.add_argument("--task")
    ctx.add_argument("--module")
    ctx.add_argument("--doc", action="append", default=[], help="extra key, e.g. registry:systems")
    sub.add_parser("get").add_argument("keys", nargs="+")
    sub.add_parser("role").add_argument("role", choices=ROLES)
    hk = sub.add_parser("hook")
    group = hk.add_mutually_exclusive_group(required=True)
    group.add_argument("--part", type=int, choices=[1, 2, 3, 4])
    group.add_argument("--update", action="store_true")
    group.add_argument("--gate", action="store_true", help="PreToolUse: deny unless governance and role are in order")
    hk.add_argument("--global", dest="global_", action="store_true", help="the call comes from the user settings")
    hk.add_argument("--module", help="with --part 4: module of this session (record and dependencies from the release)")
    hk.add_argument("--fallback", action="store_true", help="with --part: load only if SessionStart did not run")
    sub.add_parser("install").add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        return {"publish": publish, "check": check, "context": lambda: context(args), "get": lambda: get(args.keys),
                "role": lambda: role_cmd(args.role), "hook": lambda: hook(args), "install": lambda: install(args.check)}[args.cmd]()
    except Unavailable as exc:
        print(f"Redis error: {exc}", file=sys.stderr)
        return 1
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        if isinstance(exc, SystemExit) and not isinstance(exc.code, str):
            raise
        print(f"AGE GOVERNANCE NOT LOADED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
