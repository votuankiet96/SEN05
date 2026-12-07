---
id: RISK-006
type: risk
title: "WE Redis 6379 is non-persistent and restarted by package upgrades"
category: operations
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "CONFIG GET save/appendonly on OG8 :6379; needrestart.conf without redis override; incidents 2026-10-08, 2026-10-23, 2026-12-04 from notes (INFERRED)"}
affects: [OG8-6379, WE, BO]
principles: [DP05]
follow_up_owner: MA-WE
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Past signals and BO profiles on OG8 :6379 vanish on restart; we-worker does not detect a restart that happens without a connection error and must be reloaded by hand (about 38 minutes).

## Why it matters

BO20 reads db0; an unnoticed empty or partial db0 would silently change backtest inputs.

## Handling so far

Recorded only. Relevant to the AGE design: a system Redis unit for 6381 would be exposed to the same restarts. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
