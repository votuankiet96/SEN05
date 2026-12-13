---
id: DEC-20261208-008
type: decision
title: "Deploy AGE v1.3 on OG8 (TASK-20261208-003 stage [D]) from final commit 1d0f6a5 with the bound deployment script"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: 02e937ed-aaee-417e-8639-4b8ddb89f7bb, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session 02e937ed-aaee-417e-8639-4b8ddb89f7bb, 2026-12-08, after the MA's [D]
    proposal (commit a5e36e3). Attributed, not authenticated.
    "Owner chính thức phê duyệt DEC-20261208-008 (D3), triển khai SEN05 AGE v1.3 trên OG8 từ commit
    1d0f6a57e0870d91408dee956c250e5824d06462, bằng script đã được ràng buộc SHA-256 và kiểm thử."
    "Owner chấp nhận các giới hạn kỹ thuật đã được MA và SA báo cáo, đồng thời đồng ý chuyển tiêu chí kiểm thử
    portability sang đợt clean-up và packaging tiếp theo trên BO20."
    "Việc publish lên Redis 6381 trong lần triển khai này chỉ mang tính chuyển tiếp, không phải yêu cầu của kiến
    trúc đích."
    "Chưa thực hiện các công việc clean-up và packaging trong lần triển khai này."
subject_revision: {kind: git-commit, value: 1d0f6a57e0870d91408dee956c250e5824d06462}
scope: >
  Stage [D] of TASK-20261208-003 on OG8 only, run by the Owner from a plain terminal (not under Claude) with
  `bash ~/.cache/age_v13_deploy/age_v13_deploy.sh deploy`, script SHA-256
  478ae5933a1fad4f33d5b39914254fb42fba158bf4c2f6acb3a2007e1e3e5875 (150 lines). Any other script content needs a new
  approval. The script reads first, then after one "yes":
  (1) `git merge --no-ff` of the subject commit into main;
  (2) fast-forwards `released` to that merge (`git fetch . main:released`);
  (3) `publish` to Redis 6381 and `check`;
  (4) `install` and `install --check` into ~/.claude/settings.json;
  (5) a restore drill (`cp -p <backup>`, SHA-256 equal, not installed) and a second `install`.
  Also approved: the two-line extension of tools/test_age_check.py (TASK Log, outside Plan section 2); the MA's
  post-deploy checks listed in the TASK Handoff, including nested `claude -p` sessions in a scratch directory under the
  real user settings and hook dry runs in the WE workspace and its worktrees (read only, synthetic session ids); and
  the rollback in Consequences.
  Not approved: any change to WE files, settings or services; Redis 6379/6380; credentials; tools/age_remote.py;
  other VMs or multi-VM synchronization; trading services; the follow-up work named in Context.
date_proposed: "2026-12-08"
date_decided: "2026-12-08"
supersedes: []
related: [TASK-20261208-003, DEC-20261208-007, RISK-001, RISK-010, RISK-011, RISK-017]
---

## Context

The DEC-20261208-007 candidate stage is complete:

- [U], [I] and [V] passed for e39c0ec (TASK Evidence and Log).
- The SA final audit gave CONDITIONAL PASS, accepted by the Owner, with conditions C1–C6.
- C1: IE commit 1d0f6a5 changes only `governance_version` "1.2" → "1.3" in roles/cards/MA.md and IE.md.
- MA verified C1 on 2026-12-08:
  - `git diff --stat e39c0ec 1d0f6a5` shows 2 files, 2 lines;
  - age_check 1132/0, and 1185/0 after a test merge into main 8df8e6f;
  - test_age_check 21/21 and test_age_redis 40/40; largest hook part 8,991 characters;
  - `revert -m 1` restores the main tree, and rc is 128 without `-m 1`.
- [I] and [V] are not rerun for 1d0f6a5. Per C1 the code and card lengths are unchanged.

The script was tested end to end on independent clones, with a temporary HOME and a temporary Redis on port 16381:

| Run | Result |
|---|---|
| deploy | PASS |
| second deploy | refused |
| full rollback | main tree equal to 8df8e6f; settings SHA-256 equal to the original; Redis back to framework 1.2 |
| deploy stopping at a failed `publish`, then rollback | PASS |
| run under Claude | refused |
| test mode pointed at the real repository | refused |

