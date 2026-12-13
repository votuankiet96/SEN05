---
id: DEC-20261208-009
type: decision
title: "AGE v1.4: legacy clean-up and portable release package (TASK-20261208-004 candidate stage) and the governance v1.4 text"
class: D3
status: approved
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-08 (attributed, not
    authenticated): "Owner chính thức phê duyệt DEC-20261208-009 (D3) và TASK-20261208-004, theo baseline
    aa3268bff7eb4c3dcbbb35481b726540e8f0fa69 và kết quả Independent Architecture Review PASS của SA."
    "Chấp nhận bổ sung N1 và N2 trong phạm vi đã duyệt." "Cho phép bắt đầu giai đoạn ứng viên AGE v1.4 Clean-up &
    Portable Packaging." "Phê duyệt này chỉ áp dụng cho giai đoạn ứng viên. Chưa cho phép triển khai chính thức,
    thay đổi released, dừng Redis 6381 hoặc xóa thành phần legacy trên môi trường đang vận hành."
subject_revision: {kind: git-commit, value: aa3268bff7eb4c3dcbbb35481b726540e8f0fa69}
scope: >
  Proposed. On approval the subject is bound to (a) the commit on main that contains this record and
  TASK-20261208-004 as reviewed by the Owner, and (b) the governance v1.4 source text with SHA-256
  508b03eccc702bc6d94ba198724500b10e9ced8b70999ebe07f3834c173e85c5
  (records/evidence/DEC-20261208-009/SEN05_AGE_Governance_v1.4.md, 29,784 bytes; diff against v1.3 in
  records/evidence/DEC-20261208-009/governance_v1.3_to_v1.4.diff and below).
  Approves: the candidate stage of TASK-20261208-004 exactly as its front matter scope and Plan state (IE
  implementation on a task branch in a separate worktree, unit and isolated integration tests on OG8, the
  deployment rehearsal on clones with a temporary HOME, the W0 Windows probe run by the Owner on BO20 (one
  PowerShell block writing only under C:\age_w0\, the extension's bundled claude.exe called by absolute path, one
  extension session in that folder; real user settings, the BO workspace and its project settings untouched), the candidate package build and the MA's independent rebuild,
  MA independent review, SA confirmation of B1, C1 and C2), and the v1.4 text as the governance source of that
  candidate.
  Not approved: any merge into main, any move of `released`, any real install, any change to
  ~/.claude/settings.json, stopping or removing age-redis.service, deleting ~/.config/sen05_age, legacy state,
  caches, worktrees or branches, any WE change (WE changes go through MA-WE), any action on BO20 other than W0,
  Redis 6379/6380, trading data or services. Deployment on OG8 [D-OG8], the clean-up after OG8 acceptance and the
  BO20 install [B] need one later Owner decision bound to the package's source_commit, its manifest digest, the
  SHA-256 of the zip file itself and the SHA-256 of tools/age_deploy.sh; OG8 and BO20 then install that same zip,
  and no package is rebuilt during deployment.
date_proposed: "2026-12-08"
date_decided: "2026-12-08"
supersedes: []
related: [TASK-20261208-004, DEC-20261208-008, DEC-20261208-007, TASK-20261208-003, RISK-001, RISK-010, RISK-011, RISK-017]
---

## Context

The Owner directive "AGE Clean-up & Portable Packaging" (2026-12-08) asks for one lean governance system: no
Redis, no SSH or cross-VM mechanism, no parallel legacy architecture, a package that installs once per user
account on Linux and Windows, OG8 as the post-clean-up verification host and BO20 (Windows) as the first
portability test. Verified capabilities must not degrade.

MA-AGE (session d8b728d9) surveyed OG8 on 2026-12-08 (read only). Main facts, VERIFIED unless marked:

- tools/age_redis.py (874 lines) serves the hooks, the role gate, `install` and `get` from git `released`, and
  `publish`/`check` for the Redis 6381 mirror. Ten `--global` hooks in ~/.claude/settings.json call it.
- age-redis.service (127.0.0.1:6381, `save ""`, `appendonly no`) runs and republishes on start; no session
  depends on it. Credentials and config: ~/.config/sen05_age/ (4 files).
- tools/age_remote.py (SSH forced-command pilot for BO20) is not in OG8 authorized_keys; BO20 side UNKNOWN.
- Duplicate project hooks: sen05_age/.claude/settings.json and wisdom_engine/.claude/settings.json (also in the two
  WE worktrees) call tools/age_redis.py; they stay silent only while the `--global` hooks are installed.
- `python3 -I <missing file>` exits 2. Once tools/age_redis.py is gone, the WE project UserPromptSubmit hooks
  would exit 2, which Claude Code treats as a blocked prompt (INFERRED from the hook contract); once the
  `--global` entries are replaced, they would also stop being silent and inject a second copy. The WE hooks must
  therefore be removed before the switch.
