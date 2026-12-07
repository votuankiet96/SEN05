---
id: AGE-GOV-L5
title: "Level 5 - Operating Protocol"
framework_version: "1.1"
state: design-baseline  # NOT a signed or released governance version
source: governance/source/SEN05_AGE_Governance_v1.1.md
source_sha256: 61bc501616e4837f3676c3c9a43225ddffa5aba823e5bb804fe61562a329c649
source_lines: "173-203"
body_sha256: fd5a56f2ee1fed8c83b555115481001ad834c6445d93af39a6022088f8809a45
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 5 — Operating Protocol

### Shared knowledge and operating state

Separate approved Governance Knowledge (Constitution, Domain, System, Roles, Protocol) from Operational State (decisions, tasks, sessions, communications). Use a persistent, version-controlled source of truth for governance; Redis distributes it at runtime. Redis may be volatile provided the baseline can be reloaded. Decisions and tasks requiring recovery also need a durable record; do not treat a disposable Redis instance as their only copy.

### Session lifecycle

1. Initialization: identify client host, execution host, repository, module, role, model, environment and session ID; do not infer authority from model or IP alone.
2. Knowledge sync: load approved governance version and relevant role boundaries.
3. Situational awareness: load relevant decisions, tasks and current state; check concurrent work.
4. Working: discuss or implement only within authority.
5. Verification: test against acceptance criteria, record evidence and limitations.
6. Handover: record outcomes, open questions, blockers and next steps so a new session can resume.

Context layers: Mandatory (constitution, domain, role and restrictions), Relevant (module and task), On-demand (additional evidence). Avoid injecting all system history into every prompt.

### Work coordination

Owner requests → MA discussion and design → appropriate D1/D2/D3 approval → IE implementation and testing → MA independent review → SA/Owner involvement where required. Use shared task records and verified results, not hidden chat history. A blocked or flawed plan is reported, not silently rewritten by the implementer.

### Concurrency and handoff

Use isolated worktrees for implementation where feasible; maintain task ownership and check concurrent work before editing. A Git worktree does not necessarily isolate auto-memory or credentials: verify behavior of installed tools. Never stage, stash, reset, overwrite or commit pre-existing WE changes without a separately approved baseline and review of secrets/ignored files. Preserve the original `CLAUDE.md` and memory; migrate and validate knowledge before replacing bootstrap instructions. Do not change global Claude settings. Keep role-specific configuration and launch context explicit. Hooks and permissions are tool-specific; use plain-file bootstrap and a common retrieval interface for Claude and Codex, validating each integration independently.

### Security boundaries

Distinguish behavioral governance (instructions), application guardrails (hooks, permissions, Redis ACL), and infrastructure enforcement (OS accounts, filesystem/network/SSH restrictions). Shared Linux credentials mean the first two are not a hard security boundary. Record that limitation; do not claim malicious or accidental bypass is impossible. Infrastructure hardening is a separate D3 project. Production is excluded from the AGE pilot.

Semi-automatic coordination is approved: human initiates discussion/work; sessions automatically check shared governance and relevant changes at appropriate hook events. No autonomous task dispatch or unattended multi-agent orchestration in the initial phase. No dependency from existing trading processes to AGE.

