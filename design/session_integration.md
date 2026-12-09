# Session integration (Claude Code)

Status: v1.4 candidate (TASK-20261208-004), not released and not installed. `tools/age.py` plus user-level Claude Code
hooks; no CLAUDE.md and no project settings are written. Test evidence is in the task record.

## 1. Claude Code facts used

| Fact | Label |
|---|---|
| SessionStart and UserPromptSubmit stdout is added to the model context; one hook output is limited to 10,000 characters | VERIFIED (2.1.337: documentation and measurement) |
| Hooks of one event run in parallel; `resume` keeps the session id; `/clear` starts a new one | VERIFIED (2.1.337) |
| A running process takes SessionStart hooks only from the settings as they were when it started; UserPromptSubmit is re-read | VERIFIED (2.1.337) |
| PreToolUse with exit 2 blocks the tool; a crash, a missing interpreter or a hook timeout would let it run, hence an outer time limit and `\|\| exit 2` | VERIFIED (2.1.339, Linux) |
| On Windows hooks run in Git Bash (CLI binary and VS Code extension), a hook over its timeout lets the tool run, and both a `Bash` and a `PowerShell` tool exist | VERIFIED (2.1.339, W0 on BO20 run by the Owner, TASK-20261208-004) |

## 2. Release and install

- `build --commit` packs a whitelist from one commit with `MANIFEST.json` (source path and SHA-256 of every file).
  The Owner approves `source_commit`, manifest digest and zip SHA-256.
- `install` checks the three values and that it runs the zip's own `age.py`, then copies into
  `<base>/current` (the earlier one becomes `<base>/previous`), merges the hooks into the user settings with a backup and
  records everything in `<base>/install.json`. `<base>`: `~/.local/share/sen05_age`, `%LOCALAPPDATA%\sen05_age`.
- State of sessions is in `<base>/state`; files untouched for 30 days are pruned at SessionStart. `state/roles.jsonl`
  keeps one line per confirmed role and is never pruned.

## 3. What a session gets

- **Source.** Only `<base>/current`, checked against the manifest digest of the install record. On any failure a part
  prints `AGE GOVERNANCE NOT LOADED: <reason>` and exits 0; the gate then denies.
- **Parts** (SessionStart `startup|clear|compact`, with a once-per-session UserPromptSubmit fallback): 1 = L1+L2,
  2 = L3, 3 = L4+L5, 4 = role line, measured facts, conventions, role card, `## Now` of `catchup.md` in the main
  checkout, module record, retrieval help; in the AGE repository also how it differs from the installed release.
- **Load markers.** A load counts only when the four parts succeeded from the installed release, with L1-L5,
  conventions and the card in full, at most 120 s apart. A newer installed release gives `AGE UPDATE` on the next prompt.
- **Role.** A prompt that is exactly `ROLE: SA|MA|IE` records a designation (refused under a nested Claude process or
  when a role is confirmed) and prints the command `"<python>" -I "<base>/current/age.py" role <R> <session_id>`.
- **Gate** (PreToolUse, all tools, including subagents): installed release verifiable, load complete and current; then a
  confirmed role, or the exact role command in the `Bash` tool. Denied in all of: no role, interpreter not starting,
  crash, hang (watchdog inside Python; outside it `timeout` on Linux and the `timeout.exe` of Git for Windows on
  Windows). Windows needs Git for Windows at its default path.

## Limits

- Application guardrail under one shared account (RISK-001): whoever can write the account's files can change hooks,
  state or the installed release; the nested-process refusal can be bypassed with `setsid` or a double fork.
- `disableAllHooks` in any settings layer switches the hooks off; a session whose hooks never run is not gated.
- In a process started before the install, `/compact` is not followed by a reload (no SessionStart).
