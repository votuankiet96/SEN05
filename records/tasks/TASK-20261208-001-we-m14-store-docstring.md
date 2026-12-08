---
id: TASK-20261208-001
type: task
title: "WE M14: correct the config-store docstring of we_module/redis_connector.py (WE and DES do not share one store)"
module: WE
class: D1
status: done
owner_role: MA
assignee: {role: IE, instance: IE-1, session: eadf4176-065a-4fa7-aeb4-1078e4381cea}
approval: DEC-20261208-005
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
    - "Integration stage, only the IE-3 session named in Handoff (see Plan): in the task worktree, git rebase onto
      og_program when the designated commit cannot fast-forward, git rebase --abort if it stops, git patch-id --stable
      of the reviewed and the rebased commit, the pytest and collect-only commands above on a rebased commit; in the
      main checkout ~/Desktop/wisdom_engine, read-only git status/diff/log/ls-files and one git merge --ff-only of
      that commit into og_program; fill Evidence and Log of this task file"
  forbidden:
    - "Any change to code, identifiers, other docstrings or comments, other files, tests, configs"
    - "Edits in the main checkout ~/Desktop/wisdom_engine other than the one git merge --ff-only of the integration stage"
    - "Integration (rebase for integration, merge into og_program) before the Log has `MA review PASS, commit <hash>`
      and the Handoff names the IE-3 session id and that commit; by any other session; of any other commit, or of a
      rebase whose git patch-id --stable differs from the reviewed commit; a merge that is not a fast-forward"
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
  - "Integration (IE-3): og_program moves by fast-forward only, by exactly one commit, from the tip recorded before the
    merge; that commit is the designated commit, or its rebase onto og_program with the same git patch-id --stable
    (both ids in Evidence); after a rebase, pytest test_redis_connector.py and test_architecture.py and collect-only give the same counts
    on the rebased commit"
  - "Integration (IE-3): the diff og_program before..after touches only core_engine/src/we_module/redis_connector.py; in the main
    checkout that file equals its blob at og_program; git status --porcelain, git diff --cached --name-status (32
    staged we_core/ entries) and the SHA-256 of git diff --cached --binary are the same before and after; no push"
  - "Post-integration (MA): the MA checks the two integration criteria itself (not from the IE-3 summary) and that
    we-worker and dashboard 8517 kept their PIDs (no restart); only then the MA sets status done"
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

Tích hợp (IE-3, sau MA review; điều chỉnh 2026-12-08 theo Owner và phương án SA, thay cho "MA tích hợp" ở commit
AGE 0e6a4f8). Đường `git merge --ff-only` từ checkout chính đã diễn tập khi lập baseline 444897a: index 32 mục
`we_core/` không đổi.
1. MA review độc lập. Khi đạt: MA ghi vào Log `MA review PASS, commit <hash>` và ghi dòng `INTEGRATE: …` vào Handoff
   (session id của IE-3, commit được phép tích hợp). Thiếu một trong hai: không có quyền tích hợp.
2. IE-3 (đúng session id trong Handoff) kiểm: Handoff hợp lệ; checkout chính ở `og_program`. Ghi lại trước khi merge:
   tip `og_program`, `git status --porcelain`, `git diff --cached --name-status`, SHA-256 của `git diff --cached --binary`.
3. Nếu commit được chỉ định không fast-forward được (nhánh M15 đã vào trước): trong worktree của task, rebase nhánh lên
   `og_program`; so `git patch-id --stable` của commit đã review và của commit sau rebase (phải bằng nhau); chạy lại
   pytest hai file trong phạm vi và collect-only trên commit mới. Rebase dừng vì xung đột hoặc patch-id khác:
   `git rebase --abort`, chuyển `blocked`, báo MA.
4. Từ checkout chính: `git merge --ff-only <commit>` (commit được chỉ định hoặc bản rebase ở bước 3). Ghi lại các giá trị
   của bước 2 sau merge và so sánh; ghi bằng chứng vào Evidence và Log. Trạng thái giữ `review`.
