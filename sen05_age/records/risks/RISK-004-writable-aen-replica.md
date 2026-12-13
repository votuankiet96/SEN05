---
id: RISK-004
type: risk
title: "AEN replica on og18 accepts writes"
category: integrity
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "INFO replication on og18 :6379: role slave, slave_read_only 0"}
affects: [og18, og18-6379, DE]
principles: [DP01, DP09]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

The replica that feeds DE live candles is writable.

## Why it matters

A local write (by mistake or by a tool) would make DE's input differ from the AEN master without any error. This is a potential integrity risk, not evidence of corruption.

## Handling so far

Recorded only. Changing replication settings on og18 is a production change (D3). Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
