---
id: TASK-20261208-004
type: task
title: "AGE v1.4: legacy clean-up and portable release package for Linux and Windows (candidate stage; acceptance on OG8, then BO20)"
module: AGE
class: D3
status: proposed
owner_role: MA
assignee: {role: IE, instance: null, session: null}
approval: null                # DEC-20261208-009 once the Owner approves it
workspace:
  path: /home/administrator/Desktop/sen05_age_worktrees/TASK-20261208-004
  branch: task/TASK-20261208-004-v14
  base_revision: null         # main at the approval commit of DEC-20261208-009; set by the MA at approval
scope:
  allowed:
    - "git worktree add of the workspace path above with the new branch above from base_revision; commits only on that branch (author 'IE (Sonnet 5.5)')"
    - "In the branch: create, modify, move or delete exactly the files listed in Plan section 3, and nothing else"
    - "Independent test repositories (git clone --no-local of the branch) in the IE session scratchpad or ~/.cache/age_v14_test/; inside them only: create and move `released`, build packages"
    - "Unit tests with HOME (and LOCALAPPDATA in Windows-path tests) set to a temporary directory; `install`, `rollback`, `uninstall` only with such a temporary HOME"
    - "Isolated integration tests on OG8: nested `claude -p` (Claude Code 2.1.339) with `--setting-sources project,local` and `--settings <file inside a test directory>`, working directory inside a test directory, `--strict-mcp-config` with a local test MCP server; model haiku is enough. The real user hooks (v1.3) must not run in these sessions; the IE proves it in Evidence"
    - "Nested test sessions keep their state only inside the temporary install directory of the test"
    - "Read only: the real AGE repository, its refs and the listing of ~/.local/state/sen05_age; WE (git rev-parse, git --no-optional-locks status only); systemctl --user show / systemctl show for MainPID of redis-server, redis6380, age-redis; sha256sum of ~/.claude/settings.json; ss -ltn"
    - "In the main checkout ~/Desktop/sen05_age: edit only this task file (status, assignee, Evidence, Open questions, Handoff, Log) and commit it with git commit --only <this file>"
  forbidden:
    - "Any change of refs `main` or `released` in the real repository or in any repository sharing its refs (its worktrees): git branch -f, update-ref, merge, reset, rebase, stash, push, any --force, gc --prune"
    - "Writing ~/.claude/settings.json, ~/.claude/settings.local.json, ~/.claude.json, managed settings, or any .claude/settings*.json outside the branch and test directories; running install, rollback or uninstall with the real HOME; writing ~/.local/share/sen05_age"
    - "Stopping, starting or editing age-redis.service; any Redis command; ~/.config/sen05_age; Redis 6379/6380; writing or deleting ~/.local/state/sen05_age, ~/.cache/age_v13_*, the TASK-20261208-003 worktree or branch"
    - "The WE repository, its worktrees and its settings (MA-WE items, Plan section 9); trading data and services; SSH; BO20; network beyond Claude Code itself"
    - "Editing governance/levels/* by hand (only tools/age_split.py from the v1.4 source); any change of the bodies of L1-L4; a v1.4 source other than the bytes with SHA-256 508b03ec…85c5"
    - "records/** or catchup.md in the branch (those live on main only)"
    - "Anything not in the Plan: no command beyond those of Plan section 4, no hook event beyond SessionStart, UserPromptSubmit and PreToolUse, no environment variable or file that bypasses a check, no new role, no service, no database, no sync or remote mechanism"
    - "Starting the deployment stage (Plan section 6)"
