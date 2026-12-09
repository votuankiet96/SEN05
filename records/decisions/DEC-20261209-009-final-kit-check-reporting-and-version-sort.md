---
id: DEC-20261209-009
type: decision
title: "Final installation kit 1.4: acceptance check reports the nested call in full, extension versions sorted by number; accepted white paper included"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner chính thức phê duyệt DEC-20261209-009 và Universal Installation Kit của AGE 1.4:
    File: AGE_Install_Kit_v1.4.zip SHA-256: 94a284cdf899c8b269118101ad04f18ec4bb88585374f2c85010d1be713b305b White
    Paper SHA-256: 5f5bd3429386e407c3046538e6567ba5d49f01dd97bb9db2a6c5af97375a219f" "Chính thức đóng băng AGE 1.4.
    Không bổ sung tính năng, sửa tài liệu hoặc thay đổi Runtime, Governance, Registry và Role Cards."
subject_revision: {kind: git-commit, value: 4f90768733b6b0a72a94da2ce5e38970df039b7b}
scope: >
  AGE_Install_Kit_v1.4.zip, SHA-256 94a284cdf899c8b269118101ad04f18ec4bb88585374f2c85010d1be713b305b (OG8
  ~/sen05_age_audit/v14/kit/candidate/). Its files are in records/evidence/DEC-20261209-009/kit/:
  - age_kit.py 4af55a1bf33c31efee338fca9c0431f9370751fd8367672e8e522000c47a2da9 (two changes, below);
  - the four wrappers, changed only in the embedded SHA-256 of age_kit.py: Install_AGE.bat a9c3cea3…,
    Uninstall_AGE.bat 92ffd145…, Install_AGE.sh d70ddffe…, Uninstall_AGE.sh 3813166b…;
  - SEN05_AGE_White_Paper.html 5f5bd3429386e407c3046538e6567ba5d49f01dd97bb9db2a6c5af97375a219f: rewrite 1269b437
    (commit 2dbeccf, records/evidence/WP-20261209-rewrite/) with only the "Resume an earlier session" guidance cell
    changed in EN and VI, as worded by the Owner (RISK-018);
  - README.md 9399e5b32ee43f7548662a837ee75ec5298824b8c120a22cadecaa791d4daadb: 02f6b2fb… with only "what is
    verified" replaced by "how to install and use it" in the white paper line;
  - the approved package (zip a978cc1b…da70888, manifest 319b964e…4446, commit 69618a9), unchanged.
  On approval it replaces aedcddba… (DEC-20261209-007) as the official kit; kit 465822fe… (DEC-20261209-008) was
  never released. Also in scope: rerunning `age_kit.py check` of this kit on OE10 in the existing role session, with no
  reinstall, to complete the acceptance of DEC-20261209-007.
  Not changed: AGE runtime, governance, registry, role cards, install and uninstall logic.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: [DEC-20261209-008]
related: [DEC-20261209-007, DEC-20261209-006, DEC-20261209-005]
---

## Context

On OE10 the first `age_kit.py check` (kit aedcddba) reported `[FAIL] nested designation refused: session unknown;
roles.jsonl 1 -> 1; reply: ''`. MA-OE's diagnosis showed the following:
- `find_claude()` chose the right executable.
- The same subprocess call succeeded: Claude Code 2.1.337, exit 0, a session id.
- The nested designation was refused (roles.jsonl 1 → 1).

The cause of the first failure remains UNKNOWN. The report could not show it, because when stdout was not JSON the
check printed only stderr, and dropped the executable, the exit code and stdout.

Code review found a separate logic error, not the OE10 cause: `find_claude()` chose the last extension folder by
name. 2.1.99 sorts after 2.1.337 by name, and the two parent folders were concatenated.

The Owner asked to:
- improve the report without recording credentials;
- fix the version sort, as a small change;
- build no process discovery;
- combine the fix with the accepted white paper;
- rerun acceptance on OE10 with the final kit, without reinstalling.

## Decision (proposed)

1. **Report.** When the nested `claude -p` call gives no JSON session id, the detail line contains:
   - the executable path;
   - the exit code;
   - the roles.jsonl count;
   - stdout and stderr, cut to 300 characters each.

   Anything that looks like a credential is masked first: `sk-ant-…`, `Bearer …`, and `api key`, `token`,
   `password`, `secret` or `authorization` followed by a value. The PASS path and its reply text are unchanged.
2. **Version sort.** `find_claude()` takes the extension binary with the highest numeric version across both
   extension folders. `claude` on PATH is still preferred, as before.
