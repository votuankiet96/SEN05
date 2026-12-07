#!/usr/bin/env python3
"""AGE runtime Redis tool (Phase 2): publish, check, context. Python stdlib + redis-cli only.

Redis (127.0.0.1:6381) only distributes the text of the git branch `released`; git stays the source of truth.
Everything is published with one MSET and read with one MGET; every value is verified against the SHA-256
list in `sen05:age:version`. Credentials are read from ~/.config/sen05_age/{writer,reader}.pass and passed to
redis-cli through the environment variable REDISCLI_AUTH, never as an argument.

Usage:
  python3 -I tools/age_redis.py publish
  python3 -I tools/age_redis.py check                       # exit 0 = Redis equals `released`
  python3 -I tools/age_redis.py context --role IE --task TASK-20261207-002 [--doc registry:systems]
  python3 -I tools/age_redis.py get registry:systems card:IE         # only the keys asked for
  python3 -I tools/age_redis.py role SA                              # record this session's role, print its card
  python3 -I tools/age_redis.py hook --part N | --update             # Claude Code hooks (JSON on stdin)
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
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
MANDATORY = list(LEVELS)                                                      # plus the role card
ROLES = ("SA", "MA", "IE")
STATE = Path.home() / ".local" / "state" / "sen05_age" / "sessions"
HOOK_LIMIT = 9500          # Claude Code keeps at most 10,000 characters of one hook output
TASK_LIMIT = 4000
PARTS = {1: ["constitution", "domain"], 2: ["system"], 3: ["roles", "protocol"]}


class Unavailable(Exception):
    """Redis cannot be used: down, refused, incomplete or not matching its own digests."""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git(*args: str) -> bytes:
    run = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    if run.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {run.stderr.decode().strip()}")
    return run.stdout


def released() -> tuple[str, str, dict[str, str]]:
    """(commit, framework_version, {key: text}) read from the branch `released`, never from the working tree."""
    commit = git("rev-parse", "--verify", "released^{commit}").decode().strip()
    version = re.search(r'(?m)^version:\s*"([^"]+)"', git("show", "released:VERSION").decode()).group(1)
    docs = {}
    for key, path in DOCS.items():
        raw = git("show", f"released:{path}")
        if key in LEVELS:
            raw = raw[raw.index(b"\n---\n", 4) + 5:]
        docs[key] = raw.decode("utf-8")
    return commit, version, docs


def cli(user: str, *args: str, as_json: bool = False) -> str:
    env = dict(os.environ, REDISCLI_AUTH=(CONF / f"{user}.pass").read_text().strip())
    cmd = ["redis-cli", "-h", "127.0.0.1", "-p", "6381", "--user", f"age-{user}", *(["--json"] if as_json else []), *args]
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
        out = dict(zip(keys, values[1:]))
        for key, value in out.items():
            if value is None or sha(value) != version["keys"].get(key):
                raise Unavailable(f"{key}: missing or digest mismatch")
    except (ValueError, TypeError, KeyError, IndexError, OSError, subprocess.SubprocessError) as exc:
        raise Unavailable(f"{type(exc).__name__}: {exc}") from exc
    return version, out


def load(keys: list[str]) -> tuple[dict, dict[str, str], str]:
    """(version, {key: text}, source label): Redis if it verifies, else the branch `released` read through git."""
    try:
        version, values = read("reader", keys)
        return version, values, "redis"
    except Unavailable as exc:
        print(f"Redis unavailable ({exc}); reading branch `released` from git", file=sys.stderr)
        commit, framework, docs = released()
        return {"framework_version": framework, "commit": commit}, {k: docs[k] for k in keys}, "files (Redis unavailable)"


def module_record(module: str) -> str:
    modules = (ROOT / "registry" / "modules.yaml").read_text(encoding="utf-8")
    entry = re.search(rf"(?ms)^  - id: {re.escape(module)}\n.*?(?=^  - id: |\Z)", modules)
    return entry.group(0).rstrip() if entry else "no record found"


def task_summary(task_id: str) -> str | None:
    """Front matter, the Handoff section and the module record of a task (working tree), at most TASK_LIMIT chars."""
    files = sorted((ROOT / "records" / "tasks").glob(f"{task_id}-*.md"))
    if not files:
        return None
    rel = files[0].relative_to(ROOT)
    text = files[0].read_text(encoding="utf-8")
    front = text[:text.index("\n---\n", 4) + 5].rstrip()
    handoffs = re.findall(r"(?ms)^## Handoff\n(.*?)(?=^## |\Z)", text)
    module = re.search(r"(?m)^module:\s*(\S+)", text).group(1)
    out = (f"task {task_id} (working tree). full file: {rel}\n{front}\n\n## Handoff\n"
           f"{handoffs[-1].strip() if handoffs else '(none)'}\n\nmodule {module} (registry/modules.yaml, working tree):\n{module_record(module)}")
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
    keys = MANDATORY + [f"card:{args.role}"] + [d for d in args.doc if d not in MANDATORY]
    bad = [d for d in args.doc if d not in DOCS]
    if bad:
        print(f"unknown --doc {bad}; valid: {sorted(DOCS)}", file=sys.stderr)
        return 2
    version, values, source = load(keys)
    parts = [f"GOVERNANCE: framework {version['framework_version']}, commit {version['commit']}",
             f"ROLE: {args.role}" + (f", TASK: {args.task}" if args.task else "")]
    parts += [f"----- {key} -----\n{values[key].rstrip()}" for key in keys]
    if args.task:
        summary = task_summary(args.task)
        if summary is None:
            print(f"task file not found: {args.task}", file=sys.stderr)
            return 2
        parts.append(summary)
    body = "\n\n".join(parts)
    print(f"SOURCE: {source}\nCHARS: {len(body)} (after this header)\n\n{body}")
    return 0


def get(keys: list[str]) -> int:
    bad = [k for k in keys if k not in DOCS]
    if bad:
        print(f"unknown key {bad}; valid: {sorted(DOCS)}", file=sys.stderr)
        return 2
    _, values, source = load(keys)
    print(f"SOURCE: {source}\n\n" + "\n\n".join(f"----- {k} -----\n{values[k].rstrip()}" for k in keys))
    return 0


# ---- session state and hooks -------------------------------------------------------------------------------

def state_path(session_id: str) -> Path | None:
    return STATE / f"{session_id}.json" if re.fullmatch(r"[A-Za-z0-9_-]+", session_id or "") else None


def read_state(session_id: str) -> dict:
    path = state_path(session_id)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}
    except (OSError, ValueError):
        return {}


def write_state(session_id: str, state: dict) -> None:
    path = state_path(session_id)
    if path:
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        path.write_text(json.dumps(state), encoding="utf-8")


def session_role(state: dict) -> tuple[str | None, str]:
    """The role is never inferred from the model: AGE_ROLE of this session, else the role recorded for it."""
    if os.environ.get("AGE_ROLE") in ROLES:
        return os.environ["AGE_ROLE"], "AGE_ROLE"
    if state.get("role") in ROLES:
        return state["role"], "recorded for this session"
    return None, ""


def fit(blocks: list[tuple[str, str, str]]) -> str:
    """Join (name, text, fallback) blocks under HOOK_LIMIT; a block that does not fit is replaced, never cut."""
    out = ""
    for name, text, fallback in blocks:
        block = text if len(out) + len(text) + 2 <= HOOK_LIMIT else fallback
        out += ("\n\n" if out else "") + block
    return out


def hook_part(n: int, data: dict) -> str:
    session_id = data.get("session_id", "")
    state = read_state(session_id)
    if n in PARTS:
        version, values, source = load(PARTS[n])
        head = f"AGE CONTEXT part {n}/4 — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
        return fit([("head", head, head)] + [(k, f"----- {k} -----\n{values[k].rstrip()}",
                                              f"----- {k} -----\nrun: get {k}  (too large to inject here)") for k in PARTS[n]])
    role, how = session_role(state)
    keys = [f"card:{role}"] if role else []
    version, values, source = load(keys)
    head = f"AGE CONTEXT part 4/4 — framework {version['framework_version']}, commit {version['commit']}, SOURCE {source}"
    tool = f'python3 -I "{ROOT}/tools/age_redis.py"'
    role_tool = f'AGE_SESSION_ID={session_id} {tool}' if state_path(session_id) else tool
    if role:
        role_line = f"ROLE: {role} ({how}). This is settled for this session; do not ask the Owner again and do not infer a role from the model."
    else:
        role_line = (f"ROLE NOT SET: ask the Owner which role you hold (SA, MA or IE), never infer it from the model. Then run "
                     f"`{role_tool} role <ROLE>`: it records the role for this session and prints its card. Read-only until then.")
    task_id = os.environ.get("AGE_TASK") or state.get("task")
    summary = (task_summary(task_id) or f"TASK {task_id}: file not found") if task_id else None
    diff = subprocess.run(["git", "-C", str(ROOT), "diff", "--name-only", "released", "--", *DOCS.values()],
                          capture_output=True, text=True).stdout.split()
    unreleased = f"UNRELEASED (working tree differs from released, not in Redis): {', '.join(diff)}" if diff else "UNRELEASED: none"
    guide = (f"AGE Redis: 127.0.0.1:6381 on OG8 (user unit age-redis; read-only user age-reader); it serves branch `released`.\n"
             f"RETRIEVAL (on demand; do not reload what is above):\n- `{tool} get registry:systems registry:modules registry:roles card:<ROLE>`\n"
             f"- {ROOT}/records/ (decisions, tasks, risks), {ROOT}/design/, {ROOT}/governance/levels/TD_technical_direction.md\n"
             "- A new released version is announced by an \"AGE UPDATE\" message that includes the changed text.")
    if session_id:
        write_state(session_id, {**state, "session_id": session_id, "role": role, "task": task_id, "source": data.get("source") or "prompt",
                                 "version": version, "recorded_at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    blocks = [("head", head, head), ("role", role_line, role_line)]
    if role:
        blocks.append(("card", f"----- card:{role} -----\n{values[f'card:{role}'].rstrip()}", f"run: get card:{role}"))
    if summary:
        blocks.append(("task", summary, f"task {task_id}: too large to inject; read records/tasks/{task_id}-*.md"))
    return fit(blocks + [("unreleased", unreleased, unreleased), ("guide", guide, guide)])


def hook_update(data: dict) -> str:
    """UserPromptSubmit: if `released` moved since this session loaded it, inject the changed text that concerns it."""
    session_id = data.get("session_id", "")
    state = read_state(session_id)
    old = state.get("version")
    if not old:                                       # nothing was loaded for this session
        return ""
    values = json.loads(cli("reader", "MGET", PREFIX + "version", as_json=True))
    if values[0] is None:
        return ""
    new = json.loads(values[0])
    if new["commit"] == old["commit"]:
        return ""
    role, _ = session_role(state)
    changed = [k for k, d in new["keys"].items() if old["keys"].get(k) != d]
    relevant = [k for k in changed if k in MANDATORY or (role and k == f"card:{role}")]
    version, texts = read("reader", relevant) if relevant else (new, {})   # one MGET: text and digests of one version
    changed = [k for k, d in version["keys"].items() if old["keys"].get(k) != d]
    others = [k for k in changed if k not in texts]
    head = (f"AGE UPDATE: released {old['commit'][:7]} → {version['commit'][:7]} (framework {version['framework_version']}); "
            f"changed keys: {changed or 'none'}. Your role stays {role or 'NOT SET'}. The text below replaces what you loaded earlier.")
    tail = f"Changed but not injected (read when needed with `get`): {others}" if others else ""
    blocks = [("head", head, head)] + [(k, f"----- {k} (new) -----\n{texts[k].rstrip()}", f"run: get {k}  (too large to inject here)") for k in texts]
    write_state(session_id, {**state, "version": version})
    return fit(blocks + ([("tail", tail, tail)] if tail else []))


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


def hook(args: argparse.Namespace) -> int:
    """Always exit 0 and print one line on error: a failing hook must never block the session."""
    try:
        data = json.load(sys.stdin) if not sys.stdin.isatty() else {}
    except ValueError:
        data = {}
    try:
        if args.update:
            out = hook_update(data)
        else:
            out = hook_part(args.part, data) if not args.fallback or fallback_due(args.part, data) else ""
        if out:
            print(out)
    except Exception as exc:  # noqa: BLE001
        if not args.update:                      # an update check that fails stays silent
            print(f"AGE hook error ({type(exc).__name__}): {exc}")
    return 0


def role_cmd(role: str) -> int:
    session_id = os.environ.get("AGE_SESSION_ID", "")
    if not state_path(session_id):
        print("no session id (AGE_SESSION_ID unset): the role cannot be recorded; ask the Owner to open the session with AGE_ROLE", file=sys.stderr)
        return 1
    write_state(session_id, {**read_state(session_id), "session_id": session_id, "role": role})
    return get([f"card:{role}"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("publish")
    sub.add_parser("check")
    ctx = sub.add_parser("context")
    ctx.add_argument("--role", required=True, choices=["SA", "MA", "IE"])
    ctx.add_argument("--task")
    ctx.add_argument("--doc", action="append", default=[], help="extra key, e.g. registry:systems")
    sub.add_parser("get").add_argument("keys", nargs="+")
    sub.add_parser("role").add_argument("role", choices=ROLES)
    hk = sub.add_parser("hook")
    group = hk.add_mutually_exclusive_group(required=True)
    group.add_argument("--part", type=int, choices=[1, 2, 3, 4])
    group.add_argument("--update", action="store_true")
    hk.add_argument("--fallback", action="store_true", help="with --part: load only if SessionStart did not run")
    args = parser.parse_args()
    try:
        return {"publish": publish, "check": check, "context": lambda: context(args), "get": lambda: get(args.keys),
                "role": lambda: role_cmd(args.role), "hook": lambda: hook(args)}[args.cmd]()
    except Unavailable as exc:
        print(f"Redis error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
