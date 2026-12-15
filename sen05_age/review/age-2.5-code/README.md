# AGE — AI Governance Engine (SEN05)

AGE distributes approved governance knowledge to AI sessions and keeps durable records of decisions,
tasks and risks. It never produces trading signals, never executes orders, and no trading process may
depend on it.

## Source of truth

- The governance text is `governance/source/SEN05_AGE_Governance_v2.5.md` (supersedes v2.0 and earlier, kept in
  `governance/source/history/`). `VERSION` records its SHA-256, which the validator prints.
- `governance/levels/` holds the same text split into the five levels plus the preamble. Each file's body is a byte-exact slice of the source (verified by `tools/age_check.py`).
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
| `roles/cards/` | Role cards for PA and PM |
| `design/` | Design documents: approval and tasks, session integration, the technical direction of 1.6 (history), governance 2.0 drafts and white paper, the white paper 2.5 |
| `tools/age.py` | The runtime (`hook`, `role`, `get`) and `build`, `install`, `verify`, `rollback`, `uninstall`, `export-evidence` |
| `package/` | Installers and README of the release package |
| `tools/age_deploy.sh` | OG8 deployment script (Owner only, after a deployment decision) |
| `tools/age_check.py` | Read-only repository validator (no network) |
| `tools/age_split.py` | Regenerates `governance/levels/` from the source named in `VERSION` |
| `tools/test_age.py`, `tools/test_age_check.py` | Tests of `age.py` and of the validator, on temporary copies |

## Release package

`python3 -I tools/age.py build --commit <sha>` builds `dist/sen05_age-<version>-<commit7>.zip` from a clean clone of
that commit and prints the three values the Owner approves: `source_commit`, manifest digest, zip SHA-256. The same
commit always gives the same bytes. Sessions load governance only from an installed package, never from this
repository. Install, verify, rollback, uninstall and the session flow: `package/README.md`.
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
git HEAD. Tests: `python3 -I tools/test_age_check.py` and `python3 -I tools/test_age.py`.

## Security reality (pilot)

- All AI sessions on OG8 run as one Linux user: any session can read or change this repository, SSH keys, the installed AGE release and other sessions' files (RISK-001).
- The role gate is an application guardrail: it stops tool use without a designated role, not a process that edits state files or hooks, and the refusal of nested designation can be bypassed with `setsid` or a double fork.
- Role boundaries are behavioural instructions. `tools/age_check.py` and the digest checks prevent accidents, not deliberate misuse.
- Git history gives traceability, not identity; commit authors are labels (RISK-011).
- The Owner approves significant changes directly; records quote the Owner and are attributed, not authenticated. No agent records an approval the Owner did not give.
- The only check that governance text matches what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).

## Boundaries of this repository

It has no remote and contains no credentials. It does not modify the WE repository, any `CLAUDE.md`, existing Redis
instances, services, SSH, network or production. AGE reaches a host only when the Owner installs an approved package there.
