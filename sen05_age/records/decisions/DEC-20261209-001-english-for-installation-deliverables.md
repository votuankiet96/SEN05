---
id: DEC-20261209-001
type: decision
title: "English is the standard language of all AGE installation packages and technical deliverables (Owner convention); approved v1.4 artifacts are kept unchanged"
class: D1
status: approved
module: AGE
proposer: {role: Owner, instance: "System Owner", session: d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, host: OG8}
approver: {role: Owner, identity: "System Owner"}
provenance:
  level: P1
  evidence: >
    Owner statement to the MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880, 2026-12-09 (attributed, not
    authenticated; RISK-011): "Owner establishes English as the standard language for all AGE installation packages
    and technical deliverables. This includes installer scripts, deployment wrappers, console output, status
    messages, warnings, error messages, source code comments, README files, installation guides, and technical
    documentation. Do not use Vietnamese in installation-facing components. Apply this requirement to all future
    releases and deployments, including BO20. Preserve the integrity of the currently approved v1.4 artifacts. Do not
    modify approved artifacts without controlled change or repeat deployment solely for language consistency. Record
    this as a permanent project convention."
    The statement as sent is in records/evidence/DEC-20261209-001/owner_statement_2026-12-09.txt (the subject).
subject_revision: {kind: sha256, value: 5ec8251ed72d5d2557b9811c380743b6d26603f47de3f36c1fec60040972ddca}
scope: >
  All AGE installation packages and technical deliverables from 2026-12-09, on every host including BO20: installer
  scripts, deployment wrappers, console output, status, warning and error messages, source code comments, README
  files, installation guides and technical documentation. These use English only. Not affected: the conversation
  between the Owner and sessions (roles/conventions.md, "Language: clear Vietnamese"), and the governance text.
  Approved v1.4 artifacts are kept byte for byte, among them run_deploy.sh, run_rollback.sh, og8_deploy_guide.md and
  the package. Changing them, or deploying again, for language alone is excluded.
date_proposed: "2026-12-09"
date_decided: "2026-12-09"
supersedes: []
related: [DEC-20261208-011, TASK-20261208-004]
---

## Context

The v1.4 deployment wrappers and the OG8 deployment guide print and use Vietnamese. The Owner set English as the
standard for everything that installs, deploys or documents AGE.

## Decision

- The convention is effective now and is permanent. It applies to:
  - the AGE clean-up wrapper for OG8, which is not approved yet;
  - every wrapper, guide and package for BO20 [B];
  - all later releases.
- Approved v1.4 artifacts stay unchanged. A later controlled change may translate them only for another reason,
  never for language alone.
- The authoritative place for Owner conventions is `roles/conventions.md`, which is part of the released governance
  text. Adding this line there needs the next governance release and its own Owner approval. Until then, this
  record is the authoritative text. The MA proposes the line with the next release:
  "AGE installation packages and technical deliverables (installers, wrappers, console output and messages, code
  comments, README, installation guides, technical documentation): English only."

## Consequences

- Owner-facing replies in sessions stay Vietnamese. Command blocks handed to the Owner run English-only scripts.
- Records (DEC, TASK, RISK, evidence) are written in English. Existing Vietnamese text in older records stays as it
  is.

## Log

- 2026-12-09: issued and approved by the Owner (statement quoted in provenance). Recorded by MA-AGE session d8b728d9.
