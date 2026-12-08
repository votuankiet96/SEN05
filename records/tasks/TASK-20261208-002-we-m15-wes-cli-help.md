---
id: TASK-20261208-002
type: task
title: "WE M15: correct the CLI help of wes_module/main.py (DES output db, config file, DFS --config default)"
module: WE
class: D1
status: in_progress
owner_role: MA
assignee: {role: IE, instance: IE-2, session: bb8335f9-ede7-4a88-a2b0-690b34d23e24}
approval: DEC-20261208-005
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
    - "Integration stage, only the IE-3 session named in Handoff (see Plan): in the task worktree, git rebase onto
      og_program when the designated commit cannot fast-forward, git rebase --abort if it stops, git patch-id --stable
      of the reviewed and the rebased commit, the pytest and collect-only commands above on a rebased commit; in the
      main checkout ~/Desktop/wisdom_engine, read-only git status/diff/log/ls-files and one git merge --ff-only of
      that commit into og_program; fill Evidence and Log of this task file"
  forbidden:
    - "Any change to option names, defaults, roles, code paths or identifiers; any other string of main.py
      (including line 101); any other file"
    - "The other 'de_config.yaml' / 'db0 của DE' texts in wes_module (configuration.py, data_engine.py, ...): they are
      DE-copy text (DES keeps DE names; RISK-016). List them in Evidence only, do not edit"
    - "Edits in the main checkout ~/Desktop/wisdom_engine other than the one git merge --ff-only of the integration stage"
    - "Integration (rebase for integration, merge into og_program) before the Log has `MA review PASS, commit <hash>`
      and the Handoff names the IE-3 session id and that commit; by any other session; of any other commit, or of a
      rebase whose git patch-id --stable differs from the reviewed commit; a merge that is not a fast-forward"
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
  - "Integration (IE-3): og_program moves by fast-forward only, by exactly one commit, from the tip recorded before the
    merge; that commit is the designated commit, or its rebase onto og_program with the same git patch-id --stable
    (both ids in Evidence); after a rebase, pytest test_cli.py and test_wes_architecture.py and collect-only give the same counts
    on the rebased commit"
  - "Integration (IE-3): the diff og_program before..after touches only core_engine/src/wes_module/main.py; in the main
    checkout that file equals its blob at og_program; git status --porcelain, git diff --cached --name-status (32
    staged we_core/ entries) and the SHA-256 of git diff --cached --binary are the same before and after; no push"
  - "Post-integration (MA): the MA checks the two integration criteria itself (not from the IE-3 summary) and that
    we-worker and dashboard 8517 kept their PIDs (no restart); only then the MA sets status done"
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

Tích hợp (IE-3, sau MA review; điều chỉnh 2026-12-08 theo Owner và phương án SA, thay cho "MA tích hợp" ở commit
AGE 0e6a4f8). Hai nhánh M14 và M15 cùng gốc `abf111a` và sửa hai file khác nhau; nhánh vào sau phải rebase.
1. MA review độc lập. Khi đạt: MA ghi vào Log `MA review PASS, commit <hash>` và ghi dòng `INTEGRATE: …` vào Handoff
   (session id của IE-3, commit được phép tích hợp). Thiếu một trong hai: không có quyền tích hợp.
2. IE-3 (đúng session id trong Handoff) kiểm: Handoff hợp lệ; checkout chính ở `og_program`. Ghi lại trước khi merge:
   tip `og_program`, `git status --porcelain`, `git diff --cached --name-status`, SHA-256 của `git diff --cached --binary`.
3. Nếu commit được chỉ định không fast-forward được (nhánh M14 đã vào trước): trong worktree của task, rebase nhánh lên
   `og_program`; so `git patch-id --stable` của commit đã review và của commit sau rebase (phải bằng nhau); chạy lại
   pytest hai file trong phạm vi và collect-only trên commit mới. Rebase dừng vì xung đột hoặc patch-id khác:
   `git rebase --abort`, chuyển `blocked`, báo MA.
4. Từ checkout chính: `git merge --ff-only <commit>` (commit được chỉ định hoặc bản rebase ở bước 3). Ghi lại các giá trị
   của bước 2 sau merge và so sánh; ghi bằng chứng vào Evidence và Log. Trạng thái giữ `review`.
5. MA tự kiểm kết quả tích hợp theo tiêu chí, rồi mới chuyển `done`.

