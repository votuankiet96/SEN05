#!/usr/bin/env python3
"""AGE remote read access for one host (Phase 6 pilot: BO20). Run only as an SSH forced command.

authorized_keys on OG8 (one line):
  restrict,from="10.11.12.20",command="/usr/bin/python3 -I <AGE>/tools/age_remote.py" ssh-ed25519 ... age-bo20-pilot

The client's command arrives in SSH_ORIGINAL_COMMAND and is matched against a fixed list; it is never given to a
shell. Everything is read-only except the session state that the existing hooks keep for a session
(~/.local/state/sen05_age/sessions/<id>.json), and only for sessions that this access path created.

Commands:
  version                       released commit and framework (Redis, else git)
  get <key> [<key> ...]         released text of keys (age_redis.py get)
  index                         DEC/TASK/RISK records on branch main: id, type, class, status, module, title
  record <ID>                   one record as committed on main, with the commit of its last change
  hook part <1-4>               Claude Code SessionStart text for module BO (hook JSON on stdin)
  hook update                   Claude Code UserPromptSubmit release check (hook JSON on stdin)
  role <SA|MA|IE> <session_id>  record the role of a session that started through this access path
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("age_redis", HERE / "age_redis.py")   # -I keeps tools/ off sys.path
age = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(age)

CLIENT = "BO20"
MODULE = "BO"
LOG = Path.home() / ".local" / "state" / "sen05_age" / "remote" / f"{CLIENT}.log"
SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
RECORD = re.compile(r"(DEC|TASK)-\d{8}-\d{3}|RISK-\d{3}")
RECORD_DIRS = {"DEC": "records/decisions", "TASK": "records/tasks", "RISK": "records/risks"}
FIELDS = ("id", "type", "class", "status", "module", "title")
SSH = ("C:/Windows/System32/OpenSSH/ssh.exe -i ~/.ssh/age_bo20_pilot -o UserKnownHostsFile=~/.ssh/known_hosts_age_pilot "
       "-o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=5 administrator@10.11.12.8")


class Refused(Exception):
    pass


def git_text(*args: str) -> str:
    return age.git(*args).decode("utf-8")


def main_commit() -> str:
    return git_text("rev-parse", "--verify", "main^{commit}").strip()


def record_paths(commit: str) -> list[str]:
    return [p for p in git_text("ls-tree", "-r", "--name-only", commit, "--", *RECORD_DIRS.values()).split()
            if p.endswith(".md") and "/templates/" not in p]


def front(text: str) -> dict[str, str]:
    head = text.split("\n---\n", 1)[0] if text.startswith("---\n") else ""
    out = {}
    for name in FIELDS:
        m = re.search(rf"(?m)^{name}:\s*(.+?)\s*$", head)
        out[name] = m.group(1).strip('"') if m else "-"
    return out


def cmd_version() -> int:
    version, _, source = age.load([])
    print(f"framework {version['framework_version']}, released commit {version['commit']}, "
          f"published_at {version.get('published_at', '-')}, SOURCE {source}")
    return 0


def cmd_index() -> int:
    commit = main_commit()
    rows = [front(git_text("show", f"{commit}:{p}")) for p in record_paths(commit)]
    print(f"records on branch main, commit {commit} (attributed, not authenticated; status as recorded)")
    print("id | type | class | status | module | title")
    for r in sorted(rows, key=lambda r: r["id"]):
        print(" | ".join(r[f] for f in FIELDS))
    return 0


def cmd_record(rec_id: str) -> int:
    commit = main_commit()
    prefix = f"{RECORD_DIRS[rec_id.split('-')[0]]}/{rec_id}-"
    paths = [p for p in record_paths(commit) if p.startswith(prefix)]
    if len(paths) != 1:
        raise Refused(f"record {rec_id}: {len(paths)} files on main")
    last = git_text("log", "-1", "--format=%H %cI", commit, "--", paths[0]).strip()
    blob = git_text("rev-parse", f"{commit}:{paths[0]}").strip()
    print(f"record {rec_id}: {paths[0]} on branch main {commit}; last change {last}; blob {blob}\n")
    print(git_text("show", f"{commit}:{paths[0]}").rstrip())
    return 0


def own_session(session_id: str) -> bool:
    """True if the session is new or was started through this access path; never touch an OG8 session's state."""
    state = age.read_state(session_id)
    return not state or state.get("client") == CLIENT


def hook_input() -> dict:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict) or not SESSION.fullmatch(str(data.get("session_id", ""))):
        raise Refused("hook input without a valid session_id")
    if not own_session(data["session_id"]):
        raise Refused("session id belongs to a session not started through this access path")
    return {"session_id": data["session_id"], "source": str(data.get("source", ""))[:20]}


def cmd_hook(kind: str, data: dict) -> int:
    sid = data["session_id"]
    try:
        if kind == "update":
            out = age.hook_update(data)
        else:
            out = age.hook_part(int(kind), data, MODULE)
            if kind == "4":
                age.write_state(sid, {**age.read_state(sid), "client": CLIENT})
                out += (f"\n\nREMOTE ({CLIENT}, seen by OG8 as {(os.environ.get('SSH_CLIENT') or '?').split()[0]}): the commands and "
                        f"paths above are on OG8. From {CLIENT} use the pilot key: `{SSH} <command>` with `version`, "
                        "`get <key>`, `index`, `record <ID>`. To record your role after the Owner states it: "
                        f"`{SSH} role <SA|MA|IE> {sid}`.")
    except Exception as exc:  # noqa: BLE001  (a hook must never block the session)
        out = f"AGE hook error ({type(exc).__name__}): {exc}"
    if out:
        print(out)
    return 0


def dispatch(words: list[str]) -> int:
    match words:
        case ["version"]:
            return cmd_version()
        case ["get", *keys] if 0 < len(keys) <= len(age.DOCS) and all(k in age.DOCS for k in keys):
            return age.get(keys)
        case ["index"]:
            return cmd_index()
        case ["record", rec_id] if RECORD.fullmatch(rec_id):
            return cmd_record(rec_id)
        case ["hook", "part", n] if n in ("1", "2", "3", "4"):
            return cmd_hook(n, hook_input())
        case ["hook", "update"]:
            return cmd_hook("update", hook_input())
        case ["role", role, sid] if role in age.ROLES and SESSION.fullmatch(sid):
            state = age.read_state(sid)
            if state.get("client") != CLIENT:
                raise Refused("role: no session started through this access path has this id")
            os.environ["AGE_SESSION_ID"] = sid
            return age.role_cmd(role)
    raise Refused("command not allowed")


def log(words: list[str], code: int, note: str = "") -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                                "client": os.environ.get("SSH_CLIENT", "").split(" ")[0], "cmd": " ".join(words)[:200],
                                "exit": code, "note": note[:200]}) + "\n")
    except OSError:
        pass


def main() -> int:
    raw = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    words = raw.split() if re.fullmatch(r"[A-Za-z0-9:_ .-]{1,400}", raw) else []
    try:
        code = dispatch(words)
        log(words, code)
        return code
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        log(words or [raw[:60]], 2, str(exc))
        return 2
    except age.Unavailable as exc:
        print(f"AGE unavailable: {exc}", file=sys.stderr)
        log(words, 1, str(exc))
        return 1
    except SystemExit as exc:                       # age.git() failure
        print(f"AGE error: {exc}", file=sys.stderr)
        log(words, 1, str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
