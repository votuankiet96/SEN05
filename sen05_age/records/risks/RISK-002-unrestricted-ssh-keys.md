---
id: RISK-002
type: risk
title: "SSH keys from OG8 to og18, BO20 and OE accept arbitrary commands"
category: security
status: open
severity: high
evidence: {status: VERIFIED, observed: "2026-12-07", method: "Phase 1 ran hostname/ver/systemctl/ss through each key; no forced command replaced them"}
affects: [OG8, og18, BO20, OE]
principles: [C04, C05, DP08, DP10]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Key-based SSH from the shared OG8 account to two production hosts (og18, OE) and to BO20 executes any command. 'Read-only' access is a working convention.

## Why it matters

Any OG8 session, or anything that obtains the shared account, can change production hosts. This contradicts 'Right to know does not imply right to modify' at the technical level and weakens DP08 research-production separation.

## Handling so far

Recorded only. Restricting keys (command=, separate keys per purpose) touches production access and is D3. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