acceptance_criteria:
  - "Tiers are reported separately: [U] unit, [I] isolated integration on OG8, [D-OG8] deployment on OG8, [B] BO20. The candidate stage is complete when every [U] and [I] criterion passes; [D-OG8] and [B] need a later Owner decision. No criterion is reported as passed on inference"
  - "AC01 [U] Governance only from the installed release: with git absent from PATH and no AGE repository, parts 1-4, `get` and `role` work and inject the package files' bodies byte for byte; tools/age.py contains no Redis client, credential path, port 6381, ssh or age_remote reference (grep in Evidence)"
  - "AC02 [U] Integrity: an installed file changed, missing or not in the manifest's list, or a manifest whose SHA-256 differs from the digest recorded at install, gives `AGE GOVERNANCE NOT LOADED`, no load marker, and the gate denies"
  - "AC03 [U] install: refused without `--expect <sha256>` or when the package's manifest digest differs, nothing written; refused when settings.json is not a JSON object; foreign keys and foreign hooks kept by value (JSON compare before/after without AGE entries); the v1.3 entries (tools/age_redis.py, with or without --global) replaced; a second run changes nothing; byte-exact timestamped backup; atomic write; the generated commands are correct for Linux and for Windows (platform and paths injected: forward slashes, quoted interpreter path, `|| exit 2` on the gate only)"
  - "AC04 [U] rollback swaps current and previous and the recorded digest follows; without previous it changes nothing and prints how the first switch is undone (Plan section 7); uninstall removes only AGE entries, keeps a backup and the state; verify then reports not installed; verify exits 0 only when files, manifest, digest, hooks and interpreter are all in order"
  - "AC05 [U] Kept behaviour, ported from tools/test_age_redis.py: load completeness over parts 1-4 of one load; gate allows before a role only the exact role command of its own session id (new form `<python> -I <age.py> role <ROLE> <session_id>`) and denies the variants of TASK-20261208-003 AC03; designation exactness, nested-Claude refusal with the process chain injected for Linux (/proc) and Windows (Toolhelp32 snapshot); `role`; legacy and corrupt state; version change gives AGE UPDATE; every hook output under 9,500 characters for AGE, WE (fixture), a worktree and an unregistered workspace, with the v1.4 text"
  - "AC06 [U] Reality: hostname matched case-insensitively (vm-og -> OG8, VM-BO20 -> BO20); git missing -> branch, HEAD and changed files UNKNOWN; a folder that is not a repository says so; a worktree reads catchup.md of its main checkout; missing catchup.md -> CATCHUP UNKNOWN plus how to create it (Plan section 4), and no file is written"
  - "AC07 [U] In the AGE repository workspace, part 4 says when refs/heads/released differs from the installed release commit (information only, never a load source)"
  - "AC08 [U] State lives under the install directory; every prompt touches the session's state file; files untouched for 30 days are pruned at SessionStart; a file touched within 30 days is never removed; ~/.local/state/sen05_age is never read or written"
  - "AC09 [U] build: refuses unless the validator passes on a clean clone of `released`; two builds of one commit give the same MANIFEST.json and zip bytes; the zip holds exactly the whitelist of Plan section 2; the package digest is SHA-256 of MANIFEST.json. age_check exit 0 on the branch; tools/test_age_check.py passes with the nit fixed; v1.4 source SHA-256 508b03ec…85c5; L1-L4 bodies byte-identical to v1.3"
  - "AC10 [I] Nested sessions with the test package (real user hooks excluded and shown to be excluded): without a role Bash, Read, Edit, Write, a local MCP tool and a subagent's Bash and Read are denied; the exact role command runs and refuses (nested); missing interpreter, a crashing tool and a hang inside the tool are denied; /compact reloads parts 1-4 with a complete load; a session id with no state (old session resumed) gets parts 1-4 through the prompt fallback and ROLE NOT SET; reinstalling a newer test package between turns gives AGE UPDATE"
  - "AC11 [I] Handoff: session A writes `## Now` of a test workspace catchup.md; a new independent session B shows that text in part 4"
  - "AC12 [I] Tokens: input plus cache-creation tokens from Claude Code usage of nested sessions in one test folder, without AGE, with v1.3 (test clone) and with the v1.4 package; the difference and the share of each part reported; no part injected twice in one session (transcript check)"
  - "AC13 [I] Gate latency p95 under 300 ms over at least 50 calls"
  - "AC14 [I] No interference, before/after: real main and released hashes, SHA-256 of ~/.claude/settings.json, WE HEAD and status line count, MainPID of redis-server, redis6380 and age-redis, ~/.config/sen05_age list and mtimes, listing of ~/.local/state/sen05_age; branch diff has no records/ or catchup.md"
  - "[D-OG8] (later Owner decision): preconditions of Plan section 6 met; install from the approved zip with `--expect`; verify passes; Owner sessions in VS Code: governance once, REALITY right, role flow, handoff between two sessions, /compact, resume of an old session; WE workspace shows the WE record and WE catchup; tokens measured on the real install; Redis 6379/6380 MainPIDs unchanged; after Owner acceptance the clean-up of Plan section 6 is done and checked (no 6381 listener, no age-redis unit, no ~/.config/sen05_age, no tools/age_redis.py reference in any settings file)"
  - "[B] (same later decision, after OG8 acceptance): the same zip and digest on BO20 with install.cmd; verify passes; REALITY shows BO20 / VM-BO20 and the workspace; role flow; missing interpreter, crash and hang denied by the real Windows Claude Code (test settings through --settings and --setting-sources in a scratch folder, real settings untouched); /compact and resume; handoff between two sessions; tokens; rollback and uninstall keep non-AGE settings identical; no Redis or SSH used"
