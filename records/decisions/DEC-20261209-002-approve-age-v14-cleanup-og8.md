---
id: DEC-20261209-002
type: decision
title: "Clean-up of legacy AGE v1.3 and Redis 6381 on OG8 after the [D-OG8] acceptance (TASK-20261208-004 Plan section 6, SA A3, C1-C5), with one self-checking script"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner phê duyệt DEC-20261209-002 tại commit 935d7cdcec31d94d281a33cb7c1e5f8953962ce1:
    cleanup AGE v1.3 trên OG8 bằng run_cleanup.sh SHA-256
    a6de1660d5783c42311e29475e4e601d3733d992db902c7352bda99bbf873f94." "C4: Owner chấp nhận trì hoãn sao lưu ngoài VM
    để ưu tiên hoàn thành cleanup và portability. Giữ nguyên toàn bộ thư mục audit trên OG8 và ghi nhận RISK-017 chưa
    được giải quyết."
subject_revision: {kind: git-commit, value: 935d7cdcec31d94d281a33cb7c1e5f8953962ce1}
scope: >
  OG8 only. The Owner closes every Claude session and runs, from a plain terminal, the one block given in Decision.
  The block checks the SHA-256 of ~/sen05_age_audit/v14/run_cleanup.sh (copy of
  records/evidence/DEC-20261208-011/run_cleanup.sh, SHA-256
  a6de1660d5783c42311e29475e4e601d3733d992db902c7352bda99bbf873f94) and runs it.
  The script checks every condition first. It then runs the approved
  `age_deploy.sh cleanup` (SHA-256 4d60d4744e1e8f9af959d1a271a52720b67f21e81a852d612a09180a9332fcff, unchanged).
  That step removes only the following:
  - the legacy v1.3 state ~/.local/state/sen05_age;
  - the v1.3 caches ~/.cache/age_v13_test and ~/.cache/age_v13_deploy;
  - the ~/.claude/settings.json.age-bak-* files up to the first-transition backup (audit copy kept, C2);
  - the merged worktrees and branches task/TASK-20261208-003-v13 and task/TASK-20261208-004-v14;
  - age-redis.service, that is Redis 6381 (stop, disable, unit file removed, daemon-reload);
  - ~/.config/sen05_age.
  Trading components (Redis 6379, Redis 6380, we-worker) and their data are only read: the MainPIDs must be the same
  before and after. Not approved: any other change; the v1.4 package and install; ~/.claude/settings.json; the
  audit folder (only new files are added there); WE; BO20 [B].
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261208-011, DEC-20261209-001, TASK-20261208-004, RISK-001, RISK-011, RISK-017]
---

## Context

The Owner accepted [D-OG8] on 2026-12-09
(`records/evidence/DEC-20261208-011/og8_acceptance.md`, which is C1). The Owner then allowed the MA to prepare the
clean-up under C1–C5. The clean-up script must be English only, handle the user D-Bus correctly, check every
condition before any change, and be run as one block. The deployment wrapper had stopped on a broken user bus
(defect D-W1, `deploy_2026-12-09.txt`).

Before writing the script, the MA checked OG8 read-only (all VERIFIED, 2026-12-09):
- both worktrees are clean;
- both task branches are merged into main;
- nothing is connected to Redis 6381;
- the only reverse dependency of age-redis.service is default.target;
- with its own bus settings, step 1 of the script passes on OG8.

## Decision

Approve the clean-up above. It is run by the Owner with this one block, after every Claude session is closed:

```bash
f=~/sen05_age_audit/v14/run_cleanup.sh; echo "a6de1660d5783c42311e29475e4e601d3733d992db902c7352bda99bbf873f94  $f" | sha256sum -c --quiet - && bash "$f"
```

The script works in four steps.

1. **Environment.**
   - It stops if a claude process is running.
   - It sets XDG_RUNTIME_DIR=/run/user/$(id -u) and DBUS_SESSION_BUS_ADDRESS=unix:path=$XDG_RUNTIME_DIR/bus and
     stops if the user bus is not reachable.
   - redis-server, redis6380, we-worker and age-redis must be active with a MainPID.
   - It stops if a client is connected to 6381.