3. **Wrappers.** They embed the new SHA-256 of age_kit.py. Nothing else changes in them.
4. **OE10.** The Owner copies the kit to OE10 and extracts it into a new folder. AGE is not reinstalled. In the
   existing OE role session, the new `check` runs once.

   Acceptance of DEC-20261209-007 is complete when all of these hold:
   - `ACCEPTANCE CHECKS: 15 PASS, 0 FAIL`;
   - `/compact` and resume both answer role MA, framework 1.4;
   - `catchup.md` is created;
   - the Owner confirms no effect on trading.

   If the nested call fails again, the report now shows why, and MA-AGE decides from that evidence.

## Evidence (VERIFIED, OG8)

The details are in records/evidence/DEC-20261209-009/tests_2026-12-09.txt.
- **T1, version sort:** new 2.1.340 against the old choice 2.1.338-x, from a fake extensions tree.
- **T2, masking:** the cases listed in the file.
- **T3, real check** from the extracted kit: 14 PASS, 0 FAIL. The nested refusal passed.
- **T4, fake failing claude:** the FAIL line shows the path, `exit 3`, the masked stdout and the masked stderr. The
  saved report contains no secret string.
- **T5, wrapper:** the SHA check passed, and the run stopped at the running-Claude check with "AGE was not changed".
- **Kit:** `sha256sum -c` gives OK for all eight files. The HTML and the README are byte-identical to the accepted
  ones.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the OE10 diagnosis.
- 2026-12-09: rebuilt before any approval: the constant SECRET was renamed CREDENTIAL_LIKE, because the name tripped the
  repository secrets check. Kit 5a40c07a… became 940420b8…; T1-T5 were rerun with the same results.
- 2026-12-09: rebuilt before any approval with white paper 1269b437 (Owner: package the official kit with white
  paper 1269b437 and helper 4af55a1b). Kit 940420b8… became a40d2dac…; only SEN05_AGE_White_Paper.html and
  SHA256SUMS differ (entry by entry comparison; the same build method reproduces 940420b8 exactly). T1-T5 not rerun:
  no executable file changed. The OE10 rerun in scope is done (DEC-20261209-007 Log). 940420b8 moved to superseded/.
- 2026-12-09: Owner approved option A for RISK-018 and the last document change before release: the white paper
  Resume guidance cell (EN and VI, the Owner's wording) and the README phrase "what is verified". Kit a40d2dac…
  (never released) became 94a284cd…. Entry by entry against 940420b8: only README.md, SEN05_AGE_White_Paper.html and
  SHA256SUMS differ; age_kit.py, the four wrappers and the package are byte-identical; the package's 19 files match
  manifest 319b964e; governance, registry, role cards and tools unchanged in the repository. Tests not rerun (Owner).
- 2026-12-09: approved by the Owner (P1, quoted above). Released without rebuilding: the approved zip was
  checked (94a284cd…) and moved unchanged to ~/sen05_age_audit/v14/kit/AGE_Install_Kit_v1.4.zip; the white paper
  (5f5bd342…) was extracted byte for byte beside it; SHA256SUMS there lists both and Remove_SSH_Pilot_BO20.bat, and
  `sha256sum -c` passes. The former official kit aedcddba… moved to superseded/. AGE 1.4 is frozen: no feature,
  document, runtime, governance, registry or role card change. RISK-018 stays open for a future improvement.
  The Owner deploys this kit on DP6 (Windows), then DE (Linux).
- 2026-12-09: subject_revision bound to commit 4f90768 (this record with scope 94a284cd… and every kit file but
  the package, which DEC-20261209-005 approved), as in DEC-20261209-005 and -007: the validator accepts a sha256 subject
  only for a tracked file, and the zip is kept outside the repository. The zip SHA-256 stays in scope and in the
  Owner's quoted approval.
- 2026-12-09: DP6 (Windows, data host) installed with kit 94a284cd (install 20261209T140810Z); check 15 PASS,
  0 FAIL (dp6_check_20261209T141456Z.txt). VM and module UNKNOWN as expected (registry). Open: /compact, resume and
  the catchup.md state. DE runs on og18, a production host: DEC-20261209-006 requires a per-host D3 decision based on
  the read-only survey of host_survey.md before install.
- 2026-12-09: DP6 acceptance closed by the Owner ("Owner xác nhận đã hoàn tất cài đặt và nghiệm thu AGE 1.4 trên DP6
  (Windows)."): dp6_acceptance_close_2026-12-09.md. /compact, resume and the catchup.md state rest on the Owner
  statement. DE (og18) proceeds under DEC-20261209-010.