5. MA tự kiểm kết quả tích hợp theo tiêu chí, rồi mới chuyển `done`.

## Evidence

Commit under review: `a4d0883b4ddfb283673a161c63a45f3d5454f206` (branch p5/TASK-20261208-001-m14, parent abf111a, author "IE-1 (Sonnet 5.5)", not pushed). Commands run from the workspace root with ~/Desktop/wisdom_engine/.venv/bin/python.

New sentence (line 16 of the module docstring): "Cùng khuôn với DES (core_engine/src/wes_module/redis_connector.py) nhưng là hai kho RIÊNG: WE ghi kho của ``redis.store`` trong we_config.yaml, DES ghi kho của ``des.redis.store`` trong wes_config.yaml; mỗi config tự chỉ kho của mình." No db number, no secret.

Claims and proof:
- VERIFIED: WE store = `redis.store` of we_config.yaml. yaml.safe_load by key name: keys server, db, key_prefix, keep_versions present; key_prefix `L_CONFIG`, server name `events`. Parser: we_module/configuration.py:197-216 (store_cfg from `redis.store`).
- VERIFIED: DES store = `des.redis.store` of wes_config.yaml, same method: key_prefix `L_CONFIG`, server name `wes`. The two server names differ and the two configs list different servers (`events` vs `wes`); the two db values differ (not repeated here). Parser: wes_module/configuration.py:194-209.
- VERIFIED: same layout. WE: we_module/redis_connector.py:293-317 (LIST `key_prefix` via lindex, HASH `{key_prefix}:{version}`, field `config`). DES: wes_module/redis_connector.py:354-372 (same keys and field).
- VERIFIED: DES file is core_engine/src/wes_module/redis_connector.py; `des_module/` does not exist (`ls core_engine/src`: bo_run, dashboard, we_module, wes_module); `grep des_module core_engine/src` hits only the old sentence at base.
- VERIFIED: after the edit the sentence has no reference to des_module/ or to a shared store.
- INFERRED (not tested at runtime): the two stores are separate instances/dbs in the running system. Config values say so; I did not connect to Redis (forbidden).

