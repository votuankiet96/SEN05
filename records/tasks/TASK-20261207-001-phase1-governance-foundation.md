---
id: TASK-20261207-001
type: task
title: "Phase 1 — Governance Foundation"
module: AGE
class: D3
mode: owner-directed
status: done
owner_role: Owner
assignee: {role: null, instance: "OG8 WE Claude Code session (no AGE role)", session: null}
approval: DEC-20261207-002
workspace: {path: "~/Desktop/sen05_age", branch: main, base_revision: null}
scope:
  allowed:
    - "Create and edit files inside ~/Desktop/sen05_age"
    - "Initialise a local git repository there and commit locally (no remote, no tags, no signatures)"
    - "Read-only inspection of OG8 and, through existing keys, read-only commands on og18/BO20/OE"
  forbidden:
    - "Any change to ~/Desktop/wisdom_engine, existing CLAUDE.md files, Claude/Codex settings"
    - "Any change to Redis 6379/6380, deploying Redis 6381"
    - "Services, SSH, network, production, git push, Owner signatures or approvals"
acceptance_criteria:
  - "Repository created at a verified, previously unused path"
  - "Five levels stored as structured, versioned documents with changelog; text provably identical to the approved source"
  - "Registries: systems, modules, roles, decisions, tasks, risks"
  - "Role cards: SA, MA, IE"
  - "Design: approval recording/verification, D1-D3 classification, task management"
  - "Technical design prepared for Redis 6381, bootstrap, hooks, session start (Phases 2-3)"
  - "Validator passes; nothing outside the AGE directory changed"
created: "2026-12-07"
updated: "2026-12-07"
related: [DEC-20261207-001, DEC-20261207-002]
---

## Plan

1. Verify the target path; create the directory and a local git repository.
2. Store v1.1 and v1.0 verbatim; split v1.1 into byte-exact level files with digests.
3. Write registries, record formats, seed records, role cards and design notes.
4. Write a read-only validator; run it, plus negative tests on a scratch copy.
5. Check that nothing outside the AGE directory changed; commit locally; report and stop.

## Evidence

See the Phase 1 report delivered to the Owner on 2026-12-07 and the output of `python3 -I tools/age_check.py`.

Added by the IE session (Sonnet) under TASK-20261207-002 on 2026-12-07, run on the corrected working tree
before commit Y (git HEAD at that time = the commit of TASK-20261207-002 `proposed`).

Validator, `python3 -I tools/age_check.py` (VERIFIED, exit 0):

```text
[ok] governance
[ok] registries
[ok] records
[ok] secrets
passed checks: 841, failures: 0
source_sha256: 9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419
HEAD: 2060153f4c094418bb15b48cc4a24a0179ec904f
```

Tests, `python3 -I tools/test_age_check.py` (VERIFIED, all passed, including the known-limit test):

```text
----------------------------------------------------------------------
Ran 21 tests in 8.056s

OK
```

Boundary check: "SA review 2026-12-07: in 06:02–06:15 UTC the only files changed outside the AGE directory were the Phase 1 session scratchpad, the XFCE desktop icon cache and WE we_run.log (written by we-worker); method: file mtimes (INFERRED attribution)"

## Open questions and blockers

Listed in `design/phase2_plan.md` (open questions) and the Phase 1 report.

## Handoff

Done. Nothing is unfinished or uncommitted for this task. Final verification is recorded in the Evidence of TASK-20261207-002.

## Log

- 2026-12-07: created by the OG8 WE Claude Code session; status set to review after Phase 1 work.
- 2026-12-07: evidence added by IE under TASK-20261207-002; mode field retired in repo_schema 0.2, kept here as history.
- 2026-12-07: `design/phase2_plan.md`, cited above, was replaced by `design/redis_6381.md` (TASK-20261207-002); the old text is in git at 6a2bb85.
- 2026-12-07: set to done. Owner approved commit a4a6cebe29cbeefd2d16d770d891b50647d977db and accepted Phase 1 (DEC-20261207-004, P1, attributed, not authenticated).
