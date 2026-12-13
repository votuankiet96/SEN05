---
id: DEC-20261208-007
type: decision
title: "Approve the AGE v1.3 refactor plan and TASK-20261208-003 (candidate implementation and tests only), at AGE commit ce3ac2d"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: 02e937ed-aaee-417e-8639-4b8ddb89f7bb, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session 02e937ed-aaee-417e-8639-4b8ddb89f7bb, 2026-12-08, after the SA final
    review (CONDITIONAL PASS) and the MA's final package. Attributed, not authenticated.
    "Owner chính thức phê duyệt kế hoạch refactor SEN05 AGE v1.3 và gói triển khai cuối cùng mà MA vừa trình bày,
    bao gồm các quyết định Q1–Q6 và phạm vi hiệu chỉnh Governance v1.3."
    "Phê duyệt hiện tại cho phép triển khai và kiểm thử bản ứng viên, chưa phải phê duyệt merge, thay đổi
    "released", cài đặt global hooks thật hay nghiệm thu đưa vào sử dụng."
    Mandatory conditions in the same message: (1) a session counts as having loaded a governance version only when
    all required content was loaded from one `released` commit; (2) tests that change `released` run in an
    independent test repository, never through a worktree sharing refs with the main repository; (3) unit, isolated
    integration and VS Code results are reported separately, and full acceptance is not claimed before the required
    tests are done.
subject_revision: {kind: git-commit, value: ce3ac2daeb425d91893d61ba86e8b3d2365023f6}
scope: >
  TASK-20261208-003 exactly as written at the subject commit: candidate implementation of AGE v1.3 in the worktree
  and branch named there, from base 497cd405bb292b32e288c1f0f443ea572bdf9c70, with its allowed and forbidden actions
  and acceptance criteria, including the Governance v1.3 text changes listed in its Plan section 3 (Levels 1, 2 and 3
  unchanged); tests [U] and [I] by the IE, [V] by the Owner on independent test clones. Not approved: merge into main,
  any change of the real `released`, installing hooks in real user settings, use in production, any change to Redis
  6381 or its credentials, tools/age_remote.py, multi-VM synchronization, WE files or services, Redis 6379/6380,
  trading services. The deployment stage [D] needs a new Owner D3 decision.
date_proposed: "2026-12-08"
date_decided: "2026-12-08"
supersedes: []
related: [TASK-20261208-003, DEC-20261208-006, RISK-001, RISK-010, RISK-011, RISK-017]
---

## Context

The Owner asked for a minimal refactor:
- AGE portable by copying the folder;
- every Claude session loads the approved governance and works only under an Owner-designated role;
- no dependency on Redis or other VMs for basic governance.

The sequence was:
1. The MA (session 02e937ed) produced a plan.
2. The Owner adjusted it (B: role designation, C: one gate for all workspaces, D: fail closed, E: catchup.md, F: Redis
   and synchronization limits).
3. The MA revised the plan with experiments on Claude Code 2.1.339. Verified: PreToolUse blocks Bash, Read, Edit,
   ToolSearch, MCP and subagent tools; it fails open on a crash, a missing interpreter or a timeout unless wrapped
   with `timeout … || exit 2`.
4. The SA gave CONDITIONAL PASS with blockers B1–B5.
5. The Owner decided Q1–Q6 and accepted B1–B5.
6. The MA presented the final package.

## Decision

Approved:
- the plan and package, as transcribed into TASK-20261208-003 at the subject commit;
- the Governance v1.3 text changes in its Plan section 3;
- implementation and testing of the candidate within the scope above.

## Consequences and limits

**Transcription details added by the MA, within the approved intent.** The Owner may object to any of them, and an
objection needs a revised task and a new approval:
- the load-marker rule for Owner condition 1 (four part markers, one commit, at most 120 s apart; `--update` must
  inject changed mandatory text in full);
- [V] tests run on an independent clone opened as a workspace (project fallback hooks), because a real install is
  not approved;
- `records/**` and `catchup.md` change on main only, never in the task branch;
- the MA creates the AGE `catchup.md` on main now, instead of the IE in the branch, so that it is maintained from the
  start;
- the MA-WE confirmation and the WE `catchup.md` change are requested through the Owner; no session messages another
  session.

**Limits:**
- Approvals are attributed, not authenticated (RISK-011).
- Hooks are application guardrails under one shared Linux account, not a security boundary (RISK-001).
- Q2 (refusing designation in a nested Claude process) is a barrier that `setsid` or a double fork can bypass.

## Log

- 2026-12-08: created (approved) by MA-AGE (session 02e937ed), recording the Owner's statement quoted above.
