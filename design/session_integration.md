# Session integration (Claude Code)

Status: v1.3 candidate (TASK-20261208-003), not released and not installed. Sections 4-7 of the earlier pilot are test
history of the v1.2 tool. Linux only. `tools/age_redis.py` plus Claude Code hooks; no CLAUDE.md is written.

## 1. Claude Code facts used

| Fact | Label |
|---|---|
| SessionStart and UserPromptSubmit stdout is added to the model context; one hook output is limited to 10,000 characters | VERIFIED (2.1.337: documentation and measurement) |
| Hooks of one event run in parallel; `resume` keeps the session id; `/clear` starts a new one | VERIFIED (2.1.337) |
| A running process takes SessionStart hooks only from the settings as they were when it started; UserPromptSubmit is re-read | VERIFIED (2.1.337) |
| PreToolUse with exit 2 blocks the tool; a crash, a missing interpreter or a timeout would let it run, hence `timeout 10 ... \|\| exit 2` | VERIFIED (2.1.339) |

## 2. What it does

- **Source.** Everything is read with `git show` from `refs/heads/released` of the AGE repository. No Redis, no network.
  On any failure a part prints `AGE GOVERNANCE NOT LOADED: <reason>` and exits 0; the gate then denies.
- **Parts** (SessionStart `startup|clear|compact`, with a once-per-session UserPromptSubmit fallback): 1 = L1+L2,
  2 = L3, 3 = L4+L5, 4 = role line, measured facts (hostname, VM, AGE PRIMARY, workspace, module, branch, HEAD, changed
  files, role), conventions, role card, `## Now` of `catchup.md` in the main checkout, module record, retrieval help.
- **Load markers.** A load counts only when the four parts succeeded from one commit equal to `released`, with L1-L5,
  conventions and the card in full, at most 120 s apart. `--update` renews them only if every changed mandatory text
  fits in its message; otherwise it says to `/compact` or open a new session.
- **Role.** `--update` records a designation when the whole prompt is `ROLE: SA|MA|IE` (refused under a nested Claude
  process, or when a role is already confirmed) and prints the command. `role <R>` succeeds only with that designation
  and a complete current load. A state without designation evidence counts as no role.
- **Gate** (PreToolUse, all tools, including subagents): released readable, state readable, load complete and current;
  then a confirmed role, or the exact role command. Everything else is denied.
- **Workspace and module** come from `workspace:` in `registry/modules.yaml`, matched with the folder name of the main
  checkout (`--module` of a project hook overrides). Unregistered: `WORKSPACE UNKNOWN`.
- **Global and project hooks.** `install` writes the hooks with `--global`. A call without `--global` (project settings
  of AGE or WE) does nothing when the user settings hold the `--global` gate.
- `AGE_TASK` adds a task summary to part 4. The CLAUDE.md change notice works as before.

## 3. Install and open a session

See `README.md`. The AGE project settings (`.claude/settings.json`) work without `install`, in this folder only.

## Limits

- Application guardrail under one shared Linux account (RISK-001): state files and settings can be edited by a session
  that has a role; the nested-process refusal can be bypassed with `setsid` or a double fork.
- A session whose hooks never run is not gated.
- `age_remote.py` cannot confirm a role (no designation reaches a remote session).

# History: pilot tests of the v1.2 tool

## 4. Test results, Phase 3 (2026-12-07, all CLI sessions; transcripts compared byte for byte with `released`)

| # | Test | Result |
|---|---|---|
| T1 | Hook parts 1–4 alone | exit 0; 6,942 / 7,099 / 7,270 / 7,047 chars; L1–L5 byte-exact; task Plan absent |
| T2 | New SA session | correct role, D2 pilot rule, C01–C08, Level 2 order, `released` commit, `get` command; Redis host had to be inferred, so a line was added |
| T3 | New IE session with task | role, no approval power, task state and Handoff correct; 4 parts, 28,152 chars, one commit |
| T4 | Panel flow simulated in the CLI | asked for the role; after "You are SA" ran only `role SA`; recorded |
| T5 | `/compact` | 4 parts reloaded (`SessionStart:compact`); role answered without asking |
| T6 | Resume without `AGE_ROLE` | same session id, role kept, no second load of part 1 |
| T7 | Update | one message, 0.16 s, changed own-card text injected, others listed; next prompt silent |
| T8 | Redis stopped | `SOURCE files`; same 28,232 chars, byte-exact |
| T9 | Working tree edited in a clone | `UNRELEASED` lists the file; real repo: none |
| T10 | No interference | global settings hash, WE (61), 6379/6380 MainPID, 6381 listener unchanged; no CLAUDE.md |
| T11 | Process started without the settings file, file created, `/clear`, new prompts | SessionStart did not fire, the fallback loaded 4 parts once (6,942 / 7,099 / 7,270 / 1,179 chars), one commit, L1–L5 byte-exact in the model request, role asked, not repeated on later prompts |
| T12 | Same, then `AGE_SESSION_ID=<id> role IE`; normal process | role recorded; fallback prints nothing a second time; with the file present at start only SessionStart fires |

