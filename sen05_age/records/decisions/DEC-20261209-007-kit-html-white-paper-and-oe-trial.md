---
id: DEC-20261209-007
type: decision
title: "Installation kit 1.4 with the bilingual HTML white paper; trial deployment of AGE on the production host OE (OE10) with that kit"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner phê duyệt DEC-20261209-007 tại commit d933c2c: kit AGE_Install_Kit_v1.4.zip (aedcddbae98cdb7f3477753abc5f4cd0120d87232b7fcf2f9c75756fe8a9a7bc) và triển khai thử AGE trên OE10 theo OE_steps.md." "Owner sẽ copy kit sang OE10, cài đặt và nghiệm thu. Giữ nguyên kiến trúc, Runtime, Governance và Registry. Không mở rộng phạm vi công việc."
subject_revision: {kind: git-commit, value: d933c2c7efcd7198dc50232d872eeb7318d6ba39}
scope: >
  1. Kit. AGE_Install_Kit_v1.4.zip, SHA-256 aedcddbae98cdb7f3477753abc5f4cd0120d87232b7fcf2f9c75756fe8a9a7bc (OG8
  ~/sen05_age_audit/v14/kit/; the replaced zip c3f5f781… is in its superseded/ folder). Its files are in records/evidence/DEC-20261209-007/kit/. It is the kit of
  DEC-20261209-005 (c3f5f781…) with two changes:
  - WHITE_PAPER.md is replaced by SEN05_AGE_White_Paper.html
    a74db7e579ad07cd9dd61b25dc9a655f0c29f754bf91525a484794c7c5ba4e5a: standalone, offline, English and Vietnamese,
    for human readers; never loaded into AI sessions;
  - README.md 02f6b2fb34adfde4b765fd8d456d8eef10e163208f68e0902cbca5434016408a: one table row renamed.
  age_kit.py (a9fb5cb8…), the four wrappers and the approved package (zip a978cc1b…da70888, manifest 319b964e…4446,
  source_commit 69618a9) are byte-identical to the kit that passed on BO20. On approval, this kit replaces c3f5f781…
  as the official kit.
  2. OE trial deployment. The Owner installs this kit on the OE host for the Windows account whose Claude Code sessions
  AGE governs, following records/evidence/DEC-20261209-007/OE_steps.md
  (19c378be469fc50bb59610f49672792b2c5209e0c1f713ba93cfeda6348714c3). Conditions of DEC-20261209-006 apply.
  Not in scope: any change to a trading process, service, configuration or connection; installing Python or Git on
  OE; the registry, governance, runtime and role cards; og18.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261209-006, DEC-20261209-005, DEC-20261209-004, RISK-001]
---

## Context

The Owner narrowed the work to two items:
1. Finish the white paper as a standalone bilingual (EN/VI) HTML file and add it to the universal installation kit.
2. Use the same kit, as fixed and accepted on BO20, for a trial deployment on OE10 (Windows). The Owner copies the kit,
   extracts it, runs Install_AGE.bat and performs acceptance.

The Owner approved the principle of DEC-20261209-006 and asked for the required deployment approval in the simplest
form, reusing the installer's own checks, with an extra check only for a real risk the installer does not cover.
The registry, runtime and design are unchanged, and the scope is not widened.

## Decision

1. **One kit.** The kit above is the official kit from approval on. Its code is the code accepted on BO20, so the BO20
   acceptance carries over: 19/19 criteria, and 15 PASS for the fixed helper. WHITE_PAPER.md remains in
   records/evidence/DEC-20261209-005/kit/ as the earlier text. The HTML file is the maintained white paper.
2. **OE trial deployment**, D3, under DEC-20261209-006:
   - **Kit unchanged.** The step 1 hash check proves it.
   - **No effect on trading.** The installer writes only:
     - the account's Claude user settings;
     - `%LOCALAPPDATA%\sen05_age`;
     - `%USERPROFILE%\sen05_age_audit`;
     - a temporary folder for the rehearsal, which it removes.

     It reads no trading file and starts or stops no process except its own temporary ones.
   - **Automation check.** The installer cannot cover one risk: a scheduled task or service that starts Claude Code
     under this account would be gated by AGE. Step 2 of OE_steps.md lists such tasks and services, read only, and
     must print none. The installer covers the rest of the host survey:
     - prerequisites;
     - running Claude processes;
     - settings state;
     - earlier AGE.
   - **Handoff.** The OE workspace's `catchup.md` names DEC-20261209-007 and DEC-20261209-006.
3. **Acceptance on OE.** The deployment is accepted when all of these hold:
   - the hash matches;
   - the automation check prints none;
   - the installer reports `INSTALL OK`;
   - `ACCEPTANCE CHECKS: 15 PASS, 0 FAIL`;
   - `/compact` and resume both answer "role MA, framework 1.4";
   - `catchup.md` has been created;
   - the Owner confirms that no trading process, service or connection was stopped, restarted or changed.

   Expected and accepted: REALITY shows `module UNKNOWN`, because module OE has no workspace field (registry option A).
4. **Rollback.** Uninstall_AGE.bat restores the user settings bytes. Trading is not involved.

## Evidence

- Kit files: SHA256SUMS in records/evidence/DEC-20261209-007/kit/. The first five lines equal those of
  DEC-20261209-005. Extracted from the zip on OG8, `sha256sum -c SHA256SUMS` gives OK for all eight files.
- The helper has no dependency on the kit's file list: age_kit.py reads no README, white paper or SHA256SUMS.
- HTML checks on OG8 (2026-12-09):
  - The tag structure parses cleanly. No duplicate ids. Every anchor resolves.
  - No external URL, script, font or image.
  - No IP address, account name, session id or key fingerprint.
  - Rendered in headless Chrome in English and Vietnamese at desktop and mobile widths.
- REALITY on OE (INFERRED from the code and the registry):
  - hostname WIN-LJ33FHB00VT is in registry:systems → `VM OE`;
  - module OE has no `workspace` → `module UNKNOWN`;
  - the check's REALITY item tests only the hostname, so it passes.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9, after the Owner's scope change and approval of the
  DEC-20261209-006 principle. Runtime, governance, registry and role cards unchanged.
- 2026-12-09: approved by the Owner at d933c2c (P1, quoted above). Kit aedcddba… is now the official kit at
  ~/sen05_age_audit/v14/kit/ (SHA256SUMS there updated); c3f5f781… moved to superseded/. The Owner copies the kit to
  OE10, installs and performs acceptance per OE_steps.md; MA-AGE grades the report.
- 2026-12-09: OE10 check rerun without reinstall (final helper 4af55a1b): 14 PASS, 1 FAIL. The FAIL is the user
  settings keys model and modelSettings, changed by the Owner on purpose; the Owner accepted it as a configuration
  exception and kept the original result. Nested session denied through the designed "no confirmed role" branch.
  Evidence: oe10_check_20261209T090823Z.txt. Open: /compact, resume, catchup.md, no-trading-impact confirmation.
- 2026-12-09: OE10 acceptance closed by the Owner within the approved scope (oe10_acceptance_close_2026-12-09.md):
  check 14 PASS, 1 FAIL as an accepted settings exception; /compact and resume PASS (role MA, framework 1.4);
  catchup.md created and injected after /compact (Owner statement); no explicit no-trading-impact sentence in the
  record, OE operational issues handled separately (Owner). Resume context freshness recorded as RISK-018.
