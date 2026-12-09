---
id: DEC-20261208-011
type: decision
title: "Deploy AGE v1.4 on OG8 (TASK-20261208-004 stage [D-OG8]) from the approved package 69618a9 with the bound deployment script; clean-up and BO20 excluded"
class: D3
status: proposed
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: null, identity: null}
provenance: {level: P0, evidence: null}
subject_revision: {kind: git-commit, value: 69618a9a180bf8ae5baf5bf70e40c826e14c18c4}
scope: >
  Stage [D-OG8] of TASK-20261208-004 on OG8 only. The Owner runs it from a plain terminal, not under Claude, following
  records/evidence/DEC-20261208-011/og8_deploy_guide.md (SHA-256
  f712bde97732a5ebc50b3cae7c2d4157353e6c708ba279fbbe55ab61bc11c207), Parts 1 to 4. Bound values:
  source_commit 69618a9a180bf8ae5baf5bf70e40c826e14c18c4;
  manifest SHA-256 319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446;
  zip SHA-256 a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888, the file
  ~/sen05_age_audit/v14/sen05_age-1.4-69618a9.zip;
  tools/age_deploy.sh of 69618a9, SHA-256 4d60d4744e1e8f9af959d1a271a52720b67f21e81a852d612a09180a9332fcff, run as
  ~/sen05_age_audit/v14/age_deploy.sh, with the subcommands preflight, deploy, verify and, if needed, rollback.
  Any other zip, script or value needs a new approval.
  Also approved: the MA's acceptance checks of the guide's Part 3. These include nested `claude -p` sessions in a
  scratch directory under the real user settings (SA condition A1), dry runs of the installed hook commands in the WE
  workspace with synthetic session ids, and the token measurement.
  Not approved: `age_deploy.sh cleanup` and every clean-up action, including stopping or removing Redis 6381 or
  age-redis.service, deleting ~/.config/sen05_age, the legacy state, the v1.3 caches, settings backups, worktrees or
  branches (SA condition A3: a separate Owner decision after acceptance and C1-C5). Also not approved: stage [B] on
  BO20; any change to WE files, settings or services; Redis 6379/6380; trading services and data; credentials; code
  changes or a rebuild of the package.
date_proposed: "2026-12-09"
date_decided: null
supersedes: []
related: [TASK-20261208-004, DEC-20261208-009, DEC-20261208-010, RISK-001, RISK-011, RISK-017]
---

## Context

The candidate stage approved by DEC-20261208-009 is complete:

- The IE built candidate 69618a9. [U], [I] and [W0] passed (TASK Evidence).
- The MA review gave **PASS**, with an independent rebuild that was byte-identical.
- The **SA final audit** gave **CONDITIONAL PASS** with conditions A1–A4, C1–C5 and B1–B2. The SA recorded it in
  `records/evidence/TASK-20261208-004/sa_final_audit_2026-12-09.txt` (SHA-256 `3ed9430d…6c74`, commit e30fc6e).
- On 2026-12-09 the Owner told the MA: "Owner chấp nhận kết quả SA Final Audit và toàn bộ điều kiện A1–A4, C1–C5,
  B1–B2."

Facts checked by the MA on 2026-12-09 (VERIFIED):
- N2 holds: `git diff aa3268b main` over the whitelist paths is empty.
- The script blob at 69618a9 has SHA-256 `4d60d474…fcff`.
- The two v1.3 settings backups have SHA-256 `3b016ecd…`. This equals PRE_SHA of the v1.3 deployment, so they are the
  settings from before AGE.

Evidence preserved by the MA before this decision, at the Owner's request:
- Location: `~/sen05_age_audit/v14/` (folder mode 700, files 600), with `SHA256SUMS`.
- The approved zip and `age_deploy.sh` (from the 69618a9 blob).
- `deploy_vars.sh`, holding the bound values.
- The IE test evidence `ie_tests_2026-12-08.tar.gz` (the [I] logs, the AC15 rehearsal, the v1.3 measurement clone,
  and the before/after records).
- The settings backups `settings.json.age-bak-20261208T155730{015294,509670}Z` and the current settings
  (`ac96a935…`).
