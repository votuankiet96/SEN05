# AGE — AI Governance Engine (SEN05)

Status: **Phase 1 accepted (DEC-20261207-004); Phase 2 accepted (DEC-20261207-005, `released` = 310d811); Phase 3 pilot built, awaiting Owner acceptance.**
AGE Redis serves the released text on 127.0.0.1:6381; the project hooks in `.claude/settings.json` load it into sessions opened in this workspace. See `design/redis_6381.md` and `design/session_integration.md`.

AGE distributes approved governance knowledge to AI sessions and keeps durable records of decisions,
tasks and risks. It never produces trading signals, never executes orders, and no trading process may
depend on it.

## Source of truth

- The governance text is `governance/source/SEN05_AGE_Governance_v1.2.md` (supersedes v1.1 and v1.0, kept in
  `governance/source/history/`). `VERSION` records its SHA-256, which the validator prints.
- `governance/levels/` holds the same text split into the five levels plus preamble and technical
  direction. Each file's body is a byte-exact slice of the source (verified by `tools/age_check.py`).
- Everything else (registries, records, role cards, design notes) is **derived material**. A revision becomes
  effective when the Owner approves that exact commit and the git branch `released` points to it.
- Git history in this repository is local only (no remote). Commit author names are attribution, not
  authentication (Level 4, Approval provenance).

## Layout

| Path | Purpose |
|---|---|
| `VERSION`, `CHANGELOG.md` | Governance version, source digest, change history |
| `governance/source/` | Governance source documents (`history/` = superseded) and their provenance |
| `governance/levels/` | Per-level text (byte-exact slices of the source, made by `tools/age_split.py`) |
| `registry/` | Reference registries: systems, modules, roles (machine-readable YAML) |
| `records/` | Durable operational records: decisions, tasks, risks, templates |
| `roles/cards/` | Role cards for SA, MA, IE |
| `design/` | Three design documents: approval and tasks, Redis 6381 (Phase 2), session integration (Phase 3) |
| `tools/age_check.py` | Read-only repository validator (no network, no Redis) |
| `tools/age_redis.py` | Publishes `released` to AGE Redis; `check`, `context`, `get`, `role`; `hook` for Claude Code |
| `.claude/settings.json` | Project hooks (SessionStart, UserPromptSubmit) that call `tools/age_redis.py hook` |
| `tools/age_split.py` | Regenerates `governance/levels/` from the source named in `VERSION` |
| `tools/test_age_check.py` | Tests for the validator (mutations of a temporary copy) |

## Evidence labels

Every factual statement about the running system carries one of:
`VERIFIED` (checked directly, with date and method), `INFERRED` (derived from notes or indirect evidence),
`UNKNOWN` (not established). Point-in-time observations must be rechecked before acting on them.

## Validate

```bash
python3 -I tools/age_check.py
```

Exit code 0 means every check passed; the output lists each check and ends with the source SHA-256 and the
git HEAD. Tests: `python3 -I tools/test_age_check.py`.

## Security reality (pilot)

- All AI sessions on OG8 run as one Linux user: any session can read or change this repository, SSH keys, Redis passwords and other sessions' files (RISK-001).
- Role boundaries are behavioural instructions. Redis ACLs and `tools/age_check.py` prevent accidents, not deliberate misuse.
- Git history gives traceability, not identity; commit authors are labels (RISK-011).
- The Owner approves significant changes directly; records quote the Owner and are attributed, not authenticated. No agent records an approval the Owner did not give.
- The only check that governance text matches what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).

## Boundaries of this repository (Phase 1)

Changes are limited to this directory. It does not modify the WE repository, any existing `CLAUDE.md`
or Claude/Codex settings, Redis 6379/6380, services, SSH, network or production. It has no remote and
contains no credentials. Phase 2 (Redis 6381) and later phases need separate Owner authorization.
