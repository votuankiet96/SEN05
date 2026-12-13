---
id: DEC-20261209-005
type: decision
title: "Installation kit 1.4: read child output and write console output as UTF-8 (Windows encoding defect found in [B]); white paper added"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner phê duyệt DEC-20261209-005 tại commit a4d9170: kit AGE_Install_Kit_v1.4.zip (c3f5f78194e3add79e424d520105ab7f969f54f24d85a4e868e4222241682638), gồm bản sửa encoding và WHITE_PAPER.md." "Đóng TASK-20261208-004 và hồ sơ triển khai OG8/BO20. Dự án AGE v1.4 vẫn để mở."
subject_revision: {kind: git-commit, value: a4d9170c2010b1ed26b08538ea46624f65ed711c}
scope: >
  Replaces the kit of DEC-20261209-004 with AGE_Install_Kit_v1.4.zip, SHA-256
  c3f5f78194e3add79e424d520105ab7f969f54f24d85a4e868e4222241682638 (OG8 ~/sen05_age_audit/v14/kit/; the replaced zip
  337e5916… and the earlier candidate dc507d22… without the white paper are in its superseded/ folder). Its files are in records/evidence/DEC-20261209-005/kit/:
  - age_kit.py a9fb5cb8cc2d299467387ce706a95df66dbc9e79311fb04cbc5f8cd9b53fe0cf (the only code change);
  - Install_AGE.bat 68ba82182411ca1feb8f8a284bf7f894823581ebee1f3010a26e145471d8b2f4;
  - Uninstall_AGE.bat e42017d0f2df4ee26353b964b8045fdbc463bd529a5d27fbc94bf4384311c8b5;
  - Install_AGE.sh daac80cf82465e81b747dddaa290df2efb62a01d8872e68a17f6805496aa4c2e;
  - Uninstall_AGE.sh 770a5c8607604f4b0e00fb57a44e67e2d8462408c64fae024889fc1d55eb14fa;
  - README.md ddd7a080ec0eb5f0a898106282bf274f741a653f0e425475b3aeaf137e60e727 (one row added: WHITE_PAPER.md);
  - WHITE_PAPER.md 0132685425a22414e6e78bf787ecb07fe4f4a6aa08c4f5886a8237b5d1a4be91 (new: the as-built white
    paper, English, for human readers);
  - the approved package, unchanged: zip a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888, manifest
    319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446, source_commit
    69618a9a180bf8ae5baf5bf70e40c826e14c18c4.
  The wrappers change only in the embedded SHA-256 of age_kit.py.
  Also approved: one Windows test on BO20, `age_kit.py check` of the new kit, without -X utf8, in the existing role
  session. There is no reinstall on BO20 or OG8: the installed AGE is the same package, and the kit is needed only to
  install, uninstall and check.
  Not changed: the AGE runtime package, governance, role cards, registry, Remove_SSH_Pilot_BO20.bat.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-004, DEC-20261209-003, TASK-20261208-004, RISK-001]
---

## Context

In [B] on BO20, `age_kit.py check` (kit of DEC-20261209-004) stopped after its second item. It hit a
`UnicodeDecodeError` (cp1252, byte 0x90), then raised `TypeError` from `json.loads(None)`. The Owner allowed MA-BO
to rerun the check with `-X utf8` for diagnosis: 15 PASS, 0 FAIL. The Owner asked for a minimal fix, with:
- Windows and Linux compatibility;
- no extra parameter for the Owner;
- every subprocess call checked;
- no change to runtime, governance, role cards or registry;
- no reinstall unless needed.

## Root cause (VERIFIED)

- age.py writes UTF-8: it reconfigures its streams.
- age_kit.py read child output with `text=True` and no encoding, so Python decoded it with the locale encoding:
  cp1252 on Windows, UTF-8 on Linux.
- The governance text has "Đ" (UTF-8 C4 90), and 0x90 is undefined in cp1252.
- A second defect of the same kind had not been reached yet. On Windows, the kit's own stdout under Claude's Bash
  tool is cp1252, so printing a Vietnamese nested reply would fail.

Details are in `records/evidence/DEC-20261209-005/rehearsal_2026-12-09.txt`.

## Decision

1. Every `subprocess` call in age_kit.py decodes with `encoding="utf-8", errors="replace"`. There are four:
   - `run()`: install, uninstall, rehearsal and the Claude process check;
   - `age()`: hooks and verify;
   - the gate `Popen`;
   - the nested `claude` call.
2. `main()` reconfigures stdout and stderr to UTF-8, as age.py does.
3. The wrappers embed the new SHA-256 of age_kit.py. SHA256SUMS and the kit zip are rebuilt.
4. The Owner replaces the kit on Google Drive with the new zip.
5. On BO20, the new `check` runs once without `-X utf8` as the Windows test.

## Evidence

- Reproduced on OG8 by forcing cp1252 decoding: the same byte 0x90 at the same position 198 as on BO20.
- The fixed helper under cp1252 decoding and a cp1252 stdout, with a nested reply in Vietnamese: 15 PASS, 0 FAIL.
- Install and uninstall still pass, with the settings bytes restored.
- Linux real check on OG8: 14 PASS, 0 FAIL.
- Wrappers and zip checked: R1–R7 in the rehearsal file.
- `-X utf8` sets Python's UTF-8 mode, which explains BO20's 15 PASS with the old helper.
- Windows real run of the fixed helper: pending (the BO20 test in Scope).

## Consequences

- Hosts use the kit without any extra flag.
- BO20 and OG8 keep their installations; nothing is reinstalled.
- [B] grading uses the `-X utf8` run allowed by the Owner (old helper; the checks themselves are the same code) plus
  the Windows test of the new helper.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the BO20 report and the Owner's request for a
  minimal fix.
- 2026-12-09: revised (still proposed) at the Owner's request to integrate the white paper into the official kit.
  - Added WHITE_PAPER.md and one README row. age_kit.py and the wrappers are unchanged (a9fb5cb8…), so a Windows
    check of the helper from candidate dc507d22 or from c3f5f781 tests the same code.
  - Kit zip now c3f5f781…2638. Candidate dc507d22 was never approved; it moved to superseded/.
- 2026-12-09: Windows test on BO20 PASS. The fixed helper a9fb5cb8… (kit c3f5f781…, SHA-256 checked before
  extraction) ran `check` without -X utf8: 15 PASS, 0 FAIL, exit 0, no encoding error; the Vietnamese nested reply
  printed intact.
  - Evidence: `records/evidence/DEC-20261209-005/bo20_check_20261209T070557Z.txt`.
  - An earlier download from Google Drive had delivered the old kit 337e5916; MA-BO detected it by the helper
    SHA-256 and did not run it.
- 2026-12-09: approved by the Owner (statement quoted in provenance) at a4d9170, with every digest in Scope
  (unchanged since; 074d90a only added the Windows test to this Log). Recorded by MA-AGE session d8b728d9.
  - The official kit is AGE_Install_Kit_v1.4.zip c3f5f781…2638. It supersedes the kit of DEC-20261209-004.
  - Next: the Owner replaces the kit on Google Drive and removes the older files of the same name.
  - The white paper is for the Owner to review before the toolkit is distributed widely.

