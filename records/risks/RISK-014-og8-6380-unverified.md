---
id: RISK-014
type: risk
title: "Contents and readers of OG8 Redis 6380 are unverified"
category: data
status: open
severity: low
evidence: {status: INFERRED, observed: "2026-12-07", method: "Unit and DP6 connections VERIFIED; requires credentials not held by WE; 261,227 L_CANDLE_* keys noted on 2026-11-27"}
affects: [OG8-6380, DF]
principles: [DP01]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

OG8 :6380 is attributed to DF live candles, but its current contents and consumers could not be read.

## Why it matters

An unowned store on the AGE host; AGE must not touch it.

## Handling so far

Recorded only. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
