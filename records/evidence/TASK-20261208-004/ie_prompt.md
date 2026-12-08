# IE implementation prompt, TASK-20261208-004 (AGE v1.4 candidate stage)

Prepared by MA-AGE session d8b728d9 on 2026-12-08. The Owner designates `ROLE: IE` in a separate message first; this
text is sent after the role is confirmed. The TASK file on main is authoritative; if this prompt differs from it,
the TASK wins and the difference is reported.

---

Bạn là IE-AGE (Sonnet) cho TASK-20261208-004: AGE v1.4, dọn legacy và tạo release package portable cho Linux và
Windows. Phạm vi là **giai đoạn ứng viên**, được Owner phê duyệt bằng DEC-20261208-009 (D3), baseline
`aa3268bff7eb4c3dcbbb35481b726540e8f0fa69`. Phê duyệt này không cho phép triển khai thật.

## Đọc trước khi làm

Đọc toàn bộ các file sau trong `/home/administrator/Desktop/sen05_age`, nhánh main:

1. `records/tasks/TASK-20261208-004-age-v14-cleanup-portable-package.md` (nguồn chuẩn):
   - front matter: `scope.allowed`, `scope.forbidden`, `acceptance_criteria`;
   - Plan mục 1–9;
   - Evidence, Open questions, Log (kể cả văn bản N1 và N2).
2. `records/decisions/DEC-20261208-009-approve-age-v14-cleanup-packaging.md`.
3. `records/evidence/DEC-20261208-009/SEN05_AGE_Governance_v1.4.md` (SHA-256 `508b03ec…85c5`) và file diff.
4. `records/evidence/TASK-20261208-004/bo20_survey_2026-12-08.txt` (môi trường Windows thật).
5. `tools/age_redis.py`, `tools/test_age_redis.py`, `tools/age_check.py`, `tools/age_split.py`, `README.md`,
   `design/session_integration.md`.

## Kiểm tra trước khi bắt đầu

- TASK có `status: approved`, `approval: DEC-20261208-009`, `base_revision: aa3268b…`.
- **Log của TASK có văn bản N1 và N2.** Nếu chưa có: dừng, báo Owner, không làm gì thêm. (Đã ghi ngày 2026-12-08.)
- `git -C /home/administrator/Desktop/sen05_age worktree list` chưa có worktree TASK-20261208-004.
- Ghi `in_progress`, assignee (session id của bạn) và một dòng Log vào file TASK trên main, rồi
  `git commit --only <file TASK>`.

## Workspace

```
git -C /home/administrator/Desktop/sen05_age worktree add -b task/TASK-20261208-004-v14 \
  /home/administrator/Desktop/sen05_age_worktrees/TASK-20261208-004 aa3268bff7eb4c3dcbbb35481b726540e8f0fa69
```

- Commit chỉ trên nhánh này, với
  `git -c user.name="IE (Sonnet 5.5)" -c user.email="noreply@anthropic.com" commit …`.
- Trong nhánh không có `records/**` hay `catchup.md`.

## Việc cần làm (theo Plan; thứ tự gợi ý)

1. **Governance v1.4** (Plan 3):
   - chép đúng bytes, kiểm SHA-256 `508b03ec…85c5`;
   - `git mv` v1.3 sang `history/`;
   - sửa `VERSION`, `SOURCES.md`, `governance/README.md`;
   - chạy `tools/age_split.py`;
   - chứng minh thân L1–L4 giống hệt v1.3, từng byte.
2. **`tools/age.py`** (`git mv` từ `age_redis.py`), theo Plan 4:
   - Các lệnh: `hook`, `role <ROLE> <session_id>`, `get`, `build --commit`, `install <zip> <zip_sha256>
     <manifest_sha256> <source_commit>`, `verify [--repo]`, `rollback`, `uninstall`, `export-evidence`.
   - Bỏ toàn bộ Redis, `context`, `AGE_TASK`, `--global`, `--module`, và việc đọc governance qua git.
   - Watchdog cho gate.
   - Kiểm tra Claude lồng nhau trên Windows bằng Toolhelp32.
   - UTF-8; hostname không phân biệt hoa thường; REALITY không cần git; gợi ý khởi tạo catchup.
   - State trong thư mục cài, prune sau 30 ngày, `roles.jsonl`.
   - Không bao giờ ghi settings cấp project.
   - Chỉ dùng Python stdlib và đường dẫn tuyệt đối.
