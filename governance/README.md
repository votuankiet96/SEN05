# Governance text

## Files

| File | Content | Source lines (v1.1) |
|---|---|---|
| `levels/00_preamble.md` | Title, status, revision scope | 1–6 |
| `levels/L1_constitution.md` | Level 1 — AI Constitution (C01–C08, operating cycle) | 7–34 |
| `levels/L2_domain.md` | Level 2 — Mission, philosophy, objective hierarchy, DP01–DP14 | 35–76 |
| `levels/L3_system.md` | Level 3 — Governance principles, registries baseline, data flows, observations | 77–140 |
| `levels/L4_roles.md` | Level 4 — Roles, decision authority D1–D3, work modes, approval provenance | 141–172 |
| `levels/L5_protocol.md` | Level 5 — Knowledge vs state, session lifecycle, coordination, concurrency, security boundaries | 173–203 |
| `levels/TD_technical_direction.md` | Technical design direction, rollout, acceptance gates, Phase 1 boundary | 204–236 |

Each file starts with YAML front matter (`id`, `source_sha256`, `source_lines`, `body_sha256`, `verbatim`)
followed by a byte-exact slice of `source/SEN05_AGE_Governance_v1.1.md`. Concatenating the bodies in the
order above reproduces the source exactly; `tools/age_check.py` enforces this.

## Change process (proposed, not yet approved)

1. A change is proposed as a new source document version (e.g. `source/SEN05_AGE_Governance_v1.2.md`)
   with a decision record (`records/decisions/`, class D3 for Constitution or governance revisions).
2. The level files are regenerated from the new source by a deterministic split (Phase 1 used a one-off
   script; a committed `tools/` command is a Phase 2 item). Slices are never edited by hand.
3. `VERSION` and `CHANGELOG.md` are updated in the same commit.
4. The release becomes authoritative only when the Owner approves that exact commit. Until an Owner-held
   signing mechanism exists (see `design/approval_and_decisions.md`), `state` stays `design-baseline` and
   approvals are attributed, not authenticated.

## Interpretation rules

- Levels 1–2 are identical in v1.0 and v1.1 (verified byte-for-byte during Phase 1).
- If derived material (registries, role cards, design notes) conflicts with the level text, the level
  text wins and the conflict is reported as a deviation.
- Observations quoted in Level 3 are point-in-time evidence from the OG8 review on 2026-12-07, not
  audited facts. Current values live in `registry/` and `records/risks/` with evidence labels.
