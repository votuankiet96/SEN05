---
id: DEC-20261208-005
type: decision
title: "Approve TASK-20261208-001 (WE M14) and TASK-20261208-002 (WE M15) with integration by IE-3, at AGE commit 32b61f3"
class: D1
status: approved
module: WE
proposer: {role: MA, instance: "MA-WE (Opus 5.5) on OG8", session: 80ddf2a5-e8a2-4917-a169-b770d617674b, host: OG8}
approver: {role: MA, identity: "MA-WE session 80ddf2a5-e8a2-4917-a169-b770d617674b (Opus 5.5)"}
provenance:
  level: P1
  evidence: >
    Approval statement of the MA-WE session (role MA recorded in AGE for session
    80ddf2a5-e8a2-4917-a169-b770d617674b), 2026-12-08, given in that session. Attributed, not authenticated.
    "MA-WE phê duyệt D1: TASK-20261208-001 (M14) và TASK-20261208-002 (M15) đúng như bản tại commit AGE
    32b61f38c6d130f0f7653da895697f934ffc3e4d, với phạm vi, tiêu chí nghiệm thu và quy trình tích hợp bởi IE-3 ghi
    trong hai file task."
    Owner instruction to that session, same day: "Tôi đồng ý với đề xuất điều chỉnh của SA. Tôi cho phép MA-WE sửa
    TASK-20261208-001, TASK-20261208-002 và các DEC liên quan theo phương án SA đã đề xuất."
subject_revision: {kind: git-commit, value: 32b61f38c6d130f0f7653da895697f934ffc3e4d}
scope: >
  TASK-20261208-001 and TASK-20261208-002 exactly as written at the subject commit: the edits, workspaces, branches,
  base abf111ad08ba19bb65b9febfe006e43321f75dbd, allowed and forbidden actions and acceptance criteria are those of
  DEC-20261208-003/004 unchanged, plus the integration stage: the IE-3 session named in each task's Handoff, after the
  MA's `MA review PASS, commit <hash>` in the Log, may rebase that commit onto og_program only with an unchanged
  git patch-id --stable and integrate it with one git merge --ff-only into og_program from the main checkout; the MA
  sets done only after its own post-integration check. No IE start is authorized by this decision; any change of
  scope or criteria needs a new decision.
date_proposed: "2026-12-08"
date_decided: "2026-12-08"
supersedes: [DEC-20261208-003, DEC-20261208-004]
related: [TASK-20261208-001, TASK-20261208-002, DEC-20261208-003, DEC-20261208-004, RISK-007, RISK-016]
---

## Context

DEC-20261208-003/004 approved the two tasks at AGE commit 0e6a4f8, with integration into og_program done by the MA
after review. The SA proposed, and the Owner accepted on 2026-12-08, that an IE session (IE-3) integrates instead,
under an explicit hand-off from the MA. The tasks were revised accordingly (AGE commit 32b61f3, both back to
`proposed`); a change of scope needs a new approval, so this decision replaces the two earlier ones by one D1
decision covering both tasks.

## Options considered

- One new D1 decision for both tasks, superseding 003/004 (chosen, as instructed by the Owner).
- Two new decisions, one per task: same effect, more records.

## Decision

Class D1 (inside WE; docstring/help text only, integrated into WE's own branch og_program; no Redis key, schema, CLI
option, output or other module changes). Approved by the MA of WE as stated above.

## Consequences and limits

- Provenance P1: the statement is the MA session's own, attributed, not authenticated (RISK-011). The AGE state of
  this session records role MA with module AGE (it runs in the AGE workspace); its WE assignment rests on the Owner's
  confirmation of 2026-12-07 and the instruction quoted above.
- Integration rights exist only through the Handoff line written by the MA after review; the integrating IE does
  not review its own work, and the MA remains the reviewer and the only role that sets `done`.
- No production, configuration, Redis or service change is approved here; no IE has been allowed to start.

## Log

- 2026-12-08: recorded as approved (P1) by MA-WE, session 80ddf2a5-e8a2-4917-a169-b770d617674b; supersedes
  DEC-20261208-003 and DEC-20261208-004.
