---
id: DEC-20261209-006
type: decision
title: "AGE may govern AI sessions on production hosts after explicit per-host Owner approval; AGE stays independent of production trading systems"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner đồng ý nguyên tắc DEC-20261209-006, cho phép chuẩn bị triển khai AGE trên OE10,
    giữ nguyên điều kiện an toàn và không ảnh hưởng Live Trading. Hoàn tất phê duyệt triển khai cần thiết theo cách
    đơn giản nhất." The proposal is the one committed at e7af61f, review file SHA-256 as in subject_revision.
subject_revision: {kind: sha256, value: ae710570588e65ddf0fd75d884dbaf82371d031b6f2be4caafadc395410dce67}
scope: >
  The meaning of the Level 5 sentence "Production is excluded from the AGE pilot." (governance v1.4, Security
  boundaries; source line 221) and of the registry boundary of module OE "Production; AGE pilot excluded", until the
  next governance revision. No change to governance text, registry, runtime or kit.
  Principle (the Owner's words): "AGE may govern AI sessions on production hosts following explicit Owner approval.
  AGE must remain operationally independent of production trading systems and must not become a runtime dependency
  of any live trading process."
  Not approved by this decision: any deployment on a production host (each host needs its own D3 decision).
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-005, DEC-20261209-007, TASK-20261208-004, RISK-001]
---

## Context

The Owner agreed in principle that AGE may govern AI sessions on production hosts, and asked:
- to review the position, scope and authority of "Production is excluded from the AGE pilot";
- to propose a minimal controlled change if needed;
- not to change governance or runtime yet.

The next deployments are OE (Windows) and the DE host og18 (Linux), both production hosts. The review is in
`records/evidence/DEC-20261209-006/review_2026-12-09.md`.

## Decision

1. **Until the next governance revision, the L5 sentence and the OE registry boundary mean the following:**
   - **Pilot work.** The AGE pilot changes no production system. No trading process, service, configuration or
     connection is stopped, restarted or changed, and AI work on production remains D3.
   - **Governing sessions.** AGE may govern the AI sessions of a user account on a production host. This requires
     a D3 decision of the Owner for that host.
   - **Independence.** AGE must remain operationally independent of production trading systems and must never
     become a runtime dependency of a live trading process.
2. **Each production-host deployment decision must:**
   - use the approved universal kit unchanged;
   - rest on a read-only host survey (`host_survey.md`) showing that no trading process, service, scheduled task or
     cron job starts Claude Code under the account to be governed, or name how such automation is excluded;
   - record that the kit writes only that account's Claude user settings, `<base>` and `~/sen05_age_audit`;
   - name the host's `catchup.md` as the place that tells its sessions, in injected text, that AGE is approved
     there.
3. **At the next governance revision**, the L5 sentence and the OE boundary are replaced by the principle text. The
   same revision carries the registry items of the registry review: the stale "planned" wording, the AGE primary-host
   note, roles.yaml, and the OE and DE workspace fields once confirmed. Every host then installs once.

## Consequences

- No reinstall on OG8 or BO20.
- Sessions on OE and og18 will still read the L5 sentence until the revision. Their `catchup.md` and the host
  decision state the Owner's approval. A session that reports the conflict before acting is behaving correctly.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 at the Owner's request. Governance, registry and runtime
  unchanged.
- 2026-12-09: approved by the Owner (P1, quoted above), with leave to prepare the OE10 deployment. The first
  production-host decision is DEC-20261209-007. Its read-only check for automation that starts Claude Code is the host
  survey of item 2; the installer's own checks cover the other survey items.
