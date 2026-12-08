# Session integration (Phases 3 and 4 pilot, AGE and WE workspaces)

Status: Phase 3 released (DEC-20261207-006); Phase 4 AGE part released (DEC-20261207-007; tests in §7). The WE part is
not covered here. One project settings file (`.claude/settings.json`) plus `tools/age_redis.py`. No CLAUDE.md is written
(a project CLAUDE.md is only read and copied, §2), no global or local settings, no new script.

## 1. Claude Code facts used (CLI 2.1.337)

| Fact | Label |
|---|---|
| SessionStart and UserPromptSubmit stdout is added to the model context; one hook output is limited to 10,000 characters | VERIFIED (documentation; measured: 7,270-char outputs arrive whole) |
| SessionStart `source` (startup, resume, clear, compact, fork) is filtered by the matcher; resume keeps the session id; `-p` runs hooks | VERIFIED |
| Hooks of one event run in parallel: parts arrive in any order (observed 3, 1, 2, 4) | VERIFIED |
| A running Claude process reads `.claude/settings.json` hooks for `UserPromptSubmit` on every prompt, but takes the `SessionStart` hooks only from the file as it was **when the process started**: a new conversation (`/clear`, new panel session) in a process started earlier fires no SessionStart | VERIFIED by experiment (§5) |
| `CLAUDE_ENV_FILE` exists only for SessionStart, so the session id is passed inline to the `role` command instead | VERIFIED |

## 2. What it does

- **SessionStart** (`startup|clear|compact`, not `resume`: the transcript keeps the earlier text): four hooks, each
  under 9,500 characters, headed `AGE CONTEXT part N/4 — framework, commit, SOURCE`.
  1 = L1+L2; 2 = L3; 3 = L4+L5; 4 = role line, `conventions`, role card, module record with dependencies (`--module`), task
  summary, `UNRELEASED` line, retrieval help.
  A key that does not fit is replaced by `run: get <key>`, never cut.
- **Role** (never inferred from the model): `AGE_ROLE` if set, else the role recorded for this session in
  `~/.local/state/sen05_age/sessions/<session_id>.json`, else part 4 says `ROLE NOT SET`: the AI asks the Owner once,
  then runs `AGE_SESSION_ID=<id> age_redis.py role <SA|MA|IE>` (the id is printed in the message), which records the role and prints the card. After resume or compaction the
  recorded role is restored and nobody asks again. Each session has its own file.
- **Task** (`AGE_TASK`): front matter, `## Handoff`, the module record from the working tree (left out when it is the
  session's `--module`, whose released record is injected instead), at most 4,000 characters, with the file path.
  `context --task` uses the same summary.
- **UserPromptSubmit fallback** `hook --part N --fallback` (N = 1–4, same text as SessionStart): on the first prompt of a
  session whose state does not show a SessionStart (`source` startup/resume/clear/compact), each part claims a marker file
  `<session_id>.partN` and prints once. Silent when SessionStart ran and on later prompts. Role and state work as above.
- **Phase 4 additions.** Part 4 always prints `conventions` (`roles/conventions.md`, all roles, also when no role is set).
  `--module <ID>` (also `context --module`) adds that module's record from `registry:modules` **as released** with its
  `dependencies`, and stores the module and one digest per record in the session state. Without `--module`: as before.
  Part 4 also keeps a copy of `$CLAUDE_PROJECT_DIR/CLAUDE.md` in the state directory.
- **UserPromptSubmit** `hook --update` (needs the state written by SessionStart or the fallback; otherwise silent): reads
  `version`; only if the commit differs from the one loaded does it read more. It then prints one `AGE UPDATE` message
  with the changed text of the keys that concern the session (L1–L5, `conventions` and its own card, within the limit)
  and lists other changed keys for `get`; the CLAUDE.md notice (below) is independent of it. Silent when nothing changed. A failing check is not silent (see Failures below).
- `get <key>…` prints only the keys asked for (digest-checked; falls back to `released` through git, labelled).
  `UNRELEASED` lists published files where the working tree differs from `released`; Redis never serves them.
- **Module records in `--update`:** when `registry:modules` changed, record digests are compared: ids are listed as
  modified, added or removed (a change of `dependencies` is a modification); the full new text is printed only for the
  session's module and the modules in its `dependencies`. Without a module in the session (no record digests kept), `registry:modules` is only named in the list of changed keys that were not injected; read it with `get`.
- **CLAUDE.md notice:** each prompt compares the project CLAUDE.md with the kept copy. If different: one
  `PROJECT CLAUDE.md CHANGED since your session loaded it` message with the unified diff (≤ 6,000 chars, files > 100 KB
  not diffed); longer: the headings added or removed and "re-read CLAUDE.md". The copy is then renewed. Errors: silent.
- **Failures:** every hook exits 0. The release check is silent on success; if it fails (Redis or tool error) the AI gets
  one `AGE WARNING` line (not repeated until a check succeeds), because it can no longer tell whether its knowledge is
  current. A start from files (Redis down) now keeps digests, so later updates still work.
- **Transition:** `conventions` is optional in an older `released`/Redis (the tool may be newer than the release):
  part 4 says `conventions: not in the released version loaded here`; `check` and `publish` still work.
- `AGE_REDIS_PORT` (default 6381) points the tool at a test instance; this is how candidates are tested before release.

## 3. Opening a session

- **VS Code panel:** open a session in the AGE workspace. No role is set; the AI asks. Answer "You are SA". If the
  window was opened before `.claude/settings.json` last changed, SessionStart may not fire; the fallback loads the same
  context on the first prompt. Reload the window (Developer: Reload Window) to get SessionStart again.
- **Terminal:** `C=$(ls -d ~/.vscode-server/extensions/anthropic.claude-code-*-linux-x64 | sort -V | tail -1)/resources/native-binary/claude`
  then `AGE_ROLE=SA "$C" --model opus -n SA` or `AGE_ROLE=IE AGE_TASK=<TASK-id> "$C" --model sonnet -n IE`.

**WE workspace** (`~/Desktop/wisdom_engine/.claude/settings.json`, written by the WE MA; merge with existing hooks): the
AGE file with the absolute tool path and `--module WE`. A WE session also keeps a copy of its CLAUDE.md per session in
the state directory. Size: 14,734 bytes at WE commit 9fbe52c (VERIFIED 2026-12-08); the 896 KB reported on 2026-12-07
(RISK-008) is a historical figure, not the current state.
```json
{"hooks": {
  "SessionStart": [{"matcher": "startup|clear|compact", "hooks": [
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 1", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 2", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 3", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 4 --module WE", "timeout": 20}
  ]}],
  "UserPromptSubmit": [{"hooks": [
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 1 --fallback", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 2 --fallback", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 3 --fallback", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --part 4 --module WE --fallback", "timeout": 20},
    {"type": "command", "command": "python3 -I \"/home/administrator/Desktop/sen05_age/tools/age_redis.py\" hook --update", "timeout": 5}
  ]}]
}}
```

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
- WE part of Phase 4 (hooks in the WE workspace, by the WE MA, with the template in §3); Codex through `AGENTS.md`; `PreToolUse` hook; per-role permissions.
