---
id: RISK-012
type: risk
title: "BO20 backtests may use zero commission"
category: economics
status: open
severity: medium
evidence: {status: INFERRED, observed: "2026-12-07", method: "Audit note of 2026-12-04 (FTMO account run): BO20 commission 0 on every trade, swap present"}
affects: [BO]
principles: [DP13, DP09]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

An earlier audit reported zero commission in BO20 results while the live account paid commission.

## Why it matters

If confirmed, backtest results overstate net performance (DP13). Account, instrument and total cost model must be checked before calling it a defect.

## Handling so far

Recorded only; needs BO module confirmation. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
