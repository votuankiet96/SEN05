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
updated: "2026-12-07"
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
