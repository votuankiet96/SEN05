---
id: RISK-015
type: risk
title: "Backtest data (DF/SQL) and live data (AEN) come from independent sources"
category: data
status: open
severity: medium
evidence: {status: INFERRED, observed: "2026-12-07", method: "Earlier measurements in notes: about 0.5% of bars differ in OHLC between AEN and SQL (2026-10-28); BTC bar-for-bar equal (2026-10-25)"}
affects: [DF, AEN, WE, DE, BO]
principles: [DP09, DP01]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Research and backtests use DF candles from SQL; live decisions use AEN candles. Their upstream provenance and equivalence are not established.

## Why it matters

Backtest-live differences may come from data rather than strategy code; comparisons must check provenance, timestamps and OHLC first.

## Handling so far

Recorded only. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
