---
id: DEC-20261213-002
type: decision
title: "Publish the AGE repository as folder sen05_age/ on main of the public GitHub repository votuankiet96/SEN05"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: 2070e763-5de0-4d99-ba18-b331a5db08c1, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner to MA-AGE session 2070e763, 2026-12-13 (attributed, not authenticated; RISK-011): "Hãy push folder sen05_age
    đó lên main nhé: https://github.com/votuankiet96/SEN05". MA-AGE then reported, verified read-only, that the
    repository is public (GitHub API visibility: public) and that the AGE repository holds internal IP addresses (23
    files), the Redis and host layout and 19 risk records describing security weaknesses (RISK-001 to RISK-019), and
    asked how to proceed with four options (make private first, recommended; push to public now; push a reduced copy;
    do not push). The Owner chose "Push ngay lên repo public".
subject_revision: {kind: git-commit, value: a6807628c8d9d47e0903a276c36101dcbc83ab41}
scope: >
  One push: the history of the AGE repository main (up to a6807628 plus the commit adding this record) is added with
  git subtree under the prefix sen05_age/ on main of https://github.com/votuankiet96/SEN05, in a separate clone,
  fast-forward only, no force, no other branch or file of that repository changed. The AGE repository on OG8 gets no
  remote; it stays the authoritative original (S03). Later pushes need a new Owner request.
date_proposed: "2026-12-13"
date_decided: "2026-12-13"
supersedes: []
related: [DEC-20261213-001, RISK-001, RISK-002, RISK-003, RISK-004, RISK-017, RISK-019]
---

## Context

The AGE repository had one copy, on OG8, with no remote (RISK-017). The Owner asked to put it on the SEN05 GitHub
repository, which holds the trading modules as top-level folders.

## Decision

Publish as above, on the Owner's informed choice. The Owner accepted the public disclosure of internal addresses, the
infrastructure layout and the security risk records.

## Consequences and limits

- Public and not fully reversible: deleting files later leaves them in Git history, forks and caches.
- The risk records RISK-001 to RISK-019 become a public description of weaknesses of the trading infrastructure;
  none of them is fixed by this decision.
- The GitHub copy is a published copy, not the authoritative original; it does not change how AGE loads governance
  (installed package, no network).
- The push uses the Git credential stored on OG8 (RISK-003).

## Log

- 2026-12-13: proposed and approved in the same exchange, as quoted above.
