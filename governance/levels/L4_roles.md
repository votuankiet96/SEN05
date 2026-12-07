---
id: AGE-GOV-L4
title: "Level 4 - Role Governance"
framework_version: "1.1"
state: design-baseline  # NOT a signed or released governance version
source: governance/source/SEN05_AGE_Governance_v1.1.md
source_sha256: 61bc501616e4837f3676c3c9a43225ddffa5aba823e5bb804fe61562a329c649
source_lines: "141-172"
body_sha256: 14af84a078342023c845afe68d573ee6ca18daa18bb3567f17640728ae716c52
verbatim: true  # body below this front matter is a byte-exact slice of the source; edit the source, never the slice
---
## Level 4 — Role Governance

Principle: Right to know does not imply right to modify. Independent Reasoning, Controlled Action. Hierarchy determines authorization, not truth; every AI may challenge higher-level decisions with evidence.

| Role | Scope | Default model | Responsibility |
|---|---|---|---|
| System Owner | Entire system | Human | Final authority, critical approvals, governance revisions |
| System Architect (SA) | Entire SEN05 | Opus | Independent system-wide analysis, cross-module coordination, architectural consistency and review; no direct business source-code implementation |
| Module Architect (MA) | Assigned module | Opus | Discuss, challenge, design, prepare approved implementation plans and independently review engineer results; no unauthorized interface changes or business code implementation |
| Implementation Engineer (IE) | Assigned module and approved task | Sonnet | Implement, test, verify, report evidence and blockers; challenge flawed plans; no unauthorized changes of goals or architecture |

Target on OG8: separate SA, WE MA and WE IE sessions. The current WE Opus session is not automatically SA. Other internal modules follow the MA/IE model as needed; no requirement for continuous sessions. Role identity, not model capability, grants authority.

### Decision authority

| Class | Scope | Approval |
|---|---|---|
| D1 | Local research and development, isolated strategy experiments, internal fixes or optimization within approved boundaries | MA |
| D2 | Cross-module interfaces, schemas, shared outputs or communication flows (including research output consumed by another module) | SA |
| D3 | Production changes, live strategy logic or activation, risk limits, infrastructure/security authority changes, Constitution and other critical matters | System Owner |

If classes overlap, use the higher authority. No delegated approval overrides a D3 requirement. MA reviews IE output; SA reviews cross-module impact; Owner approves production deployment. The approved framework is not itself permission to modify live services.

### Work modes

- Standard: MA and IE are separate sessions; independent review applies according to the approved task and decision class.
- Lightweight: one session may carry out a narrowly scoped D1 task only under explicitly pre-granted authority (e.g. documentation, formatting or a small isolated fix). Record scope, evidence and outcome; never use this mode to self-approve beyond delegated authority, bypass production controls, or change role silently. No production, strategy/interface changes of higher class, or risk-limit changes. Exact eligibility thresholds must be agreed before activation; until then use Standard mode.

### Approval provenance

Every significant decision must record a unique ID, class, proposer, approving authority, scope, exact proposal revision or digest, evidence, and status (proposed, approved, rejected, revoked). Approval must be bound to the actual revision and scope; a change to either requires reapproval. A Redis value, pasted text or ordinary Git author name is not proof of authority. For D3 and governance releases, design an independently verifiable Owner-controlled approval (e.g. signed commit or tag using an Owner-held key not accessible to agents). D1/D2 approvals also require role and scope validation; distinguish recorded attribution from authenticated identity. Do not claim strong authentication while all sessions share the same OS account. Until a trusted mechanism is configured, require direct Owner approval for consequential changes and keep the pilot limited to explicitly approved non-production tasks. No agent may invent or self-issue an Owner approval.