2. **Conditions.** It checks:
   - the age_deploy.sh digest;
   - that the repository is on main;
   - C1: `og8_acceptance.md` is on main;
   - A3/C4: this record is on main with `status: approved`;
   - C2: the first-transition backup copy matches the live backup;
   - C2/C3: the audit folder SHA256SUMS and the bundle checksum;
   - C5: `verify` and `verify --repo`;
   - that both worktrees are clean and merged.
3. **Clean-up.** It runs `age_deploy.sh cleanup`.
4. **Checks after.** It checks:
   - `verify` and `verify --repo`;
   - that trading MainPIDs are unchanged;
   - that nothing listens on 6381;
   - that every removed path is gone;
   - that settings.json is unchanged;
   - SHA256SUMS.

   It writes post_cleanup_state.txt and prints `CLEANUP OK`.

A stop before step 3 changes nothing. A stop during or after step 3 says so and tells the Owner not to rerun.

The SA conditions are met as follows:
- A3: separate approval, only after C1–C5.
- C1: acceptance recorded (above).
- C2: settings backups copied; `settings_backups/` holds the v1.3 backups and settings.json.age-bak-20261209T022002958101Z.
- C3: zip and [I] logs in `~/sen05_age_audit/v14` with SHA256SUMS.
- C4: the Owner's statement in the approval, recorded in provenance: either an off-VM copy of `~/sen05_age_audit`
  was made, or the reason none was made.
- C5: checked by the script just before the clean-up.
- A2: `verify` before clean-up, inside the script.

## Evidence

- `records/evidence/DEC-20261208-011/rehearsal_cleanup_2026-12-09.txt`: rehearsal in a temporary HOME, cases G1–G8,
  all as expected, including a broken user bus and a second run.
- Script: English only (ASCII), `bash -n` OK.

## Consequences

- After clean-up, the legacy runtime evidence on disk and Redis 6381 are gone for good. The evidence stays in:
  - `records/evidence/TASK-20261208-003` and `records/evidence/TASK-20261208-004` (committed);
  - `~/sen05_age_audit`: the git bundle, the settings backups and the logs.
- The first-transition rollback (A4) is no longer available once the backups in ~/.claude are removed. The audit copy
  stays for a manual restore.
- No clean-up step touches Redis 6379/6380, we-worker or trading data.

## Log

- 2026-12-09: created (proposed) by MA-AGE session d8b728d9 after the Owner's [D-OG8] acceptance.
  - Supersedes the earlier prepared run_cleanup.sh (7075bf39…6054), which was never approved.
  - The new script adds the D-Bus handling, the A3/C4 record check, the C2 byte comparison, the worktree checks,
    English messages (DEC-20261209-001) and the post-clean-up checks.
- 2026-12-09: approved by the Owner (statement quoted in provenance), recorded by MA-AGE session d8b728d9.
  - Subject: this record at commit 935d7cd, with run_cleanup.sh a6de1660…3f94 and age_deploy.sh 4d60d474…fcff.
  - C4: the off-VM copy is deferred by the Owner. The audit folder ~/sen05_age_audit stays complete on OG8.
    RISK-017 stays open and unresolved; after the clean-up, the bundle and audit folder on OG8 are the only copy of
    the legacy evidence that is not in Git.
  - Next: the Owner closes every Claude session and runs the block in Decision.
- 2026-12-09: executed by the Owner (run_cleanup.sh run 20261209T025108Z): CLEANUP OK, all four steps passed.
  - MA independently confirmed the final state: legacy paths, age-redis.service, port 6381, worktrees and task
    branches are gone; trading MainPIDs unchanged; v1.4 verify OK.
  - Evidence: `records/evidence/DEC-20261208-011/cleanup_2026-12-09.txt`. RISK-017 stays open (C4 deferred).
