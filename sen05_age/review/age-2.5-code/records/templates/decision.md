---
id: DEC-<MODULE>-YYYYMMDD-NNN   # the module id first, e.g. DEC-WE-20261214-001
type: decision
title: ""
class: D1                     # D1 | D2 | D3  (higher class wins when in doubt)
status: proposed              # proposed | approved | rejected | revoked | superseded
module: null                  # module id from registry/modules.yaml, or null for system-wide
proposer: {role: PM, instance: null, session: null, host: OG8}
approver: {role: null, identity: null}            # Owner | PA (D1 only) ; identity is a name, not proof
provenance: {level: P0, evidence: null}           # P0 none | P1 approval statement of the entitled role (the Owner; for D1 also the PA session) recorded with date, quote, session id (attributed, not authenticated). Agents never create Owner approvals.
subject_revision: {kind: null, value: null}       # git-commit | sha256 | none
scope: ""                     # exactly what is approved; anything outside needs a new decision
date_proposed: "YYYY-MM-DD"
date_decided: null
supersedes: []
related: []                   # TASK-..., RISK-..., DEC-...
---

## Context

What problem, which evidence, which constraints.

## Options considered

## Decision

## Consequences and limits

## Log

- YYYY-MM-DD: created (proposed) by <role/instance>.
