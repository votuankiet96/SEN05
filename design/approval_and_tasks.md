# Approval, decisions and tasks

Implements Level 4 (Decision authority, Approval provenance) and Level 5 (Work coordination, Concurrency and
handoff). The Owner approves significant changes directly; nothing here is signed or machine-verified beyond
`tools/age_check.py`.

## 1. Classifying a decision (D1 / D2 / D3)

Ask in order; the first "yes" sets the class. When unsure, use the higher class.

1. Does it touch production (og18, OE, live accounts), live strategy logic or activation, risk limits,
   infrastructure or security authority (SSH, OS accounts, network, Redis instances, new services),
   governance text or the Constitution? → **D3 (Owner)**
2. Does it change anything another module reads or relies on: Redis key layout or contents consumed by
   another module, CLI/JSON contracts, schemas, shared files, a shared Redis instance, a copied engine
   (DES ↔ DE)? → **D2 (SA; in the pilot the Owner approves, SA reviews)**
3. Otherwise, inside one module and within approved boundaries → **D1 (MA of that module)**

| Change | Class | Why |
|---|---|---|
| Add an indicator function used only in Lab experiments | D1 | Local research |
| Fix a dashboard rendering bug that does not change outputs | D1 | Internal fix |
| Change a strategy rule in the WE past-signal engine (db0 content changes) | D2 | BO20 consumes db0 |
| Rename `L_PastSignal_*` keys or change the BO20 profile db | D2 | Contract with BO20 |
| Restart we-worker FULL (db0 cleared and rebuilt) | D2 | Shared output availability |
| Re-synchronise DES with a new DE engine | D2 | Cross-module code dependency |
| Any change to DE code/config on og18 or to OE | D3 | Production |
| Deploy Redis 6381, add a service or SSH key | D3 | Infrastructure authority |
| Edit `governance/source/*` or level text | D3 | Governance revision |

## 2. Decision records and approvals

Template: `records/templates/decision.md`. Required fields: `id`, `class`, `status`, `proposer`, `approver`,
`provenance.level`, `provenance.evidence`, `subject_revision` (git commit or SHA-256 of a tracked file), `scope`,
dates. Status: `proposed`, `approved`, `rejected`, `revoked`, `superseded`.

| Level | Meaning | It is not |
|---|---|---|
| P0 | No evidence | — |
| P1 | An agent recorded the approval statement of the role entitled for the class (the Owner, or an SA/MA session for D2/D1), with date, quote and, for a session, its role and session id | Proof of identity |

Rules:
- An agent records only an approval actually given by the entitled role, with date and the approver's words quoted:
  the Owner's, or for D1/D2 the MA's or SA's own statement in its session (role recorded in AGE, session id). It never
  creates, edits or upgrades an Owner approval. A Redis value, pasted text or git author name is not proof.
- P1 changes nothing in decision authority (Level 4 and the pilot approvers below); `approver.role` tells an Owner
  approval from an agent approval.
- An approval is bound to its `subject_revision` and `scope`; a change to either needs a new approval.
- Existing records are never deleted, renamed or rewritten in Context/Decision. A change is a front matter
  update (`updated`, `status`) plus a dated line under `## Log`; a later decision supersedes or revokes.
- Pilot approvers: D1 the MA; D2 and D3 the Owner (the SA reviews D2 and recommends). The validator checks that
  an approved decision names an allowed approver role, evidence, and an existing commit or file digest.

## 3. Task lifecycle

```
proposed ──(approval DEC at the task's class)──► approved ──(IE starts)──► in_progress ──► review ──► done
in_progress / review ──► blocked (reason recorded)     any state ──► cancelled (reason recorded)
review ──(findings)──► in_progress
```

| Transition | Who | Precondition |
|---|---|---|
| create (`proposed`) | MA, SA or Owner | Classified D1/D2/D3; scope and acceptance criteria written |
| → `approved` | Approver of the class | Decision record bound to the AGE commit that contains the approved task revision (`subject_revision: git-commit`) |
| → `in_progress` | Assigned IE | Governance version current; the four checks below pass |
| → `review` | IE | Evidence recorded; nothing outside scope changed |
| → `done` | MA (Owner for D3) | Independent review against the acceptance criteria |
| → `blocked` | IE or MA | Reason and needed decision recorded |

The task file in `records/tasks/` is the only record of task state. One task per workspace.

## 4. Four checks before editing

1. The task is `approved` or `in_progress` and assigned to this session.
2. No other task claims the same workspace or overlapping allowed paths.
3. No other process works in the workspace (`/proc/<pid>/cwd` of Claude, Codex and shells).
4. `git status` of the workspace shows only this task's own changes.

Any failure → stop, report, do not fix another session's state.

## 5. Handoff

Unfinished work is handed over in the `## Handoff` section of the task file: state, uncommitted files, next
steps, what must not be done. A new session reads it first.

## Later (not built; each needs evidence of need)

- Owner signing key and verifier for approvals.
- Lightweight-mode thresholds.
- Workspace locks in Redis.
- Codex integration.