created: "2026-12-08"
updated: "2026-12-08"
related: [DEC-20261208-009, DEC-20261208-008, TASK-20261208-003, RISK-001, RISK-010, RISK-011, RISK-017]
---

## Plan

Nguồn: chỉ thị Owner "AGE Clean-up & Portable Packaging" (2026-12-08), khảo sát của MA-AGE session d8b728d9
(DEC-20261208-009 Context), và phê duyệt định hướng của Owner cùng ngày (4 câu trả lời và các yêu cầu bổ sung). Đây
là kế hoạch đề xuất. Chưa được phê duyệt triển khai.

### 1. Mục tiêu

Copy → Install → Open Claude → Assign Role → Work → Handoff, giống nhau trên OG8 (Linux) và BO20 (Windows).
Không làm suy giảm năng lực đã kiểm chứng của v1.3: nạp L1–L5 đầy đủ, áp dụng liên tục, role do Owner chỉ định,
gate trước mọi tool, REALITY, catchup.md, kiểm tra version, SessionStart/resume/compact, fail-closed, tiết kiệm token.

### 2. Package và cài đặt

Tên file: `sen05_age-<version>-<commit7>.zip`. Chỉ chứa các file trong whitelist sau, lấy từ cây của `released`:

| Trong package | Nguồn trong repo |
|---|---|
| `age.py` | `tools/age.py` |
| `install.sh`, `install.cmd`, `README.md` | `package/` |
| `VERSION` | `VERSION` |
| `governance/levels/*.md` (7 file) | giống vậy |
| `roles/conventions.md`, `roles/cards/{SA,MA,IE}.md` | giống vậy |
| `registry/{systems,modules,roles}.yaml` | giống vậy |
| `MANIFEST.json` | sinh ra khi build |

- `MANIFEST.json` có schema, framework, `source_sha256`, `released_commit` và `{path: sha256}` của mọi file kể trên.
  Khóa được sắp xếp và không có thời điểm build, nên build lại vẫn ra cùng bytes.
