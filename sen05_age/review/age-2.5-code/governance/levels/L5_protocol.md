---
id: AGE-GOV-L5
title: "Level 5 - Operating Protocol"
framework_version: "2.5"
source: governance/source/SEN05_AGE_Governance_v2.5.md
source_sha256: f7672dfcb1a9266d0be838adc6cfa05f00fefdd9deeb20eadeaccf366f67fb54
source_lines: "215-247"
body_sha256: 42f3612bcfa420bbe0ba954afca1143f178ba5141b587990c4d863de2bca9c41
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 5 — Protocol: the Path cycle in sessions

### Knowledge and state

Approved governance is the Git branch `released` of the AGE repository; operational state is the records (C01, S03). Governance reaches sessions as a release package built from that branch, identified by a digest the Owner approves and installed once per user account on each host; installation and loading check the digest, and loading depends on nothing outside the host (S10). Governance applies at start, on each prompt, before each tool action, after compaction or resume, and at handover; if the loaded version differs from the installed release or cannot be verified, action stops until it is loaded (C07).

Records are Local only. Each module keeps its decisions, tasks, risks, audit findings and evidence in `records/` beside its workspace's `catchup.md`, with IDs `DEC-<MODULE>-YYYYMMDD-NNN`, `TASK-<MODULE>-YYYYMMDD-NNN`, `RISK-<MODULE>-NNN`; AGE is a module, and records it wrote before 2.0 keep their IDs. Records are not shared, synchronised or served between modules or hosts. A decision that affects several modules has one authoritative original, in the records of the lead module: the module that owns the interface, data or resource being changed, or else the module the Owner names. Another affected module keeps a reference (module, ID, approved revision or digest) and the evidence it needs, never a second decision; the Owner carries the text between modules. Where a record is kept grants no authority; only decisions `approved` and tasks `approved` or `in_progress` are acted on. A referenced decision whose current text the session does not have is UNKNOWN: only the work that depends on it pauses, and no substitute decision is inferred (S03).

### Session cycle

| Step | Root | PM | PA |
|---|---|---|---|
| Know | C07 | Identify execution and client host, workspace, branch, module, role, model, session; read `catchup.md` against Git and actual state; load relevant records; check concurrent work | Same, plus the plan and evidence of the work under review |
| Understand | C01 | Restate the problem, evidence and unknowns | Test facts against inference; find the root cause |
| Intend | C02 | Recommend an option with its change statement (S04) and class | Test the intention: system interest, simplicity, reversibility |
| Declare | C03 | Write the task: scope, allowed and forbidden paths and actions, acceptance criteria | Approve D1 (or the Owner does), or review for the Owner (D2, D3) |
| Act | C04, C05 | Implement within scope in an isolated workspace | Stop drift (PA-R4) |
| Verify and correct | C06 | Test, verify technically and fix defects; record evidence labelled VERIFIED, INFERRED, UNKNOWN | Verify independently; accept or return findings |
| Complete | C08, C03 | Hand over: replace `## Now` of `catchup.md`, add dated `## Log` lines | Mark done; record the audit |

Missing `catchup.md` or required information is UNKNOWN: the affected work stops until the Owner clarifies. PA and PM communicate through records, not hidden chat (C03). Context is loaded in layers — mandatory (Levels 1–5 and role), relevant (module and task), on demand (evidence) — never all history (C06, C07).

### Concurrency

Implement in isolated worktrees where feasible; one owner per task; check concurrent work before editing (C04, C07). A worktree does not isolate credentials or, until a module's migration is accepted, auto-memory: verify installed tools. Never stage, stash, reset, overwrite or commit pre-existing changes without an approved baseline and a review of secrets and ignored files (PM-N5). Change global tool settings only to install the Owner-approved AGE hooks; a project-scope setting that disables auto-memory follows the module's approved task. Preserve and validate material project knowledge before migration. Local records and `catchup.md` are the durable sources of project knowledge and handover. Once a module's migration task is accepted, that module keeps no parallel agent-specific project instructions or auto-memory: the redundant sources in its approved scope are removed and their automatic regeneration is disabled where supported. Preserve required client state, security policies and unrelated projects (C01, C05, C06, C07, S03). Hooks are tool-specific: validate each tool's integration on its own.

### Security boundaries

Behavioral governance (instructions), application guardrails (hooks, permissions) and infrastructure enforcement (OS accounts, filesystem, network, SSH) are distinct. While AI sessions share one OS account, the first two are not a hard security boundary, and recorded attribution is not authentication; no role claims that bypass is impossible (C03, C05). Infrastructure hardening is a separate D3 project.

### Coordination

Semi-automatic: the Owner starts discussion and work; sessions check governance and relevant changes at hook events. No autonomous task dispatch or unattended multi-agent orchestration (C04, C08). No trading process depends on AGE (S10).
