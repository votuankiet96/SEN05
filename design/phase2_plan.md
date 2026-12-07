# Phase 2 plan — Central Redis (proposal)

Status: **proposal; requires separate Owner authorization (D3: new infrastructure on OG8).**
v1.1 Phase 2: "deploy isolated OG8 Redis 6381 locally, with access control, bounded resource use, versioned
publication and bootstrap. Test recovery. Do not alter 6379/6380 or expose 6381 to other hosts yet."

## Preconditions (decisions needed before starting)

1. Owner (and AI Architect) review of the Phase 1 repository at a named commit; corrections applied.
2. Unit type: A (system, needs Owner sudo) or B (user unit) — `redis_6381.md` §2.
3. Key layout: accept the per-release prefix + `current` pointer (`publication_and_bootstrap.md` §2) or keep
   the flat v1.1 candidate keys.
4. Who may publish, and with which credential (Owner only, or SA with a decision record).
5. AOF off (disposable instance) or on.

## Steps (each verified before the next)

| # | Step | Verification |
|---|---|---|
| 1 | Recheck: 6381 free, resources, 6379/6380 `run_id` and keyspace snapshot | Saved snapshot |
| 2 | Generate passwords and ACL file outside the repo (mode 600; never printed) | `ACL DRYRUN` for each user and command class |
| 3 | Install config and unit (option chosen), start, bind loopback only | `ss` shows 127.0.0.1:6381 only; remote connect refused |
| 4 | Add `tools/age_publish.py`, `tools/age_bootstrap.py`, `tools/age` (read path only) with tests | Unit tests; negative tests (tampered doc, partial release, wrong user) |
| 5 | Publish the reviewed Phase 1 commit | Read-back manifest digest = git digest |
| 6 | Restart and flush tests | Same release restored; readers never see a mixed release |
| 7 | Redis-down test | Tools fall back to files with `cached-files` label |
| 8 | Check 6379/6380 unchanged; WE untouched | Same `run_id`; WE `git status` unchanged; no new process in WE |
| 9 | Report with evidence; stop for review | Phase 2 report |

## Not in Phase 2

Hooks and settings (Phase 3), WE migration and worktrees (Phase 4), role sessions (Phase 5), any network
exposure or cross-VM access (Phase 6 + separate security design), any change to 6379/6380, production.

## Rollback

Option B: `systemctl --user disable --now age-redis`, delete the user config/state directories and the unit
file. Option A: Owner removes the system unit, config and data directory. The AGE git repository is unaffected.

## Open questions carried from Phase 1

- Whether needrestart restarts user units (test before relying on option B).
- Hook payload format and VS Code panel support for `--settings` (Phase 3).
- Auto-memory behaviour for git worktrees (Phase 3/4).
- Codex capabilities on OG8 (Phase 3).
- Owner signing key location and pinning (later D3).
- Lightweight-mode thresholds (Owner).
