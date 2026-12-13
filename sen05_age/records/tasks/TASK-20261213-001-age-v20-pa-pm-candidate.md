---
id: TASK-20261213-001
type: task
title: "AGE 2.0 candidate: governance 2.0 text, roles PA and PM in runtime, cards, registry, validator, package, kit and Vietnamese white paper (no installation)"
module: AGE
class: D3
status: approved
owner_role: MA
assignee: {role: IE, instance: IE-AGE, session: null}
approval: DEC-20261213-001
workspace:
  path: /home/administrator/Desktop/sen05_age_worktrees/TASK-20261213-001
  branch: task/TASK-20261213-001-v20
  base_revision: "main at the commit that adds this task file (git log -1 --format=%H -- this file)"
scope:
  allowed:
    - "git worktree add of the workspace path above with the new branch above from base_revision; commits only on that branch (author 'IE (Sonnet 5.5)')"
    - "In the branch: create, modify, move or delete exactly the files of Plan steps 1-9, and nothing else"
    - "Independent test clones (git clone --no-local of the branch) under ~/.cache/age_v20_test/ or the IE session scratchpad; unit and integration tests with HOME (and LOCALAPPDATA in Windows-path tests) set to a temporary directory"
    - "Build the candidate package and kit (Plan step 10) into ~/.cache/age_v20_test/dist/, twice, from the final candidate commit"
    - "Read only: the real AGE repository, ~/.local/share/sen05_age (listing and sha256 only), sha256sum of ~/.claude/settings.json, ~/sen05_age_audit/v16/ (kit 1.6 as the base of kit 2.0)"
    - "In the main checkout ~/Desktop/sen05_age: edit only this task file (status, assignee session, Evidence, Open questions, Handoff, Log) and commit it with git commit --only <this file>"
  forbidden:
    - "Any change of refs `main` or `released`: branch -f, update-ref, merge, reset, rebase, stash, push, any --force, gc --prune"
    - "Any change of the approved text: the source v2.0 differs from design/governance-2.0/SEN05_AGE_Governance_v2.0_draft.md (sha256 2e73a91d) only in the two lines of Plan step 1"
    - "Any change of the white paper content beyond filling the placeholders <commit>, <digest>, <commit phát hành>, <ghi khi phát hành>"
    - "install, rollback, uninstall or verify with the real HOME; writing ~/.claude/settings*.json, ~/.claude.json, ~/.local/share/sen05_age, ~/sen05_age_audit/v16/"
    - "Redis, services, SSH, network, other hosts, WE or any trading module; catchup.md; records other than this task file"
acceptance_criteria:
  - "tools/age_check.py passes on a clean clone of the candidate commit; tools/test_age.py and tools/test_age_check.py pass; counts reported"
  - "Concatenated level bodies equal the source v2.0 byte for byte; `diff` of source v2.0 against draft r1 shows only the two lines of Plan step 1"
  - "With a temporary HOME: ROLE: PA and ROLE: PM are confirmed and show their cards; ROLE: SA, ROLE: MA, ROLE: IE are refused; the gate denies tools without a confirmed role"
  - "Every injected part, measured with its real headers, is at most HOOK_LIMIT (9,500 characters) and every level appears exactly once (catchup ## Now near 1,500 characters, Linux and Windows paths)"
  - "Historical records stay valid: records written with roles SA, MA, IE (approver MA for D1, follow_up_owner SA or MA-<module>) still pass the validator"
  - "git diff --stat base_revision..candidate lists only the files of Plan steps 1-9"
  - "Package and kit built twice give identical SHA-256; the kit's next-step text names ROLE: PA or ROLE: PM; the white paper in the kit differs from design/governance-2.0/SEN05_AGE_White_Paper.html (sha256 8314688b) only in the filled placeholders"
  - "sha256 of ~/.claude/settings.json and of ~/.local/share/sen05_age/current/MANIFEST.json are identical before and after the task"
  - "Evidence (commands, outputs, measured sizes, digests) under records/evidence/TASK-20261213-001/, labelled VERIFIED / INFERRED / UNKNOWN"
created: "2026-12-13"
updated: "2026-12-13"
related: [DEC-20261213-001, DEC-20261210-001, RISK-001]
---

## Plan

1. **Source.** `governance/source/SEN05_AGE_Governance_v2.0.md` is a byte copy of the approved draft r1 with exactly two
   lines changed: line 1 becomes `# SEN05 — AI Governance Framework v2.0`; the `Status:` line becomes `Status: Governance
   text for the AGE pilot. Supersedes v1.6. Approval is given directly by the System Owner and recorded as attributed,
   not cryptographically authenticated.` Move v1.6 to `history/`; add the v2.0 row to `SOURCES.md` (origin:
   DEC-20261213-001).
2. **Split.** `tools/age_split.py` produces `00_preamble.md` and `L1`–`L5` only. `TD_technical_direction.md` moves to
   `design/technical_direction_v1.6.md` with its body unchanged (historical; no longer governance). `governance/README.md`
   follows.
3. **Version.** `VERSION` 2.0 (supersedes 1.6, source and sha256); `CHANGELOG.md` entry.
4. **Runtime** `tools/age.py`: `ROLES = ("PA", "PM")`; cards `PA`, `PM`; designation and deny texts; the RETRIEVAL lines
   without the technical-direction line; PARTS rebalanced only if a part exceeds HOOK_LIMIT (report the measurement
   first; the gate logic, HOOK_LIMIT, marker mechanism and number of parts stay unchanged).
5. **Cards.** `roles/cards/PA.md` and `roles/cards/PM.md` (card_version 1.0, governance_version 2.0): mission, the IDs of
   their rights and prohibitions in Level 4 (by reference, not restated), session start, escalation. Delete `SA.md`,
   `MA.md`, `IE.md`. `roles/conventions.md`: only role names that changed.
6. **Registry.** `registry/roles.yaml`: roles Owner, PA, PM; decision classes as Level 4 of 2.0; planned instances one PA
   and one PM per workspace; the advisor as a note, not a role.
7. **Validator** `tools/age_check.py`: D1 approver `PA` or `Owner`, with `MA` accepted for decisions dated before 2.0;
   follow_up_owner `Owner`, `PA-<module>`, `PM-<module>`, with `SA` and `MA-<module>` accepted as legacy.
8. **Templates and README.** `records/templates/*`: proposer PM, D1 approver PA, task assignee PM, owner_role PA;
   `records/README.md` and `README.md`: role names only.
9. **Tests.** `tools/test_age.py`, `tools/test_age_check.py` follow the new roles without weakening any assertion; add
   tests for refusal of `ROLE: SA`, `ROLE: MA`, `ROLE: IE` and for legacy records.
10. **Build.** Package `sen05_age-2.0-<commit>.zip` from the final candidate commit; kit `AGE_Install_Kit_v2.0` = kit 1.6
    with version, package and role texts changed only; the white paper is `design/governance-2.0/SEN05_AGE_White_Paper.html`
    with the placeholders filled (Vietnamese only, by Owner decision 2026-12-13). Record all SHA-256 in Evidence.

Stop at the candidate: status `review`, Handoff filled. MA-AGE reviews; the Owner approves Gate 2 by the digests. Nothing
is installed on any host before Gate 2.

## Evidence

## Open questions and blockers

## Handoff

## Log

- 2026-12-13: created (approved) by MA-AGE session 2070e763 under DEC-20261213-001 Gate 1 and the Owner's approval of
  the transition ("2. Ok": MA-AGE plans, IE-AGE implements, MA-AGE reviews; 1.6 stays in force until 2.0 is released).