3. **Lệnh hook trên Windows:**
   - Cài cả F1 và F2 (Plan 4), chọn qua **một** hằng, có test cho cả hai.
   - Dạng cuối cùng do MA chốt sau W0 và ghi vào Log của TASK. Dùng đúng dạng đó.
   - Nếu tới cuối giai đoạn ứng viên mà Log chưa có quyết định này: báo blocker, không tự chọn.
   - F3 chỉ làm khi MA yêu cầu.
4. **Package:** `package/install.sh`, `package/install.cmd` (`py -3` rồi `python`), `package/README.md` (cài, verify,
   rollback, uninstall, giới hạn `disableAllHooks`, cách khởi tạo catchup.md).
5. **Test:**
   - `git mv tools/test_age_redis.py tools/test_age.py`, phủ AC01–AC10.
   - Sửa nit trong `tools/test_age_check.py`.
6. **Tài liệu, registry, cards** (Plan 3):
   - Câu `deployment` của WE: đúng nguyên văn, kiểm SHA-256 `a6453f11…b29e`.
   - BO: `workspace: Robots`.
   - Bản ghi AGE.
   - Bỏ `OG8-6381`.
   - Cards: `governance_version: "1.4"`; sửa câu chữ thẻ MA, `card_version` "0.3".
   - Xóa `tools/age_remote.py`, `.claude/settings.json`, `design/redis_6381.md`.
7. **`tools/age_deploy.sh`** (`preflight`, `deploy`, `verify`, `rollback`, `cleanup`), theo Plan 6 và 7:
   - `preflight` có kiểm tra N2 (Plan 6, AC15);
   - chỉ **diễn tập** trên clone với HOME tạm (AC15);
   - không bao giờ chạy trên môi trường thật.
8. **[I] trên OG8** (AC11–AC16):
   - `claude -p --setting-sources project,local --settings <file test>`, model haiku;
   - chứng minh hooks v1.3 thật **không** chạy;
   - đo token bằng usage của request đầu tiên; đo độ trễ;
   - kiểm không ảnh hưởng gì, trước và sau.
9. **Build ứng viên:** `age.py build --commit <commit ứng viên cuối>`, ghi vào `~/.cache/age_v14_test/dist/`. Báo
   `source_commit`, manifest digest và SHA-256 của zip.

## Tuyệt đối không

- Đổi ref `main` hoặc `released` trong repo thật hay worktree của nó (merge, reset, rebase, `branch -f`, `update-ref`,
  stash, push, `--force`).
- Chạy `install`/`rollback`/`uninstall` với HOME thật.
- Ghi `~/.claude/settings*.json`, `~/.claude.json`, `~/.local/share/sen05_age`, hoặc bất kỳ `.claude/settings*.json`
  nào ngoài nhánh và thư mục test.
- Mọi lệnh Redis; age-redis.service; `~/.config/sen05_age`; Redis 6379/6380.
- Xóa hay ghi `~/.local/state/sen05_age`, `~/.cache/age_v13_*`, worktree hay nhánh TASK-20261208-003.
- WE, trading, SSH, BO20.
- Sửa file của session khác (ví dụ `records/evidence/DEC-20261208-010/`). Trên main chỉ sửa file TASK-004.
- Thêm lệnh, hook event, biến môi trường bỏ qua kiểm tra, service, database hay cơ chế đồng bộ ngoài Plan.
- Sửa `governance/levels/*` bằng tay.

## Báo cáo và bàn giao

- Mỗi AC: lệnh đã chạy, output thật, kết quả. Gắn nhãn VERIFIED, INFERRED hoặc UNKNOWN. Không báo đạt bằng suy luận.
- **Dừng và báo blocker, không tự sửa kế hoạch**, khi:
  - kế hoạch sai, hoặc một AC không đạt được;
  - cần làm gì đó ngoài scope;
  - part 3 vượt 9.500 ký tự;
  - không đo được token;
  - thiếu quyết định W0 ở cuối giai đoạn.
- Khi [U] và [I] đạt và đã build zip:
  - chuyển TASK sang `review`;
  - điền Evidence và Handoff: commit ứng viên, đường dẫn zip, ba giá trị, giới hạn còn lại.
- Không merge, không triển khai. Phần còn lại là MA review độc lập, MA build lại, SA, rồi Owner quyết định.
