---
id: DEC-20261210-001
type: decision
title: "Governance 1.6: remove the read-only records share from governance, runtime text, kit and white paper"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: edf57712-b43d-40df-b793-54ed069099cd, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner request to the MA-AGE session edf57712-b43d-40df-b793-54ed069099cd, 2026-12-10 (attributed, not
    authenticated; RISK-011), after the share was removed (DEC-20261209-011 Log): "Ok, hiểu rồi. Vậy thôi, tôi quyết
    định lại, bỏ phần global records đó, bạn hãy build bản package mới nhé, làm tới bước như cũ là được rồi". MA-AGE
    stated its reading before building: remove the share mechanism only; keep the Global/Local record split; version
    1.6; stop at a candidate with digests for the Owner's approval; nothing installed on any VM.
subject_revision: {kind: git-commit, value: 403f1a57940fa94c4743f89c46df3b0918acc10c}
scope: >
  The text changes below to the preamble and Level 5, the IE card, records/README.md and one runtime text line;
  the 1.6 package built from the candidate commit; a 1.6 Universal Installation Kit equal to kit 1.5 without the
  Global Records step, its commands and the two Connect_Records wrappers; the white paper sections on the share.
  Levels 1-4, TD, decision classes, registry, gate logic, hooks, install and uninstall logic, and every trading
  process, service, configuration or connection are out of scope. Approval (a later Owner statement) binds the
  candidate commit, the package and manifest SHA-256, the kit SHA-256 and the white paper SHA-256, before any VM is
  updated.
date_proposed: "2026-12-10"
---

## Context

DEC-20261209-012 (governance 1.5) introduced Global Records read by other hosts through the read-only SMB3 share of
DEC-20261209-011. On BO20 the share worked from the interactive logon, but the Claude session, which runs from DEV22
by key-based SSH, could not use the stored credential (check_20261210T032700Z). The Owner runs every session that
way, so no Windows session can use the share. The Owner removed it (DEC-20261209-011 revoked) and then asked for a
package without it, so that governance, kit and white paper no longer describe a mechanism that does not exist.

## Decision (proposed)

1. **Governance 1.6** (source `SEN05_AGE_Governance_v1.6.md`, SHA-256 a05ec395…; Levels 1-4 and TD unchanged):
   - Preamble: title v1.6, "Supersedes v1.5", revision scope names the removal of the share.
   - Level 5: "Other hosts read them through the read-only share `\\10.11.12.8\sen05_records` (Linux:
     `/mnt/sen05_records`)." becomes "Sessions on other hosts have no direct access to them; when their work depends
     on one, the Owner provides its text." The sentence "Runtime, governance, role, gate, Local Records and
     `catchup.md` never depend on the share." is removed; "If a Global Record cannot be read" becomes "cannot be
     read or has not been provided"; "re-read it" becomes "read it again, or ask the Owner for its current text".
   - Unchanged: the Global/Local split, where each is kept, IDs, UNKNOWN and pause of dependent work only.
2. **Derived files:** IE card 0.4 (a Global decision on a host other than OG8 is the text the Owner provides);
   governance_version 1.6 in the three cards; records/README.md; the RETRIEVAL line of tools/age.py (text only).
3. **Kit 1.6:** kit 1.5 (age_kit.py 49d238b0) without the Global Records step 7, the commands `records`,
   `records-disconnect`, `records-server-remove`, `records-rehearse`, the GLOBAL RECORDS line of `check`, and
   Connect_Records.sh/.bat. Install, uninstall and check logic otherwise unchanged; the kit no longer uses sudo.
4. **White paper:** the share parts removed; Global Records described as kept on OG8 and given by the Owner.

## Acceptance (per host, after approval)

`Uninstall_AGE`, then `Install_AGE` of kit 1.6: INSTALL OK (AGE local); in a Claude session `ACCEPTANCE CHECKS: 15
PASS, 0 FAIL`; the session shows framework 1.6; catchup.md unchanged by the update.

## Rollback

Kit 1.5 (32192689, ~/sen05_age_audit/v15/kit/) by Uninstall_AGE then Install_AGE, skipping its step 7.

## Log

- 2026-12-10: proposed by MA-AGE on the Owner request quoted above.
- 2026-12-10: candidate built and tested (tests_2026-12-10.txt); waits for the Owner. Commit 403f1a5; package
  sen05_age-1.6-403f1a5.zip 4f7897afe0b403e5e8f1445a2b485c29aee63376f530c96d49e8e7955f52f96a, manifest
  bb5355d69b67e118b6f2bd0b9d9b8600c74c8a20fe2eb43937770207131fbfe5; kit AGE_Install_Kit_v1.6.zip
  8b57aec5703ddf5a2572fab0549a2795ddd19c0be398be7b9865e6accfd7556d (age_kit.py 690a40da…); white paper
  9daca43d68d465e3dac9ff455d173094b31c017ea53a2824cd95fbb65db28223; files in ~/sen05_age_audit/v16/candidate/.
  `released` stays at b3de5eb until approval. Deployment after approval: OG8, BO20, DP6, OE10, og18 by Uninstall_AGE
  then Install_AGE of kit 1.6 (OE10 and og18 under DEC-20261209-006 conditions; this decision is their per-host D3).
