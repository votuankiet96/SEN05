---
id: RISK-018
type: risk
title: "A resumed session keeps the REALITY line and catchup.md ## Now from its last load"
category: governance
status: open
severity: low
evidence: {status: VERIFIED, observed: "2026-12-09", method: "code read of the installed age.py (a82773e5): SessionStart matcher, hook_part, hook_update, fallback_due, load_complete; finding raised by MA-OE on OE10"}
affects: [AGE]
principles: [C07, DP01]
follow_up_owner: Owner
pilot_handling: record-only
created: "2026-12-09"
updated: "2026-12-09"
related: [DEC-20261209-007, TASK-20261208-004]
---

## Observation

This is a limit of the current design, not a runtime fault: every code path behaves as written.
- The SessionStart hooks run on `startup|clear|compact`, not on `resume`.
- Part 4 alone computes the REALITY line, `## Now` of catchup.md and the UNRELEASED note.
- The UserPromptSubmit hook `--update` handles only three things: role designation, the project CLAUDE.md notice and
  a change of the installed release. Its part fallback runs only for a session that never loaded.
- A resumed session therefore keeps, in its restored transcript, the REALITY line ("measured now") and `## Now` from
  its last load. A long-running session has the same snapshot.

The resume case was raised by MA-OE on OE10. The reason `resume` was left out of the matcher is not recorded
(UNKNOWN). INFERRED: to avoid injecting governance text a second time when the transcript already holds it.

## What is not affected (VERIFIED)

- **Governance validity.** On every prompt, the loaded release is compared with the installed one; a change gives
  `AGE UPDATE`. Before every tool call, the gate requires a complete load of the current release.
- **Role.** It is kept in the session state, and the gate checks it before every tool call. If the state has been
  pruned after 30 days unused, the session reloads with ROLE NOT SET (fail-closed).

## Why it matters

A resumed session may act on an old handoff or Git state. The most concrete case (INFERRED) is that it replaces
`## Now` from stale knowledge, overwriting a newer handoff written by another session. The impact is low on a host
with one session and medium in a workspace shared by several roles.

L5 step 3 already requires a session to read catchup.md and check it against Git and the actual state. The
injection is support for that duty, not the duty itself.

## Handling so far

The Owner accepted resume under the kit's original criterion: same session, role and governance 1.4. The Owner
decided not to delay AGE 1.4 deployment and to keep this risk for future improvement.

Option A, approved by the Owner, adds usage guidance only. The white paper's "Resume an earlier session" cell now
says, in EN and VI: the confirmed role and loaded governance are retained, subject to the current release and
session validity; before continuing, re-read catchup.md and verify the current environment and task state. That
cell is in the kit of DEC-20261209-009. The runtime is unchanged, and no resume hook is added now.

Candidate improvement, for a later release if evidence shows the need:
- Add a `resume` SessionStart entry that runs a light hook.
- The hook prints that release and role are unchanged, the REALITY line measured again, and the current `## Now`.
- Expected cost: about 1,700 characters (about 0.5k tokens), and about 160 ms once per resume (part 4 measured on
  OG8). It adds nothing on each prompt.

It must not reuse `hook --part 4`. That writes a part-4 marker more than LOAD_SPREAD (120 s) after parts 1-3.
`load_complete` then fails, and the gate denies every tool.

A per-prompt change check is not proposed (YAGNI). It would also cover long sessions, but it costs Git calls on
every prompt and reports the session's own writes.

## Log

- 2026-12-09: recorded by MA-AGE session d8b728d9 from MA-OE's finding and the Owner's direction: design limit, not
  a runtime fault; record for future improvement; deployment of 1.4 not delayed.
- 2026-12-09: Owner approved option A (guidance in the white paper Resume cell); no resume hook now; runtime 1.4
  unchanged.