## Evidence

## Open questions and blockers

## Handoff

Quyền tích hợp: chưa cấp. Chỉ MA ghi, sau dòng `MA review PASS, commit <hash>` trong Log, đúng một dòng:
`INTEGRATE: IE-3 session <session id>, commit <40 hex>; MA-WE session <session id>, <ngày>`.
Không có dòng đó, hoặc commit/session khác với dòng đó: không ai được tích hợp.

Owner chưa cho phép IE nào bắt đầu task này (2026-12-08).
Owner cho phép IE-2 khởi động preflight (2026-12-08), nguyên văn: "Tôi đồng ý với kế hoạch và hai prompt cho
TASK-20261208-002 (M15). [...] Sau đó, tôi cho phép bạn: - Ghi assignee.instance = IE-2. - Ghi nguyên văn sự cho phép
của Owner vào Log. - Giữ TASK ở trạng thái approved. Tôi sẽ mở session Sonnet mới và gửi Prompt A. Lưu ý: Đây mới là
quyền khởi động session và thực hiện preflight. IE-2 chưa được phép sửa code hoặc chuyển in_progress. Quyền triển khai
sẽ được tôi xác nhận riêng sau khi xem kết quả Prompt A."
Vậy IE-2 chỉ được đọc và chạy bốn bước kiểm (giai đoạn 1 của Prompt A), rồi báo Owner. Chuyển in_progress, ghi
assignee.session và sửa main.py chỉ sau khi Owner xác nhận riêng.

## Log

- 2026-12-08: created (proposed) by MA-WE (Opus 5.5), session a4415442-ce36-4694-a823-d444834819ba.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-004 (P1, subject = AGE commit 0e6a4f8 with this task as proposed).
- 2026-12-08: workspace ready (MA-WE): worktree at the path above, branch created from abf111a; status clean, 117 files,
  no real config; core_engine imports resolve to the worktree; pytest --collect-only 1917 tests; main checkout status
  and its 32 staged we_core/ entries unchanged. Python: ~/Desktop/wisdom_engine/.venv/bin/python (no .venv in the
  worktree). Waiting for an IE session.
- 2026-12-08: revised by MA-WE (Opus 5.5), session 80ddf2a5-e8a2-4917-a169-b770d617674b, on the Owner's instruction (SA's proposal):
  integration by IE-3 after `MA review PASS, commit <hash>` in the Log and a Handoff line naming its session id and
  the commit; rebase allowed only with an unchanged git patch-id; git merge --ff-only into og_program;
  post-integration criteria; the MA sets done only after its own check. Status back to proposed: DEC-20261208-004
  covers only the revision at AGE commit 0e6a4f8.
- 2026-12-08: approved (D1) by MA-WE in DEC-20261208-005 (P1, subject = AGE commit 32b61f3 with this task as
  revised), superseding DEC-20261208-003/004. No IE has started; the Owner has not yet allowed one to start.
- 2026-12-08: IE-2 preflight allowed by the Owner (quote in Handoff), recorded by MA-WE (Opus 5.5), session
  a4415442-ce36-4694-a823-d444834819ba; assignee.instance = IE-2. Status stays approved: the Owner's permission
  covers starting the session and the preflight only (no code change, no in_progress until the Owner confirms
  separately). Scope and criteria unchanged (DEC-20261208-005).
- 2026-12-08: IE-2 (Sonnet 5.5), session bb8335f9-ede7-4a88-a2b0-690b34d23e24: preflight PASS (4 checks of
  approval_and_tasks.md section 4; handoff matches record and git: HEAD abf111ad08ba19bb65b9febfe006e43321f75dbd,
  worktree clean, AGE HEAD ed73d66). Owner then gave the separate implementation permission, verbatim: "Tôi cấp quyền
  riêng cho session IE-2 (`bb8335f9-ede7-4a88-a2b0-690b34d23e24`) bắt đầu Giai đoạn 2 theo đúng phạm vi và tiêu chí đã
  được phê duyệt trong DEC-20261208-005." (steps: record session id and in_progress; edit only the 5 literals; run the
  checks and record Evidence/Handoff/Log in this file; commit --only; set review; no rebase, merge, integration,
  restart or scope extension; stop and report anything outside the approved scope). assignee.session set, status
  in_progress.