- **Package digest** là SHA-256 của `MANIFEST.json`. Owner phê duyệt giá trị này và nhập nó khi cài.
- Thư mục cài cho từng tài khoản: Linux dùng `~/.local/share/sen05_age/`, Windows dùng `%LOCALAPPDATA%\sen05_age\`.
  Bên trong có:
  - `current/` và `previous/`;
  - `state/` (session);
  - `install.json`: digest đã duyệt, đường dẫn interpreter, thời điểm cài, file backup settings, digest trước đó,
    và backup của lần chuyển đổi đầu tiên nếu có.
- `install.sh`: tìm `python3` (≥ 3.9), chạy `age.py install "$@"`.
  `install.cmd`: thử `py -3` rồi `python`, chạy `age.py install %*`.
  Owner chạy `sh install.sh --expect <digest>` hoặc `install.cmd --expect <digest>`.
- Các lệnh hook dùng đường dẫn tuyệt đối của interpreter đã chạy installer (Windows dùng dấu `/`):
  - SessionStart `startup|clear|compact`: `"<py>" -I "<base>/current/age.py" hook --part N`, N = 1–4, timeout 20 giây.
  - UserPromptSubmit: `… hook --part N --fallback` (N = 1–4) và `… hook --update`.
  - PreToolUse `*`: `"<py>" -I "<base>/current/age.py" hook --gate || exit 2`, timeout 30 giây.

### 3. File trong branch (đầy đủ; ngoài danh sách là cấm)

- Governance:
  - Thêm `governance/source/SEN05_AGE_Governance_v1.4.md`, đúng bytes của
    `records/evidence/DEC-20261208-009/SEN05_AGE_Governance_v1.4.md`.
  - `git mv` bản v1.3 sang `governance/source/history/`.
  - Sửa `VERSION` (1.4, supersedes 1.3, source, sha256, received 2026-12-08), `governance/source/SOURCES.md`, và
    `governance/README.md` (bảng hiện còn ghi v1.2).
  - Sinh lại `governance/levels/*` bằng `tools/age_split.py`.
- Tools:
  - `git mv tools/age_redis.py tools/age.py`, rồi sửa theo mục 4.
  - `git mv tools/test_age_redis.py tools/test_age.py`, rồi sửa.
  - Xóa `tools/age_remote.py`.
  - `tools/test_age_check.py`: sửa nit, test `test_sources_row_format_change_fails` phải sửa dòng digest của nguồn
    hiện hành, không phải dòng của bản đã bị thay.
  - `tools/age_check.py` và `tools/age_split.py` chỉ sửa nếu cần cho v1.4 hoặc các registry dưới đây; phải ghi lý do.
- Package: thêm `package/install.sh`, `package/install.cmd`, `package/README.md` (cài, verify, rollback, uninstall,
  cách khởi tạo catchup.md).
- Xóa:
  - `.claude/settings.json` (hooks cấp project bị trùng);
  - `design/redis_6381.md`.
- Tài liệu:
  - Viết lại `design/session_integration.md` theo kiến trúc package.
  - `design/approval_and_tasks.md`: chỉ sửa những dòng coi Redis của AGE là thành phần hiện hành.
  - `README.md`, `CHANGELOG.md`.
  - `.gitignore`: thêm `dist/`.
- Registry:
  - `registry/modules.yaml`:
    - bản ghi AGE (responsibilities, outputs, deployment, verification);
    - câu `deployment` của WE, theo đúng chữ MA-WE cung cấp qua Owner;
    - `workspace:` của BO, chỉ khi kết quả kiểm tra BO20 cho biết.
  - `registry/systems.yaml`:
    - bỏ instance `OG8-6381` và dòng service age-redis của OG8;
    - BO20 chỉ thêm dữ kiện đã được kiểm tra.
- Role cards:
  - `roles/cards/{SA,MA,IE}.md`: `governance_version: "1.4"`.
  - MA card, sửa nit: "disagreement that SA cannot resolve" thành "disagreement after SA audit (SA audits; it does
    not decide)". Đổi `card_version` của MA thành "0.3".

### 4. `tools/age.py`

**Lệnh:**
- `hook --part N [--fallback] | --update | --gate`
- `role <SA|MA|IE> <session_id>`
- `get <key>…`
- `build [--out DIR]` (chỉ chạy trong repo AGE)
- `install --expect <sha256>`
- `verify [--repo PATH]`
- `rollback`
- `uninstall`

**Bỏ:**
- `publish`, `check`, `cli`, `read`, `Unavailable`, `CONF`, `PREFIX`, `MAX_VALUE`;
- `context`, `task_summary`, `AGE_TASK`;
- `--global`, `global_installed`, `--module` (module lấy từ registry theo workspace);
- đọc governance qua `git show released:`;
- lệnh `role` có tiền tố `AGE_SESSION_ID=…`.

**Giữ nguyên logic:** load markers, load completeness, `fit`, designation, gate, role, CLAUDE.md notice,
release update (so digest của từng key với manifest đã cài), catchup block, REALITY, fallback.

**Mới hoặc sửa:**
- Đọc governance từ `<base>/current`. Mỗi part kiểm tra SHA-256 các file nó dùng với manifest, và digest manifest với
  `install.json`. Gate chỉ so digest đã nạp với digest đã cài, không băm lại toàn bộ file.
- Ngay sau khi import, gate bật một watchdog (thread) thoát với mã 2 sau 10 giây. Mọi lỗi của gate đều thoát với mã 2.
  `|| exit 2` lo trường hợp interpreter không chạy được. Bỏ `timeout` của coreutils.
- Kiểm tra Claude lồng nhau:
  - Linux: dùng `/proc` như cũ.
  - Windows: duyệt tiến trình cha bằng `ctypes` (CreateToolhelp32Snapshot), tên exe `claude.exe`.
  - Không đọc được chuỗi tiến trình thì coi là lồng nhau, như cũ.
- stdout và stderr dùng UTF-8.
- Hostname so khớp không phân biệt hoa thường.
- Git chỉ dùng cho REALITY:
  - không có git hoặc git lỗi → `UNKNOWN`;
  - không phải repo → `not a git repository`.
- Thiếu catchup.md:
  - Báo `CATCHUP UNKNOWN`, rồi một dòng hướng dẫn: "with the Owner's consent, the session of the module's role
    creates catchup.md in the main checkout with `## Now` (Updated, Scope, Branch, State, Done, Approved, Pending,
    Next) and `## Log`; never overwrite an existing file".
  - Hook không bao giờ ghi file này.
- Trong workspace là repo AGE:
  - báo khi `refs/heads/released` khác commit của bản đã cài;
  - báo file trong working tree khác bản đã cài (thay cho dòng UNRELEASED).
- Dòng RETRIEVAL dùng đúng lệnh `get` của bản đã cài. Records (DEC/TASK/RISK) chỉ có trong repo AGE chính trên OG8.
- State nằm trong `<base>/state`:
  - mỗi lần UserPromptSubmit chạm (`utime`) vào file state của session;
  - SessionStart xóa các file state, marker và bản sao CLAUDE.md không được chạm trong 30 ngày.
- `install`:
  - kiểm tra manifest và digest trước khi ghi bất cứ thứ gì;
  - copy đúng các file có trong manifest vào thư mục staging, kiểm tra lại;
  - xoay vòng `previous ← current ← staging`;
  - gộp settings: bỏ mọi entry AGE (lệnh chứa `<base>/current/age.py` hoặc `tools/age_redis.py`), thêm entry mới,
    backup, ghi atomic;
  - ghi `install.json`;
  - lần đầu thay hooks v1.3 thì ghi đường dẫn backup vào `first_transition_backup`.

### 5. Kiểm thử ứng viên

[U] và [I] chạy trên OG8 theo acceptance criteria.

[I] dùng `claude -p --setting-sources project,local --settings <file test>`. Cờ `--setting-sources` có trong
Claude Code 2.1.339 (VERIFIED bằng `--help`, MA, 2026-12-08). IE phải chứng minh hooks v1.3 thật không chạy trong
các session test.

Đo token theo AC12. Nếu cách đo không áp dụng được thì báo blocker, không thay bằng số ký tự.

Sau [U]/[I]: MA review độc lập, SA audit độc lập, rồi Owner quyết định triển khai.

### 6. Triển khai (cần quyết định riêng của Owner; ghi ở đây để audit)

Một script triển khai, ràng buộc bằng SHA-256, có các lệnh con `deploy`, `rollback`, `cleanup`. Owner chạy từ terminal
thường.

**Điều kiện trước [D-OG8]:** MA-WE đã gỡ hooks AGE khỏi `.claude/settings.json` của WE và của hai worktree WE
(TASK-20261208-001/002), hoặc đã gỡ các worktree đó. Lý do:
- Sau khi merge, `tools/age_redis.py` không còn. Hook project của WE sẽ thoát với mã 2, tức là chặn prompt.
- Sau khi cài, entry `--global` không còn, nên hook project thôi im lặng và nạp governance lần thứ hai.

Trong lúc v1.3 còn chạy, gỡ các hooks này không ảnh hưởng gì, vì chúng đang im lặng.

**[D-OG8]:**
1. `git bundle` mọi ref của repo AGE ra ngoài repo.
2. Merge `--no-ff` vào main, rồi fast-forward `released`.
3. `build`. Owner so digest với giá trị đã duyệt.
4. `install --expect`, rồi `verify`.

Legacy giữ nguyên cho tới khi Owner nghiệm thu: age-redis.service, `~/.config/sen05_age`, `~/.local/state/sen05_age`,
cache v1.3, worktree TASK-003.

**`cleanup` (chỉ sau khi Owner nghiệm thu OG8):**
- Lưu evidence vào `records/evidence/TASK-20261208-003/` (commit trên main, kiểm tra không có secret):
  - `~/.cache/age_v13_deploy/age_v13_deploy.sh` (kiểm tra SHA-256 478ae593…5875) và `deploy.log`;
  - `~/.local/state/sen05_age/remote/og8-local-tests-20261208.log`.
- Dịch vụ và credentials: stop, disable và xóa `age-redis.service`, `daemon-reload`; xóa `~/.config/sen05_age`.
- State và cache: xóa `~/.local/state/sen05_age` (runtime mới không dùng), `~/.cache/age_v13_test`,
  `~/.cache/age_v13_deploy`.
- Git:
  - xóa worktree và nhánh TASK-20261208-003, TASK-20261208-004;
  - giữ `git bundle` cho tới khi BO20 nghiệm thu xong.
- Settings: xóa các backup settings của v1.3 và backup `first_transition_backup`.
- Kiểm tra lại: không có listener 6381, MainPID của 6379/6380 không đổi.

**[B]:**
- Cùng file zip, cùng digest.
- Owner chạy `install.cmd --expect`.
- Chạy các test fail-closed trong một thư mục tạm, bằng `--settings` và `--setting-sources`.
- Rollback trên BO20 là `uninstall`, vì đây là lần cài đầu tiên.

### 7. Rollback

- **Sau khi đã có package:** `age.py rollback` đổi `current` và `previous` cho nhau; settings không đổi.
- **Lần chuyển đổi đầu tiên trên OG8 (v1.3 → v1.4), trước khi nghiệm thu:** script `rollback` làm các bước sau:
  1. Khôi phục `~/.claude/settings.json` từ `first_transition_backup`, đúng từng byte.
  2. `git revert -m 1` merge trên main, rồi fast-forward `released` tới commit revert. Cây trở lại đúng v1.3 và
     `tools/age_redis.py` có lại.
  3. Gỡ thư mục cài (`uninstall`).

  Redis 6381, credentials và state cũ vẫn còn, vì cleanup chỉ chạy sau nghiệm thu. Vì vậy v1.3 chạy lại như trước.
  Script được test trên clone và HOME tạm trước khi xin phê duyệt.
- **BO20:** `uninstall` trả settings về như trước (các phần không thuộc AGE giống hệt).

### 8. Kiểm tra BO20, chỉ đọc (Owner chạy trên BO20 rồi gửi kết quả)

Chạy trong Windows PowerShell, bằng đúng tài khoản sẽ dùng Claude Code. Trước khi chạy, đổi `$ws` thành thư mục sẽ
mở trong Claude Code. Khối lệnh không ghi gì; chỉ in tên biến môi trường, không in giá trị.

```powershell
$ws = 'C:\CHANGE\ME'
& {
  $ErrorActionPreference = 'SilentlyContinue'
  function Show($label, $value) { '  {0}: {1}' -f $label, $value }
  function Run($exe, [string[]]$a) {
    try { $o = & $exe @a 2>&1 | Select-Object -First 8 | ForEach-Object { "$_" }; Show "$exe $($a -join ' ')" (($o -join ' | ') + "  [rc=$LASTEXITCODE]") }
    catch { Show "$exe $($a -join ' ')" "ERROR $($_.Exception.Message)" }
  }
  function Present($p) { if (Test-Path -LiteralPath $p) { $i = Get-Item -LiteralPath $p -Force; if ($i.PSIsContainer) { 'present (folder)' } else { "present, $($i.Length) bytes" } } else { 'absent' } }
  '== host'
  Show 'hostname' (hostname)
  Show 'user' "$env:USERDOMAIN\$env:USERNAME"
  Show 'os' ((Get-CimInstance Win32_OperatingSystem).Caption + ' ' + [Environment]::OSVersion.Version)
  Show 'powershell' "$($PSVersionTable.PSVersion) $($PSVersionTable.PSEdition)"
  Show 'ComSpec' $env:ComSpec
  Show 'USERPROFILE' $env:USERPROFILE
  Show 'LOCALAPPDATA' $env:LOCALAPPDATA
  Show 'env names CLAUDE*/ANTHROPIC*/PYTHON* (values hidden)' ((Get-ChildItem env: | Where-Object { $_.Name -match '^(CLAUDE|ANTHROPIC|PYTHON)' } | ForEach-Object { $_.Name }) -join ', ')
  '== programs on PATH'
  foreach ($c in 'python','python3','py','git','bash','pwsh','claude','code') { $f = @(Get-Command $c -All); if ($f.Count) { $f | ForEach-Object { Show $c $_.Source } } else { Show $c 'not found' } }
  Show 'Git Bash (default path)' (Present 'C:\Program Files\Git\bin\bash.exe')
  '== versions'
  foreach ($c in 'python','python3') { if (Get-Command $c) { Run $c @('-c','import sys; print(sys.executable, sys.version.split()[0])') } }
  if (Get-Command py) { Run 'py' @('-0p') }
  if (Get-Command git) { Run 'git' @('--version') }
  if (Get-Command pwsh) { Run 'pwsh' @('-NoProfile','-Command','$PSVersionTable.PSVersion.ToString()') }
  if (Get-Command claude) { Run 'claude' @('--version') }
  foreach ($d in "$env:USERPROFILE\.vscode\extensions","$env:USERPROFILE\.vscode-server\extensions") { Get-ChildItem -LiteralPath $d -Directory -Filter 'anthropic.claude-code-*' | ForEach-Object { Show 'VS Code extension' $_.FullName } }
  Get-Process -Name claude,code | Group-Object Name | ForEach-Object { Show "running $($_.Name)" $_.Count }
  '== Claude settings (key names and hook commands only)'
  $cs = Join-Path $env:USERPROFILE '.claude\settings.json'
  Show $cs (Present $cs)
  if (Test-Path -LiteralPath $cs) {
    Show 'sha256' (Get-FileHash -LiteralPath $cs -Algorithm SHA256).Hash
    try {
      $j = Get-Content -LiteralPath $cs -Raw | ConvertFrom-Json -ErrorAction Stop
      Show 'top-level keys' (($j.PSObject.Properties | ForEach-Object { $_.Name }) -join ', ')
      if ($j.hooks) { foreach ($e in $j.hooks.PSObject.Properties) { foreach ($g in @($e.Value)) { foreach ($h in @($g.hooks)) { $t = [string]$h.command; Show "hook $($e.Name) [$($g.matcher)]" $t.Substring(0, [Math]::Min(120, $t.Length)) } } } }
    } catch { Show 'settings.json' 'NOT valid JSON' }
  }
  foreach ($p in "$env:USERPROFILE\.claude\settings.local.json","$env:USERPROFILE\.claude\CLAUDE.md","$env:ProgramFiles\ClaudeCode\managed-settings.json","$env:ProgramData\ClaudeCode\managed-settings.json") { Show $p (Present $p) }
  '== AGE remnants'
  foreach ($p in "$env:LOCALAPPDATA\sen05_age","$env:USERPROFILE\.local\share\sen05_age","$env:USERPROFILE\.local\state\sen05_age","$env:USERPROFILE\.config\sen05_age") { Show $p (Present $p) }
  Get-ChildItem -LiteralPath "$env:USERPROFILE\.ssh" -Force | Where-Object { $_.Name -match 'age' } | ForEach-Object { Show '.ssh file (name only)' $_.Name }
  '== workspace'
  Show 'path' $ws
  Show 'exists' (Present $ws)
  if ((Test-Path -LiteralPath $ws) -and (Get-Command git)) {
    Run 'git' @('-C',$ws,'rev-parse','--abbrev-ref','HEAD')
    Run 'git' @('-C',$ws,'rev-parse','--short','HEAD')
    Run 'git' @('-C',$ws,'rev-parse','--path-format=absolute','--git-common-dir')
    Show 'changed files' ((& git --no-optional-locks -C $ws status --porcelain 2>$null | Measure-Object).Count)
  }
  foreach ($f in 'catchup.md','CLAUDE.md','AGENTS.md','.claude\settings.json','.claude\settings.local.json') { Show $f (Present (Join-Path $ws $f)) }
  '== end'
}
```

Kèm kết quả, Owner cho biết thêm:
- Owner mở Claude trên BO20 bằng cách nào: VS Code Remote-SSH từ DEV22, VS Code chạy ngay trên BO20, hay terminal.
- Thư mục `$ws` thuộc module nào.

Shell mà Claude Code trên Windows dùng để chạy hook là UNKNOWN. Khối lệnh này không xác định được điều đó mà không
sửa settings. Câu hỏi được giải quyết bằng test fail-closed ở [B]. Nếu `|| exit 2` không có tác dụng trên shell đó,
IE dừng và báo MA; không tự đổi thiết kế.

### 9. Phối hợp với MA-WE (theo thẩm quyền của WE; MA-AGE không sửa WE)

1. Gỡ hooks AGE khỏi `.claude/settings.json` của WE và của các worktree WE còn dùng. Đây là điều kiện trước [D-OG8],
   theo mục 6.
2. `CLAUDE.md` của WE, dòng 11 và 151: thay đường dẫn cứng `~/Desktop/sen05_age/tools/age_redis.py get` bằng câu trỏ
   tới dòng RETRIEVAL của AGE context.
3. `## Now` trong catchup.md của WE (mục 1 Handoff của TASK-20261208-003).
4. Chữ của câu `deployment` cho WE trong registry. MA-WE cung cấp; IE đưa vào release này.

## Evidence

(none yet)

## Open questions and blockers

1. Python trên BO20 (phiên bản, đường dẫn) và shell chạy hook trên Windows: UNKNOWN, chờ kết quả kiểm tra BO20 (mục 8).
2. Thư mục workspace và module trên BO20: UNKNOWN, chờ kết quả kiểm tra BO20.
3. Key `age_bo20_pilot` phía BO20: UNKNOWN. Nếu còn, gỡ key là việc phía BO20 trong [B], cần Owner duyệt.

## Handoff

Đã đề xuất (proposed). Chờ Owner:
- duyệt diff v1.4 và DEC-20261208-009;
- chạy kiểm tra BO20 ở mục 8 và gửi kết quả.

MA cập nhật Plan nếu kết quả BO20 đòi hỏi. Chưa tạo worktree hay branch, chưa thay đổi gì ngoài các record.

## Log

- 2026-12-08: created (proposed) by MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880.
