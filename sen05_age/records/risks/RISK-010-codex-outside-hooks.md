---
id: RISK-010
type: risk
title: "Codex sessions are outside Claude Code hooks and settings"
category: governance
status: open
severity: medium
evidence: {status: INFERRED, observed: "2026-12-07", method: "Codex processes observed on OG8; Codex configuration and hook support not examined"}
affects: [OG8, WE, AGE]
principles: [C07]
follow_up_owner: SA
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Governance delivered through Claude Code hooks would not reach Codex sessions.

## Why it matters

A tool-neutral, plain-file retrieval path is needed (Level 5 Concurrency and handoff). Codex capabilities on OG8 are UNKNOWN.

## Handling so far

Recorded only. Addressed in design/session_integration.md. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
