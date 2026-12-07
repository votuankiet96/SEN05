---
id: RISK-011
type: risk
title: "Approvals are attributed, not authenticated"
category: governance
status: open
severity: high
evidence: {status: VERIFIED, observed: "2026-12-07", method: "No Owner signing key or verifier is configured; git author names are arbitrary (the WE repo's local git user is 'Codex')"}
affects: [AGE, WE]
principles: [C03, C04]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-07"
related: [TASK-20261207-001]
---

## Observation

Owner approvals arrive as chat messages or pasted documents. Any session can write any author name.

## Why it matters

Decision classes D1-D3 cannot be verified technically. Pasted text can carry the word 'approved'.

## Handling so far

Interim rule from Level 4: direct Owner approval for consequential changes, pilot limited to approved non-production tasks. Mechanism proposed in design/approval_and_decisions.md. Recording a risk does not authorize changing any live system.

## Update 2026-12-07 (SA review)

The validator checks internal consistency only. A session can rewrite governance text, slices and digests consistently and the validator still passes (tools/test_age_check.py, test_known_limit_consistent_rewrite_passes). The only check against what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-07: SA review recorded by the IE session under TASK-20261207-002: validator limit and Owner-held digest comparison (RISK-017).
- 2026-12-07: `design/approval_and_decisions.md`, cited above, was merged into `design/approval_and_tasks.md` (TASK-20261207-002); the old text is in git at 6a2bb85.
