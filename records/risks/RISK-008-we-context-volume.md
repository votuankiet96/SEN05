---
id: RISK-008
type: risk
title: "WE CLAUDE.md is 896 KB of history loaded as mandatory context"
category: governance
status: mitigating
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "stat on ~/Desktop/wisdom_engine/CLAUDE.md (896,222 bytes); 147 auto-memory files for that directory (2 added by the Phase 1 session)"}
affects: [WE]
principles: [C07, C06]
follow_up_owner: MA-WE
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-08"
related: [TASK-20261207-001, DEC-20261207-007]
---

## Observation

Project instructions are a chronological history log. Auto-memory is keyed by working directory, so every session opened in the WE directory shares the same instructions and memory.

## Why it matters

This conflicts with Level 5 context layers (mandatory / relevant / on-demand). It is unknown how much of the file a session actually loads. Separate role sessions in the same directory would share memory.

## Handling so far

Recorded only. Phase 4 (knowledge migration) archives and classifies, preserving the original. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-07: WE auto-memory also holds an outdated AGE note (v1.0, 'CHƯA làm gì', written 05:39 UTC). Not changed by AGE; for Phase 4 migration.
- 2026-12-08: mitigating (by the IE session, on the Owner's instruction). P4-AGE delivers module-aware context and a CLAUDE.md change notice so a session gets the released knowledge and the changes to the project CLAUDE.md without relying on the 896 KB file alone. Not closed until the WE test is completed. The validator has no status `mitigated`; `mitigating` is the closest allowed value.
