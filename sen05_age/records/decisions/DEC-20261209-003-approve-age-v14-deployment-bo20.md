---
id: DEC-20261209-003
type: decision
title: "Deploy AGE v1.4 on BO20 (TASK-20261208-004 stage [B]) from the same approved package, with one install command and scripted acceptance"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner phê duyệt DEC-20261209-003 tại commit 511fdc28f34500eb3a224323c5af8ef8ff77ddb1,
    với toàn bộ artifact và SHA-256 được ràng buộc trong quyết định." "Cho phép triển khai AGE v1.4 trên BO20 và gỡ 3
    file SSH pilot sau khi xác nhận chúng chỉ phục vụ pilot AGE cũ, không còn được sử dụng và đã ghi fingerprint. Nếu
    không xác nhận được, dừng trước khi xóa." "Owner sẽ chuyển package và hai script qua Google Drive." "Không thay
    đổi package, không thêm dependency và không ảnh hưởng hệ thống BO." "Việc khởi tạo catchup.md của Robots sẽ thực
    hiện riêng sau khi cài đặt thành công."
subject_revision: {kind: git-commit, value: 511fdc28f34500eb3a224323c5af8ef8ff77ddb1}
scope: >
  Stage [B] of TASK-20261208-004 on BO20 (VM-BO20, Windows user Administrator) only, following
  records/evidence/DEC-20261209-003/bo20_deploy_guide.md. The bound files:
  - the approved package, unchanged: source_commit 69618a9a180bf8ae5baf5bf70e40c826e14c18c4, manifest SHA-256
    319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446, zip SHA-256
    a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888;
  - bo20_install.py, SHA-256 01e1786546ff87c78079a50b2e7c051c37a3c07285c09b4f4c5e2c1cfd8ba4fd: install and the
    uninstall used as rollback;
  - bo20_accept.py, SHA-256 0ee8ef701f816051bbeb44c40416ab3605061b14bc59c1e58c1170c3cb34a6ea: acceptance checks.
  Approved actions on BO20:
  - copy the three files into C:\Users\Administrator\Downloads\sen05_age_v14;
  - install AGE for the user (user settings hooks and %LOCALAPPDATA%\sen05_age), after the rehearsal in a temporary
    profile;
  - write the records in %USERPROFILE%\sen05_age_audit\v14;
  - remove the SSH pilot files age_bo20_pilot, age_bo20_pilot.pub and known_hosts_age_pilot, after their public key
    fingerprint is recorded; the private key is never copied;
  - the acceptance session in the Robots workspace: B1 tool calls, role MA, bo20_accept.py including one nested
    `claude -p "ROLE: SA" --model haiku` in a temporary folder, /compact and resume;
  - uninstall if a mandatory [B] criterion fails or MA asks.
  Not approved:
  - any change to the Robots workspace, its project settings or the BO20 trading and backtest services and data;
  - creating catchup.md in Robots (an Owner decision of its own);
  - any new dependency, network use, Redis, SSH or sync between VMs;
  - any change to the package.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [TASK-20261208-004, DEC-20261208-011, DEC-20261209-001, DEC-20261209-002, RISK-001, RISK-011, RISK-017]
---

## Context

[D-OG8] is complete: deployed, accepted and cleaned up on OG8 (DEC-20261208-011, DEC-20261209-002). The Owner asked
for [B] with five steps:
1. copy the package;
2. install with one command;
3. open Claude;
4. assign the role;
5. acceptance.

The constraints:
- English throughout (DEC-20261209-001);
- no package change, no architecture change, no new dependency, no sync between VMs;
- nothing installed before this approval.

The facts used:
- BO20 survey 2026-12-08: VM-BO20, user Administrator, Python 3.12.7 with py, Git for Windows 2.55, user settings
  B98A4B0D…ED19, SSH pilot files present.
- W0 2026-12-08: Robots project settings E9909636…77A4 (568 bytes); hooks run in Git Bash; gate form F1.
- [I] and the MA review: the package uses no Redis or SSH.

## Decision

Approve [B] on BO20 as bound in Scope, run by the Owner as in the guide.

1. **Copy.** Three files; each is checked against its SHA-256 before use.
2. **Install.** One PowerShell command checks the SHA-256 of bo20_install.py and runs it. The script:
   - checks the environment and the package;
   - records the state before;
   - rehearses install, verify and uninstall in a temporary profile on BO20, using a byte copy of the user
     settings;
   - installs with the package's install.cmd;
   - checks that `verify` passes, that settings outside AGE are identical and that the Robots project settings are
     unchanged;
   - removes the SSH pilot files.
3. **Open Claude** in Robots: B1 without a role (Bash grep, Grep, Read of a .cs file and Glob are each denied with
   `AGE GATE`).
