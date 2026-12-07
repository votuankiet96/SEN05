---
id: DEC-20261207-006
type: decision
title: "Accept the Phase 3 pilot (session integration); commit 719062c becomes the released revision"
class: D3
status: approved
module: AGE
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the IE session on 2026-12-07, recorded by the IE session (exact receipt time not recorded).
    Attributed, not authenticated. "Tôi chính thức phê duyệt Phase 3 tại commit: 719062c4cbc8f8ae1943fef989e93542cbd6ce81"
    and "Tôi đồng ý chấp nhận rủi ro trộn phiên bản giữa các hooks trong giai đoạn pilot và chưa cần bổ sung cơ chế xử lý."
subject_revision: {kind: git-commit, value: 719062c4cbc8f8ae1943fef989e93542cbd6ce81}
scope: "Phase 3 pilot accepted (SessionStart hooks, UserPromptSubmit fallback and update, role per session); commit 719062c4cbc8f8ae1943fef989e93542cbd6ce81 becomes the released revision. Governance v1.2 is unchanged. Excludes Phase 4."
date_proposed: "2026-12-07"
date_decided: "2026-12-07"
supersedes: []
related: [DEC-20261207-005]
---

## Context

Phase 3 added project hooks (`.claude/settings.json`) and `tools/age_redis.py hook`. The first VS Code test failed
because SessionStart hooks do not fire in a process started before the settings file existed; the fix added a
UserPromptSubmit fallback. The Owner's later VS Code test (session 457213d2) passed; its transcript showed four
parts of one commit at startup and again after compaction, role kept, no duplicate load.

## Decision

The Owner approved the commit above. The git branch `released` is moved to it, then `age_redis.py publish`
republishes it to Redis. The Owner accepts, for the pilot, the risk that the four parallel hooks read different
versions if a publish lands during their start (each part's header shows its commit); no mechanism is added.

## Consequences and limits

- Provenance is P1: the quotes are attributed to the Owner, not authenticated.
- The Owner keeps the independent copy of the repository deferred; RISK-017 stays open.
- Phase 4 (WE integration) is not authorized by this decision.

## Log

- 2026-12-07: recorded as approved (P1) by the IE session (Sonnet) from the Owner's statement quoted above.
