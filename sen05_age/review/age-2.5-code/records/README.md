# Records

Durable operational records: one Markdown file per record, with YAML front matter for the fields tools
read and a free-text body for context and evidence. Git history is the audit trail. Records are not
published to Redis.

| Directory | Record | ID format | Template |
|---|---|---|---|
| `decisions/` | Decision Registry | `DEC-<MODULE>-YYYYMMDD-NNN` | `templates/decision.md` |
| `tasks/` | Task Registry | `TASK-<MODULE>-YYYYMMDD-NNN` | `templates/task.md` |
| `risks/` | Risk Registry (risks and deviations) | `RISK-<MODULE>-NNN` | `templates/risk.md` |

The file name starts with the ID (`DEC-AGE-20261214-001-short-slug.md`). IDs are never reused. Records of module AGE
written before 2.0 keep their IDs without the module (`DEC-20261207-001`); the validator accepts both forms.

Handoff: the `## Handoff` section of the task file.

## Local Records

Records are Local only (Level 5, governance 2.0). This folder holds the Local Records of module AGE. A module keeps its
own in `records/` beside its workspace's `catchup.md`, with the IDs above; it may copy these templates. A decision that
affects several modules has one original, in the records of the lead module; another module keeps a reference to it, never
a second decision. Audits go to `evidence/<ID>/`; lasting findings become risks. Level 5 is the rule; this section only
points to it.

## Rules

1. **Append, do not rewrite history.** Change a record by updating its front matter and adding a dated
   line under `## Log`. Never delete a record; use status `rejected`, `revoked`, `cancelled` or `closed`.
2. **Bind approvals to revisions.** A decision names the exact revision it approves
   (`subject_revision`: git commit or SHA-256 of a file). Changing that subject requires a new approval.
3. **Approvals:** an agent records only an approval actually given by the role entitled for the class (the Owner;
   for D1 also the PA session), with date, quote and, for a session, role and session id (provenance P1:
   attributed, not authenticated). Agents never create, edit or upgrade an Owner approval.
   Decisions are never deleted or rewritten; a later decision supersedes or revokes them.
4. **Evidence labels** (`VERIFIED`, `INFERRED`, `UNKNOWN`) apply to facts in risks and task evidence.
5. **No secrets.** Records must not contain credentials, tokens, cookies or private data.

## Status vocabularies

- Decision: `proposed`, `approved`, `rejected`, `revoked` (and `superseded` when replaced by a later decision).
- Task: `proposed`, `approved`, `in_progress`, `review`, `done`, `blocked`, `cancelled`.
- Risk: `open`, `mitigating`, `accepted`, `closed`.