4. **Assign the role**: `ROLE: MA`.
5. **Acceptance.** B1 with the role: all four calls run and the graphify hook blocks nothing. Then bo20_accept.py,
   which checks:
   - verify;
   - REALITY (VM-BO20, AGE PRIMARY no, workspace Robots, module BO, not a git repository);
   - CATCHUP UNKNOWN with the hint;
   - tokens;
   - handoff between two sessions in a scratch workspace;
   - the gate: no role denied, role allowed, interpreter missing denied, crash denied, hang before and after the
     watchdog denied, p95 latency;
   - nested designation refused and its tools denied (B2, Toolhelp32);
   - Robots project settings unchanged and user settings outside AGE identical;
   - pilot files gone.

   Then /compact and resume in the panel.

MA-AGE on OG8 grades the pasted results against the [B] criteria of TASK-20261208-004, records them, and proposes the
Owner's acceptance sentence.

Rollback is `bo20_install.py uninstall`: hooks and release removed; user settings restored to the bytes from before
the install.

## Evidence

- `records/evidence/DEC-20261209-003/rehearsal_2026-12-09.txt`: both scripts rehearsed on OG8 (Linux code path) in a
  temporary HOME. Cases I1–I5, A1–A3 and U1 all behaved as expected. A no-role test defect found in A1 was fixed
  before the digests were bound.
- Not exercised on OG8: the Windows-only calls (tasklist, install.cmd through cmd, Git Bash, LOCALAPPDATA, the
  extension's claude.exe, Toolhelp32). Step 4 of the installer exercises install.cmd, verify and uninstall on BO20
  before anything real is touched. The acceptance checks cover the rest on BO20.

## Consequences

- After [B] passes, AGE governs Claude sessions of the Windows user Administrator on BO20 from the same release as
  OG8. BO20 holds governance read-only and creates no records.
- Until [B] passes, no record or registry entry says that AGE governs BO20.
- The guardrail limits of RISK-001 apply on BO20 as on OG8.
- The workspace Robots has no catchup.md. AGE reports CATCHUP UNKNOWN until the Owner decides to create it.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after [D-OG8] was completed and the Owner asked for the
  BO20 preparation. Nothing installed on BO20.
- 2026-12-09: approved by the Owner (statement quoted in provenance), recorded by MA-AGE session d8b728d9.
  - Subject: this record at 511fdc2, with the zip, bo20_install.py and bo20_accept.py digests in Scope (unchanged).
  - Owner condition on the SSH pilot files: delete them only after confirming they serve only the old AGE pilot,
    are no longer used and their fingerprint is recorded; otherwise stop before deleting. bo20_install.py deletes
    them in step 5 without such a check, so the check runs in the Owner's install block before the script. If any
    check fails, the block stops before the install and before any deletion. The checks:
    - `age_bo20_pilot.pub` exists and its comment is `age-bo20-pilot`, the key named by the Phase 6 pilot
      (commit 497cd40);
    - its key body differs from the one key OG8 accepts, `backtest_system@BO20` (ED25519,
      SHA256:GMWZ82AZoUlAGuWXea/iFionPI+MzD3AmsL99RJ9sOU), which stays untouched;
    - none of the three file names appears in `%USERPROFILE%\.ssh\config`, the user settings or the Robots project
      settings.
  - Verified on OG8, 2026-12-09, read only:
    - OG8 `authorized_keys` holds one key (`backtest_system@BO20`) and no line with `age-bo20-pilot`, 10.11.12.20
      or age_remote;
    - `tools/age_remote.py` is not on main;
    - ~/.local/state/sen05_age (its log) was removed by the clean-up.

    The pilot key therefore opens nothing on OG8.
  - The script records the fingerprint in pre_install_state.json (step 3) before it deletes (step 5).
  - Transfer by Google Drive. The guide was revised for the transfer, the pilot pre-check and one acceptance
    message; the scripts and package are unchanged.
  - Robots catchup.md: a separate step after a successful install.
- 2026-12-09: the install procedure for [B] is replaced by DEC-20261209-004 (approved at db5dd8b): the universal kit
  AGE_Install_Kit_v1.4.zip and Remove_SSH_Pilot_BO20.bat, following
  records/evidence/DEC-20261209-004/bo20/BO20_steps.md.
  - bo20_install.py, bo20_accept.py and the PowerShell blocks of bo20_deploy_guide.md are no longer used and stay
    as records.
  - The [B] scope, criteria and the SSH pilot conditions of this decision are unchanged.
- 2026-12-09: executed by the Owner with the kit of DEC-20261209-004 (install 20261209T063428Z, SSH pilot removal
  20261209T063326Z).
  - Graded by MA-AGE: all 19 [B] criteria PASS (`records/evidence/DEC-20261209-004/bo20/b_grading_2026-12-09.md`,
    a99fe12).
  - Accepted by the Owner: "Owner nghiệm thu [B] trên BO20 theo b_grading_2026-12-09.md".
  - SSH pilot fingerprint SHA256:xO+sIkX0xTFtSYZY6wBsAiwxAe/+dbxgsLSjEAdOWcs. The three files were removed after the
    pre-checks; the backtest_system key was kept.

