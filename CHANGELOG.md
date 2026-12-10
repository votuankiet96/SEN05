# Changelog

Governance text versions (`VERSION: version`) and repository formats (`VERSION: repo_schema`) are tracked
separately. Entries describe what changed and who proposed it; they are not approvals.

## 1.6 — candidate (DEC-20261210-001)

Requested by the Owner after the records share was removed (DEC-20261209-011 revoked); text by MA-AGE (attributed,
not authenticated). Levels 1 to 4 and TD are unchanged.

- Governance (preamble, Level 5): the read-only records share is removed; sessions on other hosts receive a Global
  Record as text from the Owner; Global and Local Records otherwise unchanged.
- Role cards: IE 0.4 (a Global decision on another host is the text the Owner provides); governance_version 1.6.
- Tool: one text line of the RETRIEVAL block in `tools/age.py`; no logic change.
- Records: `records/README.md` follows Level 5.

## 1.5 — candidate (DEC-20261209-012, Gate 1; DEC-20261209-011)

Plan by MA-AGE, approved by the Owner at Gate 1 (attributed, not authenticated). Levels 1 to 4 and TD are unchanged.

- Governance (preamble, Level 5): records are Global (OG8, read through a read-only share) or Local (module
  workspace, beside catchup.md) with module-prefixed IDs; only approved records are acted on; an unreadable Global
  Record is UNKNOWN and pauses only dependent work; one MA session per workspace updates catchup.md; IE hands over
  in the task record, SA in audit evidence and risks.
- Role cards: MA 0.4, SA 0.4, IE 0.3 (record locations, IE verification of the decision it works under).
- Tool: one text line of the RETRIEVAL block in `tools/age.py`; no logic change.
- Records: `records/README.md` names Global and Local Records and the Local ID formats.

## 1.4 — candidate (TASK-20261208-004; not merged, not released, not installed)

Plan by MA-AGE, audited by the SA, approved by the Owner for the candidate stage only (DEC-20261208-009; attributed,
not authenticated). Levels 1 to 4 are unchanged.

- Governance: sessions load from an installed release package built from `released` and approved by its digest; the
  Redis pilot mirror is retired; one package for Linux and Windows.
- Tool: `tools/age_redis.py` became `tools/age.py` (Python stdlib): `build`, `install`, `verify`, `rollback`,
  `uninstall`, `export-evidence`; gate watchdog; Windows process check; state in the install folder. Removed: `publish`,
  `check`, `context`, `AGE_TASK`, `--global`, `--module`, loading through git.
- Added `package/`, `tools/age_deploy.sh`. Removed `tools/age_remote.py`, `.claude/settings.json`, `design/redis_6381.md`.

## 1.3 — released 2026-12-08 (TASK-20261208-003; DEC-20261208-008)

Plan by MA-AGE, audited by the SA, approved by the Owner for the candidate stage only (DEC-20261208-007; attributed,
not authenticated). Levels 1, 2 and 3 are unchanged.

- Governance: the SA is the Senior Auditor with no approval authority in the pilot; D2 is approved by the Owner after SA
  review; only the Owner designates a session's role; sessions load from the git branch `released` and the loaded version
  is checked before actions; `catchup.md` per workspace.
- Tool: session paths read git, not Redis; load-completeness markers; `hook --gate` (PreToolUse), `--global`, role
  designation and confirmation; part 4 shows measured facts and `catchup.md`; `install [--check]`. `AGE_ROLE` removed.
- Known consequence: `tools/age_remote.py` (unchanged, not deployed) can still read, but its `role` command is now
  refused, because a remote session cannot receive a designation.

## 1.2 / repo_schema 0.2 — Phase 1 correction (TASK-20261207-002)

Drafted by the SA session and implemented by the IE session (Sonnet); approved by the Owner in
DEC-20261207-003 (attributed, not authenticated). Guided by Minimum Necessary Complexity, KISS, YAGNI, DRY and
Proportional Reasoning. Awaiting Owner acceptance of the resulting commit.

- Added: Governance v1.2 (systems thinking and simplicity in Level 3; External Architecture Advisor in Level 4;
  direct-approval acceptance gate), `tools/age_split.py`, `tools/test_age_check.py`, role `Advisor`,
  RISK-017, `design/approval_and_tasks.md`, a `## Handoff` section in the task template, an RDP access path.
- Changed: v1.1 moved to `governance/source/history/`; levels regenerated from v1.2 (Levels 1–2 unchanged);
  `VERSION` no longer stores approval state; validator checks that an approved decision binds an existing
  commit or file digest; evidence labels of mixed registry entries lowered to INFERRED; role cards 0.2;
  `design/redis_6381.md` rewritten as a flat-key, single-publisher design; README gains "Security reality".
- Removed: signature-based approval and the two higher provenance levels, `state` and `owner_signed_release`, handoff records and
  template, the per-release key scheme, `design/approval_and_decisions.md`, `design/task_management.md`,
  `design/publication_and_bootstrap.md`, `design/phase2_plan.md`.

## [Unreleased] — Phase 1 Governance Foundation (2026-12-07)

Proposed by the OG8 WE Claude Code session acting under the Owner's Phase 1 request (not as SA).

- Created this independent local repository at `~/Desktop/sen05_age` (no remote).
- Stored v1.1 (current design baseline) and v1.0 (superseded) verbatim, with SHA-256 digests.
- Split v1.1 into seven byte-exact parts: preamble, Levels 1–5, technical direction.
- Added registries (systems, modules, roles), record formats and templates (decision, task, risk, handoff),
  seed records (DEC-20261207-001/002, TASK-20261207-001, RISK-001…RISK-016), role cards (SA, MA, IE),
  design notes (approval and decisions, task management, Redis 6381, publication and bootstrap,
  session integration, Phase 2 plan) and the read-only validator `tools/age_check.py`.
- repo_schema 0.1.

## 1.1 — design baseline (2026-12-07)

Owner accepted the OG8 technical review. Levels 1–2 unchanged. Clarified decision classes (D1 research,
D2 shared outputs, D3 production/security/governance), added work modes, approval provenance, concurrency
and handoff, security boundaries, revised rollout (6 steps) and acceptance gates. Source:
`governance/source/SEN05_AGE_Governance_v1.1.md`. Not a signed release.

## 1.0 — design draft (superseded)

Initial five-level framework agreed between the Owner and an AI Architect. Source:
`governance/source/history/SEN05_AGE_Governance_v1.0.md`.
