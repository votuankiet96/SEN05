# Approval recording, verification and decision classes

Status: **proposal (Phase 1)**. Implements Level 4 "Decision authority" and "Approval provenance" as formats
and procedures. Nothing here is enforced yet; the verifier is a Phase 3 deliverable.

## 1. Classifying a decision (D1 / D2 / D3)

Ask in order; the first "yes" sets the class. When unsure, use the higher class.

1. Does it touch production (og18, OE, live accounts), live strategy logic or activation, risk limits,
   infrastructure or security authority (SSH, OS accounts, network, Redis instances, new services),
   governance text or the Constitution? → **D3 (Owner)**
2. Does it change anything another module reads or relies on: Redis key layout or contents consumed by
   another module, CLI/JSON contracts, schemas, shared files, a shared Redis instance, a copied engine
   (DES ↔ DE)? → **D2 (SA; Owner while no SA exists)**
3. Otherwise, inside one module and within approved boundaries → **D1 (MA of that module)**

Examples for WE (proposed classification, to be confirmed by the Owner):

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

## 2. Provenance levels

| Level | Name | What it is | What it is not |
|---|---|---|---|
| P0 | none | No evidence | — |
| P1 | attributed | An agent recorded an instruction it received in chat or a pasted document, with date and quote | Proof of identity |
| P2 | role-session record | Written by a launched role session (instance id, session id, governance commit) through the AGE tools | Authentication: the shared Linux account can write the same record |
| P3 | owner-signed | Owner signature over the exact commit or digest with an Owner-held key, verified against a pinned key | Protection against a process that controls the verifier or its pin (see §5) |

Rules (from Level 4):
- A Redis value, pasted text or git author name is never proof of authority.
- No agent may create, edit or upgrade an Owner approval. Agents may only record P1 evidence of an Owner
  instruction they actually received, quoting it.
- An approval is bound to `subject_revision` (git commit or SHA-256 of the plan file) and to `scope`.
  Any change to either needs reapproval.

Minimum provenance per class:

| Class | Target (after mechanism exists) | Interim (now) |
|---|---|---|
| D1 | P2 by the module's MA instance | Owner P1, because no MA instance exists |
| D2 | P2 by the SA instance | Owner P1 |
| D3 | P3 | Owner P1 with the Owner quoting the exact commit or digest being approved |

## 3. Record format

`records/templates/decision.md`. Required fields: `id`, `class`, `status`, `proposer`, `approver`,
`provenance.level`, `provenance.evidence`, `subject_revision`, `scope`, dates. Status values: `proposed`,
`approved`, `rejected`, `revoked`, `superseded`. Revocation is a new log line plus `status: revoked`; the
record is never deleted.

## 4. Verifier (Phase 3, `age verify-approval <DEC-id> [--action ...]`)

1. Parse the record; reject unknown class, status or provenance level, or missing required fields.
2. Reject if the approver role is not allowed for the class (D1: MA/SA/Owner; D2: SA/Owner; D3: Owner).
3. Recompute the subject digest (or resolve the commit); reject on mismatch or absence.
4. Reject if provenance is below the minimum for the class under the active policy (interim or target).
5. For P3: verify the signature and that the signing key matches the pinned Owner key.
6. Reject if revoked or superseded, or if the requested action/path is outside `scope`.
7. Output `valid` or `invalid` with every reason. Never "warn and continue" for D3.

Negative tests to ship with it: wrong approver role, D3 labelled P3 without signature, digest changed after
approval, revoked record, action outside scope, forged Owner identity string.

## 5. Owner-signed approvals (proposal for a later D3 decision)

- Key: an SSH or GPG signing key generated and held only on an Owner device that OG8 agents cannot reach.
  Whether DEV22 qualifies is UNKNOWN (it is the VS Code client; agents run on OG8, not on DEV22, as far as
  observed). Never forward the Owner's agent into OG8 (agent forwarding would let OG8 processes sign).
- Signing: the Owner signs a tag on the exact AGE commit, e.g. `approve/DEC-20261207-002` or `gov-v1.1`,
  in their own clone, then transfers the tag to the OG8 repository.
- Verification: `git verify-tag` with an `allowed_signers` file. The pin (Owner key fingerprint) must not be
  writable by agents to be meaningful: root-owned file (needs sudo, D3) or compared out-of-band by the Owner.
- Limit: under the shared Linux account a process can replace the verifier or the pin. P3 then means "the
  Owner can independently confirm", not "agents cannot bypass". Infrastructure hardening is a separate D3.

## 6. Work modes

- Standard (default): MA and IE are separate sessions.
- Lightweight: **inactive** until the Owner approves thresholds. Candidate thresholds for discussion:
  D1 only; one module; documentation, formatting, comments or tests only, or a fix of at most ~30 changed
  lines with no change to any output another module reads; pre-granted in writing by the MA for a named
  task; evidence recorded as in Standard mode.