- Session state ~/.local/state/sen05_age/sessions: 163 files, 1.6 MB in two days, with no pruning.
- Hook outputs: 7,082 / 7,171 / 8,733 / 4,917 characters; the limit per hook output is 9,500.
- Level 5 of v1.3 says sessions load governance "directly from the local Git branch `released`". An installed
  package makes that sentence untrue, so the text needs a revision (D3).

The Owner approved the architecture direction on 2026-12-08 (installed release package used identically on OG8
and BO20; v1.4 with an exact diff; a read-only BO20 check run by the Owner; DEC-20261208-008 follow-ups in the
same release) and added requirements, all carried into TASK-20261208-004: check against the Owner-approved digest,
no Redis anywhere, no Git needed to load governance, but Git facts of the workspace still reported (else UNKNOWN), Windows
fail-closed verified for missing Python, crash and timeout, a rollback for the first switch from v1.3, keep audit
evidence and the rollback means until acceptance and then remove the legacy, no deletion of active session state
and a safe re-load for resumed old sessions, catchup.md never overwritten (a missing file is announced with how to create
it), measured tokens, non-AGE Claude settings preserved, Redis 6379/6380 and trading untouched. That message
approved the direction, not the implementation or the deployment.

The SA's Independent Architecture Review of the plan was accepted by the Owner on 2026-12-08 (quoted as given to
the MA, attributed, not authenticated). The Owner asked the MA to complete this record and the TASK for:

- **B1, package approval and integrity:** build from the candidate commit; bind the approval to source_commit, the
  manifest digest and the SHA-256 of the actual zip; the same artifact on OG8 and BO20; no rebuild during
  deployment; after the merge, verify that the whitelist content on `released` equals the manifest; install before
  the merge if the migration order and rollback are shown to be safe.
- **C1, audit evidence:** keep the role designation evidence before the old session state is deleted, metadata only
  (no context, credentials or unneeded CLAUDE.md copies); keep the git bundle and the audit evidence outside the
  operational package.
- **C2, Windows:** use the BO20 survey; identify the shell that the Claude Code extension actually uses before fixing
  the Windows hook design; verify the gate on the real BO20 for no role, an interpreter that does not start, a crash,
  a timeout (including before the watchdog starts) and role assignment; never state that AGE governs BO20 before the
  mandatory criteria pass; otherwise stop and report.
- **Migration:** close the Claude sessions before the switch; MA-WE handles every hardcoded path and legacy hook,
  worktrees included; rollback stays possible until acceptance; afterwards the legacy runtime, the AGE Redis, the
  SSH pilot and old dependencies are removed completely; trading untouched.

Only the SA's confirmation that B1, C1 and C2 are handled is required; no full re-audit. Baseline for that
confirmation (TASK-20261208-004 at the commit reported to the Owner with this revision):

| Condition | Where it is handled |
|---|---|
| B1 build from the candidate commit; approval bound to source_commit, manifest digest and zip SHA-256 | Plan 2; AC09; package criterion |
| B1 same artifact on OG8 and BO20, no rebuild during deployment | Plan 2, 6; [D-OG8], [B] |
| B1 installer checks the three values and installs only from the zip | Plan 2, 4; AC03 |
| B1 released equal to the manifest after the merge | Plan 6 step 3; AC04 (`verify --repo`) |
| B1 install before merge, with rehearsed migration and rollback | Plan 6, 7; AC15 |
| C1 role evidence of legacy sessions kept before deletion, metadata only | Plan 6; AC10 |
| C1 role evidence kept from v1.4 on (never pruned) | Plan 4; AC08 |
| C1 git bundle and evidence outside the operational package | Plan 6 (~/sen05_age_audit/, records/evidence/) |
| C2 BO20 survey used | TASK Evidence; Plan 2, 3, 4, 6; AC03, AC06, [B] |
| C2 hook shell of the extension identified before the Windows design is fixed | Plan 5 W0; AC17 |
| C2 real BO20 gate: no role, interpreter not starting, crash, timeout incl. before the watchdog, role assignment | Plan 4 rule; AC17, [B] |
| C2 no claim that AGE governs BO20 before [B] passes; stop and report otherwise | Plan 3, 4, 6; [B] |
| Migration: sessions closed, legacy paths and hooks, rollback until acceptance, full removal after, trading untouched | Plan 6, 7, 9; AC15, AC16, [D-OG8] |

Status of the inputs (MA-AGE, 2026-12-08):

- MA-WE items 1-3 are done and checked: WE 4d710bd and 06f78d2, WE worktrees removed, no `age_redis` reference left in
  WE (VERIFIED).
