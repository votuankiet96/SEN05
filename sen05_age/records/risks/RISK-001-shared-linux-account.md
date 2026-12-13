---
id: RISK-001
type: risk
title: "All AI sessions share one Linux account"
category: security
status: open
severity: high
evidence: {status: VERIFIED, observed: "2026-12-07", method: "id, ps: every Claude Code and Codex process on OG8 runs as the same user (member of group sudo)"}
affects: [OG8, WE, AGE]
principles: [C04, C05]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-09"
related: [TASK-20261207-001]
---

## Observation

Every AI session on OG8 runs as the same OS user. Files, SSH keys, git credentials and Redis passwords readable by one session are readable by all.

## Why it matters

Hooks, permission settings and Redis ACLs can guide behaviour but cannot separate roles: any session can edit the files that configure another session or read its credentials. Role authority is therefore behavioural, not enforced.

## Handling so far

Recorded only. Level 5 'Security boundaries' states that the first two control layers are not a hard boundary. OS-level separation is a separate D3 infrastructure project. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-09: AGE v1.4 (SA final audit condition A2, TASK-20261208-004 Evidence, DEC-20261208-011).
  - The per-call gate compares only the manifest digest with `install.json`.
  - A changed `age.py`, or a consistent rewrite of the installed files, `MANIFEST.json` and `install.json` by any
    session of this account, is not detected.
  - `install.json` is the root of trust and is writable by every session.
  - Detection covers accidental damage and incomplete installs only.
  - A nested Claude session launched detached (`setsid`, double fork) breaks the process chain and is not detected,
    on Linux and on Windows.
