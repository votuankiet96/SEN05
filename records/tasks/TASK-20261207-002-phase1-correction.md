---
id: TASK-20261207-002
type: task
title: "Phase 1 correction (Governance v1.2, simplification)"
module: AGE
class: D3
status: review
owner_role: Owner
assignee: {role: IE, instance: "IE session (Sonnet)", session: null}
approval: DEC-20261207-003
workspace: {path: "~/Desktop/sen05_age", branch: main, base_revision: 6a2bb8560e78f62c779d6e9d73e4f412a8428727}
scope:
  allowed:
    - "Create, edit and delete files only inside ~/Desktop/sen05_age"
    - "Commit locally with: git -c user.name=\"IE-Sonnet (TASK-20261207-002)\" -c user.email=\"noreply@anthropic.com\" commit ..."
  forbidden:
    - "Edit Level 1 and Level 2"
    - "Touch ~/Desktop/wisdom_engine, any CLAUDE.md, Claude/Codex settings, auto-memory (~/.claude/...; no memory writes)"
    - "Touch Redis 6379/6380, services, SSH, network, production; deploy Redis 6381; install packages"
    - "git push, git tag, edit git config"
    - "Create or imply an approval the Owner has not given"
    - "Add frameworks, processes, documents or features beyond the steps in the Plan"
acceptance_criteria:
  - "v1.2 chỉ khác v1.1 ở A1–A4; L1/L2 trùng từng byte; 7 level được sinh lại bằng tools/age_split.py; validator exit 0."
  - "tools/test_age_check.py pass toàn bộ, gồm test giới hạn đã biết."
  - "DEC-001/002 không đổi; DEC-003 trích lời thật của Owner; không có DEC-004 hay branch released khi Owner chưa duyệt Y."
  - "design/ còn 3 file; không còn tham chiếu tới các cơ chế đã gỡ."
  - "Không có thay đổi ngoài ~/Desktop/sen05_age; không remote, không tag; không có gì được triển khai."
created: "2026-12-07"
updated: "2026-12-07"
related: [DEC-20261207-001, DEC-20261207-002, DEC-20261207-003, TASK-20261207-001]
---

## Plan

The message below is copied verbatim from the Owner's message that opened this task, from the approval line to
the end. Nothing is added or removed inside the block.

