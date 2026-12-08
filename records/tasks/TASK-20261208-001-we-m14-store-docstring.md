---
id: TASK-20261208-001
type: task
title: "WE M14: correct the config-store docstring of we_module/redis_connector.py (WE and DES do not share one store)"
module: WE
class: D1
status: approved
owner_role: MA
assignee: {role: IE, instance: null, session: null}
approval: DEC-20261208-003
workspace:
  path: /home/administrator/Desktop/wisdom_engine_worktrees/TASK-20261208-001
  branch: p5/TASK-20261208-001-m14
  base_revision: abf111ad08ba19bb65b9febfe006e43321f75dbd
scope:
  allowed:
    - "Edit the module docstring of core_engine/src/we_module/redis_connector.py, only the sentence(s) of the
      write_config / read_config / config_version bullet that describe the shared store and the DES file path
      (currently lines 15-16)"
    - "Read any file of the WE repository; read the two real configs only with yaml.safe_load by key name"
    - "Run in the workspace: ruff check --no-cache on the edited file; pytest on core_engine/tests/test_redis_connector.py
      and core_engine/tests/test_architecture.py; pytest --collect-only on core_engine/tests"
    - "Commit in the task branch with git commit --only core_engine/src/we_module/redis_connector.py"
    - "Fill Evidence, Handoff and Log of this task file; set status in_progress and review"
  forbidden:
    - "Any change to code, identifiers, other docstrings or comments, other files, tests, configs"
    - "Edits in the main checkout ~/Desktop/wisdom_engine; merge into og_program (the MA integrates after review)"
    - "git stash, git reset, git add -A/., git rm --cached, git checkout -- <path>, git push, git config changes"
    - "Running the whole test suite; running any CLI main(); restarting services; writing Redis; SSH to other hosts"
    - "Hard-coding db numbers in the new text (they come from config); printing or storing secret values"
acceptance_criteria:
  - "The diff against base_revision touches only core_engine/src/we_module/redis_connector.py, inside the module docstring"
  - "AST of the module equals the base AST once the module docstring is removed (no code change)"
  - "The new text is true for the current code and configs: WE keeps its versioned config in the store named by
    redis.store of we_config.yaml, DES in des.redis.store of wes_config.yaml; same layout (LIST key_prefix + HASH
    key_prefix:version, field config), separate stores; the DES file is core_engine/src/wes_module/redis_connector.py.
    Each claim cited with file:line in Evidence (VERIFIED)"
  - "No reference left in the edited sentence to des_module/ or to a shared store"
  - "ruff check --no-cache on the file: no findings (base: none)"
  - "pytest test_redis_connector.py and test_architecture.py pass (same counts as at base); collect-only 1917 tests"
  - "One commit on branch p5/TASK-20261208-001-m14, author naming the IE role; no push; main checkout untouched"
created: "2026-12-08"
updated: "2026-12-08"
related: [RISK-007, RISK-016]
---

## Plan

Nguồn: mâu thuẫn M14 trong `~/Desktop/wisdom_engine/docs/history/phase4_verification_2026-12-07.md` (dòng 138).

Sự thật MA đã kiểm (2026-12-08, VERIFIED):
- Docstring hiện tại (`redis_connector.py:15-16`, blob base `8dd48b82…`) ghi: cùng khuôn với DES
  (`des_module/src/redis_connector.py`) "nên WE và DES dùng chung MỘT kho".
- Theo config thật: kho WE ở `redis.store` của `we_config.yaml` (db 10), kho DES ở `des.redis.store` của
  `wes_config.yaml` (db 12). Hai kho riêng. `des_module/` không còn tồn tại; DES nằm ở `core_engine/src/wes_module/`.
- Test `test_redis_connector.py` là hermetic (`MemoryRedis`), không cần Redis thật.

Các bước của IE:
1. Bốn bước kiểm trước khi sửa (`design/approval_and_tasks.md` mục 4) trong workspace.
2. Sửa đúng câu trong gạch đầu dòng `write_config` / `read_config` / `config_version`: giữ ý "cùng khuôn", sửa thành
   hai kho riêng, mỗi config tự chỉ kho của mình, và trỏ đúng file DES. Không ghi số db.
3. Kiểm theo tiêu chí; ghi bằng chứng (lệnh và kết quả) vào Evidence; commit `--only`; chuyển `review`.

Tích hợp (MA, sau review): từ checkout chính `git merge --ff-only p5/TASK-20261208-001-m14` (đường này đã diễn tập
khi lập baseline 444897a: index 32 mục `we_core/` không đổi).

## Evidence

## Open questions and blockers

## Handoff

## Log

- 2026-12-08: created (proposed) by MA-WE (Opus 5.5), session a4415442-ce36-4694-a823-d444834819ba.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-003 (P1, subject = AGE commit 0e6a4f8 with this task as proposed).
- 2026-12-08: workspace ready (MA-WE): worktree at the path above, branch created from abf111a; status clean, 117 files,
  no real config; core_engine imports resolve to the worktree; pytest --collect-only 1917 tests; main checkout status
  and its 32 staged we_core/ entries unchanged. Python: ~/Desktop/wisdom_engine/.venv/bin/python (no .venv in the
  worktree). Waiting for an IE session.
