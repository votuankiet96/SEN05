---
id: RISK-009
type: risk
title: "Several AI agents work in the WE tree without coordination"
category: integrity
status: open
severity: high
evidence: {status: VERIFIED, observed: "2026-12-07", method: "ps and /proc/<pid>/cwd: two Claude Code processes in ~/Desktop/wisdom_engine and Codex processes on OG8; another session ran in-place mutation tests that temporarily rewrote dashboard files"}
affects: [WE, OG8]
principles: [C07, C08, C04]
follow_up_owner: MA-WE
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Agents edit, test and temporarily mutate the same files with no task ownership or locking.

## Why it matters

A session can read, test or commit another session's half-finished or mutated file without knowing it.

## Handling so far

Recorded only. Task ownership and worktree isolation are designed in design/task_management.md for later phases. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-07: `design/task_management.md`, cited above, was merged into `design/approval_and_tasks.md` (TASK-20261207-002); the old text is in git at 6a2bb85.
