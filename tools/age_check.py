#!/usr/bin/env python3
"""Read-only validator for the AGE repository (Phase 1).

Checks: governance source digest and byte-exact level slices; registry structure, identifiers, evidence
labels and cross-references; record front matter, identifiers, vocabularies and references; absence of
obvious secrets. No network, no Redis, no writes. Exit 0 = all checks passed.

Usage:  python3 -I tools/age_check.py [repo_root]
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

import yaml

LABELS = {"VERIFIED", "INFERRED", "UNKNOWN"}
LEVEL_ORDER = ["00_preamble.md", "L1_constitution.md", "L2_domain.md", "L3_system.md",
               "L4_roles.md", "L5_protocol.md", "TD_technical_direction.md"]
DECISION_STATUS = {"proposed", "approved", "rejected", "revoked", "superseded"}
TASK_STATUS = {"proposed", "approved", "in_progress", "review", "done", "blocked", "cancelled"}
RISK_STATUS = {"open", "mitigating", "accepted", "closed"}
PROVENANCE = {"P0", "P1", "P2", "P3"}
CLASS_APPROVERS = {"D1": {"MA", "SA", "Owner"}, "D2": {"SA", "Owner"}, "D3": {"Owner"}}
ID_FORMAT = {"decision": r"DEC-\d{8}-\d{3}", "task": r"TASK-\d{8}-\d{3}", "risk": r"RISK-\d{3}",
             "handoff": r"HO-\d{8}-\d{3}"}
RECORD_DIRS = {"decisions": "decision", "tasks": "task", "risks": "risk", "handoffs": "handoff"}
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"discord(app)?\.com/api/webhooks/\d+/"),
    re.compile(r"(?i)\b(password|passwd|pwd|requirepass|masterauth|secret|token)\s*[:=]\s*['\"]?[^\s'\"#]{6,}"),
    re.compile(r"(?im)^\s*(requirepass|masterauth|masteruser)\s+\S{4,}"),   # redis.conf directive syntax
    re.compile(r"(?m)^\s*user\s+\S+\s.*\s>[^\s#]{4,}"),                      # redis ACL line with a clear-text password
]


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.passes = 0

    def check(self, ok: bool, what: str) -> bool:
        if ok:
            self.passes += 1
        else:
            self.failures.append(what)
        return ok


def split_front_matter(raw: bytes) -> tuple[dict, bytes]:
    if not raw.startswith(b"---\n"):
        raise ValueError("missing front matter")
    end = raw.index(b"\n---\n", 4)
    meta = yaml.safe_load(raw[4:end].decode("utf-8")) or {}
    return meta, raw[end + 5:]


def check_governance(root: Path, rep: Report) -> None:
    version = yaml.safe_load((root / "VERSION").read_text(encoding="utf-8"))
    src = root / version["source"]
    rep.check(src.is_file(), f"VERSION source missing: {version['source']}")
    if not src.is_file():
        return
    data = src.read_bytes()
    src_sha = hashlib.sha256(data).hexdigest()
    rep.check(src_sha == version["source_sha256"], "VERSION source_sha256 does not match the source file")
    rep.check(version.get("state") in {"design-baseline", "released"}, "VERSION state invalid")
    if version.get("state") == "released":
        rep.check(version.get("owner_signed_release") not in (None, "none"),
                  "state 'released' requires an owner-signed release reference")
    rebuilt = b""
    for name in LEVEL_ORDER:
        path = root / "governance" / "levels" / name
        if not rep.check(path.is_file(), f"level file missing: {name}"):
            continue
        meta, body = split_front_matter(path.read_bytes())
        rep.check(meta.get("source_sha256") == src_sha, f"{name}: source_sha256 differs from the source")
        rep.check(meta.get("body_sha256") == hashlib.sha256(body).hexdigest(), f"{name}: body_sha256 mismatch (slice edited?)")
        rep.check(meta.get("verbatim") is True, f"{name}: verbatim flag missing")
        rep.check(str(meta.get("framework_version")) == str(version["version"]),
                  f"{name}: framework_version differs from VERSION")
        rebuilt += body
    rep.check(rebuilt == data, "concatenated level bodies differ from the governance source")
    for line in (root / "governance" / "source" / "SOURCES.md").read_text(encoding="utf-8").splitlines():
        for path_txt, digest in re.findall(r"`([^`]+\.md)`[^`]*`([0-9a-f]{64})`", line):
            target = root / "governance" / "source" / path_txt
            rep.check(target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == digest,
                      f"SOURCES.md digest mismatch for {path_txt}")


def check_verification(entry: dict, where: str, rep: Report) -> None:
    ver = entry.get("verification")
    if not rep.check(isinstance(ver, dict), f"{where}: verification block missing"):
        return
    rep.check(ver.get("status") in LABELS, f"{where}: verification.status must be one of {sorted(LABELS)}")
    rep.check(bool(ver.get("observed")) and bool(ver.get("method")), f"{where}: verification needs observed and method")


def check_registries(root: Path, rep: Report) -> dict:
    reg = root / "registry"
    systems = yaml.safe_load((reg / "systems.yaml").read_text(encoding="utf-8"))
    modules = yaml.safe_load((reg / "modules.yaml").read_text(encoding="utf-8"))
    roles = yaml.safe_load((reg / "roles.yaml").read_text(encoding="utf-8"))
    rep.check(systems.get("schema") == "age.registry.systems/0.1", "systems.yaml schema id")
    rep.check(modules.get("schema") == "age.registry.modules/0.1", "modules.yaml schema id")
    rep.check(roles.get("schema") == "age.registry.roles/0.1", "roles.yaml schema id")

    host_ids = [h["id"] for h in systems["hosts"]]
    redis_ids = [r["id"] for r in systems["redis_instances"]]
    rep.check(len(set(host_ids)) == len(host_ids), "duplicate host id")
    rep.check(len(set(redis_ids)) == len(redis_ids), "duplicate redis instance id")
    for h in systems["hosts"]:
        check_verification(h, f"host {h['id']}", rep)
    for r in systems["redis_instances"]:
        check_verification(r, f"redis {r['id']}", rep)
        rep.check(r.get("host") in host_ids, f"redis {r['id']}: unknown host {r.get('host')}")
    for n in systems.get("networks", []):
        check_verification(n, f"network {n['id']}", rep)
        rep.check(all(m in host_ids for m in n["members"]), f"network {n['id']}: unknown member")
    for a in systems.get("access_paths", []):
        check_verification(a, f"access {a['from']}", rep)

    module_ids = [m["id"] for m in modules["modules"]]
    rep.check(len(set(module_ids)) == len(module_ids), "duplicate module id")
    known = set(host_ids) | set(redis_ids) | set(module_ids)
    for m in modules["modules"]:
        where = f"module {m['id']}"
        for field in ("purpose", "responsibilities", "boundaries", "inputs", "outputs", "dependencies", "deployment"):
            rep.check(field in m, f"{where}: missing field {field}")
        rep.check(all(h in host_ids for h in m.get("hosts", [])), f"{where}: unknown host")
        rep.check(all(d in known for d in m.get("dependencies", [])), f"{where}: unknown dependency")
        check_verification(m, where, rep)

    role_ids = [r["id"] for r in roles["roles"]]
    rep.check(set(roles["decision_classes"]) >= {"D1", "D2", "D3"}, "roles.yaml: decision classes D1-D3 missing")
    for r in roles["roles"]:
        card = r.get("card")
        if card:
            rep.check((root / card).is_file(), f"role {r['id']}: card file missing ({card})")
            meta, _ = split_front_matter((root / card).read_bytes())
            rep.check(meta.get("role") == r["id"], f"role {r['id']}: card front matter role differs")
    for inst in roles.get("instances", []):
        rep.check(inst.get("role") in role_ids, f"instance {inst.get('id')}: unknown role")
        rep.check(inst.get("module") in (None, *module_ids), f"instance {inst.get('id')}: unknown module")
        rep.check(inst.get("status") == "planned", f"instance {inst.get('id')}: only 'planned' is valid in Phase 1")
    return {"modules": set(module_ids), "hosts": set(host_ids), "redis": set(redis_ids)}


def check_records(root: Path, rep: Report, known: dict) -> None:
    ids: dict[str, str] = {}
    metas: list[tuple[str, dict, Path]] = []
    for sub, kind in RECORD_DIRS.items():
        for path in sorted((root / "records" / sub).glob("*.md")):
            try:
                meta, _ = split_front_matter(path.read_bytes())
            except (ValueError, yaml.YAMLError) as exc:
                rep.check(False, f"{path.name}: unreadable front matter ({exc})")
                continue
            rid = str(meta.get("id", ""))
            rep.check(meta.get("type") == kind, f"{path.name}: type must be {kind}")
            rep.check(re.fullmatch(ID_FORMAT[kind], rid) is not None, f"{path.name}: id format")
            rep.check(path.name.startswith(rid + "-") or path.name == rid + ".md", f"{path.name}: file name must start with id")
            rep.check(rid not in ids, f"{path.name}: duplicate id {rid}")
            ids[rid] = kind
            metas.append((kind, meta, path))
    allowed_refs = set(ids)
    affects_ok = known["modules"] | known["hosts"] | known["redis"]
    for kind, meta, path in metas:
        name = path.name
        for ref in meta.get("related", []) or []:
            rep.check(ref in allowed_refs, f"{name}: related id not found: {ref}")
        if kind == "decision":
            rep.check(meta.get("status") in DECISION_STATUS, f"{name}: decision status")
            cls = meta.get("class")
            rep.check(cls in CLASS_APPROVERS, f"{name}: class must be D1-D3")
            prov = meta.get("provenance") or {}
            rep.check(prov.get("level") in PROVENANCE, f"{name}: provenance level")
            if meta.get("status") == "approved":
                role = (meta.get("approver") or {}).get("role")
                rep.check(role in CLASS_APPROVERS.get(cls, set()), f"{name}: approver role {role} not allowed for {cls}")
                rep.check(prov.get("level") != "P0" and bool(prov.get("evidence")), f"{name}: approved without evidence")
                rev = meta.get("subject_revision") or {}
                rep.check(rev.get("kind") in {"git-commit", "sha256"} and bool(rev.get("value")),
                          f"{name}: approved decision must bind a subject revision")
                if prov.get("level") == "P3":
                    rep.check(False, f"{name}: P3 claimed but no signature verifier exists in Phase 1")
        elif kind == "task":
            rep.check(meta.get("status") in TASK_STATUS, f"{name}: task status")
            rep.check(meta.get("module") in known["modules"], f"{name}: unknown module")
            rep.check(meta.get("class") in CLASS_APPROVERS, f"{name}: class must be D1-D3")
            if meta.get("status") in {"approved", "in_progress", "review", "done"}:
                appr = meta.get("approval")
                rep.check(ids.get(appr) == "decision", f"{name}: active task needs an existing approval decision")
            rep.check(bool(meta.get("acceptance_criteria")), f"{name}: acceptance criteria missing")
        elif kind == "risk":
            rep.check(meta.get("status") in RISK_STATUS, f"{name}: risk status")
            ev = meta.get("evidence") or {}
            rep.check(ev.get("status") in LABELS and ev.get("observed") and ev.get("method"), f"{name}: evidence block")
            rep.check(all(a in affects_ok for a in meta.get("affects", []) or []), f"{name}: unknown affects id")
            rep.check(re.fullmatch(r"Owner|SA|MA-[A-Za-z0-9]+", str(meta.get("follow_up_owner"))) is not None,
                      f"{name}: follow_up_owner must be Owner, SA or MA-<module>")


def check_secrets(root: Path, rep: Report) -> None:
    for path in sorted(root.rglob("*")):
        if ".git" in path.parts or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in SECRET_PATTERNS:
            hit = pattern.search(text)
            rep.check(hit is None, f"possible secret in {path.relative_to(root)} (pattern {pattern.pattern[:30]}...)")


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parents[1]
    rep = Report()
    steps = [("governance", lambda: check_governance(root, rep))]
    known: dict = {}

    def registries() -> None:
        known.update(check_registries(root, rep))

    steps += [("registries", registries), ("records", lambda: check_records(root, rep, known)),
              ("secrets", lambda: check_secrets(root, rep))]
    for name, fn in steps:
        before = len(rep.failures)
        try:
            fn()
        except Exception as exc:  # a crash in one group is a failure, not a silent pass
            rep.check(False, f"{name}: check crashed: {type(exc).__name__}: {exc}")
        print(f"[{'ok' if len(rep.failures) == before else 'FAIL'}] {name}")
    print(f"passed checks: {rep.passes}, failures: {len(rep.failures)}")
    for failure in rep.failures:
        print("  -", failure)
    return 1 if rep.failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
