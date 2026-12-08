---
id: AGE-GOV-L5
title: "Level 5 - Operating Protocol"
framework_version: "1.3"
source: governance/source/SEN05_AGE_Governance_v1.3.md
source_sha256: f7293d90471a4f87b0476ef2cff3579de1ae25e1c4e42f3f0cd5eb16044cd709
source_lines: "194-224"
body_sha256: a551fa489d7eeec8e0561b85ada14cff42b2d82e2f83378043ffef0a90a59d3e
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 5 — Operating Protocol

### Shared knowledge and operating state

Separate approved Governance Knowledge (Constitution, Domain, System, Roles, Protocol) from Operational State (decisions, tasks, sessions, communications). Sessions load approved governance directly from the local Git branch `released`; loading needs no Redis, network service or other VM. Governance applies continuously: at start, on each prompt, before each tool action, after compaction or resume, and at handover. Before an action, the session's loaded version must equal `released`; if it differs or cannot be read, the action stops until the current version is loaded. During the pilot only the primary AGE repository on OG8 holds authoritative records; copies on other VMs use governance read-only and create no records. Decisions and tasks requiring recovery also need a durable record; do not treat a disposable Redis instance as their only copy.

### Session lifecycle

1. Initialization: identify client host, execution host (hostname/VM), repository, workspace, branch, module, role designated by the Owner, model, environment and session ID; do not infer authority from model or IP alone.
2. Knowledge sync: load approved governance version and relevant role boundaries.
3. Situational awareness: read the workspace `catchup.md` and check it against Git and actual state — current state, completed work, approved decisions, pending work and the next permitted step; label local state as local. If the file or required information is missing, report UNKNOWN and stop the affected work until the Owner clarifies. Load relevant decisions and tasks; check concurrent work.
4. Working: discuss or implement only within authority.
5. Verification: test against acceptance criteria, record evidence and limitations.
6. Handover: record outcomes, open questions, blockers and next steps so a new session can resume; update `catchup.md`: replace `## Now`, add dated lines to `## Log`.

Context layers: Mandatory (constitution, domain, role and restrictions), Relevant (module and task), On-demand (additional evidence). Avoid injecting all system history into every prompt.

### Work coordination

Owner requests → MA discussion and design → appropriate D1/D2/D3 approval → IE implementation and testing → MA independent review → SA/Owner involvement where required. Use shared task records and verified results, not hidden chat history. A blocked or flawed plan is reported, not silently rewritten by the implementer.

### Concurrency and handoff

Use isolated worktrees for implementation where feasible; maintain task ownership and check concurrent work before editing. A Git worktree does not necessarily isolate auto-memory or credentials: verify behavior of installed tools. Never stage, stash, reset, overwrite or commit pre-existing WE changes without a separately approved baseline and review of secrets/ignored files. Preserve the original `CLAUDE.md` and memory; migrate and validate knowledge before replacing bootstrap instructions. Do not change global Claude settings, except to install the Owner-approved AGE hooks. Keep role-specific configuration and launch context explicit. Hooks and permissions are tool-specific; use plain-file bootstrap and a common retrieval interface for Claude and Codex, validating each integration independently.

### Security boundaries

Distinguish behavioral governance (instructions), application guardrails (hooks, permissions, Redis ACL), and infrastructure enforcement (OS accounts, filesystem/network/SSH restrictions). Shared Linux credentials mean the first two are not a hard security boundary. Record that limitation; do not claim malicious or accidental bypass is impossible. Infrastructure hardening is a separate D3 project. Production is excluded from the AGE pilot.

Semi-automatic coordination is approved: human initiates discussion/work; sessions automatically check shared governance and relevant changes at appropriate hook events. No autonomous task dispatch or unattended multi-agent orchestration in the initial phase. No dependency from existing trading processes to AGE.

