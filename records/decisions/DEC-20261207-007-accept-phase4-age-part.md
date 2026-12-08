---
id: DEC-20261207-007
type: decision
title: "Accept Phase 4, AGE part (P4-AGE); commit 2ceadf3 becomes the released revision"
class: D3
status: approved
module: AGE
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the IE session, recorded by the IE session (received 2026-12-08, exact time not recorded).
    Attributed, not authenticated. "Tôi phê duyệt P4-AGE tại commit: 2ceadf31420fafda906c22aabd438a1d6b5020aa"
    The Owner also stated that the SA completed an independent review and recommends release; the review report
    itself is not stored in this repository.
subject_revision: {kind: git-commit, value: 2ceadf31420fafda906c22aabd438a1d6b5020aa}
scope: "Phase 4 AGE part: conventions, module-aware context and updates, CLAUDE.md change notice, registry corrections; P4-AGE becomes the released revision. Excludes the WE part of Phase 4."
date_proposed: "2026-12-07"
date_decided: "2026-12-08"
supersedes: []
related: [DEC-20261207-006, RISK-008]
---

## Context

The IE built the AGE part of Phase 4 and tested it in isolation (clone with its own `released` and a throwaway Redis;
results in design/session_integration.md §7). The Owner approved the commit by hash.

## Decision

The git branch `released` is moved to the commit above, then `age_redis.py publish` republishes it to Redis. The WE
`settings.json` template in design/session_integration.md is the AGE side's deliverable for the WE part.

## Consequences and limits

- Provenance is P1: the quote is attributed to the Owner, not authenticated.
- Documentation corrections requested after the SA review are committed after the released commit; they do not change
  published keys.
- The WE part (hooks in the WE workspace) is done by the WE MA and is not covered by this decision. The independent
  copy of the repository stays deferred (RISK-017).

## Log

- 2026-12-08: recorded as approved (P1) by the IE session (Sonnet) from the Owner's statement quoted above.
