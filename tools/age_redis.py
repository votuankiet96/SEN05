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
    try:
        version, values = read("reader", keys)
        source = "redis"
    except Unavailable as exc:
        print(f"Redis unavailable ({exc}); reading branch `released` from git", file=sys.stderr)
        commit, framework, docs = released()
        version, values, source = {"framework_version": framework, "commit": commit}, {k: docs[k] for k in keys}, "files (Redis unavailable)"
    parts = [f"GOVERNANCE: framework {version['framework_version']}, commit {version['commit']}",
             f"ROLE: {args.role}" + (f", TASK: {args.task}" if args.task else "")]
    for key in keys:
        parts.append(f"----- {key} -----\n{values[key].rstrip()}")
    if args.task:
        task_files = sorted((ROOT / "records" / "tasks").glob(f"{args.task}-*.md"))
        if not task_files:
            print(f"task file not found: {args.task}", file=sys.stderr)
            return 2
        text = task_files[0].read_text(encoding="utf-8")
        parts.append(f"----- task {args.task} (working tree) -----\n{text.rstrip()}")
        module = re.search(r"(?m)^module:\s*(\S+)", text).group(1)
        modules = (ROOT / "registry" / "modules.yaml").read_text(encoding="utf-8")
        entry = re.search(rf"(?ms)^  - id: {re.escape(module)}\n.*?(?=^  - id: |\Z)", modules)
        parts.append(f"----- module {module} (registry/modules.yaml, working tree) -----\n"
                     + (entry.group(0).rstrip() if entry else "no record found"))
    body = "\n\n".join(parts)
    print(f"SOURCE: {source}\nCHARS: {len(body)} (after this header)\n\n{body}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("publish")
    sub.add_parser("check")
    ctx = sub.add_parser("context")
    ctx.add_argument("--role", required=True, choices=["SA", "MA", "IE"])
    ctx.add_argument("--task")
    ctx.add_argument("--doc", action="append", default=[], help="extra key, e.g. registry:systems")
    args = parser.parse_args()
    try:
        return {"publish": publish, "check": check}[args.cmd]() if args.cmd != "context" else context(args)
    except Unavailable as exc:
        print(f"Redis error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
