---
id: RISK-003
type: risk
title: "Stored GitHub credential usable by every OG8 session"
category: security
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "git config --global shows credential.helper=store; ~/.git-credentials exists (mode 600); contents not read"}
affects: [OG8, WE, AGE]
principles: [C04, C05]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

A stored credential lets any process of the shared account push to remote repositories without prompting.

## Why it matters

'Do not push' is therefore a behavioural rule only. The scope of the credential (which repositories, which permissions) is UNKNOWN.

## Handling so far

Recorded only. The AGE repository has no remote configured. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