```text
Tôi phê duyệt triển khai TASK-20261207-002 theo prompt dưới đây:

Nhiệm vụ: TASK-20261207-002 — Hiệu chỉnh Phase 1 của AGE
0. Vai trò và khởi động
Bạn là Implementation Engineer (IE) của module AGE, model Sonnet, làm việc trong ~/Desktop/sen05_age trên OG8 (vm-og, 10.11.12.8). Bạn thực hiện đúng task này, chứng minh kết quả và báo cáo trung thực. Bạn không phê duyệt gì, không đổi mục tiêu hay kiến trúc. Nếu thấy kế hoạch sai, nêu lý do và đề xuất, rồi dừng chờ Owner.

Trước khi sửa bất kỳ file nào:

Đọc README.md, governance/levels/L1_constitution.md, L2_domain.md, L4_roles.md, L5_protocol.md, roles/cards/IE.md, records/README.md.
Báo danh tính: hostname, thư mục, vai trò IE, model.
Kiểm điều kiện:
git rev-parse HEAD = 6a2bb8560e78f62c779d6e9d73e4f412a8428727;
git status --porcelain rỗng;
python3 -I tools/age_check.py exit 0;
liệt kê for p in $(pgrep -f 'claude|codex'); do echo $p $(readlink /proc/$p/cwd); done. Được phép có một phiên SA (Opus) chỉ đọc trong cùng thư mục. Có tiến trình khác đang sửa thư mục → dừng và hỏi Owner.
Dòng đầu tin nhắn này phải là câu phê duyệt do chính Owner viết. Nếu không có, hoặc dòng đó vẫn là chữ mẫu trong ngoặc vuông → dừng và hỏi Owner.
Nếu bất kỳ điều kiện nào sai: dừng, báo cáo, không tìm cách vòng qua.

1. Bối cảnh
SA đã review Phase 1 (commit 6a2bb85): CONDITIONAL PASS. Owner yêu cầu hiệu chỉnh theo Minimum Necessary Complexity, KISS, YAGNI, DRY, Proportional Reasoning. AGE là công cụ hỗ trợ xây dựng hệ thống Auto Trading, chỉ cần năm chức năng: Shared Principles, System Awareness, Role Awareness, Shared Knowledge qua Redis, phối hợp Architect ↔ IE. Không có chữ ký số, không có xác thực phức tạp, không có điều phối agent tự động. Owner trực tiếp phê duyệt thay đổi quan trọng. External Architecture Advisor chỉ tư vấn.

2. Phạm vi
Chỉ tạo, sửa, xóa file trong ~/Desktop/sen05_age. Commit local.
Cấm:
sửa Level 1 và Level 2;
đụng ~/Desktop/wisdom_engine, mọi CLAUDE.md, settings Claude/Codex, auto-memory (~/.claude/...; không ghi memory);
đụng Redis 6379/6380, service, SSH, mạng, production; triển khai Redis 6381; cài package;
git push, git tag, sửa git config;
tạo hoặc ngụ ý phê duyệt mà Owner chưa đưa ra.
Commit theo dạng: git -c user.name="IE-Sonnet (TASK-20261207-002)" -c user.email="noreply@anthropic.com" commit ...
Không thêm framework, quy trình, tài liệu hay tính năng ngoài các bước dưới đây.
3. Quy tắc phê duyệt và lịch sử quyết định
Chỉ ghi phê duyệt mà Owner thực sự đưa ra, kèm ngày giờ và trích dẫn nguyên văn (provenance.level: P1, nghĩa là được ghi nhận, không xác thực).
Không xóa, không đổi tên, không viết lại phần Context/Decision của record có sẵn. Thay đổi một record có sẵn = cập nhật trường front matter cần thiết (updated, status) và thêm một dòng ngày tháng dưới ## Log.
DEC-20261207-001 và DEC-20261207-002 giữ nguyên hoàn toàn.
4. Các bước
T0 — Mở task và ghi phê duyệt
Tạo records/tasks/TASK-20261207-002-phase1-correction.md theo records/templates/task.md (không có trường mode):
module: AGE, class: D3, status: proposed, owner_role: Owner;
assignee: {role: IE, instance: "IE session (Sonnet)", session: null}, approval: null;
workspace: {path: "~/Desktop/sen05_age", branch: main, base_revision: 6a2bb8560e78f62c779d6e9d73e4f412a8428727};
scope lấy từ mục 2; acceptance_criteria lấy từ mục 5;
mục ## Plan: chép nguyên văn toàn bộ tin nhắn này, từ dòng phê duyệt của Owner đến hết.
Commit X: "TASK-20261207-002 proposed (plan as given by the Owner)".
Tạo records/decisions/DEC-20261207-003-approve-phase1-correction.md:
class: D3, status: approved, module: AGE;
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8};
approver: {role: Owner, identity: "System Owner"};
provenance.level: P1, provenance.evidence có hai trích dẫn:
(a) "Tôi đồng ý về cơ bản với kế hoạch hiệu chỉnh Phase 1 và nội dung Governance v1.2 trong Phụ lục A." — Owner, trong SA session, 2026-12-07T08:48:43Z, được SA chuyển lại trong prompt này;
(b) câu phê duyệt Owner viết ở dòng đầu tin nhắn này, kèm thời điểm bạn nhận được;
subject_revision: {kind: git-commit, value: <X>};
scope: "Phase 1 correction as specified in TASK-20261207-002 Plan, including governance v1.2 text (Appendix A). Excludes Phase 2 deployment.";
related: [TASK-20261207-002, DEC-20261207-001, DEC-20261207-002].
TASK-002: approval: DEC-20261207-003, status: in_progress, thêm dòng Log.
T1 — Governance v1.2
Tạo governance/source/SEN05_AGE_Governance_v1.2.md = bản sao v1.1 với đúng A1–A4 (Phụ lục A); ngoài ra giữ nguyên từng byte (UTF-8, LF).

git mv governance/source/SEN05_AGE_Governance_v1.1.md governance/source/history/.

Kiểm bằng Python:

phần từ ## Level 1 đến trước ## Level 3 của v1.2 trùng từng byte với v1.1;
diff v1.1 và v1.2 chỉ chứa A1–A4.
Lưu kết quả làm bằng chứng.

governance/source/SOURCES.md:

giữ các dòng cũ, sửa path của v1.1 thành history/… và đánh dấu "superseded";
thêm dòng v1.2 kèm SHA-256 và nguồn gốc: "Drafted by the SA session (Opus) in the Phase 1 correction plan; Owner approved Appendix A on 2026-12-07 (DEC-20261207-003). Attributed, not authenticated."
VERSION:

đặt version: "1.2", supersedes: "1.1", source, source_sha256, source_received: "2026-12-07", repo_schema: "0.2";
xóa state và owner_signed_release;
thêm comment: # Approval status is not stored in this file: see git branch 'released' and records/decisions/.
Viết tools/age_split.py (stdlib + PyYAML, tất định, chỉ ghi vào governance/levels/):

đọc nguồn trong VERSION;
cắt tại các heading ## Level 1 … ## Level 5 và ## Technical design; phần trước ## Level 1 là preamble;
ghi 7 file với tên và id/title như hiện tại;
front matter gồm id, title, framework_version, source, source_sha256, source_lines, body_sha256, verbatim: true (không có state), rồi đến thân byte-exact.
Chạy tool để sinh lại 7 file.

governance/README.md:

cập nhật bảng số dòng;
mục Change process: dùng tools/age_split.py; một bản trở thành hiệu lực khi Owner duyệt đúng commit đó và branch released trỏ tới nó; bỏ câu về state;
sửa thành "Levels 1–2 are identical in v1.0, v1.1 and v1.2".
T2 — Vai trò và thẩm quyền
registry/roles.yaml:
thêm role:
- id: Advisor
  name: External Architecture Advisor
  kind: ai
  scope: advisory to the Owner
  default_model: null
  approves: []
  responsibilities: ["Advise the Owner on architecture and governance"]
  must_not: ["Approve decisions", "Execute changes"]
  card: null
thêm vào note: "Pilot: the Owner approves D2 and D3 directly; the SA reviews D2 and recommends (Level 4, Approval provenance)."
roles/cards/SA.md:
trong mục Authority thêm dòng: "Pilot: the Owner approves D2 and D3 directly; the SA reviews D2 and recommends (Level 4, Approval provenance).";
MA.md mục Authority: "Proposes D2 (pilot: to the Owner, with SA review) and D3 (to Owner)…".
roles/cards/IE.md mục Handoff: thay records/handoffs/ bằng "the ## Handoff section of the task file".
Cả 3 thẻ: xóa dòng status: draft …, đặt card_version: "0.2".
Thay "AI Architect" bằng "External Architecture Advisor" trong README.md, CHANGELOG.md (chỉ mục mới) và design/. Không sửa trong records/ và governance/source/.
T3 — Records
records/templates/decision.md: comment của provenance đổi thành # P0 none | P1 Owner instruction recorded with date and quote (attributed, not authenticated). Agents never create approvals.
records/templates/task.md:
xóa dòng mode;
thêm mục ## Handoff (trạng thái, file chưa commit, việc tiếp theo, điều không được làm), đặt trước ## Log.
Kiểm records/handoffs/ chỉ có .gitkeep, rồi xóa thư mục và records/templates/handoff.md.
records/README.md:
bỏ dòng handoff trong bảng và trong danh sách trạng thái;
thay quy tắc 3 bằng: "Approvals: an agent records only an approval the Owner actually gave, with date and quote (provenance P1: attributed, not authenticated). Agents never create, edit or upgrade an Owner approval. Decisions are never deleted or rewritten; a later decision supersedes or revokes them.";
thêm dòng: "Handoff: the ## Handoff section of the task file."
TASK-20261207-001:
giữ nguyên front matter (kể cả mode, là lịch sử) trừ updated;
dưới ## Evidence

All commands were run by the IE session on OG8 (vm-og) on 2026-12-07. Labels: VERIFIED = checked by the command shown.

**Start conditions (VERIFIED, 09:04Z):** `git rev-parse HEAD` = 6a2bb8560e78f62c779d6e9d73e4f412a8428727;
`git status --porcelain` empty; `python3 -I tools/age_check.py` exit 0 (791 checks). `pgrep -f 'claude|codex'`
listed 4 processes: this session (pid 1184548, cwd AGE), another Claude Code session started 06:19Z with cwd AGE
(pid 1180053), Codex app-server with cwd `/home/administrator` (pid 1179634), and a transient shell. That the
pid 1180053 session is the read-only SA (Opus) session is INFERRED (model not observable); no sign of anyone
editing the directory (clean `git status`).

**Commits:** X = 2060153f4c094418bb15b48cc4a24a0179ec904f (task proposed). DEC-20261207-003 binds X.

**T1 — v1.2 against v1.1 (VERIFIED, `verify_v12.py`, run before the rest of the work; output):**

```text
PASS v1.2 has LF only
PASS v1.2 is valid UTF-8; ends with newline: True
PASS v1.2 '## Level 1' .. before '## Level 3' is byte-identical to v1.1 (6892 bytes)
hunk replace v1.1[1:1] -> v1.2[1:1]
hunk replace v1.1[3:3] -> v1.2[3:3]
hunk replace v1.1[5:5] -> v1.2[5:5]
hunk insert  v1.1[90:89] -> v1.2[90:108]
hunk insert  v1.1[153:152] -> v1.2[172:173]
hunk replace v1.1[229:229] -> v1.2[250:250]
PASS removed non-blank lines = exactly: v1.1 title, Status, Revision scope, 'Invalid or forged' bullet (4 lines)
PASS all 19 added non-blank lines occur verbatim in the Owner text stored in TASK-002 Plan (A1-A4)
PASS A2 heading added once
PASS A3 paragraph added once
PASS A4 bullet added once
PASS A1 title added once
v1.1 sha256 61bc501616e4837f3676c3c9a43225ddffa5aba823e5bb804fe61562a329c649
v1.2 sha256 9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419
RESULT ALL PASS
```

**T1 — Levels 1–2 after regeneration with `tools/age_split.py` (VERIFIED):**

```text
L1_constitution.md body identical to Phase 1 file: True | body sha256 67edf37016b6a36432c1f2218d8fee7c09ac5d0c1ab99c1230e9fe0ae2d9bb74
L2_domain.md body identical to Phase 1 file: True | body sha256 4327cc9aec34b11f6284176f73434c51e25e130331684fe2d94d05c97b1e8c9d
L1+L2 bodies == v1.1 span '## Level 1'..'## Level 3': True
```

`age_split.py` run twice gives identical files (sha256 compared). Only the front matter of L1/L2 changed
(`framework_version`, `source`, `source_sha256`, `state` removed); their bodies are byte-identical.

**Validator, `python3 -I tools/age_check.py` (VERIFIED, exit 0):**

```text
[ok] governance
[ok] registries
[ok] records
[ok] secrets
passed checks: 841, failures: 0
source_sha256: 9648977463478042c30d4a529a64893088ea5879cbb60779a8dbf68d320cb419
HEAD: 2060153f4c094418bb15b48cc4a24a0179ec904f
```

**Tests, `python3 -I tools/test_age_check.py` (VERIFIED, 21 tests; includes `test_baseline` and `test_known_limit_consistent_rewrite_passes`):**

```text
----------------------------------------------------------------------
Ran 21 tests in 8.056s

