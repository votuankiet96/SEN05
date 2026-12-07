---
id: DEC-20261207-004
type: decision
title: "Accept the corrected Phase 1; commit a4a6ceb is the released governance revision (v1.2)"
class: D3
status: approved
module: AGE
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the IE session on 2026-12-07, received before 12:55Z (exact receipt time not recorded),
    recorded by the IE session. Attributed, not authenticated.
    "Tôi chính thức phê duyệt commit `a4a6cebe29cbeefd2d16d770d891b50647d977db` và nghiệm thu Phase 1 của AGE
    theo kết quả Independent Acceptance Review của System Architect."
subject_revision: {kind: git-commit, value: a4a6cebe29cbeefd2d16d770d891b50647d977db}
scope: "Accept corrected Phase 1; commit a4a6cebe29cbeefd2d16d770d891b50647d977db becomes the released governance revision. Excludes Phase 2 deployment."
date_proposed: "2026-12-07"
date_decided: "2026-12-07"
supersedes: [DEC-20261207-001]
related: [TASK-20261207-001, TASK-20261207-002, DEC-20261207-002, DEC-20261207-003]
---

## Context

TASK-20261207-002 corrected Phase 1 (Governance v1.2). The SA performed an Independent Acceptance Review; its
findings were fixed in the commit named above (see the Log of TASK-20261207-002). The review report itself is not
stored in this repository.

## Decision

The Owner accepted the commit named in `subject_revision` and with it Phase 1. Governance v1.2
(SHA-256 `9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419`) is the governance text of that
revision and supersedes the v1.1 design baseline of DEC-20261207-001. The git branch `released` points to the
commit.

## Consequences and limits

- Provenance is P1: the quote is attributed to the Owner, not authenticated.
- `released` is a local git branch; any session of the shared Linux user can move it (RISK-001, RISK-011). It is
  meaningful only together with this decision and the Owner's own copy (RISK-017).
- It moves only on a new Owner approval recorded in a new decision.
- Phase 2 (Redis 6381) and later phases are not authorized by this decision.

## Log

- 2026-12-07: recorded as approved (P1) by the IE session (Sonnet) from the Owner's statement quoted above. The IE
  session did not issue the approval.
