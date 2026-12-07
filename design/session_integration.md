# Session integration: launch and hooks (Phase 3 design)

Status: **design only; nothing is installed.** No global settings and no existing `CLAUDE.md` is changed.

## 1. Facts this design relies on (OG8, 2026-12-07)

| Fact | Label |
|---|---|
| Claude Code runs on OG8 as the VS Code Remote extension binary under `~/.vscode-server` | VERIFIED |
| Claude Code auto-updates: 2.1.325 (Phase 1 notes) → 2.1.337 (process list, 2026-12-07); recheck hook behaviour before hook work | VERIFIED |
| `--help` lists `--model`, `--settings`, `-n/--name`, `--append-system-prompt[-file]`, `--add-dir`, `--permission-mode`, `--setting-sources` (2.1.325) | VERIFIED (help text only) |
| The binary contains the hook event names `SessionStart` and `UserPromptSubmit` (2.1.325) | VERIFIED (string presence only) |
| Hook payload fields and output format | UNKNOWN: test with synthetic hooks |
| Whether the VS Code chat panel accepts per-session `--settings` | UNKNOWN: the terminal `claude` command is the reliable path |
| Codex runs on OG8; its hook capabilities | Presence VERIFIED; capabilities UNKNOWN |

## 2. Launch (one command per role)

The Owner starts every session; no session starts another. The role is passed in the environment; one shared
hook file is passed with `--settings` (never a global setting).

```bash
# SA
cd ~/Desktop/sen05_age && AGE_ROLE=SA claude --model opus -n SA --settings <hooks.json>
# MA (module WE)
cd ~/Desktop/wisdom_engine && AGE_ROLE=MA AGE_TASK=<TASK-id> claude --model opus -n MA-WE --settings <hooks.json>
# IE (module WE, in the task workspace)
cd <task workspace> && AGE_ROLE=IE AGE_TASK=<TASK-id> claude --model sonnet -n IE-WE --settings <hooks.json>
```

`<hooks.json>` is created in Phase 3. MA-WE inherits the WE `CLAUDE.md` and memory (RISK-008).

## 3. Hooks

| Event | Action |
|---|---|
| SessionStart | Run `tools/age_redis.py context --role <ROLE> [--task <TASK-id>]` and inject its output (mandatory context, see `redis_6381.md`) |
| UserPromptSubmit | If the commit in `sen05:age:version` differs from the commit at session start, report it and list the changed keys; otherwise inject nothing |

If Redis is unavailable the context comes from files, labelled. Trading services never depend on AGE.

## Later (not built; each needs evidence of need)

- `PreToolUse` hook that blocks edits outside the task scope.
- Per-role settings (permissions) files.
- Codex integration through `AGENTS.md`.