OK
```

**Removed mechanisms (VERIFIED, `grep -rn` over the repository without `.git`):** no `released_commit`,
`sen05:age:current`, `records/handoffs`, `state: design-baseline` or `owner-directed` outside `records/` and
`governance/source/` (inside `records/` they remain only in the verbatim Plan above and as `mode: owner-directed`
in TASK-20261207-001, kept as history). No `P2`/`P3` outside `records/decisions/`, the tests and the verbatim Plan.
`design/` holds 3 files. `records/handoffs/` held only `.gitkeep` before it was removed.

**Outside the AGE directory (this session's actions VERIFIED; effects of other actors UNKNOWN):**
`git -C ~/Desktop/wisdom_engine --no-optional-locks status --porcelain | wc -l` = 61 (reference value given
by the Owner: 61; recorded, not interpreted). `ss -ltn | grep 6381` empty (exit 1). No command was run against
Redis 6379/6380, services, SSH or the network. `git remote -v` empty; `git tag` empty; branches: `main` only.

## Open questions and blockers

None block review. Choices the IE made that go slightly beyond the literal text; the Owner may reverse them:

1. Role cards: `governance_version` set to "1.2" (the plan only named `card_version` and `status`).
2. `registry/systems.yaml`: the OG8 Claude Code line was split in two; "Codex processes also present" kept as its own line.
3. `records/README.md`: the sentence "Redis may cache these records" replaced by "Records are not published to Redis"
   (consistent with `design/redis_6381.md`); `registry/README.md` and the SA card no longer mention handoff records.
4. `tools/age_check.py`: a `git-commit` subject must be a full hex hash (guards the git call); a missing role card is
   reported once instead of crashing the later checks.
5. Dangling references in records that must not be rewritten: RISK-009 (design/task_management.md), RISK-011
   (design/approval_and_decisions.md) and TASK-20261207-001 (design/phase2_plan.md) point to files removed from `design/`;
   they remain readable in git at commit 6a2bb85.
6. The "AI Architect" wording remains in the older CHANGELOG entries and in DEC-20261207-001, as instructed.
7. DEC-20261207-003 evidence (b): the exact receipt time of the Owner's message was not recorded; it lies between
   09:00:30Z (session start) and 09:04:41Z (first command).

## Handoff

Work is complete and committed in Y; nothing is left uncommitted. Next step: the Owner reviews commit Y and
accepts or rejects it by hash. Do not: create DEC-20261207-004, create the branch `released`, mark TASK-20261207-001
or TASK-20261207-002 `done`, or touch Redis, services or anything outside this directory before that approval.

## Log

DEC-20261207-001 và DEC-20261207-002 giữ nguyên hoàn toàn.
4. Các bước
T0 — Mở task và ghi phê duyệt
Tạo records/tasks/TASK-20261207-002-phase1-correction.md theo records/templates/task.md (không có trường mode):
module: AGE, class: D3, status: proposed, owner_role: Owner;
assignee: {role: IE, instance: "IE session (Sonnet)", session: null}, approval: null;
workspace: {path: "~/Desktop/sen05_age", branch: main, base_revision: 6a2bb8560e78f62c779d6e9d73e4f412a8428727};
scope lấy từ mục 2; acceptance_criteria lấy từ mục 5;
mục ## Plan: chép nguyên văn toàn bộ tin nhắn này, từ dòng phê duyệt của Owner đến hết.
Commit X: "TASK-20261207-002 proposed (plan as given by the Owner)".
Tạo records/decisions/DEC-20261207-003-approve-phase1-correction.md:
class: D3, status: approved, module: AGE;
proposer: {role: SA, instance: "SA session (Opus) on OG8", session: null, host: OG8};
approver: {role: Owner, identity: "System Owner"};
provenance.level: P1, provenance.evidence có hai trích dẫn:
(a) "Tôi đồng ý về cơ bản với kế hoạch hiệu chỉnh Phase 1 và nội dung Governance v1.2 trong Phụ lục A." — Owner, trong SA session, 2026-12-07T08:48:43Z, được SA chuyển lại trong prompt này;
(b) câu phê duyệt Owner viết ở dòng đầu tin nhắn này, kèm thời điểm bạn nhận được;
subject_revision: {kind: git-commit, value: <X>};
scope: "Phase 1 correction as specified in TASK-20261207-002 Plan, including governance v1.2 text (Appendix A). Excludes Phase 2 deployment.";
related: [TASK-20261207-002, DEC-20261207-001, DEC-20261207-002].
TASK-002: approval: DEC-20261207-003, status: in_progress, thêm dòng Log.
T1 — Governance v1.2
Tạo governance/source/SEN05_AGE_Governance_v1.2.md = bản sao v1.1 với đúng A1–A4 (Phụ lục A); ngoài ra giữ nguyên từng byte (UTF-8, LF).

git mv governance/source/SEN05_AGE_Governance_v1.1.md governance/source/history/.

Kiểm bằng Python:

phần từ ## Level 1 đến trước ## Level 3 của v1.2 trùng từng byte với v1.1;
diff v1.1 và v1.2 chỉ chứa A1–A4.
Lưu kết quả làm bằng chứng.

governance/source/SOURCES.md:

giữ các dòng cũ, sửa path của v1.1 thành history/… và đánh dấu "superseded";
thêm dòng v1.2 kèm SHA-256 và nguồn gốc: "Drafted by the SA session (Opus) in the Phase 1 correction plan; Owner approved Appendix A on 2026-12-07 (DEC-20261207-003). Attributed, not authenticated."
VERSION:

đặt version: "1.2", supersedes: "1.1", source, source_sha256, source_received: "2026-12-07", repo_schema: "0.2";
xóa state và owner_signed_release;
thêm comment: # Approval status is not stored in this file: see git branch 'released' and records/decisions/.
Viết tools/age_split.py (stdlib + PyYAML, tất định, chỉ ghi vào governance/levels/):

đọc nguồn trong VERSION;
cắt tại các heading ## Level 1 … ## Level 5 và ## Technical design; phần trước ## Level 1 là preamble;
ghi 7 file với tên và id/title như hiện tại;
front matter gồm id, title, framework_version, source, source_sha256, source_lines, body_sha256, verbatim: true (không có state), rồi đến thân byte-exact.
Chạy tool để sinh lại 7 file.

governance/README.md:

cập nhật bảng số dòng;
mục Change process: dùng tools/age_split.py; một bản trở thành hiệu lực khi Owner duyệt đúng commit đó và branch released trỏ tới nó; bỏ câu về state;
sửa thành "Levels 1–2 are identical in v1.0, v1.1 and v1.2".
T2 — Vai trò và thẩm quyền
registry/roles.yaml:
thêm role:
- id: Advisor
  name: External Architecture Advisor
  kind: ai
  scope: advisory to the Owner
  default_model: null
  approves: []
  responsibilities: ["Advise the Owner on architecture and governance"]
  must_not: ["Approve decisions", "Execute changes"]
  card: null
thêm vào note: "Pilot: the Owner approves D2 and D3 directly; the SA reviews D2 and recommends (Level 4, Approval provenance)."
roles/cards/SA.md:
trong mục Authority thêm dòng: "Pilot: the Owner approves D2 and D3 directly; the SA reviews D2 and recommends (Level 4, Approval provenance).";
MA.md mục Authority: "Proposes D2 (pilot: to the Owner, with SA review) and D3 (to Owner)…".
roles/cards/IE.md mục Handoff: thay records/handoffs/ bằng "the ## Handoff section of the task file".
Cả 3 thẻ: xóa dòng status: draft …, đặt card_version: "0.2".
Thay "AI Architect" bằng "External Architecture Advisor" trong README.md, CHANGELOG.md (chỉ mục mới) và design/. Không sửa trong records/ và governance/source/.
T3 — Records
records/templates/decision.md: comment của provenance đổi thành # P0 none | P1 Owner instruction recorded with date and quote (attributed, not authenticated). Agents never create approvals.
records/templates/task.md:
xóa dòng mode;
thêm mục ## Handoff (trạng thái, file chưa commit, việc tiếp theo, điều không được làm), đặt trước ## Log.
Kiểm records/handoffs/ chỉ có .gitkeep, rồi xóa thư mục và records/templates/handoff.md.
records/README.md:
bỏ dòng handoff trong bảng và trong danh sách trạng thái;
thay quy tắc 3 bằng: "Approvals: an agent records only an approval the Owner actually gave, with date and quote (provenance P1: attributed, not authenticated). Agents never create, edit or upgrade an Owner approval. Decisions are never deleted or rewritten; a later decision supersedes or revokes them.";
thêm dòng: "Handoff: the ## Handoff section of the task file."
TASK-20261207-001:
giữ nguyên front matter (kể cả mode, là lịch sử) trừ updated;
dưới ## Evidence, giữ dòng cũ và thêm:
output của validator;
kết quả chạy tools/test_age_check.py;
kiểm tra ranh giới: "SA review 2026-12-07: in 06:02–06:15 UTC the only files changed outside the AGE directory were the Phase 1 session scratchpad, the XFCE desktop icon cache and WE we_run.log (written by we-worker); method: file mtimes (INFERRED attribution)";
Log: "2026-12-07: evidence added by IE under TASK-20261207-002; mode field retired in repo_schema 0.2, kept here as history."
RISK-011: cập nhật updated; thêm trước ## Log:
## Update 2026-12-07 (SA review)
The validator checks internal consistency only. A session can rewrite governance text, slices and digests consistently and the validator still passes (tools/test_age_check.py, test_known_limit_consistent_rewrite_passes). The only check against what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).
kèm một dòng Log.
Tạo records/risks/RISK-017-single-copy-age-repo.md theo template:
title "AGE repository exists as a single copy on OG8", category operations, severity medium;
evidence {status: VERIFIED, observed: "2026-12-07", method: "git remote -v empty; repository only under ~/Desktop/sen05_age; VM backup UNKNOWN"};
affects [OG8, AGE], principles [C04, DP05], follow_up_owner Owner, pilot_handling depends;
Handling: "The Owner keeps an independent copy outside OG8 before Phase 2 (Owner direction 2026-12-07)." cùng câu chuẩn "Recording a risk does not authorize changing any live system."
RISK-008: cập nhật updated; thêm Log: "2026-12-07: WE auto-memory also holds an outdated AGE note (v1.0, 'CHƯA làm gì', written 05:39 UTC). Not changed by AGE; for Phase 4 migration."
T4 — Registry (registry/systems.yaml)
Các host OE, og18, BO20, AEN và Redis og18-6380: đặt verification.status: INFERRED; thêm notes ghi phần nào VERIFIED (danh tính/kết nối) và phương pháp, giữ nguyên method cũ.
OG8 services: dòng Claude Code thành "Claude Code via the VS Code Remote extension; auto-updates (2.1.325 → 2.1.337 observed on 2026-12-07); recheck before hook work".
access_paths thêm:
- from: HOST
  to: [OG8]
  mechanism: "RDP :3389"
  verification: {status: VERIFIED, observed: "2026-12-07", method: "ss on OG8 (established from 10.11.12.5)"}
và một dòng tương ứng trong HOST.observed_activity.
T5 — Validator tools/age_check.py (giữ chỉ đọc)
Bỏ kiểm state và owner_signed_release.
PROVENANCE = {"P0", "P1"}.
CLASS_APPROVERS["D1"] = {"MA", "Owner"}.
Bỏ handoffs khỏi RECORD_DIRS và ID_FORMAT.
Decision đã approved:
subject_revision.kind == "sha256" → giá trị phải bằng SHA-256 của một file trong git ls-files;
kind == "git-commit" → git -C <root> cat-file -e <value>^{commit} phải thành công.
Số dòng digest khớp trong SOURCES.md phải bằng số file *.md dưới governance/source/** (trừ SOURCES.md).
Cuối output in source_sha256: <…> và HEAD: <git rev-parse HEAD>.
T6 — Test tools/test_age_check.py
unittest stdlib. Mỗi test shutil.copytree repo (kể cả .git) vào tempfile.TemporaryDirectory(), áp một đột biến, chạy [sys.executable, "-I", "<tmp>/tools/age_check.py", "<tmp>"].
test_baseline → exit 0.
Các đột biến phải fail (exit 1):
sửa lát cắt; giả body_sha256; sửa nguồn;
D3 do MA duyệt; P3; approved với P0; subject sha256 ngẫu nhiên; git-commit không tồn tại;
task trỏ DEC không có; nhãn bằng chứng sai;
bí mật dạng requirepass, password: '…', dòng ACL có >password;
dependency lạ; trùng ID; thiếu thẻ IE; instance active; related ID lạ;
dòng SOURCES.md bị đổi định dạng.
test_known_limit_consistent_rewrite_passes: sửa một câu trong C01, cập nhật nhất quán mọi digest (nguồn, lát cắt, VERSION, SOURCES) → assert exit 0. Docstring: giới hạn đã biết, xem RISK-011.
Chạy: python3 -I tools/test_age_check.py.
T7 — Design, README, CHANGELOG
Tạo design/approval_and_tasks.md (≤ ~90 dòng) từ approval_and_decisions.md + task_management.md:

(1) câu hỏi phân loại D1–D3 và bảng ví dụ WE, giữ nguyên nhưng D2 ghi "SA; in the pilot the Owner approves, SA reviews";
(2) các trường DEC, P0/P1 và quy tắc phê duyệt ở mục 3;
(3) vòng đời task: bảng trạng thái và ai chuyển;
(4) bốn kiểm tra trước khi sửa;
(5) handoff trong file task;
(6) Later, mỗi mục một dòng: Owner signing key và verifier, ngưỡng Lightweight, lock trong Redis, Codex.
Xóa hai file cũ.

Viết lại design/redis_6381.md theo Phụ lục B. Xóa design/publication_and_bootstrap.md và design/phase2_plan.md.

Rút gọn design/session_integration.md:

giữ bảng sự kiện và thêm dòng về phiên bản tự cập nhật;
lệnh khởi chạy theo vai trò;
SessionStart → tools/age_redis.py context --role <ROLE> [--task <TASK-id>] (mandatory context, Phụ lục B);
UserPromptSubmit → nếu commit trong sen05:age:version khác commit lúc khởi động thì báo và liệt kê key đã đổi;
mục "Later": PreToolUse, settings theo vai trò, Codex qua AGENTS.md.
README.md:

Status: "Phase 1 — Governance Foundation, corrected (TASK-20261207-002); awaiting Owner acceptance.";
cập nhật bảng Layout (3 tài liệu design, tools/age_split.py, tools/test_age_check.py);
thêm mục:
## Security reality (pilot)

- All AI sessions on OG8 run as one Linux user: any session can read or change this repository, SSH keys, Redis passwords and other sessions' files (RISK-001).
- Role boundaries are behavioural instructions. Redis ACLs and `tools/age_check.py` prevent accidents, not deliberate misuse.
- Git history gives traceability, not identity; commit authors are labels (RISK-011).
- The Owner approves significant changes directly; records quote the Owner and are attributed, not authenticated. No agent records an approval the Owner did not give.
- The only check that governance text matches what the Owner approved is the Owner comparing the SHA-256 printed by the validator with an Owner-held copy (RISK-017).
CHANGELOG.md: mục mới "1.2 / repo_schema 0.2 — Phase 1 correction (TASK-20261207-002)", liệt kê ngắn những gì đã thêm, sửa, gỡ.

T8 — Kiểm chứng, commit, dừng
Chạy và lưu tóm tắt vào ## Evidence của TASK-002:

python3 -I tools/age_check.py (exit 0, có SHA-256 và HEAD);
python3 -I tools/test_age_check.py (toàn bộ OK);
kết quả kiểm L1/L2 và diff ở T1.3;
grep không còn released_commit, sen05:age:current, records/handoffs, state: design-baseline, owner-directed ngoài records/ và governance/source/; không còn "P2"/"P3" ngoài records/decisions/ và tests;
ngoài AGE không đổi: git -C ~/Desktop/wisdom_engine --no-optional-locks status --porcelain | wc -l (ghi số, so với 61, không suy diễn), ss -ltn | grep 6381 rỗng.
TASK-002: status: review, thêm Log. Commit Y: "Phase 1 correction (TASK-20261207-002)".

Báo cáo cho Owner:

danh sách file đã đổi;
bằng chứng, mỗi ý gắn nhãn VERIFIED / INFERRED / UNKNOWN;
những gì chưa làm được;
hash X, Y; SHA-256 của v1.2.
Sau đó dừng.

Chỉ khi Owner, trong session này, duyệt rõ ràng commit Y bằng hash:

tạo DEC-20261207-004 (class D3, subject git-commit Y, evidence trích nguyên văn lời Owner kèm thời điểm, scope "Accept corrected Phase 1; Y becomes the released governance revision");
git branch released Y;
TASK-001 và TASK-002 → done kèm Log;
commit Z.
Không làm bước này khi chưa có lời duyệt đó.

Nhắc Owner tự tạo bản sao độc lập trước Phase 2 (việc của Owner, IE không làm). Từ máy Owner:

git clone administrator@10.11.12.8:Desktop/sen05_age sen05_age_owner
git -C sen05_age_owner rev-parse released
sha256sum sen05_age_owner/governance/source/SEN05_AGE_Governance_v1.2.md
So kết quả với Y và với SHA-256 trong báo cáo.

5. Acceptance criteria
v1.2 chỉ khác v1.1 ở A1–A4; L1/L2 trùng từng byte; 7 level được sinh lại bằng tools/age_split.py; validator exit 0.
tools/test_age_check.py pass toàn bộ, gồm test giới hạn đã biết.
DEC-001/002 không đổi; DEC-003 trích lời thật của Owner; không có DEC-004 hay branch released khi Owner chưa duyệt Y.
design/ còn 3 file; không còn tham chiếu tới các cơ chế đã gỡ.
Không có thay đổi ngoài ~/Desktop/sen05_age; không remote, không tag; không có gì được triển khai.
Phụ lục A — Văn bản v1.2 (Owner đã duyệt; chép nguyên văn)
A1. Preamble — thay tiêu đề, đoạn Status và đoạn Revision scope của v1.1 bằng:

# SEN05 — AI Governance Framework v1.2

Status: Governance text for the AGE pilot. Supersedes v1.1. Levels 1 and 2 are unchanged. Approval is given directly by the System Owner and recorded as attributed, not cryptographically authenticated. AGE is not yet deployed; technical controls remain subject to verification and staged approval.

Revision scope: retain the five levels and the separate Redis instance on OG8:6381; add systems thinking and simplicity principles; state that the External Architecture Advisor is advisory only; align the approval acceptance gate with direct Owner approval in the pilot, without signatures, complex authentication or autonomous agent coordination.
A2. Level 3 — chèn ngay trước dòng ### Infrastructure Registry — initial baseline:

### Systems thinking and simplicity

AGE exists to support the development of the SEN05 trading system; it is not an end in itself.

Before a significant change, state briefly:
1. Purpose: which objective in the Level 2 hierarchy it serves.
2. Boundary: which modules, data flows, interfaces and owners it touches.
3. Effects: downstream consequences, feedback loops, delays and failure modes.
4. Evidence: what is verified, inferred or unknown.
5. Reversibility: how the change is verified and undone.

- Minimum Necessary Complexity: build only what a current, stated need requires.
- KISS: prefer the simplest design that meets the need and can be verified.
- YAGNI: defer mechanisms for anticipated needs until evidence shows they are needed.
- DRY: state each rule or fact once, in its authoritative place, and refer to it.
- Proportional Reasoning: scale analysis, process and controls to impact and reversibility.

Remove governance mechanisms that do not improve correctness, safety or coordination.
A3. Level 4 — chèn ngay sau đoạn kết thúc bằng "Role identity, not model capability, grants authority." (trước ### Decision authority):

The External Architecture Advisor advises the Owner on architecture and governance. It holds no approval or execution authority; its recommendations are inputs to Owner decisions.
A4. Technical design, Acceptance gates — thay bullet bắt đầu bằng "Invalid or forged approval evidence" bằng:

- Approval records name the Owner's instruction, the exact revision and the scope; during the pilot they are attributed, not authenticated. Demonstrate the limits of same-user guardrails. Do not claim security against a process with unrestricted shared-user access.
Phụ lục B — Nội dung cho design/redis_6381.md (chỉ là tài liệu; triển khai ở Phase 2)
Điều kiện trước Phase 2:
Owner cấp phép D3 riêng;
branch released tồn tại;
Owner đã giữ bản sao repo độc lập ngoài OG8 và đã đối chiếu commit và SHA-256 (RISK-017).
Dịch vụ:
user unit ~/.config/systemd/user/age-redis.service: Type=notify; ExecStart=/usr/bin/redis-server %h/.config/sen05_age/redis6381.conf; ExecStartPost=/usr/bin/python3 -I %h/Desktop/sen05_age/tools/age_redis.py publish; Restart=on-failure; WantedBy=default.target;
không cần sudo;
giới hạn: mọi phiên của user dùng chung đều dừng, sửa hoặc đọc được unit, config và mật khẩu.
Config: port 6381, bind 127.0.0.1, protected-mode yes, supervised systemd, databases 1, maxmemory 64mb, maxmemory-policy noeviction, save "", appendonly no, dir ~/.local/state/sen05_age, aclfile ~/.config/sen05_age/users.acl.
ACL:
default off;
age-writer ~sen05:age:* +@all -@dangerous;
age-reader ~sen05:age:* +@read +ping;
kiểm bằng ACL DRYRUN;
mật khẩu sinh lúc cài, lưu ~/.config/sen05_age/{writer,reader}.pass (mode 600), không in ra, không commit. Chúng chỉ chặn ghi nhầm.
Client:
redis-cli 8.0.5 có sẵn, gọi qua subprocess;
mật khẩu truyền qua biến môi trường REDISCLI_AUTH, không bao giờ qua tham số; tên user qua --user;
không tự viết client, không thêm thư viện;
Phase 2 phải kiểm thực tế việc kết hợp --user với REDISCLI_AUTH.
Versioning:
VERSION (phiên bản framework) + commit git;
branch released = commit Owner đã duyệt (có DEC), chỉ dời khi có phê duyệt mới;
publish luôn đọc file qua git show released:<path>, không bao giờ từ working tree.
Key phẳng (sen05:age:):
constitution, domain, system, roles, protocol (thân L1–L5);
registry:systems, registry:modules, registry:roles;
card:SA, card:MA, card:IE;
version: JSON {framework_version, commit, published_at, keys: {key: sha256}}.
Publish (nguyên tử):
một lệnh redis-cli --user age-writer EVAL "for i=1,#KEYS do redis.call('SET', KEYS[i], ARGV[i]) end return #KEYS" <n> <keys…> <values…>, trong đó version là key cuối;
mỗi value < 100 KB (lớn nhất hiện tại khoảng 11 KB), nếu vượt thì dừng;
sau đó đọc lại và so SHA-256;
key cũ không nằm trong version.keys thì người đọc bỏ qua, không cần logic xóa.
Đọc (nhất quán):
một lệnh redis-cli --user age-reader --json MGET sen05:age:version <keys…>;
kiểm SHA-256 từng value theo version.keys; lệch → coi như Redis không sẵn sàng.
tools/age_redis.py (Phase 2, stdlib + redis-cli) có 3 lệnh:
publish: giải nén released (git archive) vào thư mục tạm, chạy age_check.py trên đó, sau đó EVAL rồi đọc lại;
check: so Redis với released, exit 0/1;
context --role <SA|MA|IE> [--task <TASK-id>] [--doc <key>], in mandatory context:
với mọi vai trò: phiên bản và commit, toàn văn L1 (constitution), L2 (domain), L4 (roles) và thẻ vai trò;
SA: thêm L3 (system);
MA/IE có --task: thêm file task và bản ghi module trong registry/modules.yaml (đọc từ working tree, có nhãn working tree);
--doc để lấy thêm khi cần;
đầu output ghi SOURCE: redis hoặc SOURCE: files (Redis unavailable) (đọc từ released qua git) và tổng số ký tự.
Recovery:
restart (kể cả do cập nhật gói) → ExecStartPost publish lại;
flush hoặc hỏng → chạy publish;
Redis tắt → context dùng file (có nhãn);
mất repo → bản sao của Owner (RISK-017).
Nghiệm thu Phase 2:
Chỉ lắng nghe 127.0.0.1:6381.
User default bị từ chối.
Reader không SET được.
publish rồi check = 0.
systemctl --user restart age-redis rồi check = 0.
FLUSHALL, publish, check = 0.
Dừng Redis → context có nhãn files.
context --role IE --task <id> chứa toàn văn L1, L2, L4, thẻ IE và task.
redis-server và redis6380 giữ nguyên MainPID và ActiveEnterTimestamp (systemctl show).
Rollback: systemctl --user disable --now age-redis; xóa unit file, ~/.config/sen05_age, ~/.local/state/sen05_age. Repo không bị ảnh hưởng.
```

## Evidence

(filled in at the end of the task)

## Open questions and blockers

None recorded at creation.

## Log

- 2026-12-07: created (proposed) by IE session (Sonnet) from the Owner's message, as given. Owner's approval
  is recorded separately in DEC-20261207-003 after this commit.
- 2026-12-07: approved by the Owner, recorded in DEC-20261207-003 (P1, subject = commit 2060153); status set to in_progress by the IE session.
- 2026-12-07: all steps T0–T8 done; evidence recorded; status set to review by the IE session. Awaiting Owner review of commit Y.
