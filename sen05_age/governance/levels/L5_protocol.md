---
id: AGE-GOV-L5
title: "Level 5 - Operating Protocol"
framework_version: "1.6"
source: governance/source/SEN05_AGE_Governance_v1.6.md
source_sha256: a05ec395656855c0174bda2d4eaa8cd9b33662e9523f62bd04c0d6cb8e25b6ae
source_lines: "194-224"
body_sha256: f7378e12e52ba1cc25e20955bbea900edd2886ef5a88f5d134594f65ba692ab4
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 5 — Operating Protocol

### Shared knowledge and operating state

Separate approved Governance Knowledge (Constitution, Domain, System, Roles, Protocol) from Operational State (decisions, tasks, sessions, communications). Approved governance is the Git branch `released` of the primary AGE repository. It reaches sessions as a release package built from that branch, identified by a digest the Owner approves and installed once per user account on each host; installation checks the package against the approved digest. Sessions load governance from the installed release and verify it against that digest; loading needs no Redis, Git, network service or other host. Governance applies continuously: at start, on each prompt, before each tool action, after compaction or resume, and at handover. Before an action, the session's loaded version must equal the installed release; if it differs or cannot be read or verified, the action stops until the current version is loaded. Each record has one authoritative original. Global Records are AGE governance and release records, system-wide decisions and risks, and decisions that affect more than one module or shared infrastructure; they are kept in `records/` of the primary AGE repository on OG8 and changed only by authorized sessions on OG8. Sessions on other hosts have no direct access to them; when their work depends on one, the Owner provides its text. Local Records are the decisions, tasks, risks, audits and evidence of one module's work; they are kept in `records/` beside the `catchup.md` of the module's workspace, with IDs `DEC-<MODULE>-YYYYMMDD-NNN`, `TASK-<MODULE>-YYYYMMDD-NNN` and `RISK-<MODULE>-NNN`. When in doubt, a record is Global. Where a record is kept grants no authority: Level 4 approval rules apply unchanged, and only decisions with status `approved` and tasks with status `approved` or `in_progress` are acted on. If a Global Record cannot be read or has not been provided, the session reports UNKNOWN and pauses only the work that depends on it; it neither infers nor creates a substitute decision. A copy or an earlier reading is not evidence that a Global Record is still in force; read it again, or ask the Owner for its current text, before dependent work resumes. Decisions and tasks requiring recovery also need a durable record; do not treat a disposable Redis instance as their only copy.

### Session lifecycle

1. Initialization: identify client host, execution host (hostname/VM), repository, workspace, branch, module, role designated by the Owner, model, environment and session ID; do not infer authority from model or IP alone.
2. Knowledge sync: load approved governance version and relevant role boundaries.
3. Situational awareness: read the workspace `catchup.md` and check it against Git and actual state — current state, completed work, approved decisions, pending work and the next permitted step; label local state as local. If the file or required information is missing, report UNKNOWN and stop the affected work until the Owner clarifies. Load the relevant Local and Global Records; check concurrent work.
4. Working: discuss or implement only within authority.
5. Verification: test against acceptance criteria, record evidence and limitations.
6. Handover: record outcomes, open questions, blockers and next steps so a new session can resume. One MA session per workspace at a time, or a session the Owner names, updates `catchup.md`: re-read it, replace `## Now` keeping changes made since it was loaded, add dated lines to `## Log`. IE hands over in its task record; SA in its audit evidence and risk records.

Context layers: Mandatory (constitution, domain, role and restrictions), Relevant (module and task), On-demand (additional evidence). Avoid injecting all system history into every prompt.

### Work coordination

Owner requests → MA discussion and design → appropriate D1/D2/D3 approval → IE implementation and testing → MA independent review → SA/Owner involvement where required. Use shared task records and verified results, not hidden chat history. A blocked or flawed plan is reported, not silently rewritten by the implementer.

### Concurrency and handoff

Use isolated worktrees for implementation where feasible; maintain task ownership and check concurrent work before editing. A Git worktree does not necessarily isolate auto-memory or credentials: verify behavior of installed tools. Never stage, stash, reset, overwrite or commit pre-existing WE changes without a separately approved baseline and review of secrets/ignored files. Preserve the original `CLAUDE.md` and memory; migrate and validate knowledge before replacing bootstrap instructions. Do not change global Claude settings, except to install the Owner-approved AGE hooks. Keep role-specific configuration and launch context explicit. Hooks and permissions are tool-specific; use plain-file bootstrap and a common retrieval interface for Claude and Codex, validating each integration independently.

### Security boundaries

Distinguish behavioral governance (instructions), application guardrails (hooks, permissions, Redis ACL), and infrastructure enforcement (OS accounts, filesystem/network/SSH restrictions). Shared Linux credentials mean the first two are not a hard security boundary. Record that limitation; do not claim malicious or accidental bypass is impossible. Infrastructure hardening is a separate D3 project. Production is excluded from the AGE pilot.

Semi-automatic coordination is approved: human initiates discussion/work; sessions automatically check shared governance and relevant changes at appropriate hook events. No autonomous task dispatch or unattended multi-agent orchestration in the initial phase. No dependency from existing trading processes to AGE.

