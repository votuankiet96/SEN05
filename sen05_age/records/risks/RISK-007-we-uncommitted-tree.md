---
id: RISK-007
type: risk
title: "WE working tree has 61 uncommitted changes; last commit 2026-10-06"
category: reproducibility
status: mitigating
severity: high
evidence: {status: VERIFIED, observed: "2026-12-07", method: "git status --porcelain (61 entries) and git log -1 in ~/Desktop/wisdom_engine, rechecked 2026-12-07"}
affects: [WE]
principles: [DP05, C04]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-07"
updated: "2026-12-08"
related: [TASK-20261207-001]
---

## Observation

Two months of WE work exist only in the working tree, including staged renames from an older layout.

## Why it matters

Results cannot be tied to a code revision (DP05), no worktree can be created from a meaningful base, and an accidental reset/stash would lose work. Any baseline commit needs a review of secrets and ignored files first.

## Handling so far

Recorded only. Phase 4 proposes a baseline under separate Owner authorization; the AGE pilot must not stage, stash, reset or commit WE changes. Recording a risk does not authorize changing any live system.

## Log

- 2026-12-07: recorded during Phase 1 by the OG8 WE Claude Code session (no AGE role).
- 2026-12-08: mitigating (SA session, on the Owner's instruction; Owner chose to baseline core_engine for Phase 5). VERIFIED by the SA: WE baseline commit 444897aecd15fbb0c5348890d3c32aac85e4af17 tracks the 95 files of core_engine/ (tree equals the working files), removes the 33 obsolete 2026-10 paths, commits the current .gitignore and run_we.sh; no value of the real configs is in the commit; a worktree from it holds the full code without configs, runs or logs and collects 1917 tests; fast-forward integration works with the remaining index. Remaining: 32 staged we_core/ entries (R100 name mapping, content equal to commit 30d477b; mapping in docs/history/staged_renames_2026-12-08.txt, index backup outside Git), so plain `git commit` must not be used; other untracked or modified files outside core_engine/ (research_notes, graphify-out, docs) are out of scope; no independent copy (RISK-017).
