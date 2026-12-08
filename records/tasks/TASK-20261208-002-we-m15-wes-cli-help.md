---
id: TASK-20261208-002
type: task
title: "WE M15: correct the CLI help of wes_module/main.py (DES output db, config file, DFS --config default)"
module: WE
class: D1
status: approved
owner_role: MA
assignee: {role: IE, instance: null, session: null}
approval: DEC-20261208-004
workspace:
  path: /home/administrator/Desktop/wisdom_engine_worktrees/TASK-20261208-002
  branch: p5/TASK-20261208-002-m15
  base_revision: abf111ad08ba19bb65b9febfe006e43321f75dbd
scope:
  allowed:
    - "Edit, in core_engine/src/wes_module/main.py, only these string literals: the description of the
      ArgumentParser in parse_args() (line 64), the help of --runner, --publisher, --load-config (lines 67-69),
      and the help of --config in _parser() (line 100)"
    - "Read any file of the WE repository; read the two real configs only with yaml.safe_load by key name"
    - "Run in the workspace: ruff check --no-cache on the edited file; pytest on core_engine/tests/test_cli.py and
      core_engine/tests/test_wes_architecture.py; pytest --collect-only on core_engine/tests; print the help by
      calling parse_args(['--help']) and _parser().parse_args(['plan', '--help']) in Python (not main())"
    - "Commit in the task branch with git commit --only core_engine/src/wes_module/main.py"
    - "Fill Evidence, Handoff and Log of this task file; set status in_progress and review"
  forbidden:
    - "Any change to option names, defaults, roles, code paths or identifiers; any other string of main.py
      (including line 101); any other file"
    - "The other 'de_config.yaml' / 'db0 của DE' texts in wes_module (configuration.py, data_engine.py, ...): they are
      DE-copy text (DES keeps DE names; RISK-016). List them in Evidence only, do not edit"
    - "Edits in the main checkout ~/Desktop/wisdom_engine; merge into og_program (the MA integrates after review)"
    - "git stash, git reset, git add -A/., git rm --cached, git checkout -- <path>, git push, git config changes"
    - "Running the whole test suite; running main() or python -m ...wes_module.main; starting DES/DFS; writing Redis;
      SSH to other hosts"
    - "Hard-coding db numbers in the new text (they come from config); printing or storing secret values"
acceptance_criteria:
  - "The diff against base_revision touches only core_engine/src/wes_module/main.py, only the five string literals named
    in scope"
  - "AST of the module equals the base AST once those five string constants are normalised (no code change)"
  - "The new text is true for the current code: DES output goes to the db of des.redis.output and the config store of
    des.redis.store (not db0 of DE); the config source is the des block of wes_config.yaml; --load-config loads that
    block; the DFS --config default is configuration.CONFIG_PATH (core_engine/src/wes_module/wes_config.yaml,
    configuration.py:93 and 1609-1611). Each claim cited with file:line in Evidence (VERIFIED)"
  - "Printed help (via the parsers, not main()) shows the new text; option names and defaults unchanged"
  - "ruff check --no-cache on the file: same statistics as at base (1 SIM115)"
  - "pytest test_cli.py and test_wes_architecture.py pass (same counts as at base); collect-only 1917 tests"
  - "One commit on branch p5/TASK-20261208-002-m15, author naming the IE role; no push; main checkout untouched"
created: "2026-12-08"
updated: "2026-12-08"
related: [RISK-007, RISK-016]
---

## Plan

Nguồn: mâu thuẫn M15 trong `~/Desktop/wisdom_engine/docs/history/phase4_verification_2026-12-07.md` (dòng 139).

Sự thật MA đã kiểm (2026-12-08, VERIFIED):
- `main.py:64` (description) và `:67-69` (help `--runner`, `--publisher`, `--load-config`) ghi "db0 của DE",
  "de_config.yaml"; `:100` ghi mặc định `dfs/config.yaml`. Blob base `c158cc4b…`.
- Đầu ra DES và kho config DES lấy từ `des.redis.output` và `des.redis.store` của `wes_config.yaml` (hiện db 12).
- `_main_dfs` gọi `load_config(args.config)`; `load_config` dùng `CONFIG_PATH` khi không truyền đường dẫn
  (`configuration.py:1609-1611`); `CONFIG_PATH` là `wes_config.yaml` cạnh `configuration.py` (`configuration.py:93`).
- Chuỗi "de_config.yaml" và "db0 của DE" còn ở nhiều chỗ khác của `wes_module`: đó là văn bản chép từ DE. Sửa chúng
  làm DES lệch thêm khỏi DE (RISK-016) và vượt định nghĩa M15, nên nằm ngoài phạm vi.
- `main()` chọn nhánh DFS khi tham số đầu là `plan|run|status|stop|clean`, nhánh DE còn lại; in help qua
  `parse_args` / `_parser()` không chạy tác vụ nào.

Các bước của IE:
1. Bốn bước kiểm trước khi sửa (`design/approval_and_tasks.md` mục 4) trong workspace.
2. Sửa năm chuỗi trong phạm vi để mô tả đúng DES/DFS hiện hành; giữ nguyên tên tuỳ chọn và vai trò. Không ghi số db.
3. Kiểm theo tiêu chí; ghi bằng chứng vào Evidence, kèm danh sách các chỗ "de_config.yaml"/"db0 của DE" ngoài phạm vi;
   commit `--only`; chuyển `review`.

Tích hợp (MA, sau review): hai nhánh M14 và M15 cùng gốc `abf111a` và sửa hai file khác nhau. Nhánh vào sau được
MA rebase lên `og_program` trong worktree của nó, rồi `git merge --ff-only` từ checkout chính.

## Evidence

## Open questions and blockers

## Handoff

## Log

- 2026-12-08: created (proposed) by MA-WE (Opus 5.5), session a4415442-ce36-4694-a823-d444834819ba.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-004 (P1, subject = AGE commit 0e6a4f8 with this task as proposed).
- 2026-12-08: workspace ready (MA-WE): worktree at the path above, branch created from abf111a; status clean, 117 files,
  no real config; core_engine imports resolve to the worktree; pytest --collect-only 1917 tests; main checkout status
  and its 32 staged we_core/ entries unchanged. Python: ~/Desktop/wisdom_engine/.venv/bin/python (no .venv in the
  worktree). Waiting for an IE session.
