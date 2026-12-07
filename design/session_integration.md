# Session integration (Phase 3 pilot, AGE workspace)

Status: **pilot built and tested, awaiting Owner acceptance.** One project settings file (`.claude/settings.json`)
plus `tools/age_redis.py`. No CLAUDE.md, no global or local settings, no new script.

## 1. Claude Code facts used (CLI 2.1.337)

| Fact | Label |
|---|---|
| SessionStart and UserPromptSubmit stdout is added to the model context; one hook output is limited to 10,000 characters | VERIFIED (documentation; measured: 7,270-char outputs arrive whole) |
| SessionStart `source` (startup, resume, clear, compact, fork) is filtered by the matcher; resume keeps the session id; `-p` runs hooks | VERIFIED |
| Hooks of one event run in parallel: parts arrive in any order (observed 3, 1, 2, 4) | VERIFIED |
| `CLAUDE_ENV_FILE` in a SessionStart hook exports `AGE_SESSION_ID` to later Bash commands | VERIFIED in the CLI; the VS Code panel is UNKNOWN until the Owner's test |

## 2. What it does

- **SessionStart** (`startup|clear|compact`, not `resume`: the transcript keeps the earlier text): four hooks, each
  under 9,500 characters, headed `AGE CONTEXT part N/4 — framework, commit, SOURCE`.
  1 = L1+L2; 2 = L3; 3 = L4+L5; 4 = role card, task summary, `UNRELEASED` line, retrieval help.
  A key that does not fit is replaced by `run: get <key>`, never cut.
- **Role** (never inferred from the model): `AGE_ROLE` if set, else the role recorded for this session in
  `~/.local/state/sen05_age/sessions/<session_id>.json`, else part 4 says `ROLE NOT SET`: the AI asks the Owner once,
  then runs `age_redis.py role <SA|MA|IE>`, which records the role and prints the card. After resume or compaction the
  recorded role is restored and nobody asks again. Each session has its own file.
- **Task** (`AGE_TASK`): front matter, `## Handoff`, module record, at most 4,000 characters, with the file path.
  `context --task` uses the same summary.
- **UserPromptSubmit** `hook --update`: reads only `version`. If the commit differs from the one loaded, it prints one
  `AGE UPDATE` message with the changed text of the keys that concern the session (L1–L5 and its own card, within the
  limit) and lists other changed keys for `get`. Silent when nothing changed or on any error.
- `get <key>…` prints only the keys asked for (digest-checked; falls back to `released` through git, labelled).
  `UNRELEASED` lists published files where the working tree differs from `released`; Redis never serves them.

## 3. Opening a session

- **VS Code panel:** open a session in the AGE workspace. No role is set; the AI asks. Answer "You are SA".
- **Terminal:** `C=$(ls -d ~/.vscode-server/extensions/anthropic.claude-code-*-linux-x64 | sort -V | tail -1)/resources/native-binary/claude`
  then `AGE_ROLE=SA "$C" --model opus -n SA` or `AGE_ROLE=IE AGE_TASK=<TASK-id> "$C" --model sonnet -n IE`.

## 4. Test results (2026-12-07, all CLI sessions; transcripts compared byte for byte with `released`)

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

## 5. Known limits
- Parts are read separately: a publish during startup could mix commits. The header of each part shows it (none seen).
- `/clear` may start a new session id; then a panel session must be told its role again (UNKNOWN, not tested).
- A task's Handoff can be stale (the AI noticed once); the role is guidance, not enforcement (RISK-001).

## Later (each needs evidence of need)
- WE integration (Phase 4); Codex through `AGENTS.md`; `PreToolUse` hook; per-role permissions.