- The WE `deployment` text was received through the Owner and is in TASK Plan 3, verbatim with its SHA-256. MA-WE also
  changed the WE MEMORY.md pointer, which was outside the original scope. The assessment of that single-session D1
  work is in the TASK Evidence; the Owner decides on it.
- The Owner decided to keep the WE migration, with no rollback. It is recorded as a known process deviation and not
  as a precedent; MA-WE adds a D1 record without retroactive approval.
- The BO20 survey was received from the Owner (raw output in records/evidence/TASK-20261208-004/). Facts that shape
  the design:
  - Windows Server 2022 with Windows PowerShell 5.1, and ComSpec is cmd;
  - Python 3.12.7 (python and py on PATH, python3 not);
  - git on PATH; Git Bash present but not on PATH; no claude, bash or pwsh on PATH;
  - Claude Code 2.1.339 runs as a VS Code server extension;
  - user settings: 288 bytes, no hooks;
  - BO workspace C:\Users\Administrator\Documents\cAlgo\Sources\Robots: not a Git repository, no catchup.md,
    a 568-byte project settings file;
  - the SSH pilot keys are still present.
  The shell Claude Code uses for hooks remains UNKNOWN until W0.

## Options considered

1. Keep loading from git `released` on OG8 and ship a package only to other hosts: two runtime paths, against the
   directive (one architecture). Rejected.
2. Ship a git bundle and let every host load from a local `released` branch: keeps the v1.3 sentence literally
   true, but needs Git on every host for loading, carries the full history and all records to other hosts, and
   still needs an install step. Rejected.
3. Installed release package built from `released`, files checked against a manifest whose SHA-256 the Owner
   approves, one installer for both platforms, same package on OG8 and BO20. Recommended.

## Decision

Proposed: option 3, implemented as TASK-20261208-004, with the governance v1.4 text below. Levels 1-4 are
byte-identical to v1.3; Level 5 changes in one paragraph; the preamble and the technical-direction note change.
Measured: L5 4,124 → 4,467 characters, TD 6,136 → 6,394; hook part 3 is expected near 9,080 of 9,500 (TASK
acceptance criterion AC05 checks it).

```diff
--- governance/source/SEN05_AGE_Governance_v1.3.md
+++ governance/source/SEN05_AGE_Governance_v1.4.md
@@ -1,8 +1,8 @@
-# SEN05 — AI Governance Framework v1.3
+# SEN05 — AI Governance Framework v1.4
 
-Status: Governance text for the AGE pilot. Supersedes v1.2. Levels 1, 2 and 3 are unchanged. Approval is given directly by the System Owner and recorded as attributed, not cryptographically authenticated.
+Status: Governance text for the AGE pilot. Supersedes v1.3. Levels 1, 2, 3 and 4 are unchanged. Approval is given directly by the System Owner and recorded as attributed, not cryptographically authenticated.
 
-Revision scope: sessions load governance from the Git branch `released` without Redis or network; the Owner designates each session's role; governance applies continuously and the loaded version is checked before actions; the SA is the Senior Auditor; each SEN05 workspace keeps `catchup.md`. Linux only; multi-VM synchronization is deferred.
+Revision scope: sessions load governance from an installed AGE release package, built from the Git branch `released` and identified by a digest the Owner approves; loading needs no Redis, Git or network. One package and one installation method serve Linux and Windows. The Redis pilot mirror is retired; AGE has no cross-host synchronization.
 
 ## Level 1 — AI Constitution (Bát Chánh Đạo)
 
@@ -195,7 +195,7 @@
 
 ### Shared knowledge and operating state
 
-Separate approved Governance Knowledge (Constitution, Domain, System, Roles, Protocol) from Operational State (decisions, tasks, sessions, communications). Sessions load approved governance directly from the local Git branch `released`; loading needs no Redis, network service or other VM. Governance applies continuously: at start, on each prompt, before each tool action, after compaction or resume, and at handover. Before an action, the session's loaded version must equal `released`; if it differs or cannot be read, the action stops until the current version is loaded. During the pilot only the primary AGE repository on OG8 holds authoritative records; copies on other VMs use governance read-only and create no records. Decisions and tasks requiring recovery also need a durable record; do not treat a disposable Redis instance as their only copy.
+Separate approved Governance Knowledge (Constitution, Domain, System, Roles, Protocol) from Operational State (decisions, tasks, sessions, communications). Approved governance is the Git branch `released` of the primary AGE repository. It reaches sessions as a release package built from that branch, identified by a digest the Owner approves and installed once per user account on each host; installation checks the package against the approved digest. Sessions load governance from the installed release and verify it against that digest; loading needs no Redis, Git, network service or other host. Governance applies continuously: at start, on each prompt, before each tool action, after compaction or resume, and at handover. Before an action, the session's loaded version must equal the installed release; if it differs or cannot be read or verified, the action stops until the current version is loaded. During the pilot only the primary AGE repository on OG8 holds authoritative records; installations on other hosts use governance read-only and create no records. Decisions and tasks requiring recovery also need a durable record; do not treat a disposable Redis instance as their only copy.
 
 ### Session lifecycle
 
@@ -224,7 +224,7 @@
 
 ## Technical design — approved direction, not deployed
 
-v1.3 note: sessions read governance from the Git branch `released`, not from Redis (Level 5). Statements below about Redis describe the Phase 2 pilot mirror on 6381, on which no session depends. Multi-VM synchronization is deferred. This revision supports Linux only.
+v1.4 note: governance reaches sessions as an installed release package built from the Git branch `released` and approved by its digest (Level 5); one package and one installer serve Linux and Windows. The Redis pilot mirror on 6381 is retired: statements below about Redis, the central Redis rollout step and the Redis acceptance gate are historical and describe no current component. AGE uses no Redis, SSH or cross-host synchronization; a host receives a new release only when the Owner installs the approved package there.
 
 - Module name: **AGE — AI Governance Engine**.
 - Host: OG8, `10.11.12.8`.
```

