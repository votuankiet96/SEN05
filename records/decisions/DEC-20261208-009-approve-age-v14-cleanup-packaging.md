---
id: DEC-20261208-009
type: decision
title: "AGE v1.4: legacy clean-up and portable release package (TASK-20261208-004 candidate stage) and the governance v1.4 text"
class: D3
status: proposed
module: AGE
proposer: {role: MA, instance: "MA-AGE (Opus 5.5) on OG8", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: null, identity: null}
provenance: {level: P0, evidence: null}
subject_revision: {kind: none, value: null}
scope: >
  Proposed. On approval the subject is bound to (a) the commit on main that contains this record and
  TASK-20261208-004 as reviewed by the Owner, and (b) the governance v1.4 source text with SHA-256
  508b03eccc702bc6d94ba198724500b10e9ced8b70999ebe07f3834c173e85c5
  (records/evidence/DEC-20261208-009/SEN05_AGE_Governance_v1.4.md, 29,784 bytes; diff against v1.3 in
  records/evidence/DEC-20261208-009/governance_v1.3_to_v1.4.diff and below).
  Approves: the candidate stage of TASK-20261208-004 exactly as its front matter scope and Plan state (IE
  implementation on a task branch in a separate worktree, unit and isolated integration tests on OG8, MA
  independent review, SA independent audit), and the v1.4 text as the governance source of that candidate.
  Not approved: any merge into main, any move of `released`, any real install, any change to
  ~/.claude/settings.json, stopping or removing age-redis.service, deleting ~/.config/sen05_age, legacy state,
  caches, worktrees or branches, any WE change (WE changes go through MA-WE), any action on BO20, Redis 6379/6380,
  trading data or services. Deployment on OG8 [D-OG8], the clean-up after OG8 acceptance and the BO20 install [B]
  need one later Owner decision bound to the candidate commit, the package digest and the deployment script.
date_proposed: "2026-12-08"
date_decided: null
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
- The approved digest is checked by the installer against the value the Owner passes; the hooks check every file
  against the manifest and the manifest against that installed digest. All of this runs under the same user
  account: it is a guardrail, not authentication (RISK-001, RISK-011). The Owner comparing the printed digest with
  the approved one remains the only independent check (RISK-017).
- Open sessions lose their role at the switch and must be designated again; a resumed old session re-loads the
  governance through the UserPromptSubmit fallback before any tool runs.
- Codex remains outside the hooks (RISK-010). RISK-017 (single copy of the repository) is not addressed by a package.

## Log

- 2026-12-08: created (proposed) by MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880 after the Owner approved the
  architecture direction; v1.4 diff and BO20 read-only check prepared (TASK-20261208-004).
