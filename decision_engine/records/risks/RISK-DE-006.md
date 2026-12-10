---
id: RISK-DE-006
title: Documentation refers to files absent from the working tree; example config outdated
severity: low
status: open
owner: MA-DE
created: 2026-12-10
evidence: [TASK-DE-20261210-001]
---
de/src/de_config.example.yaml, docs/DE_Workflow.html and docs/DE_Logic.html exist in 7d47c1e but not in the working
tree; CLAUDE.md sections 3 and 7.1 still describe them. The 27/11 example (config v22) lacks the mandatory
`trading_hours` block (v23), so a new machine set up from it would be refused by parse_plan.
