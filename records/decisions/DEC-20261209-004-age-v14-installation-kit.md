---
id: DEC-20261209-004
type: decision
title: "Universal AGE 1.4 installation kit (Windows and Linux, per user) built around the unchanged approved package; [B] on BO20 run with it"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner phê duyệt DEC-20261209-004 tại commit db5dd8b, với các artifact và SHA-256 được
    ràng buộc trong quyết định." "Cho phép sử dụng Universal Installation Kit và Remove_SSH_Pilot_BO20.bat để thực
    hiện [B] trên BO20." "Trước khi ghi phê duyệt, xác nhận package bên trong kit vẫn khớp SHA-256 đầy đủ của package
    v1.4 đã nghiệm thu trên OG8." "Ghi nhận bộ cài mới thay thế quy trình cài BO20 trước đó." "Giữ nguyên các điều
    kiện an toàn khi xóa SSH pilot." "Không triển khai lại OG8, không thêm tính năng hoặc mở rộng kiến trúc. Owner sẽ
    tải bộ cài qua Google Drive và thực hiện nghiệm thu trên BO20."
subject_revision: {kind: git-commit, value: db5dd8b2e66044ad891c58c9c6c9c60875c853dd}
scope: >
  The installation kit AGE_Install_Kit_v1.4.zip, SHA-256
  337e5916cb30717a9f9d3690ae04ba016f1fd3e0adb3bd36e0004d302bd486b4 (OG8 ~/sen05_age_audit/v14/kit/), whose files are
  in records/evidence/DEC-20261209-004/kit/ with these SHA-256:
  - age_kit.py 8674a30467ae8697b2c227477bd5e0e26fd34bc8c8202ee260b3cbba075115bc;
  - Install_AGE.bat 66c0384a924321faabd60ef9eb1498fee44f036f323d55c036662025eb3af643;
  - Uninstall_AGE.bat dc8167a4870b9039df957f66050af564004394e93ca139d0f44bdc26478474f9;
  - Install_AGE.sh 40e7397ed438f587f7e0ef77643bfe35311abc2896c93ad85d9e45782e06f501;
  - Uninstall_AGE.sh 3ca08c196a48f12249b44928bb2b23615e640d43088dd5e8989d7ac8a55dfc1b;
  - README.md a088743a3eb171243d4010c904c54e7406abec575f9e4bff75a7bc8368f2e2a4;
  - the approved package, unchanged: zip a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888, manifest
    319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446, source_commit
    69618a9a180bf8ae5baf5bf70e40c826e14c18c4.
  Use: install, uninstall and acceptance of AGE 1.4 for one user account on any Windows or Linux host where the Owner
  decides to deploy AGE; each host deployment still needs its own Owner decision.
  For [B] on BO20 (approved in DEC-20261209-003), the kit and the BO20-only script
  records/evidence/DEC-20261209-004/bo20/Remove_SSH_Pilot_BO20.bat, SHA-256
  b2b2e824e98909b394708cf433dbac01173d07e74ea03fe907f34ea2ba7e0d96, replace bo20_install.py and bo20_accept.py,
  following records/evidence/DEC-20261209-004/bo20/BO20_steps.md, SHA-256
  96c3e99c0edcfec4ca27871ebbe385b1dee844ddf1691f9ad7b9ce9699560068. The [B] scope, criteria (B1, B2) and limits of
  DEC-20261209-003 are unchanged.
  Not approved: any change to the package; any host-specific step inside the kit; redeploying AGE on OG8.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-003, DEC-20261209-001, DEC-20261208-011, TASK-20261208-004, RISK-001, RISK-017]
---

## Context

The Owner asked for one installation kit, distributable by Google Drive. It holds:
- `Install_AGE.bat`, `Uninstall_AGE.bat`, `Install_AGE.sh`, `Uninstall_AGE.sh`;
- the approved zip;
- the necessary helper;
- `README.md`.

The Owner set these requirements:
- **Running:** double-click on Windows; `bash` on Linux.
- **Location:** the installer finds its own folder.
- **Checks:** prerequisites, checksum, environment and Claude processes are checked automatically, then backup,
  install and verification.
- **Failure:** stop on the first failure with a clear reason.
- **Rights:** per user; no administrator rights or sudo.
- **Uninstall:** one run removes AGE safely and keeps the Claude settings outside AGE.
- **Host-specific steps stay outside the kit:** SSH pilot, Redis 6381, WE Worker. The kit has no dependency on
  Redis, SSH, Git or OG8.
- **Language:** English throughout (DEC-20261209-001).
- **Reuse:** the existing package and installer; no new framework, service or dependency; no package change and no
  redeploy on OG8.
- **Flow:** Download → Extract → Install → Open Claude → Assign Role → Work, with acceptance automated as far as
  possible.

## Decision