- 2026-12-10: white paper presentation revised on the Owner request "về file html hướng dẫn, nội dung đã tốt, nhưng tôi
  muốn nên visualization nhiều hơn và trực quan hơn, chữ quá nhiều ko hay": diagrams, cards and flows lead each
  section; the longer prose moved into collapsed "Read the details" blocks (no paragraph, table or list removed, except
  the reader paragraph, now a three-card map); one stale 1.5 phrase removed ("type the passwords the kit asks for",
  EN and VI; kit 1.6 asks no password). Governance, package, age_kit.py, README and wrappers unchanged. New white
  paper d83aa821ea0dd218c9db3bdacabe10fd4a64bd577c5bf4a77ebc56b90cdc49e9; new kit AGE_Install_Kit_v1.6.zip
  594226c22331dabb6868a27291e1cf11cd8d18669fb1ed7c4fc476d12a3f5f97 (built twice: identical). Kit 8b57aec5 and
  white paper 9daca43d superseded, never approved (~/sen05_age_audit/v16/superseded_8b57aec5/). Tests in
  tests_2026-12-10.txt (R5). Waits for the Owner.
- 2026-12-10: Owner keeps 1.6 ("Giữ 1.6 nhé"): the share mechanism stays removed, the Global/Local concept stays.
  Owner on the white paper: "white paper lặp lại ý khá nhiều, tôi nghĩ nên viết một cách tường minh, logic, hệ
  thống,... Nội dung và cách viết thì ok". White paper restructured so that each idea has one home: Part 3 gains Key
  concepts (five things, roles, catchup.md, records with the hosts diagram), Three kinds of control (old layers and
  enforced/expected table merged) and one Who does what (old Part 3 and Part 4 practical guide merged); Part 2 gains
  Levels in practice; Part 4 merges compact/resume/new session into Sessions, puts the complete example under MA, IE
  and SA and the worked examples under Authority; Part 7 known limitations keep the technical items only. Duplicated
  passages removed; four cross-references updated. New white paper
  43f858784ac078a17e494c300afcba682a2691ff5f405450cd1474e72b025c2e; new kit AGE_Install_Kit_v1.6.zip
  9ec49b7f01c00baca514a90fea8271e19028ffbac44a81a4b43b38ab62aa78a6 (built twice: identical). Kit 594226c2 and
  white paper d83aa821 superseded, never approved (~/sen05_age_audit/v16/superseded_594226c2/). Package, age_kit.py,
  README and wrappers unchanged. Tests: tests_2026-12-10.txt (R6). Waits for the Owner.
- 2026-12-10: Owner approved updating the public claude.ai page of the white paper ("Ok, đồng ý"); page
  https://claude.ai/artifact/4FCG7EYQCnAAFvM5uJkw6S now shows white paper 43f85878 plus one claude:search meta tag
  (page file 379e6a02efaea511b0ad4f1ad1446b3349a46cf11b2bac9d207b0beee3f1942b). The page is not an approval of 1.6.
- 2026-12-10: APPROVED by the Owner: "Duyệt nhé", the answer to MA-AGE's question naming the exact digests: kit
  AGE_Install_Kit_v1.6.zip 9ec49b7f01c00baca514a90fea8271e19028ffbac44a81a4b43b38ab62aa78a6, white paper
  43f858784ac078a17e494c300afcba682a2691ff5f405450cd1474e72b025c2e, package sen05_age-1.6-403f1a5.zip
  4f7897afe0b403e5e8f1445a2b485c29aee63376f530c96d49e8e7955f52f96a (manifest
  bb5355d69b67e118b6f2bd0b9d9b8600c74c8a20fe2eb43937770207131fbfe5), source commit 403f1a5, for reinstalling OG8,
  BO20, DP6, OE10 and og18 (attributed, not authenticated; RISK-011). Checked before release: candidate sha256sum -c
  2/2; kit contents 8/8; the package inside the kit is 4f7897af with manifest bb5355d6; age_kit.py constants VERSION
  1.6, ZIP_SHA, MANIFEST_SHA and COMMIT equal the approved values; the 19 package files other than MANIFEST.json equal
  their sources at 403f1a5 through the age.py PACKAGE map. Released without rebuilding: the approved files moved
  unchanged to ~/sen05_age_audit/v16/kit/ and extracted there (2/2 outside, 8/8 inside); candidate sums kept as
  v16/SHA256SUMS.candidate. `released` fast-forwarded from b3de5eb to 403f1a5 (git fetch . 403f1a5:released, refuses a
  non-fast-forward). Per host, after the Owner closes Claude Code: Uninstall_AGE, then Install_AGE of kit 1.6;
  acceptance as above. OE10 and og18 under DEC-20261209-006 conditions. Next: OG8.
