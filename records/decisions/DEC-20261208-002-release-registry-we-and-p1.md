---
id: DEC-20261208-002
type: decision
title: "Release AGE commit 263ca0c: WE registry record after baseline 444897a and the P1 definition"
class: D3
status: approved
module: AGE
proposer: {role: SA, instance: "SA session (Opus, Phase 5) on OG8", session: null, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the IE session, 2026-12-08 (exact receipt time not recorded). Attributed, not authenticated.
    "Tôi phê duyệt phát hành commit AGE: 263ca0cab8b8f6b57d2b4b5e30a49cc4697f4562"
subject_revision: {kind: git-commit, value: 263ca0cab8b8f6b57d2b4b5e30a49cc4697f4562}
scope: >
  263ca0c becomes the released revision. Approved content: the WE record in registry/modules.yaml after the WE
  core_engine baseline 444897a, and the adjusted definition of provenance P1 (design/approval_and_tasks.md,
  records/README.md, records/templates/decision.md) as designed by the SA. No change of D1/D2/D3 authority or of
  the pilot limits; no change of code, schema, governance levels or the WE workspace.
date_proposed: "2026-12-08"
date_decided: "2026-12-08"
supersedes: []
related: [DEC-20261207-007, DEC-20261208-001, RISK-007]
---

## Context

Between released 2ceadf3 and 263ca0c the SA committed the Phase 4 completion record (DEC-20261208-001), RISK-007 and
RISK-008 updates, the WE registry record and the P1 definition. Of the published keys only `registry:modules` differs;
`governance/`, `roles/`, `tools/` and `.claude/` are identical to the released revision.

## Decision

The git branch `released` is moved to the commit above, then `age_redis.py publish` republishes it to Redis.

## Consequences and limits

- Provenance is P1: the quote is attributed to the Owner, not authenticated.
- The WE record's `verification.status` is INFERRED (weakest level of the entry; WE's own facts are VERIFIED in the
  WE verification file, the cross-module notes are INFERRED).
- The P1 definition lives in design and records documents, which Redis does not serve.

## Log

- 2026-12-08: recorded as approved (P1) by the IE session (Sonnet) from the Owner's statement quoted above.
