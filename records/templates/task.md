---
id: TASK-YYYYMMDD-NNN
type: task
title: ""
module: WE                    # module id from registry/modules.yaml
class: D1                     # decision class of the change this task makes
mode: standard                # standard | lightweight (inactive until thresholds are approved) | owner-directed
status: proposed              # proposed | approved | in_progress | review | done | blocked | cancelled
owner_role: MA                # role accountable for the plan and review
assignee: {role: IE, instance: null, session: null}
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

## Log

- YYYY-MM-DD: created (proposed) by <role/instance>.
