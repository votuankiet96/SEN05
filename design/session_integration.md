# Session integration: launch, hooks, common retrieval (Phase 3 design)

Status: **proposal (Phase 1)**. Nothing installed. No global settings, no existing `CLAUDE.md` is changed.

## 1. Facts this design relies on (OG8, 2026-12-07)

| Fact | Label |
|---|---|
| Claude Code 2.1.325 runs on OG8 (VS Code Remote binary under `~/.vscode-server`) | VERIFIED |
| Its `--help` lists `--model`, `--settings`, `-n/--name`, `--append-system-prompt[-file]`, `--add-dir`, `--permission-mode`, `--allowedTools`, `--disallowedTools`, `--setting-sources`, `--session-id` | VERIFIED (help text only) |
| The binary contains hook event names `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`, `SessionEnd` | VERIFIED (string presence only) |
| Hook payload fields and output format on 2.1.325 | UNKNOWN — test with synthetic hooks in Phase 3 |
| Whether the VS Code chat panel accepts per-session `--settings` | UNKNOWN — the terminal `claude` command is the reliable path |
| Auto-memory directory is derived from the working directory (`~/.claude/projects/-home-administrator-Desktop-wisdom-engine`) | VERIFIED for one directory; behaviour for git worktrees UNKNOWN |
| Codex runs on OG8; its hook/config capabilities | Presence VERIFIED; capabilities UNKNOWN |

## 2. Launch (one command per role instance)

Planned helper `tools/age_launch.py <instance>` prints (does not run) a command such as:

```bash
cd <planned_workdir> && AGE_INSTANCE=MA-WE AGE_ROLE=MA AGE_MODULE=WE AGE_TASK=<TASK-id> \
  claude --model opus -n MA-WE \
         --settings ~/Desktop/sen05_age/settings/MA-WE.json \
         --append-system-prompt-file ~/Desktop/sen05_age/roles/cards/MA.md
```

| Instance | Directory | Model | Effect of the directory |
|---|---|---|---|
| SA-OG8 | `~/Desktop/sen05_age` | opus | Clean memory; AGE repo context |
| MA-WE | `~/Desktop/wisdom_engine` | opus | Inherits WE CLAUDE.md and memory (needs Phase 4 migration first; RISK-008) |
| IE-WE | WE worktree per task | sonnet | Memory behaviour for worktrees to be tested |

The Owner starts sessions. No session starts another session (no autonomous dispatch).

## 3. Per-role settings (files under `settings/`, Phase 3; passed with `--settings`, never global)

- SA: deny Edit/Write outside `~/Desktop/sen05_age`; ask for every Bash command; deny `git push`, `systemctl`, `sudo`, `redis-cli` writes.
- MA: deny Edit/Write under module source paths; allow writes to `records/` of its module in the AGE repo.
- IE: allow Edit/Write only inside the task workspace; deny `ssh`, `systemctl`, `sudo`, `git push`, `git stash`, `git reset`, Redis write commands.
These are guardrails (shared account, RISK-001). Exact rule syntax is validated on 2.1.325 in Phase 3.

## 4. Hooks (scripts in `tools/hooks/`, Phase 3)

| Event | Action | Token cost |
|---|---|---|
| SessionStart | Identify host, directory, instance, role, task, model; run `age context`; inject: governance version + commit, role card summary, restrictions, the assigned task, concurrent sessions; register the session | Once per session, kept short |
| UserPromptSubmit | Compare `sen05:age:current` with the commit loaded at start; if different, inject a one-paragraph notice and the list of changed files; else inject nothing | Zero when unchanged |
| PreToolUse (Edit, Write, MultiEdit, NotebookEdit, mutating Bash) | Deny unless: governance current, task `in_progress` and assigned to this session, path inside the task scope | None |
| Stop | Remind to update the task log if edits happened without evidence | Small |
| SessionEnd | Mark session ended; prompt for a handoff when the task is unfinished | None |

Bash mutation detection is heuristic (command patterns); it can be bypassed and must be documented as such.

## 5. Common retrieval interface (tool-neutral)

`tools/age` (Python, stdlib + PyYAML, Redis optional): `age context`, `age status`, `age task show <id>`,
`age verify-approval <id>`, `age check`. It reads Redis when available and verified, otherwise the files of
this repository, and labels the output `runtime-verified` or `cached-files`. Claude hooks call it; Codex
sessions are told (via an `AGENTS.md` in the workspace, Phase 3) to run `age context` at start. Codex
integration is validated separately and must not assume Claude-identical hooks.

## 6. Unavailable or stale governance

Read-only analysis may continue on cached files, clearly labelled. Controlled mutations are blocked by the
PreToolUse hook until the version and authority are verified. Trading services never depend on AGE.

## 7. Synthetic validation (before any real WE task)

A throwaway git repository with fake tasks: start SA/MA/IE sessions, publish a new release mid-session,
attempt an out-of-scope edit, an edit without an approved task, a forged approval, a concurrent claim of the
same workspace, Redis down. Record what is blocked, what is only warned, and what is not covered.