1. **The kit**, as bound in Scope:
   - The wrappers find their folder (`%~dp0`, `BASH_SOURCE`), check `age_kit.py` against its SHA-256 and run it.
     The `.bat` files run their Python part with `py -3 -x` and keep the window open.
   - `age_kit.py install` runs six steps and stops at the first failure, saying whether AGE was changed:
     1. prerequisites;
     2. zip and manifest SHA-256;
     3. environment: no Claude process, AGE not installed, valid settings without disableAllHooks;
     4. a copy of the user settings into `~/sen05_age_audit/install_<UTC>/`;
     5. a rehearsal of install, verify and uninstall in a temporary profile, with a byte-for-byte restore check and
        the real profile untouched;
     6. the package's own `age.py install` from the zip (the command install.cmd/install.sh run), then
        `age.py verify` and the check that settings outside AGE are identical.

     It then prints the next steps and the acceptance message.
   - `age_kit.py uninstall` asks for `YES` and checks that no Claude process runs. It then runs `age.py uninstall`
     and reports one of two outcomes:
     - the settings were restored byte for byte, or removed again if they were absent before the install;
     - only the AGE hooks were removed, keeping the later changes outside AGE that it names.
   - `age_kit.py check <session id>`, run by the role session, automates acceptance:
     - verify, role and REALITY;
     - handoff between two synthetic sessions in a scratch folder;
     - the gate: no role denied, role allowed with latency, interpreter missing, crash and both hangs denied;
     - nested `claude -p "ROLE: SA"` refused with its tools denied;
     - settings outside AGE identical to the pre-install copy.

     It cleans up its synthetic sessions and writes a report.

     Manual in Claude: /compact and resume.
2. **Outside the kit, per host.**
   - BO20: `Remove_SSH_Pilot_BO20.bat` implements the DEC-20261209-003 condition. It:
     - confirms the label `age-bo20-pilot`, that the key is not the backtest_system key, and that the names are
       referenced nowhere;
     - records the fingerprint (computed as `ssh-keygen -lf` does);
     - asks for `YES`, then deletes.

     It stops before deleting if any check fails. The B1 panel test stays a BO20 step.
   - OG8: the migration and clean-up scripts of DEC-20261208-011 and DEC-20261209-002 stay as records; OG8 is not
     redeployed.
3. **[B] on BO20.** The steps in `BO20_steps.md`:
   1. download the kit zip and the pilot script;
   2. Install_AGE.bat;
   3. Remove_SSH_Pilot_BO20.bat;
   4. B1 part 1 in Robots;
   5. `ROLE: MA`;
   6. one acceptance message (B1 part 2 and `age_kit.py check`), then /compact and resume.

   MA-AGE grades against the [B] criteria.

## Evidence

- `records/evidence/DEC-20261209-004/rehearsal_2026-12-09.txt`: cases T1–T9, W1–W5, E1–E2 and P1–P8 in a temporary
  HOME on OG8. The real profile was untouched. Three defects were found and fixed before the digests were bound.
- `records/evidence/DEC-20261209-004/og8_check_20261209T032635Z.txt`: `age_kit.py check` on the real OG8
  installation with this session: 14 PASS, 0 FAIL, including the nested refusal.
- The kit zip extracts with `sha256sum -c SHA256SUMS` all OK. A full install and uninstall from the extracted copy
  passed in the sandbox.
- Not exercised on OG8: the Windows-only calls (line 1 of the `.bat` files, tasklist, LOCALAPPDATA, Git Bash, the
  extension's claude.exe). Install step 5 rehearses on the target before the real profile is touched, and `check`
  covers the gate in Git Bash and the nested refusal there.

## Consequences

- One kit serves every host. Host-specific steps stay separate and individually approved.
- bo20_install.py and bo20_accept.py (DEC-20261209-003) are no longer used for [B]. They stay as records.
- The kit replaces nothing on OG8, which keeps v1.4 as deployed.
- The kit does not update in place: a newer package means Uninstall_AGE, then the new kit.
- Guardrail limits as in RISK-001.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 at the Owner's request for a universal installation
  kit. Nothing installed on BO20. OG8 not redeployed.
- 2026-12-09: approved by the Owner (statement quoted in provenance), recorded by MA-AGE session d8b728d9.
  - Subject: this record at db5dd8b, with every digest in Scope (unchanged).
  - Owner pre-condition, VERIFIED before recording: the package inside the kit has the full SHA-256 of the v1.4
    package accepted on OG8. The value is a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888, the
    same in each of:
    - `sen05_age-1.4-69618a9.zip` extracted from AGE_Install_Kit_v1.4.zip;
    - zip_sha256 in OG8 ~/.local/share/sen05_age/install.json;
    - the audit copy ~/sen05_age_audit/v14/ (byte-identical, cmp);
    - DEC-20261208-011.

    MANIFEST.json in it is 319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446, source_commit
    69618a9a180bf8ae5baf5bf70e40c826e14c18c4.
  - Reporting error found by the Owner: the MA reply proposing this decision abbreviated the zip digest as
    "a978cc1b…0d88". The correct ending is "…0888". The records, SHA256SUMS, README and age_kit.py carry the full,
    correct value; no artifact was affected.
  - The kit and Remove_SSH_Pilot_BO20.bat replace the earlier BO20 install procedure (bo20_install.py,
    bo20_accept.py and the PowerShell blocks of bo20_deploy_guide.md, DEC-20261209-003). Those stay as records only.
  - The SSH pilot safety conditions of DEC-20261209-003 stay in force, implemented in Remove_SSH_Pilot_BO20.bat:
    - label age-bo20-pilot;
    - not the backtest_system key;
    - referenced nowhere;
    - fingerprint recorded;
    - YES;
    - stop before any deletion if a check fails.
  - No redeploy on OG8, no new features, no architecture change. The Owner downloads the kit by Google Drive and
    runs the acceptance on BO20 (BO20_steps.md).
- 2026-12-09: used for [B] on BO20. INSTALL OK, PILOT CLEAN-UP OK, [B] accepted by the Owner.
  - Defect: `age_kit.py check` failed on Windows (cp1252 decoding of UTF-8 child output). The check was completed
    with `-X utf8`, as the Owner allowed.
  - Fix proposed in DEC-20261209-005; the kit of this decision is to be replaced by it.

