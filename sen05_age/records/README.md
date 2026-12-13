# Records

Durable operational records: one Markdown file per record, with YAML front matter for the fields tools
read and a free-text body for context and evidence. Git history is the audit trail. Records are not
published to Redis.

| Directory | Record | ID format | Template |
|---|---|---|---|
| `decisions/` | Decision Registry | `DEC-YYYYMMDD-NNN` (Local: `DEC-<MODULE>-YYYYMMDD-NNN`) | `templates/decision.md` |
| `tasks/` | Task Registry | `TASK-YYYYMMDD-NNN` (Local: `TASK-<MODULE>-YYYYMMDD-NNN`) | `templates/task.md` |
| `risks/` | Risk Registry (risks and deviations) | `RISK-NNN` (Local: `RISK-<MODULE>-NNN`) | `templates/risk.md` |

The file name starts with the ID (`DEC-20261207-001-short-slug.md`). IDs are never reused.

Handoff: the `## Handoff` section of the task file.

## Global and Local Records

This folder holds the Global Records (Level 5, governance 1.6): AGE governance and release records, system-wide
decisions and risks, and decisions that affect more than one module or shared infrastructure. Sessions on other
hosts receive a Global Record as text from the Owner; only authorized sessions on OG8 change it. A module keeps its Local Records in
`records/` beside its workspace's `catchup.md`, with the Local IDs above; it may copy these templates. Audits go
to `evidence/<ID>/`; lasting findings become risks. Level 5 is the rule; this section only points to it.

## Rules

1. **Append, do not rewrite history.** Change a record by updating its front matter and adding a dated
   line under `## Log`. Never delete a record; use status `rejected`, `revoked`, `cancelled` or `closed`.
2. **Bind approvals to revisions.** A decision names the exact revision it approves
   (`subject_revision`: git commit or SHA-256 of a file). Changing that subject requires a new approval.
3. **Approvals:** an agent records only an approval actually given by the role entitled for the class (the Owner;
   for D1/D2 also the MA/SA session itself), with date, quote and, for a session, role and session id (provenance P1:
   attributed, not authenticated). Agents never create, edit or upgrade an Owner approval.
   Decisions are never deleted or rewritten; a later decision supersedes or revokes them.
4. **Evidence labels** (`VERIFIED`, `INFERRED`, `UNKNOWN`) apply to facts in risks and task evidence.
5. **No secrets.** Records must not contain credentials, tokens, cookies or private data.

## Status vocabularies

- Decision: `proposed`, `approved`, `rejected`, `revoked` (and `superseded` when replaced by a later decision).
- Task: `proposed`, `approved`, `in_progress`, `review`, `done`, `blocked`, `cancelled`.
- Risk: `open`, `mitigating`, `accepted`, `closed`.
