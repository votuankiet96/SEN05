---
id: AGE-GOV-TD
title: "Technical design, rollout, acceptance gates, Phase 1 boundary"
framework_version: "1.6"
source: governance/source/SEN05_AGE_Governance_v1.6.md
source_sha256: a05ec395656855c0174bda2d4eaa8cd9b33662e9523f62bd04c0d6cb8e25b6ae
source_lines: "225-259"
body_sha256: 8f159a6952a8c19babd95abf3ebe7f51bb756fb68a9b8bb89749326efa919c74
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Technical design — approved direction, not deployed

v1.4 note: governance reaches sessions as an installed release package built from the Git branch `released` and approved by its digest (Level 5); one package and one installer serve Linux and Windows. The Redis pilot mirror on 6381 is retired: statements below about Redis, the central Redis rollout step and the Redis acceptance gate are historical and describe no current component. AGE uses no Redis, SSH or cross-host synchronization; a host receives a new release only when the Owner installs the approved package there.

- Module name: **AGE — AI Governance Engine**.
- Host: OG8, `10.11.12.8`.
- Separate Redis instance, port `6381` (reported free with adequate resources at review time; recheck before deployment). Keep existing `6379` and `6380` unchanged. Separate instance on the same host is not physical resource isolation; validate memory and access constraints.
- Candidate namespace `sen05:age:`: `constitution`, `domain`, `system`, `roles`, `protocol`, `version`, `decisions:*`, `tasks:*`, `sessions:*`, `events`. Detailed key schemas, atomic version publishing, access rules and recovery mechanism still require design and review.
- Source of truth: independent AGE Git repository on OG8, outside the WE working tree. Candidate path `~/Desktop/sen05_age` (verify it is safe and unused). Redis is the runtime distribution layer from the start of the technical pilot, not the authoritative approval store. Bootstrap reloads verified released governance after restart. Persist decisions, tasks and other records requiring recovery outside Redis; AOF is optional, subject to recovery requirements and implementation review.
- Claude Code integration: investigate `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `Stop`, `SessionEnd` hooks; verify support and payloads against installed version. Load relevant context and version; check the version at prompt boundaries and inject only relevant changes. Recheck before controlled mutations. Do not assume Redis changes automatically alter a running model's context. Use technical permission controls for enforcement; hooks are not a substitute for OS/network permissions.
- If the released governance cannot be read or the loaded version cannot be verified, the session performs no action until the current version is loaded. Existing trading services continue independently.
- Access should be least privilege: approved policies writable only through authorized publication, module/task writes constrained, no credentials in shared context. Detailed ACL, network, locking and approval verification design pending. Initially bind to loopback only; evaluate a dedicated user service versus a system service, without assuming immunity to package restarts. Network exposure and cross-VM authentication require a separate reviewed design.
- Avoid concurrent editing of the same working tree; propose a safe isolation/coordination mechanism before pilot. OG8 report recorded an already-dirty tree and another active AI; do not overwrite, stash, commit or reset those changes without explicit authorization.

### Rollout — revised sequence

1. Foundation: create an independent AGE repository; split the approved framework into five canonical levels; define registry schemas, role cards, approval and record formats, risk registry, and proposed technical design. No runtime services or WE changes in this phase.
2. Central Redis: deploy isolated OG8 Redis 6381 locally, with access control, bounded resource use, versioned publication and bootstrap. Test recovery. Do not alter 6379/6380 or expose 6381 to other hosts yet.
3. Session integration: build common retrieval tooling and per-session role settings/hooks; validate with synthetic tasks before connecting real WE workflows. Claude and Codex integration must not depend on an assumption of identical hooks.
4. WE knowledge migration: archive and classify existing instructions/memory; inspect the dirty working tree and propose a baseline and worktree isolation. Proceed only with separate Owner authorization; preserve existing work and secrets.
5. Three-session pilot: independent SA (Opus), WE MA (Opus), WE IE (Sonnet); use explicitly approved, non-production tasks.
6. System-wide rollout: confirm records with each module, approve network access and identity/security arrangements, then expand to DP6, og18, BO20 and OE. No trading-process dependency on AGE.

### Acceptance gates

- Published governance matches its verified source revision; a partial update must not be presented as a complete version. A clean Redis restart/reload restores the released baseline and durable records designated for recovery.
- New sessions identify their actual execution host, role, module and assigned task. Changes are detected at supported boundaries without unnecessary context injection. Stale/unavailable authority blocks controlled mutations within supported enforcement paths.
- Approval records name the Owner's instruction, the exact revision and the scope; during the pilot they are attributed, not authenticated. Demonstrate the limits of same-user guardrails. Do not claim security against a process with unrestricted shared-user access.
- Task ownership and isolation prevent conflicting edits in supported pilot workflows; concurrent activity or loss of coordination is reported, not silently ignored.
- Original WE code, pending changes, existing Redis instances and production services remain unaffected by the AGE foundation and synthetic pilot. Existing trading processes do not require AGE to operate.
- Tests report actual observations, evidence, failures and unverified items. The Owner approves progression between phases.

### Phase 1 authorization boundary

This document describes the revised design; it is not an executable instruction or authenticated approval. Only an explicit accompanying Owner request may authorize the limited Phase 1 work. Phase 1 may create files and a local repository in a new dedicated AGE directory, without modifying existing project files, global settings, services, network permissions, SSH access, production systems or existing Redis instances. Do not push to a remote or sign/tag a release as Owner. If the candidate directory already exists, or a step would cross these boundaries, stop and report. Leave Phase 2 and all subsequent changes for separate authorization.