- The test logs were checked for secret values before they were copied: none found.

## Decision

Approve stage [D-OG8] as scoped above. The SA conditions map as follows.

- **A1:** guide Part 3, items 2–4, added to the [D-OG8] acceptance criteria of the TASK. They cover:
  - a successful designation in the VS Code panel and in the terminal CLI, each with one new `roles.jsonl` line
    carrying all fields;
  - a nested `claude -p "ROLE: SA"` refused under the real hooks, with no `.designation` file, no new
    `roles.jsonl` line and its tools denied.
- **A2:** `verify`, without `--repo`, is mandatory in guide Block 2.3. It is required again before clean-up and before
  [B]. The limit of the gate is recorded in TASK Evidence and in RISK-001: the gate compares only the manifest
  digest, so a change to `age.py`, or a consistent rewrite of the files, `MANIFEST.json` and `install.json`, is not
  detected. This is detection of accidental damage and incomplete installs, not tamper protection.
- **A3:** clean-up is not part of this decision; see Consequences.
- **A4:** the Owner acknowledges the rollback scope stated in Consequences. Guide Blocks 1.3, 4.1 and 4.2 carry the
  mitigation.
- **B1, B2:** added to the [B] criteria of the TASK, for the later BO20 decision. Not part of this decision.
- **O1–O3:**
  - O1, O2: guide Block 2.4 (no sessions in the TASK-003 worktree or the v1.3 test clone until clean-up).
  - O3: guide Block 1.1, with the script's own check.
- **O4:** the Windows commands come with the [B] instructions.

## Consequences and limits

- **Rollback (first transition, before acceptance):** `age_deploy.sh rollback`, guide Part 4.
  - It reverts the merge, moves `released` back, and runs `uninstall`.
  - It then restores `~/.claude/settings.json` byte for byte from `first_transition_backup`.
  - **A4:** every non-AGE change to that file made after the install (for example `model`) is undone. The data is
    kept in the backup that `uninstall` makes; Block 4.2 lists the differing key names, and the Owner reapplies what
    should stay.
  - Redis 6381, the legacy state and the v1.3 code come back unchanged.
  - A new deployment after a rollback needs a new Owner decision.
- **Clean-up (A3), a separate Owner decision.** It may be proposed only after acceptance, when all five conditions
  hold:
  - **C1:** the Owner's acceptance of [D-OG8] is quoted verbatim in the record. Every [D-OG8] criterion, A1 and A2
    included, has passed, and the acceptance evidence is committed on main.
  - **C2:** the settings backups are copied to `~/sen05_age_audit` with SHA-256, or the Owner states that deleting
    them is accepted.
    - The v1.3 backups are already copied.
    - The `first_transition_backup` and `install.json` are copied by guide Block 2.3.
  - **C3:** the approved zip and the [I] logs are in `~/sen05_age_audit` with SHA-256. Done 2026-12-09
    (`~/sen05_age_audit/v14/SHA256SUMS`).
  - **C4:** the Owner copies the bundle and the audit folder off the VM (RISK-017), or records why not.
  - **C5:** `verify` passes just before clean-up, and no Claude session is open (the script also checks this).

  After clean-up, the legacy runtime evidence and Redis 6381 are gone for good. The v1.3 code stays in the Git
  history.
- **Between deploy and clean-up:** sessions opened in the TASK-003 worktree or in `~/.cache/age_v13_test/v/sen05_age`
  run the v1.3 project hooks again (O1). Do not open sessions there.
- **Limits that remain** (MA review and SA audit):
  - There is no end-to-end evidence before this stage. Part 3 provides it.
  - The gate's integrity check is limited (A2).
  - A nested Claude session launched detached is not detected (RISK-001).
  - Part 4 has a margin of 268 characters; if exceeded, it degrades without denying tools.
  - Approval provenance is P1: attributed, not authenticated (RISK-011).

## Log

- 2026-12-09: proposed by MA-AGE session d8b728d9 after the Owner accepted the SA final audit and its conditions.
  - Evidence preserved in `~/sen05_age_audit/v14/`.
  - Deployment guide: `og8_deploy_guide.md`.
  - Conditions taken from the SA's own record (e30fc6e).
