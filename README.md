# AGE — AI Governance Engine (SEN05)

AGE distributes approved governance knowledge to AI sessions and keeps durable records of decisions,
tasks and risks. It never produces trading signals, never executes orders, and no trading process may
depend on it.

## Source of truth

- The governance text is `governance/source/SEN05_AGE_Governance_v1.3.md` (supersedes v1.2, v1.1 and v1.0, kept in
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
| `tools/age_redis.py` | `hook` for Claude Code, `install`, `get`, `context`, `role` (all read `released` through git); `publish` and `check` for the pilot Redis mirror |
| `.claude/settings.json` | Project hooks (SessionStart, UserPromptSubmit, PreToolUse) that call `tools/age_redis.py hook` |
| `tools/test_age_redis.py` | Unit tests of the hooks, the role gate and `install`, on temporary repositories |
| `tools/age_split.py` | Regenerates `governance/levels/` from the source named in `VERSION` |
| `tools/test_age_check.py` | Tests for the validator (mutations of a temporary copy) |

## Install (Linux only)

Needs `git`, `python3` and `timeout`, and a local branch `released`. No Redis, network or other VM.

```bash
python3 -I tools/age_redis.py install           # writes the hooks into ~/.claude/settings.json, keeps a backup
python3 -I tools/age_redis.py install --check   # reports installed / not installed / wrong path / missing programs
```

Restore: `cp -p ~/.claude/settings.json.age-bak-<UTC> ~/.claude/settings.json` (from a plain terminal).

**Copy to another VM:** copy the whole folder including `.git`, check `git show-ref refs/heads/released` (a `git clone`
creates no local `released`: run `git branch released origin/released`), then `install` and `install --check`. The copy
uses governance read-only and creates no records. If the folder is moved, run `install` again.

## Open a session

1. Open Claude Code in a workspace. The governance loads; part 4 says `ROLE NOT SET` and every tool is denied.
2. The Owner sends a message that contains only `ROLE: SA`, `ROLE: MA` or `ROLE: IE`.
3. The AI runs the one command the hook prints; the role card appears and tools work.

The role holds for the life of the session; for another role open a new session (`/clear` starts a new one).
Details: `design/session_integration.md`.

## Evidence labels

Every factual statement about the running system carries one of:
`VERIFIED` (checked directly, with date and method), `INFERRED` (derived from notes or indirect evidence),
`UNKNOWN` (not established). Point-in-time observations must be rechecked before acting on them.

## Validate

```bash
python3 -I tools/age_check.py
```

Exit code 0 means every check passed; the output lists each check and ends with the source SHA-256 and the
git HEAD. Tests: `python3 -I tools/test_age_check.py` and `python3 -I tools/test_age_redis.py`.

## Security reality (pilot)

- All AI sessions on OG8 run as one Linux user: any session can read or change this repository, SSH keys, Redis passwords and other sessions' files (RISK-001).
- The role gate is an application guardrail: it stops tool use without a designated role, not a process that edits state files or hooks, and the refusal of nested designation can be bypassed with `setsid` or a double fork.
- Role boundaries are behavioural instructions. Redis ACLs and `tools/age_check.py` prevent accidents, not deliberate misuse.
- Git history gives traceability, not identity; commit authors are labels (RISK-011).
- The Owner approves significant changes directly; records quote the Owner and are attributed, not authenticated. No agent records an approval the Owner did not give.
- The only check that governance text matches what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).

## Boundaries of this repository (Phase 1)

Changes are limited to this directory. It does not modify the WE repository, any existing `CLAUDE.md`
or Claude/Codex settings, Redis 6379/6380, services, SSH, network or production. It has no remote and
contains no credentials. Phase 2 (Redis 6381) and later phases need separate Owner authorization.
