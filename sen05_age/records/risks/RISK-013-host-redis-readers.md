---
id: RISK-013
type: risk
title: "HOST 10.11.12.5 reads OG8 and og18 Redis for an unknown purpose"
category: security
status: open
severity: low
evidence: {status: VERIFIED, observed: "2026-12-07", method: "CLIENT LIST on OG8 :6379 (INFO, SCAN db0, HSCAN db15) and og18 :6379 (INFO)"}
affects: [HOST, OG8-6379, og18-6379]
principles: [C07]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

The virtualization host keeps open Redis connections to two VMs. The program and purpose are UNKNOWN.

## Why it matters

An unregistered reader of research and production data stores; possibly a monitoring or browsing tool.

## Handling so far

Recorded only; Owner to identify. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
