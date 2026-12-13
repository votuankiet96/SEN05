---
id: RISK-005
type: risk
title: "DE outputs and OE records/config share one Redis instance"
category: operations
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "INFO keyspace and CLIENT LIST on og18 :6380 (db0 DE, db3/db4 used by OE connections); db semantics INFERRED from notes"}
affects: [og18-6380, DE, OE]
principles: [DP08, DP10]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

og18 :6380 holds DE outputs (db0) and, per notes, OE order records (db3) and configuration (db4). OE holds 28-33 connections to it.

## Why it matters

One instance is a shared failure and maintenance domain for signal generation and order management. Ownership and reconciliation with broker records need confirmation by the OE module.

## Handling so far

Recorded only; needs confirmation from DE and OE owners. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
