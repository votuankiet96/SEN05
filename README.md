# AGE — AI Governance Engine (SEN05)

Status: **Phase 1 — Governance Foundation (draft, awaiting Owner and AI Architect review).**
Nothing in this repository is deployed. No runtime service, hook, Redis instance or setting reads it yet.

AGE distributes approved governance knowledge to AI sessions and keeps durable records of decisions,
tasks and risks. It never produces trading signals, never executes orders, and no trading process may
depend on it.

## Source of truth

- The approved design text is `governance/source/SEN05_AGE_Governance_v1.1.md` (design baseline v1.1,
  supersedes v1.0). It is stored byte-for-byte as received from the Owner; `VERSION` records its SHA-256.
- `governance/levels/` holds the same text split into the five levels plus preamble and technical
  direction. Each file's body is a byte-exact slice of the source (verified by `tools/age_check.py`).
- Everything else (registries, records, role cards, design notes) is **derived draft material** written
  during Phase 1. It is not approved governance until the Owner approves it as a specific git revision.
- Git history in this repository is local only (no remote). Commit author names are attribution, not
  authentication (Level 4, Approval provenance).

## Layout

| Path | Purpose |
|---|---|
| `VERSION`, `CHANGELOG.md` | Governance version, release state, source digest, change history |
| `governance/source/` | Verbatim Owner-supplied documents (`history/` = superseded) and their provenance |
| `governance/levels/` | Canonical per-level text (byte-exact slices of the source) |
| `registry/` | Reference registries: systems, modules, roles (machine-readable YAML) |
| `records/` | Durable operational records: decisions, tasks, risks, handoffs, templates |
| `roles/cards/` | Role cards for SA, MA, IE |
| `design/` | Approval/decision/task mechanisms and Phase 2–3 technical design (proposals) |
| `tools/age_check.py` | Read-only repository validator (no network, no Redis) |

## Evidence labels

Every factual statement about the running system carries one of:
`VERIFIED` (checked directly, with date and method), `INFERRED` (derived from notes or indirect evidence),
`UNKNOWN` (not established). Point-in-time observations must be rechecked before acting on them.

## Validate

```bash
python3 -I tools/age_check.py
```

Exit code 0 means every check passed; the output lists each check.

## Boundaries of this repository (Phase 1)

Changes are limited to this directory. It does not modify the WE repository, any existing `CLAUDE.md`
or Claude/Codex settings, Redis 6379/6380, services, SSH, network or production. It has no remote and
contains no credentials. Phase 2 (Redis 6381) and later phases need separate Owner authorization.
