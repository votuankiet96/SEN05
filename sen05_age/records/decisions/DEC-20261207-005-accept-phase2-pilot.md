---
id: DEC-20261207-005
type: decision
title: "Accept the Phase 2 pilot (AGE Redis 6381); commit 310d811 becomes the released revision"
class: D3
status: approved
module: AGE
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Two Owner statements to the IE session on 2026-12-07, recorded by the IE session. Attributed, not authenticated.
    (a) Authorization of Phase 2, received before 13:03Z (the time of the first Phase 2 change; exact receipt time not
    recorded): "Tôi phê duyệt triển khai Phase 2 — Central Redis của AGE." In the same message the Owner deferred the
    independent backup and asked for no further TASK, DEC or commit during deployment.
    (b) Approval of the Phase 2 commit, received before 13:25Z (time of the check; exact receipt time not recorded):
    "Tôi phê duyệt commit `310d8119f0a663f3a96ec73dfd341d8f83a396b9` và đồng ý với cả ba điều chỉnh bạn đề xuất cho Phase 3."
subject_revision: {kind: git-commit, value: 310d8119f0a663f3a96ec73dfd341d8f83a396b9}
scope: "Phase 2 pilot accepted; commit 310d8119f0a663f3a96ec73dfd341d8f83a396b9 becomes the released revision. Governance v1.2 is unchanged."
date_proposed: "2026-12-07"
date_decided: "2026-12-07"
supersedes: []
related: [DEC-20261207-004]
---

## Context

Phase 2 deployed the AGE Redis (127.0.0.1:6381, user unit `age-redis.service`) and `tools/age_redis.py`. At the
Owner's direction the deployment had no TASK, DEC or commit. The SA's quick check found the tool and the updated
registry and design files uncommitted, so Redis distributed a registry that still said 6381 was not deployed.
The commit above contains them.

## Decision

The Owner approved the commit above. The git branch `released` is moved to it, then `age_redis.py publish`
republishes it to Redis.

## Consequences and limits

- Provenance is P1: the quotes are attributed to the Owner, not authenticated.
- The Owner deferred the independent copy of the repository; RISK-017 stays open.
- Phase 3 (session integration) is not covered by this decision; its result needs its own approval.

## Log

- 2026-12-07: recorded as approved (P1) by the IE session (Sonnet) from the Owner's statements quoted above.
