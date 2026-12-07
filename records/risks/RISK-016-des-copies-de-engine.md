---
id: RISK-016
type: risk
title: "DES carries a copy of the DE engine"
category: integrity
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "core_engine/src/wes_module contains the replay engine; notes of 2026-12-07 record a resync with live DE"}
affects: [DES, DE, WE]
principles: [DP09]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

The replay engine in WE is a copy of DE code rather than a shared component.

## Why it matters

Any change in DE silently makes replay results diverge from live behaviour until DES is resynchronised. This is a cross-module dependency (D2) without a recorded contract.

## Handling so far

Recorded only. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
