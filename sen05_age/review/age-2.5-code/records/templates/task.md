---
id: TASK-<MODULE>-YYYYMMDD-NNN   # the module id first, e.g. TASK-WE-20261214-001
type: task
title: ""
module: WE                    # module id from registry/modules.yaml
class: D1                     # decision class of the change this task makes
status: proposed              # proposed | approved | in_progress | review | done | blocked | cancelled
owner_role: PA                # role that approves the plan (D1) and verifies the result
assignee: {role: PM, instance: null, session: null}
approval: null                # DEC-... that approves this task (required before in_progress)
workspace: {path: null, branch: null, base_revision: null}   # where edits happen; one task per workspace
scope:
  allowed: []                 # paths and actions permitted
  forbidden: []               # explicit exclusions
acceptance_criteria: []
created: "YYYY-MM-DD"
updated: "YYYY-MM-DD"
related: []
---

## Plan

## Evidence

Commands run, outputs, test results, measured values. Label facts VERIFIED / INFERRED / UNKNOWN.

## Open questions and blockers

## Handoff

State, uncommitted files, next steps, and what must not be done. Fill in when work is unfinished.

## Log

- YYYY-MM-DD: created (proposed) by <role/instance>.
