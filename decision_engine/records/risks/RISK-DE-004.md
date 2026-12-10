---
id: RISK-DE-004
title: Audit check C reports false failures for signals older than retention
severity: low
status: open
owner: MA-DE
created: 2026-12-10
evidence: ["audit 2026-12-06 (Claude notes): audit_data.py start not bounded by retention_seconds"]
---
Viewer only. Proposed one-line bound; would also allow removing RULE_LIVE_SINCE and RESULT_TTL_CHANGED_AT later.
Owner 06/12: record, do not fix yet.