## 5. Failure found in the Owner's VS Code test, and fix
Panel session 35262cae had no SessionStart output and no AGE text in the model request; only UserPromptSubmit ran. The
panel's process (started 13:11) was older than `.claude/settings.json` (13:27). Reproduced in the CLI with the extension's
flags: file present at start, `startup` and `clear` fire; file created later, only UserPromptSubmit fires. Fix: the
fallback above. Known remaining gap: in such a process `/compact` is not followed by a reload (no SessionStart).

## 6. Known limits
- A hook warning needs the hook to run: a session whose hooks never ran (no settings file, process older than the file and
  fallback not configured) gets none. `/compact` in a stale process is not followed by a reload.
- Parts are read separately: a publish during startup could mix commits. The header of each part shows it (none seen); the Owner accepted this risk for the pilot (DEC-20261207-006).
- `/clear` starts a new session id (observed): the new session must be told its role again.
- A task's Handoff can be stale (the AI noticed once); the role is guidance, not enforcement (RISK-001).

## 7. Phase 4, AGE part: tests (2026-12-07; candidate = clone with its own `released` and a throwaway Redis on port 6391; production Redis and `released` untouched)

| # | Test | Result |
|---|---|---|
| T1 | Parts 1–4, `--module WE`, with and without `AGE_TASK` | exit 0; 6,942 / 7,099 / 7,270 chars and part 4 6,777 (no task) / 6,865 characters (a task summary does not fit beside the WE record and card: it is replaced by `read records/tasks/…`, as designed), all < 9,500; part 4 has conventions, the WE record with notes and `DEPENDENCIES of WE: [DF, BO, OG8-6379]`, card, task |
| T2 | Old digest of DE, session module DES (depends on DE) | full DE record printed; next prompt silent. Old digest of OE: id only. Real flow, v2 published to the test Redis: DES `dependencies` changed → DES record in full, new ZZ listed as added; v3: ZZ listed as removed. A session without module: only the key name `registry:modules` in the not-injected list, no module ids |
| T2b | Redis down at start; down on a prompt; back; down again | files start keeps 12 digests; one `AGE WARNING`, silent while down, flag cleared on recovery, warns again on the next outage; no state or garbage input: silent, exit 0 |
| T3 | CLAUDE.md ALPHA → BETA → line removed, `-p` and `--resume` | answers ALPHA / BETA / "removed"; transcript has two `CHANGED` notices with the diff. **Finding 1:** under the scratchpad (`/tmp/…`) Claude Code does not load CLAUDE.md natively (first attempt answered with no ALPHA), so the test ran in `~/.cache/age_p4_t3`. **Finding 2:** `--resume` re-reads CLAUDE.md itself, so this test does not prove the hook is needed |
| T3d | One live process (stream-json, like the panel), CLAUDE.md edited between prompts | with the hook: ALPHA, BETA, "line removed"; control without hook: ALPHA, ALPHA, "line still there". The notice is what updates a running session |
| T4 | New session in the candidate AGE workspace | 4 parts, one commit, byte-exact L1–L5 and conventions in the model request, AGE record with `dependencies: none`; `check` = 0 on the candidate |
| T5 | No interference | global settings SHA-256 unchanged (`0d09cce7…a9e6`); no CLAUDE.md of mine written (WE CLAUDE.md mtime 17:01 is later than my baseline, content equals its commit, `git status` of WE unchanged: HEAD 9fbe52c, 59 lines, same hash: another session touched it); `redis-server` and `redis6380` units not restarted (since 2026-12-04); 6381 listens on 127.0.0.1 only |

## Later (each needs evidence of need)
- Codex through `AGENTS.md`; per-role permissions; multi-VM synchronization.
