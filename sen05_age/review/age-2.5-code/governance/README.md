# Governance text

## Files

| File | Content | Source lines (v2.5) |
|---|---|---|
| `levels/00_preamble.md` | Title, status, revision scope | 1–6 |
| `levels/L1_constitution.md` | Level 1 — AI Constitution (C01–C08, T1–T4, Path cycle, derivation rule) | 7–50 |
| `levels/L2_domain.md` | Level 2 — Domain: the Path applied to quantitative trading | 51–103 |
| `levels/L3_system.md` | Level 3 — System: the Path applied to the structure of SEN05 | 104–146 |
| `levels/L4_roles.md` | Level 4 — Roles PA and PM, designation, decision authority D1–D3, approval provenance | 147–214 |
| `levels/L5_protocol.md` | Level 5 — Knowledge and state, Local Records, session cycle, concurrency, security boundaries | 215–247 |

The technical direction of 1.6 is no longer governance; it is kept unchanged in `design/technical_direction_v1.6.md`.

Each file starts with YAML front matter (`id`, `source_sha256`, `source_lines`, `body_sha256`, `verbatim`)
followed by a byte-exact slice of `source/SEN05_AGE_Governance_v2.5.md`. Concatenating the bodies in the
order above reproduces the source exactly; `tools/age_check.py` enforces this.

## Change process

1. A change is proposed as a new source document version (e.g. `source/SEN05_AGE_Governance_v2.1.md`)
   with a decision record (`records/decisions/`, class D3 for Constitution or governance revisions).
2. Regenerate the level files with `python3 -I tools/age_split.py`. Slices are never edited by hand.
3. `VERSION` and `CHANGELOG.md` are updated in the same commit.
4. A version becomes effective when the Owner approves that exact commit and the git branch `released`
   points to it.

## Interpretation rules

- Level 1 keeps C01–C08 word for word from v1.0; 2.0 adds T1–T4, the Path cycle and the derivation rule.
- If derived material (registries, role cards, design notes) conflicts with the level text, the level
  text wins and the conflict is reported as a deviation.
- Level 3 holds durable principles only. Hosts, ports and observations live in `registry/` and `records/risks/`
  with evidence labels.
