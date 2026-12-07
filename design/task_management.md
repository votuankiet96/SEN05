# Task management

Status: **proposal (Phase 1)**. Implements Level 5 "Work coordination" and "Concurrency and handoff".

## 1. Lifecycle

```
proposed ──(approval DEC at the task's class)──► approved ──(IE claims workspace)──► in_progress
in_progress ──► review ──(MA review passes; Owner for D3)──► done
in_progress / review ──► blocked (reason recorded)   any state ──► cancelled (reason recorded)
review ──(findings)──► in_progress
```

| Transition | Who | Precondition |
|---|---|---|
| create (`proposed`) | MA, SA or Owner | Classified D1/D2/D3; scope and acceptance criteria written |
| → `approved` | Approver allowed for the class | Decision record bound to the task file revision |
| → `in_progress` | Assigned IE | Governance version current; workspace exists and is unclaimed |
| → `review` | IE | Evidence recorded; nothing outside scope changed |
| → `done` | MA (Owner for D3) | Independent review against acceptance criteria |
| → `blocked` | IE or MA | Reason and needed decision recorded |

The task file in `records/tasks/` is authoritative. Redis (Phase 2) may mirror status for fast checks.

## 2. Ownership and workspaces

- One task per workspace, one workspace per task. The workspace is written in the task (`path`, `branch`,
  `base_revision`).
- For WE, the intended workspace is a git worktree per task (e.g. `~/Desktop/wisdom_engine_wt/<task-id>`,
  branch `age/<task-id>`). This requires a reviewed baseline commit of the current WE tree (Phase 4, Owner
  decision; RISK-007). Until then, AGE pilot tasks must not edit the WE repository.
- Claiming: the IE writes its instance and session id into the task; in Phase 2 it also takes a lock key
  with a TTL (see `publication_and_bootstrap.md`). The file claim is the record; the lock is a fast guard.

## 3. Concurrency check before editing

1. Task is `approved`/`in_progress` and assigned to this session.
2. No other task claims the same workspace or overlapping allowed paths.
3. No other process works in the workspace (check `/proc/<pid>/cwd` of Claude, Codex and shells).
4. `git status` of the workspace contains only this task's own changes.
Any failure → stop, report, do not "fix" another session's state.

## 4. Evidence and review

- IE records commands, results, measurements, failures and unverified items with evidence labels.
- MA reviews the diff and the evidence independently (reruns key checks), not only the IE summary.
- D2/D3 tasks add SA review (cross-module impact) and Owner approval as their class requires.

## 5. Handoff

Unfinished work ends with a handoff record (`records/handoffs/`): state, uncommitted files, next steps,
governance commit read at session start. A new session starts by reading the open handoff for its task.

## 6. Limits

- Shared Linux account: claims and locks prevent accidents between cooperating sessions; they do not stop a
  session that ignores them (RISK-001).
- Codex sessions must use the same records through plain files or the common CLI (RISK-010).