Acceptance criteria:
- VERIFIED: `git diff --name-only abf111a HEAD` = core_engine/src/we_module/redis_connector.py only; `1 insertion, 1 deletion`, inside the module docstring (line 16).
- VERIFIED: AST of base (git show abf111a:...) and of HEAD equal after removing the module docstring (ast.dump comparison: True).
- VERIFIED: `ruff check --no-cache core_engine/src/we_module/redis_connector.py` from the workspace root: All checks passed.
- VERIFIED: pytest test_redis_connector.py + test_architecture.py: 78 passed. INFERRED: "same counts as at base" (I did not run the base; the AST is equal, so the tests are the same code). `pytest --collect-only -q core_engine/tests`: 1917 tests collected (matches).
- VERIFIED: one commit on the branch, author names the IE role (identity given by GIT_AUTHOR_*/GIT_COMMITTER_* environment variables, because the AGE repo has no user identity and git config changes are forbidden; in the worktree the repo config says Codex). No push. `git status --porcelain` of the workspace clean after the commit.
- VERIFIED: I did not edit the main checkout. At the end its og_program is still abf111a. UNKNOWN: its working tree shows modified research_notes/* files that are not mine (other sessions); I did not touch them and did not record the staged-entry hash (that is the IE-3 integration step).
- UNKNOWN: the integration criteria (IE-3) and post-integration checks (MA); not part of this stage.

MA-WE independent review (2026-12-08, session a4415442-ce36-4694-a823-d444834819ba; own commands, IE summary not used
as evidence). Result: PASS for commit `a4d0883b4ddfb283673a161c63a45f3d5454f206`.
- VERIFIED: branch tip = worktree HEAD = a4d0883, parent abf111a, one commit in abf111a..a4d0883, author
  "IE-1 (Sonnet 5.5)"; no remote branch contains it (not pushed); worktree file equals the commit blob; worktree
  `git status --porcelain --ignored` empty.
- VERIFIED: `git diff --name-status abf111a a4d0883` = `M core_engine/src/we_module/redis_connector.py`, 1+/1-;
  the only differing line is 16 (318 lines both), inside the module docstring node (lines 1-17); LF ending, no trailing
  whitespace.
- VERIFIED: AST without the module docstring equal (ast.dump), also with line/column attributes: no code moved.
- VERIFIED: new sentence has no des_module/, no shared-store wording, no db number. Claims against code: WE parses
  `redis.store` (we_module/configuration.py:197-216) and writes its store in ConfigFeed.start (:986); DES reads the
  `des` block (wes_module/configuration.py:164-169), parses `redis.store` (:193-209) and writes its store in
  upload_config (:227-240); same layout LIST key_prefix + HASH key_prefix:version field config
  (we_module/redis_connector.py:293-317, wes_module/redis_connector.py:354-372). The DES file has no claim of a
  store shared with WE.
- VERIFIED (configs by key name with yaml.safe_load, values not printed): both store mappings have keys db,
  keep_versions, key_prefix, server; resolved (host, port, db) differ (db differs, host string differs, port same);
  key_prefix equal. Two separate stores under the current configs; separation rests on db/host, not on the prefix.
- VERIFIED: ruff check --no-cache on the file: All checks passed, at a4d0883 and at abf111a (export of the base).
- VERIFIED: pytest test_redis_connector.py + test_architecture.py: 78 passed at a4d0883 and 78 passed at abf111a
  (git archive export in scratch); collect-only 1917 at both. Run with PYTHONDONTWRITEBYTECODE=1 -p no:cacheprovider;
  imports resolved to the tree under test.
- VERIFIED: main checkout at og_program = abf111a; its redis_connector.py blob = base blob 8dd48b82; 32 staged
  entries, all we_core/ (SHA-256 of git diff --cached --binary starts 64b3acd23ebd851d); tracked modifications are the
  same three research_notes/* files as at the start of this MA session (content not hashed then: content UNKNOWN);
  worktree 002 still at abf111a. AGE commits e5a5d83 and 3863ce3 of IE-1 touch only this task file.
- VERIFIED: we-worker MainPID 1106196, dashboard 8517 pid 1172749 (as before), /health ok.
- INFERRED: the running Redis holds the two stores apart as configured (no Redis connection made).

Integration by IE-3 (session 275402ea-e962-488d-b82c-8cc8a12570b2): IE-3 wrote nothing in this file; it reported to
the Owner in its session (final message 2026-12-08T05:59:36Z) and left its before-merge records in its scratchpad
(status_before.txt, cached_names_before.txt, rn_before.txt, 05:59:11Z). Its report: og_program at abf111a, no
rebase (so no patch-id), `git merge --ff-only a4d0883…` at 05:59:18Z, before/after identical. The MA did not use that
report as evidence; the checks below are the MA's own.

MA-WE post-integration review (2026-12-08, session a4415442-ce36-4694-a823-d444834819ba). Result: PASS.
- VERIFIED: main checkout on og_program, HEAD = og_program = a4d0883b4ddfb283673a161c63a45f3d5454f206; reflog
  `og_program@{2026-12-08 05:59:19 +0000}: merge a4d0883…: Fast-forward`, previous entry abf111a; abf111a..og_program
  = exactly one commit (a4d0883, parent abf111a), 0 merge commits; og_program tree = a4d0883 tree. No rebase: the
  integrated commit is the reviewed commit itself.
- VERIFIED: `git diff --name-status abf111a og_program` = `M core_engine/src/we_module/redis_connector.py`, 1+/1-
  (the reviewed docstring line); the file in the main checkout = og_program blob 606eda7c. Since 05:59:00Z the only
  file changed in the repository (outside .git, .venv, logs, runs) is that file.
- VERIFIED: index: 32 entries, all `A we_core/` (shown AD in status); SHA-256 of `git diff --cached --binary` =
  64b3acd23ebd851dda777658c023b9568d4e1f8536d5392cc2920d9681906402, same as the MA's pre-integration value (prefix in
  the review above).
- VERIFIED: `git status --porcelain` now = IE-3's status_before.txt byte for byte (3 modified research_notes/*, 21
  untracked, 32 AD); before-merge capture is IE-3's (attributed), the comparison is the MA's.
- VERIFIED: the three research_notes/* files preserved: SHA-256 now ef356514…, 3c7af5cb…, 5793f404… = IE-3's
  rn_before.txt (05:59:11Z); mtimes 2026-11-29/2026-12-02, older than the merge; their blobs at abf111a and
  og_program are equal (the merge did not touch them).
- VERIFIED: we-worker MainPID 1106196 (ActiveEnterTimestamp 2026-12-06 06:56:41 UTC), dashboard 8517 pid 1172749,
  /health ok: no restart. The running worker still has the old docstring in memory; no effect (text only).
- VERIFIED: no push (no remote branch contains a4d0883). Worktrees and branches kept: TASK-20261208-001 worktree at
  a4d0883 on p5/TASK-20261208-001-m14, TASK-20261208-002 at abf111a on p5/TASK-20261208-002-m15, both clean; no
  cleanup done (not in scope).
- Process gap (no effect on the result): Plan step 4 asks IE-3 to fill Evidence and Log; IE-3 left that to avoid
  editing a file the MA was committing. Recorded here by the MA instead.

## Open questions and blockers

## Handoff

State: implementation done, status `review`. Commit `a4d0883b4ddfb283673a161c63a45f3d5454f206` on p5/TASK-20261208-001-m14 (worktree clean, nothing uncommitted). Evidence above.
Next: independent MA-WE review. IE-1 does not review, integrate or set done. Integration rights: not granted (no `MA review PASS` in the Log, no INTEGRATE line).
Do not: push, touch the main checkout, edit the worktree further without a new instruction. Note for the MA: the main checkout has unrelated modified research_notes/* files (not IE-1's), relevant to the IE-3 before/after `git status --porcelain` comparison.
MA-WE (2026-12-08, session a4415442-ce36-4694-a823-d444834819ba): review PASS (Log). The only commit cleared for
integration is `a4d0883b4ddfb283673a161c63a45f3d5454f206` (or its rebase with the same git patch-id --stable, per
Plan step 3). IE-3 may integrate that commit, and no other, once the `INTEGRATE:` line below names its session.
That line is not yet written: no IE-3 session id is known to the MA (none recorded in AGE). The MA writes it when the
Owner opens IE-3; until then nobody integrates. Status stays `review`; only the MA sets `done`, after its own
post-integration check.
MA-WE (2026-12-08): IE-3 session id given by the Owner and checked in AGE (session record: role IE, module WE,
recorded 2026-12-08T05:54:52Z; transcript under the task worktree); commit a4d0883 is the branch tip. Integration
right granted by the line below (scope and criteria unchanged, DEC-20261208-005):
INTEGRATE: IE-3 session 275402ea-e962-488d-b82c-8cc8a12570b2, commit a4d0883b4ddfb283673a161c63a45f3d5454f206; MA-WE session a4415442-ce36-4694-a823-d444834819ba, 2026-12-08
State 2026-12-08 (MA-WE): done. og_program = a4d0883 (fast-forward by IE-3); the INTEGRATE right above is used up.
Open: worktree ~/Desktop/wisdom_engine_worktrees/TASK-20261208-001 and branch p5/TASK-20261208-001-m14 remain;
removing them needs its own authority (not granted by DEC-20261208-005).
Owner instruction kept from before:

Quyền tích hợp: chưa cấp. Chỉ MA ghi, sau dòng `MA review PASS, commit <hash>` trong Log, đúng một dòng:
`INTEGRATE: IE-3 session <session id>, commit <40 hex>; MA-WE session <session id>, <ngày>`.
Không có dòng đó, hoặc commit/session khác với dòng đó: không ai được tích hợp.

Owner cho phép IE-1 bắt đầu task này (2026-12-08): "Cho phép MA-WE soạn prompt và khởi động TASK-20261208-001 cho
IE-1." IE-1 là một session IE mới mở trong worktree của task; khi chuyển `in_progress`, IE-1 ghi session id của mình
vào `assignee.session`. Giai đoạn triển khai dừng ở `review`; IE-1 không tích hợp.

## Log

- 2026-12-08: created (proposed) by MA-WE (Opus 5.5), session a4415442-ce36-4694-a823-d444834819ba.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-003 (P1, subject = AGE commit 0e6a4f8 with this task as proposed).
- 2026-12-08: workspace ready (MA-WE): worktree at the path above, branch created from abf111a; status clean, 117 files,
  no real config; core_engine imports resolve to the worktree; pytest --collect-only 1917 tests; main checkout status
  and its 32 staged we_core/ entries unchanged. Python: ~/Desktop/wisdom_engine/.venv/bin/python (no .venv in the
  worktree). Waiting for an IE session.
- 2026-12-08: revised by MA-WE (Opus 5.5), session 80ddf2a5-e8a2-4917-a169-b770d617674b, on the Owner's instruction (SA's proposal):
  integration by IE-3 after `MA review PASS, commit <hash>` in the Log and a Handoff line naming its session id and
  the commit; rebase allowed only with an unchanged git patch-id; git merge --ff-only into og_program;
  post-integration criteria; the MA sets done only after its own check. Status back to proposed: DEC-20261208-003
  covers only the revision at AGE commit 0e6a4f8.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-005 (P1, subject = AGE commit 32b61f3 with this task as
  revised), superseding DEC-20261208-003/004. No IE has started; the Owner has not yet allowed one to start.
- 2026-12-08: start allowed for IE-1 by the Owner (quote in Handoff), recorded by MA-WE, session
  80ddf2a5-e8a2-4917-a169-b770d617674b; assignee.instance = IE-1. Scope and criteria unchanged (DEC-20261208-005).
- 2026-12-08: in_progress by IE-1 (Sonnet 5.5), session eadf4176-065a-4fa7-aeb4-1078e4381cea, after the Owner's explicit confirmation; four checks of approval_and_tasks.md section 4 passed (task approved and assigned, no overlapping task, no other process in the workspace, git status clean at abf111a).
- 2026-12-08: review by IE-1 (Sonnet 5.5), session eadf4176-065a-4fa7-aeb4-1078e4381cea: docstring changed in commit a4d0883b4ddfb283673a161c63a45f3d5454f206; Evidence and Handoff filled; waiting for independent MA-WE review. No integration, not done.
- 2026-12-08: MA review PASS, commit a4d0883b4ddfb283673a161c63a45f3d5454f206 (MA-WE, Opus 5.5, session
  a4415442-ce36-4694-a823-d444834819ba; evidence in Evidence). Status stays review. INTEGRATE line pending the IE-3
  session id.
- 2026-12-08: INTEGRATE line written in Handoff by MA-WE, session a4415442-ce36-4694-a823-d444834819ba: IE-3 session
  275402ea-e962-488d-b82c-8cc8a12570b2 may integrate commit a4d0883b4ddfb283673a161c63a45f3d5454f206. Status stays review.
- 2026-12-08: integrated by IE-3, session 275402ea-e962-488d-b82c-8cc8a12570b2: git merge --ff-only a4d0883 into
  og_program at 05:59:18Z, no rebase (from IE-3's session report and the og_program reflog; IE-3 did not edit this file).
- 2026-12-08: post-integration review PASS and done by MA-WE (Opus 5.5), session
  a4415442-ce36-4694-a823-d444834819ba (evidence in Evidence). Worktree and branch p5/TASK-20261208-001-m14 kept;
  their removal is not in this task's scope and needs its own authority.
