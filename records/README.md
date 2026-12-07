# Records

Durable operational records: one Markdown file per record, with YAML front matter for the fields tools
read and a free-text body for context and evidence. Git history is the audit trail. Redis (Phase 2) may
cache these records but is never their only copy.

| Directory | Record | ID format | Template |
|---|---|---|---|
| `decisions/` | Decision Registry | `DEC-YYYYMMDD-NNN` | `templates/decision.md` |
| `tasks/` | Task Registry | `TASK-YYYYMMDD-NNN` | `templates/task.md` |
| `risks/` | Risk Registry (risks and deviations) | `RISK-NNN` | `templates/risk.md` |
| `handoffs/` | Session handoffs | `HO-YYYYMMDD-NNN` | `templates/handoff.md` |

The file name starts with the ID (`DEC-20261207-001-short-slug.md`). IDs are never reused.

## Rules

1. **Append, do not rewrite history.** Change a record by updating its front matter and adding a dated
   line under `## Log`. Never delete a record; use status `rejected`, `revoked`, `cancelled` or `closed`.
2. **Bind approvals to revisions.** A decision names the exact revision it approves
   (`subject_revision`: git commit or SHA-256 of a file). Changing that subject requires a new approval.
3. **Separate attribution from authentication.** `provenance.level` says how strong the evidence is
   (see `../design/approval_and_decisions.md`). An agent may record an Owner instruction it received
   (level P1) but must never present it as authenticated, and must never create an Owner approval.
4. **Evidence labels** (`VERIFIED`, `INFERRED`, `UNKNOWN`) apply to facts in risks and task evidence.
5. **No secrets.** Records must not contain credentials, tokens, cookies or private data.

## Status vocabularies

- Decision: `proposed`, `approved`, `rejected`, `revoked` (and `superseded` when replaced by a later decision).
- Task: `proposed`, `approved`, `in_progress`, `review`, `done`, `blocked`, `cancelled`.
- Risk: `open`, `mitigating`, `accepted`, `closed`.
- Handoff: `open`, `picked_up`.
