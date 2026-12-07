# Changelog

Governance text versions (`VERSION: version`) and repository formats (`VERSION: repo_schema`) are tracked
separately. Entries describe what changed and who proposed it; they are not approvals.

## [Unreleased] — Phase 1 Governance Foundation (2026-12-07)

Proposed by the OG8 WE Claude Code session acting under the Owner's Phase 1 request (not as SA).

- Created this independent local repository at `~/Desktop/sen05_age` (no remote).
- Stored v1.1 (current design baseline) and v1.0 (superseded) verbatim, with SHA-256 digests.
- Split v1.1 into seven byte-exact parts: preamble, Levels 1–5, technical direction.
- Added registries (systems, modules, roles), record formats and templates (decision, task, risk, handoff),
  seed records (DEC-20261207-001/002, TASK-20261207-001, RISK-001…RISK-016), role cards (SA, MA, IE),
  design notes (approval and decisions, task management, Redis 6381, publication and bootstrap,
  session integration, Phase 2 plan) and the read-only validator `tools/age_check.py`.
- repo_schema 0.1.

## 1.1 — design baseline (2026-12-07)

Owner accepted the OG8 technical review. Levels 1–2 unchanged. Clarified decision classes (D1 research,
D2 shared outputs, D3 production/security/governance), added work modes, approval provenance, concurrency
and handoff, security boundaries, revised rollout (6 steps) and acceptance gates. Source:
`governance/source/SEN05_AGE_Governance_v1.1.md`. Not a signed release.

## 1.0 — design draft (superseded)

Initial five-level framework agreed between the Owner and an AI Architect. Source:
`governance/source/history/SEN05_AGE_Governance_v1.0.md`.
