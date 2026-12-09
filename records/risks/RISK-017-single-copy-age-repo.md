---
id: RISK-017
type: risk
title: "AGE repository exists as a single copy on OG8"
category: operations
status: open
severity: medium
evidence: {status: VERIFIED, observed: "2026-12-07", method: "git remote -v empty; repository only under ~/Desktop/sen05_age; VM backup UNKNOWN"}
affects: [OG8, AGE]
principles: [C04, DP05]
follow_up_owner: Owner
pilot_handling: depends
created: "2026-12-07"
updated: "2026-12-09"
related: [RISK-011, TASK-20261207-002, DEC-20261209-002]
---

## Observation

The repository has no remote and exists only under ~/Desktop/sen05_age on OG8. Whether the VM is backed up is UNKNOWN.

## Why it matters

Loss of the repository loses the governance text, decisions, tasks and risks. A copy held by the Owner outside OG8 is also the only independent reference against which the stored governance text can be compared (RISK-011).

## Handling so far

The Owner keeps an independent copy outside OG8 before Phase 2 (Owner direction 2026-12-07). Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded by the IE session (Sonnet) under TASK-20261207-002, from the Owner's direction.
- 2026-12-09: still unresolved, by the Owner's choice (DEC-20261209-002, C4). The Owner deferred the off-VM copy of
  ~/sen05_age_audit to finish the clean-up and portability first; the audit folder is kept whole on OG8.
  - From now on, the following exist only on OG8:
    - the git bundles;
    - the settings backups;
    - the v1.4 package and test logs;
    - the deployment logs.
  - The AGE repository still has no remote.
  - Recorded by MA-AGE session d8b728d9.