Check: `patch` of the v1.3 source with the diff file gives SHA-256 508b03ec…85c5 (verified by MA, 2026-12-08).

## Consequences and limits

- Sessions load governance from `<data dir>/sen05_age/current/` of the user account (Linux ~/.local/share, Windows
  %LOCALAPPDATA%). A new release reaches a host only when the Owner installs it there; on OG8, moving `released` no
  longer changes what sessions load until the package is built and installed (the AGE workspace session is told
  when `released` and the installed commit differ).
- The installer checks the zip's SHA-256, the manifest digest and source_commit against the three approved values
  the Owner passes, and installs only from the zip. The hooks check every file against the manifest and the manifest
  against the installed digest; after the merge `verify --repo` compares `released` with the manifest. All of this
  runs under the same user account: it is a guardrail, not authentication (RISK-001, RISK-011). The Owner comparing
  the printed values with the approved ones remains the only independent check (RISK-017).
- Every Claude session is closed before the switch (on OG8 and on BO20). A resumed old session re-loads the
  governance through the UserPromptSubmit fallback before any tool runs, and needs a new designation.
- Audit material stays outside the package: the git bundle in ~/sen05_age_audit/ (kept after clean-up), the role
  metadata of the legacy sessions and the v1.3 deployment evidence in records/evidence/ on main. From v1.4 on, each
  confirmed role appends one metadata line to state/roles.jsonl of the installation, which is never pruned.
- Windows fail-closed depends on the shell the Claude Code extension uses for hooks (UNKNOWN until W0). The
  candidate forms (F1 Git Bash with Git for Windows' timeout.exe, F2 cmd or PowerShell 5.1 when Claude Code denies
  on hook timeout, F3 a timed PowerShell wrapper) use absolute paths only and add no dependency. If none meets the
  rule in TASK Plan 4, the work stops and the Owner decides.
- A settings layer outside AGE's control (for example a project settings file with `disableAllHooks`) can switch the
  AGE hooks off. AGE never writes project settings; W0 reads the BO workspace one, and the limit is documented.
- Codex remains outside the hooks (RISK-010). RISK-017 (single copy of the repository) is not addressed by a package.

## Log

- 2026-12-08: created (proposed) by MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880 after the Owner approved the
  architecture direction; v1.4 diff and BO20 read-only check prepared (TASK-20261208-004).
- 2026-12-08: the Owner accepted the SA Independent Architecture Review; scope and Context revised for B1, C1, C2 and
  the migration conditions by MA-AGE session d8b728d9 (TASK-20261208-004 Log). The v1.4 text is unchanged
  (SHA-256 508b03ec…85c5). Awaiting the SA's confirmation of B1, C1 and C2, then the Owner's decision.
- 2026-12-08: the MA-WE migration report was verified, the WE deployment text added to the TASK Plan and the
  preconditions widened (TASK-20261208-004 Log). Still proposed.
- 2026-12-08: revised with the Owner's decision on the WE migration and the BO20 survey; baseline table for the SA's
  confirmation of B1, C1 and C2 added (TASK-20261208-004 Log). Still proposed.
- 2026-12-08: approved by the Owner (statement quoted in provenance), recorded by MA-AGE session d8b728d9.
  - Subject: baseline aa3268b, which contains TASK-20261208-004 at SHA-256 f7da95e5…f5b, and the v1.4 text
    508b03ec…85c5.
  - SA Independent Architecture Review: PASS, as stated by the Owner; no SA record in this repository.
  - N1 and N2 were accepted by the Owner within the approved scope. Their text has not reached the MA, so they will
    be recorded verbatim in the TASK Log when received; the IE does not start before that.
  - Candidate stage only.