Follow-up direction from the Owner, after [D] and not in this decision:
- clean up the sen05_age workspace (current vs. historical content);
- an AGE package without credentials, old session state or trading data;
- an installer that detects the environment;
- a portability test on BO20 (Windows).

## Decision

Approve stage [D] as scoped above. The SA conditions map as follows:

- **C2:** this decision binds the subject commit, records the test_age_check.py extension and allows `publish`.
- **C3:** the rollback below.
- **C4:** the script sequence, in one sitting from a plain terminal. It stops at the first failure. It checks the
  `released` MA card for 1.3 before `publish`.
- **C5:** see Consequences.
- **C6:** the Owner reloads every VS Code window after the script, and every session is designated again.

The [D] criterion "copy to a second VM end to end" moves to the packaging and portability task above. B1 (Linux
only) stays in force until then.

The [D] criteria are:
1. **Real install, `--check` and restore drill:** done by the script.
2. **User-level hooks in VS Code:** a new Owner session in sen05_age gets parts 1–4 once, from the `--global` hooks,
   and the AGE project fallback is silent. Its `ROLE: MA` designation and role confirmation show card 1.3. The MA
   grades this from the transcript.
3. **The gate under the real user settings:** a nested `claude -p` session without a role is denied Bash and Read.
4. **WE workspace and WE worktrees:**
   - the WE project hook commands are silent;
   - the `--global` part 4 carries the WE record and the WE catchup `## Now`, under 9,500 characters.

   This is checked by a dry run of the exact hook commands. The first normal WE session is graded when the Owner
   opens one.
5. **No interference:**
   - WE HEAD and git status count;
   - Redis 6379/6380 MainPIDs;
   - the tools/age_remote.py blob.

## Consequences and limits

- **Rollback.** The Owner runs `bash ~/.cache/age_v13_deploy/age_v13_deploy.sh rollback` from a plain terminal. It
  does, in order:
  1. `cp -p <backup>` of the settings;
  2. `git revert -m 1 --no-edit <merge commit>` on main;
  3. fast-forwards `released` and runs `publish` and `check` (when `released` had moved).

  The restore drops Claude Code preference changes made after install (C6). After a rollback, a new deploy needs a
  new decision: the script requires `released` at 263ca0c.
- **Between the merge and the window reload,** sessions that are already open keep their earlier hook configuration.
  They run without the gate. Whether Claude Code applies a changed settings file to a running session is UNKNOWN. So
  the reload follows the script at once.
- **C5.** After [D]:
  - no direct edit of tools/ in the main checkout;
  - run tools/test_age_redis.py before any move of `released` (part 3 headroom is about 785 characters).
- **Accepted limits:**
  - MA limits (1)–(5) and the SA limits in the TASK Log;
  - designation checks an exact message, not that a person typed it;
  - hooks are guardrails under one shared Linux account (RISK-001);
  - approvals are attributed, not authenticated (RISK-011).
- **Follow-up records after [D]:**
  - the WE `deployment` text in registry/modules.yaml (MA-WE note, TASK open question 6);
  - the test_sources_row_format_change_fails nit;
  - the MA card wording nit.

  These go to a later release, not this deployment.

Owner notes with the approval:
- The `publish` to Redis 6381 in this deployment is transitional, not a requirement of the target architecture.
- After [D] is accepted on OG8, a final refactor is planned, not started and needing its own approval:
  - remove the legacy parts no longer needed;
  - remove every Redis dependency of AGE, including `publish` and the mirror;
  - keep one current governance architecture;
  - preserve Git history and audit evidence;
  - keep continuous compliance, roles, session awareness, catchup.md, handoff and token economy;
  - package AGE with an automatic installer for Linux and Windows, and test the install on BO20.

## Log

- 2026-12-08: proposed by MA-AGE (session 02e937ed) after verifying C1 on 1d0f6a5 and testing the script.
- 2026-12-08: approved by the Owner (statement quoted in provenance), recorded by MA-AGE session 02e937ed.
- 2026-12-08: [D] run by the Owner (merge 4ee58af, released 4ee58af); MA-AGE session a1cbb2e0 checked criteria 1-5: PASS (TASK-20261208-003 Evidence). The Owner accepted the result, no rollback: "Owner chính thức chấp nhận kết quả triển khai AGE v1.3 trên OG8 theo DEC-20261208-008." (attributed, not authenticated). TASK-20261208-003 done.
