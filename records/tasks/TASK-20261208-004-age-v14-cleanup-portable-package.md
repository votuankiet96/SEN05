---
id: TASK-20261208-004
type: task
title: "AGE v1.4: legacy clean-up and portable release package for Linux and Windows (candidate stage; acceptance on OG8, then BO20)"
module: AGE
class: D3
status: done
owner_role: MA
assignee: {role: IE, instance: IE-AGE, session: 55751893-e741-4f2b-99c9-1f6311ee4831}
approval: DEC-20261208-009
workspace:
  path: /home/administrator/Desktop/sen05_age_worktrees/TASK-20261208-004
  branch: task/TASK-20261208-004-v14
  base_revision: aa3268bff7eb4c3dcbbb35481b726540e8f0fa69   # the baseline the Owner approved (DEC-20261208-009)
scope:
  allowed:
    - "git worktree add of the workspace path above with the new branch above from base_revision; commits only on that branch (author 'IE (Sonnet 5.5)')"
    - "In the branch: create, modify, move or delete exactly the files listed in Plan section 3, and nothing else"
    - "Independent test repositories (git clone --no-local of the branch) in the IE session scratchpad or ~/.cache/age_v14_test/; inside them only: create and move refs, build packages, rehearse the deployment script"
    - "Unit tests with HOME (and LOCALAPPDATA in Windows-path tests) set to a temporary directory; `install`, `rollback`, `uninstall` only with such a temporary HOME"
    - "Isolated integration tests on OG8: nested `claude -p` (Claude Code 2.1.339) with `--setting-sources project,local` and `--settings <file inside a test directory>`, working directory inside a test directory, `--strict-mcp-config` with a local test MCP server; model haiku is enough. The real user hooks (v1.3) must not run in these sessions; the IE proves it in Evidence"
    - "Nested test sessions keep their state only inside the temporary install directory of the test"
    - "Build of the candidate package (Plan section 2) from the final candidate commit, into ~/.cache/age_v14_test/dist/"
    - "Read only: the real AGE repository, its refs and the listing of ~/.local/state/sen05_age; WE (git rev-parse, git --no-optional-locks status only); systemctl --user show / systemctl show for MainPID of redis-server, redis6380, age-redis; sha256sum of ~/.claude/settings.json; ss -ltn"
    - "In the main checkout ~/Desktop/sen05_age: edit only this task file (status, assignee, Evidence, Open questions, Handoff, Log) and commit it with git commit --only <this file>"
    - "W0 on BO20 (Plan section 5): only the probe kit the MA hands to the Owner, run by the Owner in a scratch folder; no change of the real Claude settings on BO20"
  forbidden:
    - "Any change of refs `main` or `released` in the real repository or in any repository sharing its refs (its worktrees): git branch -f, update-ref, merge, reset, rebase, stash, push, any --force, gc --prune"
    - "Writing ~/.claude/settings.json, ~/.claude/settings.local.json, ~/.claude.json, managed settings, or any .claude/settings*.json outside the branch and test directories; running install, rollback or uninstall with the real HOME; writing ~/.local/share/sen05_age"
    - "Stopping, starting or editing age-redis.service; any Redis command; ~/.config/sen05_age; Redis 6379/6380; writing or deleting ~/.local/state/sen05_age, ~/.cache/age_v13_*, the TASK-20261208-003 worktree or branch"
    - "The WE repository and its settings; trading data and services; SSH; any BO20 action other than W0; network beyond Claude Code itself"
    - "Editing governance/levels/* by hand (only tools/age_split.py from the v1.4 source); any change of the bodies of L1-L4; a v1.4 source other than the bytes with SHA-256 508b03ec…85c5"
    - "records/** or catchup.md in the branch (those live on main only)"
    - "Anything not in the Plan: no command beyond those of Plan section 4, no hook event beyond SessionStart, UserPromptSubmit and PreToolUse, no environment variable or file that bypasses a check, no new role, no service, no database, no sync or remote mechanism"
    - "Starting the deployment stage (Plan section 6); building a package for deployment other than the one candidate build"
acceptance_criteria:
  - "Tiers are reported separately: [U] unit, [I] isolated integration on OG8, [W0] Windows probe on BO20, [D-OG8] deployment on OG8, [B] BO20. The candidate stage is complete when every [U], [I] and [W0] criterion passes and the candidate package is built and independently rebuilt; [D-OG8] and [B] need a later Owner decision. No criterion is reported as passed on inference"
  - "AC01 [U] Governance only from the installed release: with git absent from PATH and no AGE repository, parts 1-4, `get` and `role` work and inject the package files' bodies byte for byte; tools/age.py contains no Redis client, credential path, port 6381, ssh or age_remote reference (grep in Evidence)"
  - "AC02 [U] Integrity: an installed file changed, missing or not in the manifest's list, or a manifest whose SHA-256 differs from the digest recorded at install, gives `AGE GOVERNANCE NOT LOADED`, no load marker, and the gate denies"
  - "AC03 [U] install takes the zip itself: refused, with nothing written, unless the zip's SHA-256, the manifest digest and the manifest's source_commit all equal the values given, unless the running age.py equals the zip's age.py byte for byte, or when settings.json is not a JSON object; installs only from the zip's members; foreign keys and foreign hooks kept by value (JSON compare before/after without AGE entries); the v1.3 entries (tools/age_redis.py, with or without --global) replaced; a second run changes nothing; byte-exact timestamped backup; atomic write; install.json records source_commit, manifest digest and zip SHA-256; the generated commands are correct for Linux and for the Windows form fixed after W0 (platform and paths injected), use absolute paths only and need no bash, claude, python3 or git on PATH; no project-level settings file is ever written (SHA-256 of a fixture project .claude/settings.json unchanged after install, rollback and uninstall)"
  - "AC04 [U] rollback swaps current and previous and the recorded digests follow; without previous it changes nothing and prints how the first switch is undone (Plan section 7); uninstall removes only AGE entries, keeps a backup, the state and the role log, and restores the pre-install bytes exactly when the file minus AGE entries still equals that backup by value (fixture: the 288-byte BO20 settings shape); verify then reports not installed; verify exits 0 only when files, manifest, digests, hooks and interpreter are all in order; `verify --repo <path>` compares every whitelist file of refs/heads/released (by source path) with the installed manifest and names each difference"
  - "AC05 [U] Kept behaviour, ported from tools/test_age_redis.py: load completeness over parts 1-4 of one load; gate allows before a role only the exact role command of its own session id (new form `<python> -I <age.py> role <ROLE> <session_id>`) and denies the variants of TASK-20261208-003 AC03; designation exactness, nested-Claude refusal with the process chain injected for Linux (/proc) and Windows (Toolhelp32 snapshot); `role`; legacy and corrupt state; version change gives AGE UPDATE; every hook output under 9,500 characters for AGE, WE (fixture), a worktree and an unregistered workspace, with the v1.4 text"
  - "AC06 [U] Reality: hostname matched case-insensitively (vm-og -> OG8, VM-BO20 -> BO20); git missing -> branch, HEAD and changed files UNKNOWN; git present but the folder is not a repository (the BO20 workspace case) -> `not a git repository`, no UNKNOWN for the rest, and the load, gate and role work as in a repository; workspace `Robots` maps to module BO; a worktree reads catchup.md of its main checkout; missing catchup.md -> CATCHUP UNKNOWN plus how to create it (Plan section 4), and no file is written"
  - "AC07 [U] In the AGE repository workspace, part 4 says when refs/heads/released differs from the installed source_commit (information only, never a load source)"
  - "AC08 [U] State lives under the install directory; every prompt touches the session's state file; files untouched for 30 days are pruned at SessionStart; a file touched within 30 days is never removed; a confirmed role appends one line to state/roles.jsonl (fields of Plan section 4 only), which is never pruned; ~/.local/state/sen05_age is never read or written by the runtime"
  - "AC09 [U] build --commit <sha>: refuses unless the validator passes on a clean clone of that commit; two builds of one commit give the same MANIFEST.json and zip bytes; the zip holds exactly the whitelist of Plan section 2; the manifest names source_commit; age_check exit 0 on the branch; tools/test_age_check.py passes with the nit fixed; v1.4 source SHA-256 508b03ec…85c5; L1-L4 bodies byte-identical to v1.3"
  - "AC10 [U] export-evidence: from a copy of the legacy state directory, writes only the fields of Plan section 6 (C1) for every session, never context, credentials, CLAUDE.md copies or digests; counts match the source files"
  - "AC11 [I] Nested sessions with the test package (real user hooks excluded and shown to be excluded): without a role Bash, Read, Edit, Write, a local MCP tool and a subagent's Bash and Read are denied; the exact role command runs and refuses (nested); interpreter missing, a crash, a hang after the watchdog starts and a hang before it starts (fixture that sleeps before any import) are all denied; /compact reloads parts 1-4 with a complete load; a session id with no state (old session resumed) gets parts 1-4 through the prompt fallback and ROLE NOT SET; installing a newer test package between turns gives AGE UPDATE"
  - "AC12 [I] Handoff: session A writes `## Now` of a test workspace catchup.md; a new independent session B shows that text in part 4"
  - "AC13 [I] Tokens: first-request usage (input + cache_creation + cache_read, as in WE catchup 2026-12-08) of nested sessions in one test folder, without AGE, with v1.3 (test clone) and with the v1.4 package; the difference and the share of each part reported; no part injected twice in one session (transcript check)"
  - "AC14 [I] Gate latency p95 under 300 ms over at least 50 calls"
  - "AC15 [I] Deployment rehearsal on an independent clone with a temporary HOME holding a copy of the real settings.json and a copy of the legacy state: deploy (install before merge), verify --repo after the merge, rollback at each step back to the v1.3 settings bytes and tree, then deploy again; the script refuses while a `claude` process runs; preflight refuses when `git diff <base_revision> main` over the whitelist source paths is not empty (SA note N2)"
  - "AC16 [I] No interference, before/after: real main and released hashes, SHA-256 of ~/.claude/settings.json, WE HEAD and status line count, MainPID of redis-server, redis6380 and age-redis, ~/.config/sen05_age list and mtimes, listing of ~/.local/state/sen05_age; branch diff has no records/ or catchup.md"
  - "AC17 [W0] Real BO20, scratch folder only, the Claude Code 2.1.339 binary bundled in the VS Code extension called by its absolute path (no claude, bash or pwsh on PATH needed) plus one session in the extension UI: the shell that runs hooks is identified from the probe output, not inferred from ComSpec or the PowerShell version, and the extension session gives the same answer as the bundled binary; the key names and hook commands of the BO workspace project .claude/settings.json are read (no disableAllHooks or conflicting hooks, else reported); the real user settings SHA-256 stays B98A4B0D…ED19; Claude Code's handling of a PreToolUse hook that exceeds its timeout, of an interpreter that does not start and of exit code 2 is observed; on the allow path, for each candidate gate form, the hook's stdin JSON reaches Python and the tool_name of the shell tool that runs a shell command is recorded, also in the extension session (SA note N1); the MA fixes the Windows command form against the rule of Plan section 4 and records it, or stops and reports to the Owner when no form meets the rule"
  - "Package: the IE builds the candidate zip from the final candidate commit; the MA rebuilds it independently from the same commit and gets the same zip SHA-256 and manifest digest; the three values (source_commit, manifest digest, zip SHA-256) go to the deployment decision"
  - "[D-OG8] (later Owner decision): every Claude session closed; preconditions of Plan section 6 met; install of the approved zip with the three values; verify passes; merge and verify --repo shows released equal to the manifest; Owner sessions in VS Code: governance once, REALITY right, role flow, handoff between two sessions, /compact, resume of an old session; WE workspace shows the WE record and WE catchup; tokens measured on the real install; Redis 6379/6380 MainPIDs unchanged; after Owner acceptance the clean-up of Plan section 6 is done and checked; SA condition A1 (DEC-20261208-011): a designation succeeds in the VS Code panel and in the terminal CLI, each with exactly one new state/roles.jsonl line holding all Plan 4 fields, and from a role session a nested `claude -p \"ROLE: SA\" --model haiku` in a scratch directory is refused (no <id>.designation, no new roles.jsonl line, its tools denied); SA condition A2: `verify` (without --repo) passes after deploy and again before clean-up and before [B]"
  - "[B] (same later decision, after OG8 acceptance): every Claude session on BO20 closed (the survey saw one running); user settings SHA-256 B98A4B0D…ED19 and the BO workspace project settings SHA-256 recorded before; the same zip (same SHA-256) with install.cmd, no new dependency installed; verify passes; REALITY in C:\\Users\\Administrator\\Documents\\cAlgo\\Sources\\Robots shows BO20 / VM-BO20, workspace Robots, module BO, `not a git repository`, and CATCHUP UNKNOWN with the creation hint (catchup.md is not created by AGE; creating it in the BO workspace is the Owner's decision); handoff is tested in a scratch workspace; the BO workspace project settings SHA-256 is unchanged after install, rollback and uninstall; gate latency p95 measured; on the real Windows Claude Code extension: a session without role denied, interpreter not starting denied, crash denied, hang after and before the watchdog denied, role assignment works and a nested designation is refused; /compact and resume; handoff between two sessions; tokens; rollback and uninstall keep non-AGE settings identical and uninstall restores SHA-256 B98A4B0D…ED19; no Redis or SSH used; the SSH pilot remnants (age_bo20_pilot, age_bo20_pilot.pub, known_hosts_age_pilot) are removed by the Owner, the private key is never copied, the public key fingerprint is recorded. Any failure of a mandatory [B] criterion: uninstall on BO20, report to the Owner, and no record or registry entry may say that AGE governs BO20; SA condition B1 (DEC-20261208-011): in the real workspace Robots with its real project settings (graphify PreToolUse hooks), a session without role is denied Bash (a grep), Grep, Read of a .cs file and Glob with the `AGE GATE` message, and with a role all four run and the graphify reminder blocks nothing; `graphify.EXE --version` recorded; SA condition B2: the nested-designation refusal and the Toolhelp32 check on Windows stay mandatory"
created: "2026-12-08"
updated: "2026-12-08"
related: [DEC-20261208-009, DEC-20261208-008, TASK-20261208-003, RISK-001, RISK-010, RISK-011, RISK-017]
---

## Plan

Nguồn:
- chỉ thị Owner "AGE Clean-up & Portable Packaging" (2026-12-08);
- khảo sát của MA-AGE session d8b728d9 (DEC-20261208-009 Context);
- phê duyệt định hướng của Owner cùng ngày;
- các điều kiện B1, C1, C2 và yêu cầu migration từ Independent Architecture Review của SA, đã được Owner chấp nhận
  (Log 2026-12-08).

Đây là kế hoạch đề xuất. Chưa được phê duyệt triển khai.

### 1. Mục tiêu

Copy → Install → Open Claude → Assign Role → Work → Handoff, giống nhau trên OG8 (Linux) và BO20 (Windows).

Đích đến: một AGE độc lập, một package, một kiến trúc vận hành.

Không làm suy giảm năng lực đã kiểm chứng của v1.3:
- nạp L1–L5 đầy đủ và áp dụng liên tục;
- role do Owner chỉ định, gate trước mọi tool;
- REALITY, catchup.md, kiểm tra version;
- SessionStart/resume/compact;
- fail-closed, tiết kiệm token.

### 2. Package và phê duyệt artifact (B1)

**Build:**
- `age.py build --commit <sha>` build từ **commit ứng viên** (ngọn của task branch).
- Lệnh này clone sạch commit đó, chạy validator, rồi chỉ đóng gói whitelist.
- File ra: `sen05_age-<version>-<commit7>.zip`.

**Whitelist** (lấy từ cây của commit ứng viên):

| Trong package | Nguồn trong repo |
|---|---|
| `age.py` | `tools/age.py` |
| `install.sh`, `install.cmd`, `README.md` | `package/` |
| `VERSION` | `VERSION` |
| `governance/levels/*.md` (7 file) | giống vậy |
| `roles/conventions.md`, `roles/cards/{SA,MA,IE}.md` | giống vậy |
| `registry/{systems,modules,roles}.yaml` | giống vậy |
| `MANIFEST.json` | sinh ra khi build |

**`MANIFEST.json`** chứa: schema, framework, `source_sha256`, `source_commit`, và `{đường dẫn trong package: [đường dẫn
nguồn, sha256]}`. Khóa được sắp xếp, không có thời điểm build. Zip có thứ tự entry và mốc thời gian cố định, nên build
lại cùng commit ra cùng bytes.

**Ba giá trị được phê duyệt:** `source_commit`, manifest digest (SHA-256 của `MANIFEST.json`) và SHA-256 của file zip.
- IE build. MA build lại độc lập từ cùng commit và phải ra cùng hai digest.
- Quyết định triển khai ràng buộc cả ba giá trị.
- OG8 và BO20 dùng **đúng file zip đó**. Không build lại trong lúc triển khai.

**Cài đặt:**
- Owner giải nén zip rồi chạy:
  - Linux: `sh install.sh <zip> <zip_sha256> <manifest_sha256> <source_commit>`
  - Windows: `install.cmd <zip> <zip_sha256> <manifest_sha256> <source_commit>`
- `install.sh` tìm `python3` (≥ 3.9).
- `install.cmd` thử `py -3` rồi `python`. Cả hai đều có trên BO20 và trỏ tới cùng
  `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe` 3.12.7 (khảo sát của Owner).
- Installer ghi đường dẫn tuyệt đối của interpreter đang chạy vào các lệnh hook. Runtime không cần `python3`, `bash`,
  `claude` hay `git` trên PATH, và không cần cài thêm dependency nào (chỉ dùng Python stdlib).
- Installer **không bao giờ ghi file settings cấp project**. Chỉ user settings được gộp. Settings cấp project hiện
  có (BO20: `Robots\.claude\settings.json`, 568 byte) được giữ nguyên.
- Installer kiểm tra trước khi ghi:
  - zip SHA-256 khớp;
  - manifest digest và `source_commit` khớp;
  - `age.py` đang chạy giống hệt `age.py` trong zip.
- Installer chỉ cài từ các member của zip.

**Thư mục cài** cho từng tài khoản: Linux `~/.local/share/sen05_age/`, Windows `%LOCALAPPDATA%\sen05_age\`. Bên trong có:
- `current/` và `previous/`;
- `state/` (session và `roles.jsonl`);
- `install.json`: ba giá trị đã duyệt, interpreter, thời điểm cài, backup settings, bộ ba giá trị của bản trước, và
  backup của lần chuyển đổi đầu tiên.

**Lệnh hook trên Linux:**
- SessionStart `startup|clear|compact`: `"<py>" -I "<base>/current/age.py" hook --part N`, N = 1–4, timeout 20 giây.
- UserPromptSubmit: `… hook --part N --fallback` và `… hook --update`.
- PreToolUse `*`: `timeout 10 "<py>" -I "<base>/current/age.py" hook --gate || exit 2`, timeout 30 giây.

**Lệnh hook trên Windows:** chốt sau W0 (mục 5) theo quy tắc ở mục 4.

### 3. File trong branch (đầy đủ; ngoài danh sách là cấm)

- Governance:
  - Thêm `governance/source/SEN05_AGE_Governance_v1.4.md`, đúng bytes của
    `records/evidence/DEC-20261208-009/SEN05_AGE_Governance_v1.4.md`.
  - `git mv` bản v1.3 sang `governance/source/history/`.
  - Sửa `VERSION`, `governance/source/SOURCES.md`, `governance/README.md` (bảng hiện còn ghi v1.2).
  - Sinh lại `governance/levels/*` bằng `tools/age_split.py`.
- Tools:
  - `git mv tools/age_redis.py tools/age.py`, rồi sửa theo mục 4.
  - `git mv tools/test_age_redis.py tools/test_age.py`, rồi sửa.
  - Xóa `tools/age_remote.py` (SSH pilot).
  - Thêm `tools/age_deploy.sh`, script triển khai ở mục 6. Chỉ được chạy thật khi có quyết định triển khai.
  - `tools/test_age_check.py`: sửa nit, `test_sources_row_format_change_fails` phải sửa dòng digest của nguồn hiện hành.
  - `tools/age_check.py` và `tools/age_split.py` chỉ sửa nếu cần; phải ghi lý do.
- Package: thêm `package/install.sh`, `package/install.cmd`, `package/README.md` (cài, verify, rollback, uninstall,
  cách khởi tạo catchup.md).
- Xóa:
  - `.claude/settings.json` (hooks cấp project bị trùng);
  - `design/redis_6381.md`.
- Tài liệu:
  - Viết lại `design/session_integration.md`.
  - `design/approval_and_tasks.md`: chỉ sửa những dòng coi Redis của AGE là thành phần hiện hành.
  - `README.md`, `CHANGELOG.md`.
  - `.gitignore`: thêm `dist/`.
- Registry:
  - `registry/modules.yaml`:
    - bản ghi AGE;
    - câu `deployment` của WE: thay nguyên giá trị hiện tại bằng đúng chuỗi dưới đây (MA-WE gửi qua Owner ngày
      2026-12-08; 572 ký tự, UTF-8 SHA-256 `a6453f1117ab6be0236cf6d747ba83329ec1d793a26ede40ebd250fb1ed4b29e`; trong
      chuỗi không có dấu `"`; đặt trong dấu nháy kép như các giá trị khác; IE kiểm digest trong Evidence):

      ```text
      Repository ~/Desktop/wisdom_engine (branch og_program). Code core_engine/ tracked since baseline 444897a (2026-12-08); the index keeps 32 staged we_core/ entries from an older layout (docs/history/staged_renames_2026-12-08.txt), so commits use --only. Real configs, core_engine/runs/ and logs/ are gitignored. we-worker is a systemd --user unit, disabled at boot; dashboard 8517 started by run_we.sh (nohup). No project-level AGE hooks (.claude/settings.json removed in 4d710bd, 2026-12-08); AGE governance reaches WE sessions only through the user-level AGE installation.
      ```

      Phần liên quan tới AGE (không còn hooks cấp project) đã được MA-AGE kiểm chứng. Các phần còn lại do MA-WE
      chịu trách nhiệm, vì MA-WE giữ bản ghi của module mình. `verification` của bản ghi WE cập nhật theo
      `observed: "2026-12-08"`, method nêu WE `4d710bd`;
    - BO: thêm `workspace: Robots`. Đây là tên thư mục `C:\Users\Administrator\Documents\cAlgo\Sources\Robots`;
      Owner xác nhận module là BO. `verification` INFERRED, observed 2026-12-08, method "Owner-run read-only survey
      (records/evidence/TASK-20261208-004/bo20_survey_2026-12-08.txt)".
  - `registry/systems.yaml`:
    - bỏ `OG8-6381` và dòng service age-redis;
    - BO20 chỉ thêm dữ kiện đã kiểm.
  - Không mục nào được ghi rằng AGE quản trị BO20 trước khi [B] đạt.
- Role cards:
  - `roles/cards/{SA,MA,IE}.md`: `governance_version: "1.4"`.
  - MA card, sửa nit: "disagreement that SA cannot resolve" thành "disagreement after SA audit (SA audits; it does not
    decide)". `card_version` của MA thành "0.3".

### 4. `tools/age.py`

**Lệnh:**
- `hook --part N [--fallback] | --update | --gate`
- `role <SA|MA|IE> <session_id>`
- `get <key>…`
- `build --commit <sha> [--out DIR]` (chỉ trong repo)
- `install <zip> <zip_sha256> <manifest_sha256> <source_commit>`
- `verify [--repo PATH]`
- `rollback`
- `uninstall`
- `export-evidence <legacy state dir> <out file>` (chỉ dùng một lần, cho C1)

**Bỏ:**
- `publish`, `check`, `cli`, `read`, `Unavailable`, `CONF`, `PREFIX`, `MAX_VALUE`;
- `context`, `task_summary`, `AGE_TASK`;
- `--global`, `global_installed`, `--module`;
- đọc governance qua `git show released:`;
- tiền tố `AGE_SESSION_ID=…`.

**Giữ nguyên logic:** load markers, load completeness, `fit`, designation, gate, role, CLAUDE.md notice, release
update (so digest từng key với manifest đã cài), catchup block, REALITY, fallback.

**Mới hoặc sửa:**
- Đọc governance từ `<base>/current`. Mỗi part kiểm tra SHA-256 các file nó dùng với manifest, và manifest digest với
  `install.json`. Gate chỉ so bộ digest đã nạp với bộ đã cài.
- **Quy tắc fail-closed của gate (C2), trên mọi nền tảng.** Tool bị từ chối trong cả năm trường hợp:
  1. chưa có role;
  2. interpreter không khởi động được;
  3. Python crash;
  4. treo sau khi watchdog đã chạy;
  5. treo trước khi watchdog kịp chạy.

  Cách đạt quy tắc:
  - Trong Python: watchdog (thread) thoát với mã 2 sau 10 giây; mọi lỗi đều thoát với mã 2.
  - Ngoài Python: một giới hạn thời gian độc lập với Python.
    - Linux dùng `timeout 10` của coreutils.
    - Windows chọn sau W0, chỉ dùng đường dẫn tuyệt đối, theo thứ tự:
      - **F1**, nếu W0 cho thấy hook chạy trong Git Bash:
        `"C:/Program Files/Git/usr/bin/timeout.exe" 10 "<py>" -I "<base>/current/age.py" hook --gate || exit 2`.
        Git for Windows đã có sẵn trên BO20, nên không thêm dependency. W0 kiểm `timeout.exe` có ở đường dẫn đó.
      - **F2**, nếu hook chạy trong cmd hoặc PowerShell, và W0 cho thấy hook vượt timeout thì tool bị từ chối:
        - cmd: `"<py>" -I "<base>/current/age.py" hook --gate || exit 2`;
        - Windows PowerShell 5.1 (không có `||`): `& { try { & "<py>" -I "<base>/current/age.py" hook --gate; if
          ($LASTEXITCODE -ne 0) { exit 2 } } catch { exit 2 } }`.
      - **F3**: dùng một wrapper PowerShell có giới hạn thời gian. Chỉ dùng khi F1 và F2 không đạt, W0 cho thấy
        stdin của hook vẫn đi qua được, và độ trễ p95 dưới 300 ms.
      - Không dạng nào đạt quy tắc thì dừng và báo Owner. Không khai báo BO20 được quản trị.
- Settings cấp project nằm ngoài tầm kiểm soát của AGE. Nếu một lớp settings đặt `disableAllHooks`, các hook AGE
  không chạy và không có gate.
  - `verify` báo khi user settings có khóa này.
  - W0 đọc tên khóa của settings project trong workspace BO.
  - README nêu đây là giới hạn đã biết.
- Kiểm tra Claude lồng nhau:
  - Linux: `/proc`.
  - Windows: `ctypes` CreateToolhelp32Snapshot, tên exe `claude.exe`.
  - Không đọc được thì coi là lồng nhau.
- stdout và stderr dùng UTF-8. Hostname so khớp không phân biệt hoa thường.
- Git chỉ dùng cho REALITY:
  - không có git hoặc git lỗi → `UNKNOWN`;
  - không phải repo → `not a git repository`.
- Thiếu catchup.md:
  - Báo `CATCHUP UNKNOWN`, rồi một dòng hướng dẫn: "with the Owner's consent, the session of the module's role creates
    catchup.md in the main checkout with `## Now` (Updated, Scope, Branch, State, Done, Approved, Pending, Next) and
    `## Log`; never overwrite an existing file".
  - Hook không bao giờ ghi file này.
- Trong workspace là repo AGE: báo khi `refs/heads/released` khác `source_commit` đã cài, và file trong working tree
  khác bản đã cài. Chỉ để thông báo.
- Dòng RETRIEVAL dùng đúng lệnh `get` của bản đã cài. Records chỉ có trong repo AGE chính trên OG8.
- State nằm trong `<base>/state`:
  - mỗi prompt chạm vào file state;
  - SessionStart xóa file state, marker và bản sao CLAUDE.md không được chạm trong 30 ngày;
  - `role` ghi thêm một dòng vào `state/roles.jsonl`: session_id, role, designated_at, confirmed_at, hostname,
    workspace, module, source_commit, manifest digest. File này không bao giờ bị prune (C1).
- `install`:
  - kiểm tra theo mục 2;
  - đưa vào staging, kiểm tra lại;
  - xoay vòng `previous ← current ← staging`;
  - gộp settings: bỏ entry AGE (lệnh chứa `<base>/current/age.py` hoặc `tools/age_redis.py`), thêm entry mới,
    backup, ghi atomic;
  - ghi `install.json`;
  - lần đầu thay hooks v1.3 thì ghi `first_transition_backup`.

### 5. Kiểm thử ứng viên

- [U] và [I] chạy trên OG8. [I] dùng `claude -p --setting-sources project,local --settings <file test>`.
  `--setting-sources` có trong Claude Code 2.1.339 (VERIFIED, MA, 2026-12-08).
- Token đo như WE đã làm ngày 2026-12-08 (usage của request đầu tiên). Nếu không đo được thì báo blocker, không thay
  bằng số ký tự.
- **[W0], probe Windows trên BO20, trước khi chốt dạng lệnh Windows.** Dữ kiện đầu vào là khảo sát BO20 (Evidence):
  ComSpec là cmd, PowerShell 5.1, Git Bash có ở đường dẫn mặc định nhưng không có trên PATH, không có
  `bash`/`pwsh`/`claude` trên PATH. Shell chạy hook vẫn **UNKNOWN** và không được suy ra từ các dữ kiện đó.
  - Sau khi DEC-20261208-009 được duyệt, MA giao Owner một khối PowerShell duy nhất. Khối này chỉ ghi trong
    `C:\age_w0\`, không đụng user settings, settings của workspace BO hay workspace BO.
  - Khối PowerShell làm các bước sau:
    1. Tìm `claude.exe` trong thư mục extension
       (`C:\Users\Administrator\.vscode-server\extensions\anthropic.claude-code-2.1.339-win32-x64`) và gọi theo đường
       dẫn tuyệt đối: `-p`, `--setting-sources project`, `--settings <file của từng case>`, model haiku, mỗi case một
       thư mục con.
    2. Chạy các case. Hành động thử là tool Write tạo `ran.txt`; có file nghĩa là tool đã chạy.
       - P1: shell. Hook SessionStart `echo` ghi `$BASH_VERSION`, `%COMSPEC%`, `$PSVersionTable` vào `shell.txt`.
         Biến nào được mở rộng cho biết shell nào.
       - P2: PreToolUse thoát với mã 2 → tool phải bị từ chối (đối chứng).
       - P3: interpreter không tồn tại, có và không có `|| exit 2`.
       - P4: Python crash (`os.abort()`, `SystemExit(1)`), có và không có `|| exit 2`.
       - P5: hook ngủ 30 giây với `timeout` 5 giây → tool có chạy không.
       - P6: `C:/Program Files/Git/usr/bin/timeout.exe` có không; F1 với một lệnh treo.
       - P7 (N1), đường cho phép: mỗi dạng F1, F2-cmd, F2-PS 5.1 gọi `probe.py` thay cho `age.py`, với một lệnh shell
         thật. Probe ghi JSON stdin có tới Python không và `tool_name` của tool chạy lệnh shell. Nếu tool đó không
         phải `Bash`, MA báo Owner, vì gate chỉ cho lệnh `role` qua khi `tool_name == "Bash"`.
    3. In SHA-256 của user settings trước và sau (phải là `B98A4B0D…ED19`), và tên khóa cùng lệnh hook của
       `Robots\.claude\settings.json`.
  - Xác nhận bằng extension: Owner mở `C:\age_w0\ext` trong VS Code và gửi một prompt bất kỳ. Hook P1 của thư mục
    đó ghi `shell.txt`. Kết quả phải giống P1 của binary; nếu khác thì kết quả của extension được dùng và báo MA.
  - Khối W0 đã giao: `records/evidence/TASK-20261208-004/w0_probe.ps1`, bản 2 có P7 (SHA-256 `065ce5e101731e2a0c12e24532796ca8995331854dcbfe2255cd5d993b979541`; bản 1 `fe693a02…` thay thế, chưa chạy). Khối thứ hai, đọc kết quả của
    extension, đi kèm trong lần giao (Log 2026-12-08). Kết quả do Owner gửi được lưu cạnh file đó.
  - MA chốt dạng lệnh (F1/F2/F3, mục 4) theo kết quả, ghi vào Log và báo Owner. IE cài đặt dạng lệnh đó. SA xem lại
    lựa chọn này khi audit bản ứng viên.
- **Ứng viên:**
  1. IE build zip từ commit ứng viên cuối cùng.
  2. MA review độc lập và build lại.
  3. SA xác nhận B1, C1, C2.
  4. Owner ra quyết định triển khai, ràng buộc ba giá trị cùng SHA-256 của `tools/age_deploy.sh`.

### 6. Triển khai (cần quyết định riêng của Owner; ghi ở đây để audit)

`tools/age_deploy.sh` có các lệnh con `preflight`, `deploy`, `verify`, `rollback`, `cleanup`. Owner chạy script từ
terminal thường, không chạy dưới Claude.

**Điều kiện trước [D-OG8]:**
- **Đóng mọi Claude session.** Script từ chối nếu còn tiến trình `claude`.
- Không còn file settings, tài liệu bootstrap hay memory nào ngoài AGE tham chiếu `tools/age_redis.py` hoặc
  `sen05_age/tools`. `preflight` quét lại các vị trí này ngay trước khi chuyển đổi:
  - settings: `~/.claude/settings*.json`, `.claude/settings*.json` của mọi workspace và worktree đã biết;
  - `CLAUDE.md` của từng workspace;
  - `~/.claude/projects/*/memory/`;
  - `~/.codex/AGENTS.md`.
- Ở WE đã làm xong (VERIFIED 2026-12-08, Evidence):
  - WE `4d710bd`: settings và CLAUDE.md;
  - WE `06f78d2`: catchup;
  - worktree WE đã gỡ;
  - MEMORY.md của WE đã đổi con trỏ.
- Còn lại `~/.claude/settings.json` (installer thay), `sen05_age/.claude/settings.json` (merge xóa), worktree
  TASK-003 (cleanup).
- Câu `deployment` của WE đã có trong release (mục 3).
- **N2:** `preflight` từ chối khi `git diff <base_revision> main -- <các đường dẫn nguồn của whitelist>` không rỗng
  (`main` đã sửa registry, role card hay governance sau base). Khi đó MA đưa thay đổi đó vào ứng viên, và zip phải
  được build và duyệt lại.

**Bảo toàn bằng chứng, trước mọi thay đổi (C1):**
- `git bundle create` mọi ref của repo AGE, lưu vào `~/sen05_age_audit/`. Thư mục này nằm ngoài repo, ngoài
  package và ngoài thư mục cài. SHA-256 của bundle ghi vào Evidence. **Giữ lại sau cleanup**; Owner có thể sao ra
  ngoài VM (RISK-017).
- `age.py export-evidence ~/.local/state/sen05_age/sessions` → `records/evidence/TASK-20261208-004/legacy_session_roles.jsonl`:
  - Giữ, cho mỗi session: session_id, role, designated_at, confirmed_at, nguồn nạp, framework, commit đã nạp, module,
    recorded_at; vai trò và thời điểm trong file `.designation`; số file của từng loại.
  - Không lưu context, credentials, bản sao CLAUDE.md hay digest các key.
  - Commit lên main.
- Lưu vào `records/evidence/TASK-20261208-003/`:
  - `age_v13_deploy.sh` (kiểm tra SHA-256 478ae593…5875);
  - `deploy.log`;
  - `og8-local-tests-20261208.log`.

  Kiểm tra secret trước khi commit.

**[D-OG8], cài trước rồi mới merge (B1):**
1. `install` zip đã duyệt với ba giá trị, rồi `verify`. Lúc này `tools/age_redis.py` vẫn còn, nên rollback chỉ cần
   khôi phục settings.
2. `git merge --no-ff` commit ứng viên vào main, fast-forward `released`.
3. `verify --repo`: mọi file whitelist trên `released` phải trùng manifest. Không trùng thì rollback.
4. Owner mở session và nghiệm thu theo [D-OG8].

Legacy giữ nguyên tới khi Owner nghiệm thu: age-redis.service, `~/.config/sen05_age`, `~/.local/state/sen05_age`,
cache v1.3, worktree TASK-003.

**`cleanup` (chỉ sau khi Owner nghiệm thu OG8):**
- **Quyết định riêng của Owner** (SA A3, DEC-20261208-011), chỉ được đề xuất khi đủ C1–C5:
  - C1: Owner nghiệm thu [D-OG8], câu nghiệm thu được trích nguyên văn trong record; mọi tiêu chí đạt, kể cả A1, A2;
    bằng chứng nghiệm thu đã commit lên main.
  - C2: backup settings đã sao vào `~/sen05_age_audit` kèm SHA-256 (bản v1.3: đã sao 2026-12-09;
    `first_transition_backup` và `install.json`: run_deploy.sh bước 5), hoặc Owner ghi rõ chấp nhận xóa.
  - C3: zip đã duyệt và log [I] đã có trong `~/sen05_age_audit/v14` kèm SHA-256 (đã làm 2026-12-09).
  - C4: Owner sao bundle và thư mục audit ra ngoài VM (RISK-017), hoặc ghi lý do không làm.
  - C5: `verify` đạt ngay trước cleanup; không còn session Claude.
- Legacy runtime:
  - kiểm tra không còn entry `age_redis.py` trong mọi file settings;
  - xóa `~/.local/state/sen05_age` (chỉ sau khi export ở trên đã commit);
  - xóa `~/.cache/age_v13_test`, `~/.cache/age_v13_deploy`;
  - xóa worktree và nhánh TASK-20261208-003, TASK-20261208-004;
  - xóa backup settings của v1.3 và `first_transition_backup`.
- Redis AGE:
  - stop, disable, xóa `age-redis.service` và link `default.target.wants`, `daemon-reload`;
  - xóa `~/.config/sen05_age` (conf, ACL, pass).
- SSH pilot:
  - `tools/age_remote.py` đã bị merge xóa;
  - OG8 không có key AGE (VERIFIED 2026-12-07/08);
  - BO20 còn `age_bo20_pilot`, `age_bo20_pilot.pub`, `known_hosts_age_pilot` (khảo sát của Owner). Owner gỡ các file
    này trong [B]: ghi fingerprint của public key vào Evidence, không bao giờ sao chép private key.
- Kiểm tra lại:
  - không có listener 6381;
  - MainPID của 6379/6380 và we-worker không đổi;
  - `git bundle` và evidence vẫn còn.

**[B]:**
- Đóng mọi Claude session trên BO20 (khảo sát thấy đang có 1).
- Ghi SHA-256 của user settings (`B98A4B0D…ED19`) và của `Robots\.claude\settings.json` trước khi cài.
- Cùng file zip, cùng SHA-256, cài bằng `install.cmd`. Không cài thêm gì.
- Test fail-closed trong thư mục tạm, bằng `claude.exe` của extension (đường dẫn tuyệt đối), `--settings` và
  `--setting-sources`. Test role, `/compact`, resume trong extension thật.
- Workspace BO không có Git và chưa có catchup.md. AGE chỉ báo `CATCHUP UNKNOWN` kèm hướng dẫn. Có tạo catchup.md
  cho BO hay không là quyết định của Owner. Test handoff làm trong workspace tạm.
- Rollback là `uninstall`.
- Mọi tiêu chí bắt buộc của [B] phải đạt. Nếu không: `uninstall`, báo Owner, và không ghi ở đâu rằng AGE quản trị BO20.

### 7. Rollback

- **Lần chuyển đổi đầu tiên trên OG8, trước khi nghiệm thu:** `age_deploy.sh rollback`.
  - Trước khi merge: khôi phục `~/.claude/settings.json` từ `first_transition_backup` (đúng từng byte), rồi `uninstall`
    thư mục cài.
  - Sau khi merge: thêm `git revert -m 1` merge và fast-forward `released` tới commit revert, để cây trở lại v1.3 và
    `tools/age_redis.py` có lại.
  - Redis 6381, credentials và state cũ vẫn còn. Vì vậy v1.3 chạy lại như trước.
  - Rollback được diễn tập ở AC15.
  - **Phạm vi với settings ngoài AGE (SA A4):** settings được khôi phục đúng từng byte như lúc cài, nên mọi thay đổi
    ngoài AGE sau khi cài (ví dụ `model`) bị hoàn tác. Dữ liệu nằm trong backup do `uninstall` tạo. run_rollback.sh
    liệt kê tên khóa khác nhau; Owner áp lại bằng tay.
- **Sau khi đã có package:** `age.py rollback` đổi `current` và `previous`.
- **BO20:** `uninstall`. Phần settings không thuộc AGE giống hệt như trước.

### 8. Khảo sát BO20, chỉ đọc (Owner chạy; kết quả ghi vào Evidence)

Chạy trong Windows PowerShell, bằng đúng tài khoản sẽ dùng Claude Code. Đổi `$ws` thành thư mục sẽ mở trong Claude
Code trước khi chạy. Kèm kết quả, Owner cho biết: mở Claude trên BO20 bằng cách nào, và `$ws` thuộc module nào.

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

### 9. Phối hợp với MA-WE

1. Gỡ hooks AGE khỏi settings của WE và các worktree WE: **xong** (WE `4d710bd`; worktree 001/002 đã gỡ; VERIFIED bởi
   MA-AGE 2026-12-08).
2. `CLAUDE.md` của WE trỏ tới dòng RETRIEVAL: **xong** (WE `4d710bd`; không còn `age_redis` hay `sen05_age/tools`).
3. `## Now` trong catchup.md của WE: **xong** (WE `06f78d2`).
4. Câu `deployment` của WE: **đã nhận** qua Owner ngày 2026-12-08, ghi nguyên văn ở mục 3.
5. MEMORY.md trong auto-memory của WE: con trỏ registry đổi sang dòng RETRIEVAL. **Đã thực hiện**, ngoài phạm vi ban đầu
   (Evidence, đánh giá).
   **Đã đóng:** DEC-20261208-010 (D1, WE; AGE main `2b72341`; WE catchup `a61f44b`) ghi lại việc này là sai lệch quy
   trình đã biết, giữ nguyên, không phải tiền lệ. MA-AGE đã kiểm: subject SHA-256 khớp file evidence, không có
   phê duyệt hồi tố, dòng 22 ghi UNKNOWN.
6. Trước [D-OG8], MA-WE xác nhận lại không có tham chiếu legacy mới trong WE. `preflight` cũng quét lại.

## Evidence

- 2026-12-08, MA-AGE (chỉ đọc):
  - `git grep` trong WE (og_program @ 06f78d2) không còn hook hay đường dẫn `age_redis`, `sen05_age/tools`,
    `age_remote`; chỉ còn nhắc lịch sử trong catchup.md.
  - Không còn worktree WE.
  - Trong memory của Claude projects, `~/.claude/CLAUDE.md` và `~/.codex/AGENTS.md`: không có tham chiếu.
  - File settings trên OG8 còn `age_redis`: `~/.claude/settings.json`, `sen05_age/.claude/settings.json`, worktree
    TASK-20261208-003.
- 2026-12-08, MA-AGE xác minh báo cáo migration của MA-WE (chỉ đọc):
  - VERIFIED, commit `4d710bd` (MA-WE, 16:41:34Z): chỉ xóa `.claude/settings.json` (62 dòng) và sửa 2 dòng CLAUDE.md (dòng 11,
    151: đường dẫn `age_redis.py` thay bằng con trỏ tới dòng RETRIEVAL).
  - VERIFIED, commit `06f78d2` (16:41:54Z): chỉ sửa catchup.md.
  - VERIFIED: `git diff 069fed0 06f78d2` ngoài ba file đó không có gì; status WE 56 dòng (3 M, 21 ??, 32 AD), giống
    trước.
  - VERIFIED: không còn worktree WE; nhánh `p5/TASK-20261208-001-m14`, `p5/TASK-20261208-002-m15` được giữ. WE không còn
    file `.claude/settings*.json`.
  - VERIFIED, hooks toàn cục v1.3: `install --check` cho kết quả `installed`, released 4ee58af. SHA-256 của
    `~/.claude/settings.json` là `3e0b383d…ca87`.
  - VERIFIED, trading không bị ảnh hưởng: redis-server MainPID 1282212 và redis6380 1282169 (chạy từ 06:33Z, trước khi
    MA-WE làm); we-worker 1106196; dashboard 8517 PID 1172749.
  - VERIFIED, MEMORY.md (`~/.claude/projects/-home-administrator-Desktop-wisdom-engine/memory/MEMORY.md`, mtime
    16:41:58Z):
    - so với bản snapshot gần nhất (file-history của session `a4415442`, 06:51Z), có **hai** dòng khác;
    - dòng 36: con trỏ "Registry AGE" đổi từ `python3 -I ~/Desktop/sen05_age/tools/age_redis.py get …` thành dòng
      RETRIEVAL. Đây là phần MA-WE báo;
    - dòng 22: con trỏ RISK-006 đổi "3 lần, lần cuối 04/12" thành "4 lần, lần cuối 08/12 (chưa khôi phục, Owner giữ)".
      Nội dung khớp catchup WE. **Ai sửa dòng này và lúc nào là UNKNOWN**: mtime chỉ cho biết lần ghi cuối, và MA-WE
      không báo dòng này.
  - Không có record DEC/TASK nào cho phần việc WE này. Dấu vết chỉ gồm commit WE và catchup WE.
- Đánh giá Governance của MA-AGE. Đây là ý kiến, không phải phê duyệt; MA-AGE không có thẩm quyền với WE.
  - **Phân loại D1 về nội dung là phù hợp:**
    - thay đổi cục bộ trong WE (config, tài liệu, memory);
    - không đổi interface hay dữ liệu dùng chung;
    - không có tác động vận hành, vì hooks project của WE đang im lặng khi hooks toàn cục v1.3 còn cài (hành vi đã kiểm
      ở v1.3, AC11).
  - **Về quy trình, có hai lệch:**
    - Một session tự thiết kế, thực hiện và tự kiểm. L4 quy định Lightweight mode (một session làm việc D1) chỉ áp dụng
      khi có thẩm quyền được cấp trước, và mode này chưa được kích hoạt. Standard mode yêu cầu MA và IE là hai session,
      có review độc lập. Việc Owner có cấp quyền trực tiếp cho MA-WE hay không là UNKNOWN với MA-AGE (catchup WE ghi
      "theo yêu cầu Owner").
    - Chưa có record bền.

    Prompt do MA-AGE soạn ("Phân loại, lập kế hoạch và thực hiện theo quy trình WE") đã góp phần gây mơ hồ.
  - **MEMORY.md nằm ngoài phạm vi ban đầu, nhưng đúng mục tiêu:**
    - đúng yêu cầu migration sau review SA ("xử lý toàn bộ hardcoded paths");
    - nếu giữ con trỏ cũ, sau v1.4 nó sẽ trỏ vào file không còn tồn tại;
    - memory không có Git, nên chỉ có thể truy vết qua snapshot và catchup;
    - bản gốc trước Phase 4 vẫn còn trong `memory_2026-12-07.tar.gz`, đúng yêu cầu bảo toàn memory của L5.
  - **Ảnh hưởng thực tế:** không có tác động vận hành nào; thay đổi đúng hướng; dễ hoàn tác (đã có snapshot).
  - **Khuyến nghị:**
    - Không rollback: rollback sẽ đưa lại đường dẫn legacy mà kế hoạch đòi gỡ.
    - Không tự hợp thức hóa.
    - Owner quyết định có chấp nhận việc thực hiện bằng một session như một sai lệch đã biết hay không. Nếu chấp nhận,
      MA-WE lập record WE (D1, kèm bằng chứng ở trên) và cho biết ai sửa dòng 22.

- 2026-12-08, khảo sát BO20, chỉ đọc. Owner chạy khối lệnh ở mục 8. Output thô lưu ở
  `records/evidence/TASK-20261208-004/bo20_survey_2026-12-08.txt` (SHA-256 `907540a2…58c7`). Đây là dữ kiện do Owner
  chạy và gửi: được ghi danh Owner, MA-AGE không tự kiểm.
  - Host:
    - hostname `VM-BO20`, tài khoản `VM-BO20\Administrator`;
    - Windows Server 2022 Standard Evaluation 10.0.20348;
    - Windows PowerShell 5.1.20348.558;
    - ComSpec `C:\Windows\system32\cmd.exe`.
  - Chương trình:
    - Python 3.12.7 ở `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe`; `python` và
      `py` có trên PATH, `python3` thì không;
    - git 2.55.0.windows.5 có trên PATH;
    - Git Bash có ở `C:\Program Files\Git\bin\bash.exe` nhưng không có trên PATH;
    - không có `pwsh`, `claude`, `code` trên PATH.
  - Claude Code:
    - extension `anthropic.claude-code-2.1.339-win32-x64` nằm trong `.vscode-server\extensions`;
    - lúc khảo sát có 1 tiến trình `claude` đang chạy.
  - User settings:
    - `settings.json` 288 byte, SHA-256 `B98A4B0D…ED19`;
    - các khóa: `model`, `effortLevel`, `modelSettings`, `switchModelsOnFlag`; không có hooks;
    - không có `settings.local.json`; có `CLAUDE.md` 228 byte;
    - không thấy managed settings ở hai đường dẫn đã kiểm.
  - AGE: chưa cài. Còn sót từ SSH pilot: `age_bo20_pilot`, `age_bo20_pilot.pub`, `known_hosts_age_pilot`.
  - Workspace BO (theo Owner) `C:\Users\Administrator\Documents\cAlgo\Sources\Robots`:
    - tồn tại; không phải repo git (cả ba lệnh `git rev-parse` trả rc=128);
    - chưa có `catchup.md`;
    - `CLAUDE.md` 55.890 byte; `.claude\settings.json` 568 byte (chưa biết nội dung);
    - không có `AGENTS.md` hay `settings.local.json`.
  - Hệ quả cho thiết kế:
    - Runtime chỉ dùng đường dẫn tuyệt đối và Python stdlib.
    - AGE chạy được trong workspace không có Git.
    - Không phụ thuộc `claude` hay `bash` trên PATH, không cài thêm dependency.
    - Không ghi settings cấp project.
    - Dạng lệnh gate trên Windows: F1, chốt sau W0 (Log 2026-12-08).

### IE-AGE (session 55751893, Sonnet 5.5), 2026-12-08: candidate `69618a9a180bf8ae5baf5bf70e40c826e14c18c4`

Ứng viên: nhánh task/TASK-20261208-004-v14, 4 commit trên base aa3268b (a2e9761, 2838f57, ebb8ca7, 69618a9). Trên bản clone sạch của
69618a9: `age_check` 1285/0; `test_age_check` 21/21; `test_age` 42/42. Diff nhánh không có `records/` hay `catchup.md`.

Package: `~/.cache/age_v14_test/dist/sen05_age-1.4-69618a9.zip`; build lại lần hai ra cùng bytes.
- source_commit `69618a9a180bf8ae5baf5bf70e40c826e14c18c4`
- manifest_sha256 `319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446`
- zip_sha256 `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888`
- SHA-256 của `tools/age_deploy.sh`: `4d60d4744e1e8f9af959d1a271a52720b67f21e81a852d612a09180a9332fcff`

[U] (VERIFIED, `python3 -I tools/test_age.py`):
- AC01–AC08, AC10 đạt (lớp test cùng tên). AC01 grep `tools/age.py` còn đúng hai chỗ chữ "redis": khóa `redis_instances:` của
  registry và việc nhận ra hook v1.3 `tools/age_redis.py` để thay (AC03). Không có Redis client, 6381, ssh, age_remote, đường dẫn credential.
- AC09 đạt: nguồn v1.4 SHA-256 508b03ec…85c5; thân L1–L4 giống v1.3 từng byte; build tất định; đúng whitelist; nit đã sửa.
- Chuỗi `deployment` của WE: 572 ký tự, SHA-256 a6453f11…b29e (khớp).
- Số ký tự tối đa mỗi part: 6967 / 7124 / 9039 / 9232 (ngưỡng 9500).

[I] (VERIFIED trên OG8, Claude Code 2.1.339, haiku, `--setting-sources project,local --settings <file test>`, gói của ebb8ca7 có 19
file giống hệt từng byte gói ứng viên; log ở `~/.cache/age_v14_test/it/`):
- Hook v1.3 thật không chạy: 28 session id lồng nhau, không id nào có file trong `~/.local/state/sen05_age/sessions`; không output
  hook nào của lần chạy v1.4 nhắc `tools/age_redis.py`.
- AC11 đạt: không role thì Bash, Read, Write, Edit, ToolSearch, MCP `ping`, Agent bị từ chối (không file nào được tạo, server MCP không
  được gọi); interpreter thiếu, crash, treo trước watchdog, treo sau khi gate đã chạy đều bị từ chối; `/compact` nạp lại 4 part (4 marker
  đủ, cùng release); xóa state rồi `--resume` được 4 part qua fallback và ROLE NOT SET; cài gói test mới giữa hai turn cho AGE UPDATE;
  designation trong session lồng bị từ chối; đúng lệnh `role` được gate cho qua và lệnh tự từ chối ("has not designated").
  Fixture đã dùng (nêu rõ vì khác cấu hình thật):
  - Bash/Read của subagent: matcher gate bỏ `Agent` (vì không role thì chính `Agent` bị chặn).
  - Lệnh `role`: đầu ra SessionStart/UserPromptSubmit đưa vào /dev/null, vì model đọc governance thì từ chối chạy lệnh (ba lần thử).
- AC12 đạt: session A (fixture: như trên và không có gate) sửa `## Now`; session B độc lập, cấu hình đầy đủ, nhận đúng dòng đó ở part 4.
- AC13 đạt, token request đầu (input + cache_creation + cache_read), 2 lần giống nhau: không AGE 17330; v1.3 26867 (+9537);
  v1.4 27082 (+9752; hơn v1.3 215). Từng part: 2457 / 2613 / 2888 / 1794 (tổng 9752). Trong request mỗi part xuất hiện đúng 1 lần.
- AC14 đạt: lệnh gate đã cài, 100 lần mỗi đường: cho qua p95 160 ms, từ chối p95 165 ms.
- AC15 đạt (clone độc lập, HOME tạm, `env -i`; script `~/.cache/age_v14_test/rehearse.sh`): từ chối khi còn tiến trình `claude`; từ chối
  khi main sửa whitelist (N2); từ chối khi còn tham chiếu legacy; rollback sau install-trước-merge và sau merge đều về đúng bytes settings
  v1.3 và cây v1.3 (ngoài records); deploy lại được sau rollback (hai vòng); `verify --repo` OK sau merge. Làm thêm: `cleanup` với
  `systemctl`/`ss` giả. Khác bản thật: đường dẫn repo trong bản sao settings được đổi sang clone; `pgrep` giả cho các bước cần chạy.
- AC16 đạt: trước/sau chỉ khác `main` của repo thật (commit records của MA, ecebfc5 -> 62c0f29, trong lúc test); released 4ee58af,
  settings SHA-256 ac96a935…, WE a61f44b / 56 dòng, MainPID 1282212 / 1282169 / 1200678, `~/.config/sen05_age`, danh sách
  `~/.local/state/sen05_age`, không có `~/.local/share/sen05_age`.

Khác với Plan hoặc prompt, để MA xét:
1. Chỉ còn F1, bỏ F2 (Owner và Log W0 chốt; khác câu "cài cả F1 và F2" của `ie_prompt.md`). Không còn hằng chọn dạng.
2. Lệnh gate Linux ghi đường dẫn tuyệt đối `/usr/bin/timeout` (installer tìm), thay cho `timeout` trần, theo AC03.
3. `uninstall` chỉ gỡ hook của package, không gỡ hook v1.3. `age_deploy.sh rollback` chạy `uninstall` rồi khôi phục
   `first_transition_backup` (Plan 7 viết thứ tự ngược; trạng thái cuối như nhau).
4. Gate so digest của manifest với `install.json` (Plan 4); kiểm toàn bộ file xảy ra khi nạp part.
5. Sửa một lỗi IE tự tạo trong `age_deploy.sh` (đường dẫn log test v1.3), commit 69618a9.

Chưa kiểm (UNKNOWN):
- Chưa có phần nào của `age.py` hay `install.cmd` chạy trên Windows. Đặc biệt Toolhelp32 (ctypes): nếu lỗi thì mọi designation trên
  BO20 bị coi là lồng nhau (fail-closed). Chỉ [B] kiểm được.
- `reference_scan` của `preflight` mới chạy trên HOME tạm, chưa chạy trên file thật.

Quan sát: part 4 còn cách ngưỡng 268 ký tự (WE, `## Now` đầy 1500); vượt thì khối bị thay và gate từ chối. SHA-256 của
`~/.claude/settings.json` là ac96a935… từ lúc IE bắt đầu, khác 3e0b383d… MA đã ghi; IE không ghi file này, ai đổi là UNKNOWN.

### MA-AGE independent review (session d8b728d9), 2026-12-09: **PASS** for the candidate stage

Evidence: `records/evidence/TASK-20261208-004/ma_review_2026-12-09.txt` (SHA-256 `deafb6c0…`). Reviewed the code and
documents of 69618a9 against the Plan; not the IE summary alone.

1. Scope (VERIFIED): aa3268b..69618a9 changes only the paths of Plan 3 (34 files); no `records/` or `catchup.md`.
   IE deviations accepted: F1 only (W0 decision); absolute `/usr/bin/timeout` (AC03); `uninstall` removes only package
   hooks and `age_deploy.sh rollback` restores `first_transition_backup` after it (same end state); the gate checks the
   manifest digest, the part hooks check every file.
2. Rebuild (VERIFIED): own clone, `build --commit 69618a9…` gives manifest `319b964e…4446` and zip `a978cc1b…0888`,
   byte-identical to the IE zip. 20 members checked against the git blobs without the build code.
3. Legacy (VERIFIED in the package and the candidate tree): no Redis client, 6381, SSH or age_remote; two `redis`
   strings in age.py are registry parsing and recognition of the v1.3 hook for replacement. Removed:
   `tools/age_redis.py`, `tools/age_remote.py`, `.claude/settings.json` (duplicate project hooks), `design/redis_6381.md`,
   registry `OG8-6381`. The legacy runtime (age-redis.service, `~/.config/sen05_age`, legacy state) stays until
   `cleanup` after OG8 acceptance, as planned.
4. Preserved (VERIFIED by tests and reading): L1-L4 bodies byte-identical; v1.4 source 508b03ec…85c5; designation,
   `role`, gate, load completeness, AGE UPDATE, REALITY without git, catchup `## Now` with the creation hint, handoff
   (AC12); AGE never writes catchup.md or project settings. Tokens: v1.4 27082 against v1.3 26867 (+215, +0.8%),
   raw logs checked; no part injected twice.
5. Variant tests: valid as component and isolated integration evidence, **not** end to end on the real
   configuration. Limits: [I] excludes the real user settings by design; the role command was run with the hook
   output sent to /dev/null because haiku, after reading the governance, refused to run it; the subagent case used a
   gate matcher without `Agent`; AC12 session A ran without the gate; AC15 used a settings copy with rewritten paths and
   a fake `pgrep` (and fake `systemctl`/`ss` for `cleanup`). Nothing of age.py or install.cmd has run on Windows.
   The real role flow, /compact, resume and handoff are proven only by [D-OG8]; Windows only by [B].
6. Global settings SHA-256 3e0b383d… → ac96a935… (VERIFIED facts, INFERRED cause): the AGE hooks are exactly the
   v1.3 entries (`age_redis.py install --check`: installed); the file was written 2026-12-08 17:07:15Z, 4.5 min before
   the IE session started, and `model` is now `sonnet`. Cause INFERRED: Claude Code wrote the model choice for the IE
   session. Which non-AGE keys changed is UNKNOWN (the earlier bytes are not kept). No AGE hook was changed.
   Consequence for deployment: `rollback` restores the settings bytes of install time, so a non-AGE setting changed
   after install is undone by a rollback.
7. Part 4 margin 268 characters (WE, role MA, `## Now` of 1500): the IE note "gate denies" is **not correct**. MA test:
   an overflow replaces RETRIEVAL first, then the module record, with pointers; conventions, card and catchup stay,
   the marker stays complete and the gate allows. Risk low (degradation, not denial). Part 3 (9039, fixed text) would
   deny on overflow, but it changes only with a governance release and `test_every_output_under_limit` catches it:
   run `tools/test_age.py` before every new package (build runs only the validator).
   Nested Claude on Windows: the plain-form chain reaches claude.exe in the binary and the extension (W0, VERIFIED);
   the Toolhelp32 code of age.py has not run on Windows (UNKNOWN). If it fails, every designation on BO20 is refused
   (fail closed, visible at once). A nested session whose chain is broken (a detached launch) is not detected, on
   Linux as on Windows: a guardrail limit under RISK-001, not new in v1.4. Covered by the [B] criterion.
8. `tools/age_deploy.sh` (SHA-256 4d60d474…fcff), read in full: matches Plan 6 and 7. `preflight` refuses while
   `claude` runs, on a dirty or wrong branch, on N2, on a wrong zip triple and on legacy references (MA dry run on the
   real files today: 205 files, 0 hits). Evidence before any change: git bundle in `~/sen05_age_audit` (never deleted),
   session-role export, v1.3 script checked against 478ae593…5875, secret scan before commit. Install before merge;
   `verify --repo` failure rolls back. `cleanup` only after a merge, with evidence committed and a bundle present;
   it touches only the user unit `age-redis.service` and AGE folders, and stops if the MainPID of redis-server,
   redis6380 or we-worker changes. `~/.cache/age_v13_deploy/state` is not copied; its values (PRE_SHA 3b016ecd…,
   merge 4ee58af, backup path) are already in TASK-20261208-003. Not run on the real environment (not authorised).
9. Nits, not blocking: package/README.md shows `python3 -I` for verify/rollback/uninstall, which does not exist on
   BO20 (`py -3 -I` or `python -I`), and its "Use" step 3 does not say "with the Bash tool" (the hook text does).
   MA gives the exact Windows commands in the [B] instructions; fix in the next release.

Real environment unchanged by the candidate stage (VERIFIED 2026-12-09): no `~/.local/share/sen05_age`, released
4ee58af, Redis 6379/6380 and we-worker MainPIDs unchanged, age-redis active.

### SA Final Audit, 2026-12-09: CONDITIONAL PASS, accepted by the Owner with A1–A4, C1–C5, B1–B2

Report: `records/evidence/TASK-20261208-004/sa_final_audit_2026-12-09.txt` (SA, e30fc6e). Conditions mapped in
DEC-20261208-011 (proposed) and in the [D-OG8] and [B] criteria, Plan 6 (cleanup) and Plan 7 (rollback) above.

**Gate integrity limit (SA A2, recorded as required):** at every tool call the gate checks only
`sha256(MANIFEST.json) == install.json.manifest_sha256`, the load markers and the role. It hashes no governance file,
role card or `age.py`; the full check (`verify_release`) runs when parts load, on `get`, `role` and AGE UPDATE. A file
in `current/` changed while the manifest stays is noticed at the next load (gate denies) and by `verify`. A changed
`age.py`, or a consistent rewrite of the files, `MANIFEST.json` and `install.json` by a process of the same account, is
not detected. This detects accidental damage and incomplete installs; it is not tamper protection (RISK-001).

Preserved 2026-12-09 by the MA (SA C2, C3, at the Owner's request): `~/sen05_age_audit/v14/` (700/600) with the
approved zip, `age_deploy.sh` from the 69618a9 blob, `deploy_vars.sh`, `ie_tests_2026-12-08.tar.gz` (it, rehearsal,
rehearse.sh, before/after, v13), the two v1.3 settings backups (SHA-256 3b016ecd…, the settings before AGE) and the
current settings (ac96a935…); `SHA256SUMS`.

## Open questions and blockers

1. Đã đóng 2026-12-08: kết quả khảo sát BO20 đã nhận (Evidence).
2. Đã đóng 2026-12-08 bằng W0 (Log): hook chạy trong Git Bash, cả binary lẫn extension; hook vượt timeout thì tool
   vẫn chạy; `Robots\.claude\settings.json` chỉ có hook graphify, không có `disableAllHooks`. Cách kết hợp với deny
   của AGE kiểm ở [B].
3. Đã đóng 2026-12-08: câu `deployment` của WE đã nhận, ghi ở mục 3.
4. Đã đóng 2026-12-08 (DEC-20261208-010): Owner giữ nguyên migration của WE, coi là sai lệch quy trình đã biết, không phải tiền lệ.
   MA-WE bổ sung record D1 theo đúng trình tự thực tế, không ghi phê duyệt hồi tố. Người sửa dòng 22 của
   MEMORY.md: UNKNOWN. Bằng chứng sẵn có (snapshot trong file-history) không cho biết; không điều tra thêm.

## Handoff

**Closed 2026-12-09 (status done).** [D-OG8] and [B] are accepted, and the kit is approved (DEC-20261209-005).
Follow-up work belongs to the AGE v1.4 project, as listed in the last Log line. The text below is history.

**[D-OG8] is complete on OG8** (2026-12-09).
- Deployed under DEC-20261208-011 and accepted by the Owner (`og8_acceptance.md`).
- Cleaned up under DEC-20261209-002 (`cleanup_2026-12-09.txt`).
- Open: RISK-017 (off-VM copy deferred); MA-WE to trim the WE `## Now`.

**Next: [B] on BO20.** The Owner asked the MA to prepare it with this procedure:
1. copy the package;
2. install with one command;
3. open Claude;
4. assign the role;
5. acceptance.

The same approved zip is used. Everything is in English (DEC-20261209-001). There is no new dependency and no
cross-VM sync. Nothing is installed before the Owner approves. TASK status stays review until [B] is decided.

[B] tooling: DEC-20261209-004 (approved at db5dd8b) replaces the DEC-20261209-003 install procedure with the
universal kit plus Remove_SSH_Pilot_BO20.bat. Next: the Owner downloads both files by Google Drive and follows
`records/evidence/DEC-20261209-004/bo20/BO20_steps.md`; MA-AGE grades [B].

[B] approved by the Owner 2026-12-09 (DEC-20261209-003 at 511fdc2; SSH pilot files deleted only after the pre-check in the
install block). Next: the Owner copies the files by Google Drive and runs guide steps 2-5. Prepared:
- guide `records/evidence/DEC-20261209-003/bo20_deploy_guide.md`;
- `bo20_install.py` 01e17865…a4fd (install, with a rehearsal in a temporary profile on BO20; uninstall);
- `bo20_accept.py` 0ee8ef70…a6ea (automated acceptance checks);
- staged with the zip in OG8 `~/sen05_age_audit/v14/bo20/`;
- rehearsed on OG8: `rehearsal_2026-12-09.txt`.

[D-OG8] status (MA-AGE d8b728d9, 2026-12-09):
- Passed (VERIFIED):
  - sessions closed before the deploy;
  - install with the three values;
  - verify (A2 after deploy) and verify --repo;
  - Redis 6379/6380 MainPIDs unchanged; we-worker and age-redis not restarted;
  - resume of an old session: d8b728d9 started under v1.3 and was reloaded by the v1.4 hooks;
  - REALITY correct;
  - governance injected once, with no reinjection on later prompts;
  - A1 panel: one roles.jsonl line with all 9 Plan 4 fields;
  - A1 nested: `claude -p "ROLE: SA" --model haiku` in a scratch directory was refused ("runs under another Claude
    process"), with no designation and no roles.jsonl line, and the installed gate returns exit 2 for that session;
  - WE workspace (dry run, synthetic session): WE record and REALITY shown;
  - tokens measured: 28,389 characters in 4 parts, about 8.1k tokens (estimate).
- Finding, not an AGE defect: WE `## Now` is 1609 characters (limit 1500). The hook therefore points to the file
  instead of injecting it. MA-WE should trim it; MA-AGE does not edit WE.
- Passed in the Owner's CLI session 411cb212-aaa8-4289-bb40-dbe6456daba3 (VERIFIED from its transcript and state):
  - A1 CLI: exactly one new roles.jsonl line with all 9 fields; 2 lines in total;
  - handoff: the session reported this session's `## Now` correctly, and it found a stale "released = main" in
    catchup, now fixed;
  - /compact: the SessionStart compact hooks reloaded parts 1-4 (framework 1.4), and the role stayed MA without a
    new designation.
- Observation: state of a session aea67ae0 (source startup, 02:38:06Z, sen05_age, no role, no transcript). INFERRED:
  a Claude startup in the Owner's CLI test before 411cb212. It has no role and no effect.
- Then: the Owner's acceptance statement, `og8_acceptance.md` (C1), and the clean-up approval.
  - Before that approval: run_cleanup.sh gets the user D-Bus check and English messages (DEC-20261209-001) and is
    rehearsed again.
  - C4 needs the Owner's statement.
- [B] is a separate decision (B1, B2), in English (DEC-20261209-001).

## Log

- 2026-12-08: created (proposed) by MA-AGE session d8b728d9-fadf-4ec5-a16e-ad2fac0f9880.
- 2026-12-08: Owner accepted the SA Independent Architecture Review and asked for B1 (approval bound to source_commit,
  manifest digest and zip SHA-256; same artifact on OG8 and BO20; no rebuild; verify released against the manifest
  after merge; install before merge if safe), C1 (role evidence kept before old state is deleted, metadata only; git
  bundle and evidence outside the package), C2 (use the BO20 survey; identify the extension's hook shell before fixing
  Windows hooks; real BO20 gate checks for no role, interpreter not starting, crash, timeout including before the
  watchdog, role assignment; stop and report if not met) and the migration conditions (sessions closed, MA-WE legacy
  paths, rollback until acceptance, full removal after acceptance, trading untouched). Plan, criteria and scope revised
  by MA-AGE session d8b728d9; MA-WE items 1-3 verified done; BO20 survey results and the WE deployment text not
  received.
- 2026-12-08: MA-AGE session d8b728d9 verified the MA-WE migration report read only:
  - WE 4d710bd and 06f78d2, worktrees removed, MEMORY.md pointer changed, v1.3 global hooks installed, no change to
    trading, Redis or services (Evidence).
  - A second MEMORY.md line (RISK-006 count) also changed; who changed it is UNKNOWN.
  - Governance assessment recorded; the decision on the single-session D1 execution is left to the Owner.
  - The WE `deployment` text from MA-WE (via the Owner) was put verbatim into Plan 3 for the candidate (SHA-256
    a6453f11…b29e).
  - The migration preconditions were widened to memory and bootstrap files, with a `preflight` re-scan.
  - The BO20 survey results have still not been received.
- 2026-12-08: Owner decision on the WE migration: keep it, no rollback.
  - It is a known process deviation, not a precedent for an MA doing IE work or widening scope without approval.
  - MA-WE adds a D1 record of the actual sequence, with evidence; no retroactive approval.
  - MEMORY.md line 22: source UNKNOWN (no available evidence; no separate investigation).
- 2026-12-08: BO20 survey received from the Owner (Evidence; raw output in records/evidence/TASK-20261208-004/).
  Plan and criteria revised by MA-AGE session d8b728d9:
  - workspace without Git; absolute paths only, no dependency on claude, bash or python3 on PATH, no new dependency;
  - project settings never written, BO20 user settings bytes restored on uninstall;
  - catchup.md missing in the BO workspace: hint only, creation left to the Owner;
  - Windows gate forms F1/F2/F3 decided by W0 (hook shell still UNKNOWN, not inferred);
  - W0 uses the extension's bundled claude.exe by absolute path, plus one extension UI check;
  - BO20 SSH pilot remnants removed in [B];
  - BO `workspace: Robots` for the registry.
  Final baseline for the SA's confirmation of B1, C1 and C2.
- 2026-12-08: Owner approved DEC-20261208-009 (D3) and this TASK on baseline aa3268b after the SA Independent
  Architecture Review PASS. N1 and N2 were accepted within scope; their text has not been received, and the IE starts
  only after it is recorded here. Candidate stage only. Status approved, base_revision aa3268b, recorded by MA-AGE
  session d8b728d9.
- 2026-12-08: W0 block (w0_probe.ps1, SHA-256 fe693a02…) and IE prompt (ie_prompt.md, SHA-256 deee5dc9…) issued.
  The PowerShell syntax was not machine-checked: no pwsh on OG8.
- 2026-12-08: DEC-20261208-010 (MA-WE, AGE 2b72341, WE a61f44b) verified read only: subject digest matches, no
  retroactive approval, line 22 UNKNOWN. Plan 9 item 5 and the WE migration pending item closed. No further WE
  investigation.
- 2026-12-08: SA notes N1 and N2 (SA report confirming baseline aa3268b), verbatim as given by the Owner, who accepted
  both within the approved scope:
  > **N1. Trước khi giao khối W0 cho Owner (trong phạm vi W0 đã duyệt):** W0 hiện chỉ thử các đường *từ chối* (P2–P6). Nên thêm **một case cho đường cho phép**, chạy với dạng lệnh sẽ chọn:
  > - JSON từ stdin của hook phải tới được Python. Cụ thể, với dạng PowerShell 5.1 F2, chưa chắc process con nhận được stdin.
  > - Cần biết tool nào chạy lệnh shell trên Windows. Gate chỉ cho lệnh `role` đi qua khi `tool_name == "Bash"`.
  >
  > Nếu thiếu case này, cả hai lỗi đều vẫn fail-closed, nhưng chỉ lộ ra ở [B], sau khi OG8 đã triển khai, và lúc đó phải sửa lại dạng lệnh.
  >
  > **N2. Kiểm khi ra quyết định triển khai (preflight):** `verify --repo` chỉ phát hiện sau khi đã merge nếu `main` có sửa file thuộc whitelist (registry, role card, governance) sau `base_revision`. Ví dụ: SA được phép sửa registry trên main. Lúc đó đã phải `git revert`. Nên để `preflight` kiểm `git diff <base_revision> main -- <các đường dẫn whitelist>` rỗng trước bước install, hoặc giữ nguyên các đường dẫn đó trên main cho tới khi merge.
- 2026-12-08: N1 and N2 applied, nothing else changed: AC17 and Plan 5 (P7, allow path), AC15 and Plan 6 (preflight
  check). W0 revision 2 (SHA-256 065ce5e1…): probe.py reads the hook's stdin (3 s limit) and records event, tool_name,
  command and parent chain; cases a0 (raw), a1 (F1), a2 (F2 cmd), a3 (F2 PS 5.1), a4 (`$input |`, data only, not an
  approved form) with a real shell command; the extension session also records PreToolUse. The Owner's check found
  that revision 1 (c10_allow) did not read stdin. probe.py stdin handling tested on OG8; PowerShell syntax not
  machine-checked (no pwsh). The IE may start.
- 2026-12-08: IE-AGE session 55751893 (Sonnet 5.5) started. Checked: ie_prompt.md SHA-256 a0cb9ab7…9d12, status approved,
  approval DEC-20261208-009, base aa3268b, N1/N2 in this Log, no TASK-004 worktree, main @ 69f6419 clean. Windows command
  form (W0) not yet recorded.
- 2026-12-08: W0 block 1 (revision 2) run by the Owner on BO20; output verbatim in
  `records/evidence/TASK-20261208-004/w0_result_2026-12-08_block1.txt` (SHA-256 fb8433c2…). MA reading, Claude Code
  2.1.339 bundled binary:
  - Hook shell: **Git Bash** (VERIFIED: `$BASH_VERSION` 5.3.15 expanded, `%COMSPEC%` and `$PSVersionTable` not;
    parent chain `python.exe <- bash.exe <- bash.exe <- claude.exe`). Git Bash is not on PATH; Claude Code finds it.
  - Deny path: exit 2 denied (c2); missing interpreter and crash allowed without `|| exit 2` (c3, c5), denied with it
    (c4, c6); **a hook that exceeds its timeout lets the tool run** (c7), so F2 fails the rule of Plan 4;
    `timeout.exe 3 … || exit 2` on a hang denied (c8). c9 and a3/a4 (PowerShell syntax) fail in Bash, as expected.
  - Allow path (N1): stdin JSON reaches Python for the raw form, F1 and the `|| exit 2` form (stdin_bytes 500-547,
    json ok). **Windows exposes two shell tools: `Bash` and `PowerShell`** (haiku tried PowerShell first, then Bash);
    both hit the `*` matcher.
  - F1 parent chain stops at `timeout.exe <- timeout.exe` (claude.exe not visible); the plain form reaches claude.exe.
  - BO workspace project settings: only key `hooks`; PreToolUse `Bash|Grep` and `Read|Glob` call
    `graphify.EXE hook-guard`; no `disableAllHooks`. Not AGE; AGE does not touch them. How their output combines with
    an AGE deny is UNKNOWN until [B] (a session without role must still be denied in the real BO workspace).
  - Integrity values not printed: defect in the MA script (function `H` shadowed by the alias `h` = Get-History).
    The script only reads those files. Block 2 prints them with size and modification time.
- 2026-12-08: Provisional W0 decision (final after block 2 shows the same shell in the extension session and F1
  denies a missing interpreter and an abort):
  - Windows gate form **F1**: `"C:/Program Files/Git/usr/bin/timeout.exe" 10 "<py>" -I "<base>/current/age.py" hook --gate || exit 2`.
    F2 rejected (c7); F3 not needed.
  - Only the PreToolUse gate uses F1. The other hook events use the plain form `"<py>" -I "<base>/current/age.py" hook`,
    as on Linux. The nested-Claude check runs in the designation hook (UserPromptSubmit), whose chain reaches
    claude.exe in the plain form; it must never run under timeout.exe.
  - The role command passes only with `tool_name == "Bash"` (unchanged). Because Windows also has the `PowerShell`
    tool, the deny text before a role names the Bash tool for the role command. This is text inside the existing
    rule, not a new mechanism.
  - A nested designation on Windows (claude.exe under another claude.exe) is still unverified; it stays a [B]
    criterion.
- 2026-12-08: W0 block 2 issued: `w0_block2.ps1` (SHA-256 a927323d…): extension result, F1 with a missing
  interpreter and with `os.abort()`, integrity values.
- 2026-12-08: W0 block 2 run by the Owner on BO20; output verbatim in
  `records/evidence/TASK-20261208-004/w0_result_2026-12-08_block2.txt` (SHA-256 73dd1677…):
  - Extension session (VS Code, Claude Code 2.1.339): hooks in **Git Bash** (`$BASH_VERSION` 5.3.15), same as the
    bundled binary; stdin JSON reaches Python for SessionStart and PreToolUse; the shell command ran with
    `tool_name` **Bash**. Chain `python.exe <- bash.exe <- bash.exe <- claude.exe <- node.exe <- node.exe <- cmd.exe
    <- code-….exe`: one claude.exe, so a normal extension session is not seen as nested.
  - F1 with an interpreter that does not start, and with `os.abort()`: tool denied (both `tool_ran=False`).
  - Integrity: user settings SHA-256 B98A4B0D…ED19, 288 bytes, modified 2026-12-08T08:06:19Z, before the W0 start
    17:14:13Z: unchanged. BO project settings SHA-256 E9909636146CDA387B5C85D7E9B94289583C8C7065A28D8FDD4D3141EE2577A4,
    568 bytes, modified 2026-10-11: unchanged; baseline for [B].
- 2026-12-08: **W0 decision, final (MA, under Plan 4 and 5; AC17 [W0] passed).** On Windows:
  - The PreToolUse gate uses F1:
    `"C:/Program Files/Git/usr/bin/timeout.exe" 10 "<py>" -I "<base>/current/age.py" hook --gate || exit 2`.
    Fail closed for all five Plan 4 cases: role check (by the gate), interpreter missing (f1_missing), crash
    (f1_abort; c6), hang before the watchdog (c8), and hang after it (watchdog exit 2, as on Linux).
  - The other hook events use the plain form `"<py>" -I "<base>/current/age.py" hook`. The nested-Claude check never runs
    under timeout.exe, which hides the chain above it.
  - The role command passes only with `tool_name == "Bash"`. The deny text before a role tells the AI to run it with
    the Bash tool, because Windows also has the PowerShell tool.
  - F2 rejected (c7: a hook timeout lets the tool run); F3 not needed.
  - The IE sets the single Windows constant to F1 and keeps the F2 code only if removing it is no simpler.
  - The Owner may delete C:\age_w0 on BO20: the outputs are recorded here.
- 2026-12-08: IE-AGE 55751893: candidate 69618a9 built; [U] and [I] pass (Evidence); status review. Not merged, not deployed.
- 2026-12-09: MA-AGE d8b728d9 independent review of 69618a9: **PASS** for the candidate stage. Rebuild identical
  (manifest 319b964e…, zip a978cc1b…); tests on a clean clone 1285/0, 21/21, 42/42; legacy absent from the package;
  part 4 overflow degrades without denial (IE note corrected); settings digest change outside the AGE hooks (cause
  INFERRED: model choice). Evidence ma_review_2026-12-09.txt (deafb6c0…). Next: SA final audit. Status stays review.
- 2026-12-09: SA final audit of candidate 69618a9 (SA session 16de7af7-d01e-4e90-9ffb-8249ab1773cf, role designated by the Owner; read only, no test rerun, no candidate tool or script run): **CONDITIONAL PASS**. The Owner accepted the result and all conditions (attributed, not authenticated): "Owner chấp nhận kết quả Final Audit — CONDITIONAL PASS và toàn bộ điều kiện A1–A4, C1–C5, B1–B2." [D-OG8] may be approved with A1 (real-config role flow and nested refusal), A2 (`verify`; gate checks only the manifest digest, recorded under RISK-001), A3 (clean-up separate, only after C1–C5: acceptance recorded, settings backups, approved zip and [I] logs preserved in ~/sen05_age_audit, off-VM copy, `verify`) and A4 (first-transition rollback restores all of ~/.claude/settings.json, non-AGE keys included); [B] separate, with B1 (deny tested in the real Robots workspace with the graphify hooks) and B2. Evidence sa_final_audit_2026-12-09.txt (SHA-256 3ed9430d…6c74). Status stays review.
- 2026-12-09: MA-AGE d8b728d9, after the SA record above and the Owner's acceptance of A1–A4, C1–C5, B1–B2 (Owner to
  MA-AGE). The MA added:
  - A1 and A2 to the [D-OG8] criteria;
  - B1 and B2 to the [B] criteria;
  - C1–C5 to Plan 6 cleanup and A4 to Plan 7;
  - the gate limit to Evidence and RISK-001.

  The MA preserved the zip, test logs and settings backups in `~/sen05_age_audit/v14`. DEC-20261208-011 is proposed
  with the deployment guide. No IE work, no rebuild.
- 2026-12-09: MA-AGE d8b728d9, at the Owner's request (Minimum Necessary Complexity, KISS), cut the Owner's
  procedure to 5 steps with one command block each.
  - The MA added run_deploy.sh, run_rollback.sh and run_cleanup.sh. They wrap the approved `age_deploy.sh` and stop
    with the reason on the first failure.
  - The wrappers were rehearsed in a temporary HOME (cases A–F as expected) and copied to `~/sen05_age_audit/v14`
    (SHA256SUMS checked).
  - The guide was rewritten, and DEC-20261208-011 binds the wrapper digests.
  - The package, the code and the SA conditions are unchanged. No IE work. Status stays review.
- 2026-12-09: the Owner approved DEC-20261208-011 at commit ee186f1, with every artifact and SHA-256 bound in it.
  The Owner accepted the A4 rollback scope; clean-up and BO20 are excluded (statement in DEC provenance; attributed,
  not authenticated). Recorded by MA-AGE d8b728d9.
  - Read-only preflight parts checked on the real environment: N2 whitelist unchanged since aa3268b, `released` is an
    ancestor of main, 69618a9 not in main, reference scan clean.
  - Next: the Owner runs step 3. Status stays review until the [D-OG8] acceptance.
- 2026-12-09: the Owner ran run_deploy.sh.
  - age_deploy.sh deploy completed: install 69618a9, merge 9136343, verify and verify --repo OK.
  - The wrapper stopped at step 5/5 on a false age-redis stop: `systemctl --user` failed in the Owner's terminal
    (user D-Bus). Defects D-W1 (empty user-service values accepted in step 3) and D-W2 (rollback advice after a
    complete deploy).
  - The Owner kept v1.4. MA-AGE d8b728d9 verified the state, completed the step 5 copies (SHA256SUMS: 18 entries,
    OK) and ran the acceptance checks listed in Handoff.
  - Evidence: `records/evidence/DEC-20261208-011/deploy_2026-12-09.txt`.
  - Owner convention DEC-20261209-001: English for installation deliverables.
- 2026-12-09: Owner CLI session 411cb212 passed A1 CLI, handoff and /compact. Every [D-OG8] check before clean-up
  has passed. WE `## Now` over its limit is noted for MA-WE. Waiting for the Owner's acceptance statement (C1).
- 2026-12-09: the Owner accepted [D-OG8], quoted in `og8_acceptance.md` (C1), and allowed the clean-up preparation.
  - MA wrote run_cleanup.sh a6de1660…3f94 (English, D-Bus, self-checking) and rehearsed it (G1–G8).
  - MA proposed DEC-20261209-002.
  - The read-only checks before writing it found clean, merged worktrees, no client on 6381, and default.target as
    the only dependant of age-redis.
- 2026-12-09: the Owner approved DEC-20261209-002 at 935d7cd (run_cleanup.sh a6de1660…3f94).
  - C4: off-VM copy deferred; the audit folder stays whole on OG8; RISK-017 stays open.
  - Recorded by MA-AGE d8b728d9. Next: the Owner runs the clean-up block.
- 2026-12-09: the Owner ran the clean-up (DEC-20261209-002): CLEANUP OK.
  - MA verified the final state independently (`cleanup_2026-12-09.txt`). [D-OG8] is complete.
  - Settings note: the key `tui` was added at 02:38:26Z during the Owner's CLI test (INFERRED: written by Claude
    Code). It is not an AGE change; the AGE hooks are intact (10 commands).
  - Next: prepare [B] on BO20 as the Owner asked.
- 2026-12-09: MA-AGE d8b728d9 prepared [B] for BO20: scripts bo20_install.py and bo20_accept.py (English, standard
  library), a 5-step guide and DEC-20261209-003 (proposed).
  - The package is unchanged.
  - The scripts were rehearsed on OG8: I1–I5, A1–A3 and U1 as expected; one no-role test defect was fixed before the
    digests were bound.
  - Nothing is installed on BO20.
- 2026-12-09: the Owner approved DEC-20261209-003 at 511fdc2, with the condition: delete the SSH pilot files only
  after confirming they serve only the old AGE pilot and are unused, and stop otherwise.
  - The condition is implemented as a pre-check in the Owner's install block; the scripts are unchanged.
  - OG8 accepts only `backtest_system@BO20` and no pilot key (VERIFIED).
  - The guide was revised for the Google Drive transfer.
  - Nothing is installed on BO20 yet.
- 2026-12-09: MA-AGE d8b728d9, at the Owner's request, built a universal installation kit and proposed
  DEC-20261209-004 (D3).
  - Kit: AGE_Install_Kit_v1.4.zip 337e5916…86b4, OG8 ~/sen05_age_audit/v14/kit/. It holds Install/Uninstall .bat and
    .sh, age_kit.py 8674a304…15bc, README.md and SHA256SUMS, plus the unchanged approved zip.
  - BO20-only steps stay outside the kit: Remove_SSH_Pilot_BO20.bat b2b2e824…0d96 (the DEC-20261209-003 pilot
    condition) and the B1 panel test (BO20_steps.md).
  - If approved, these replace bo20_install.py and bo20_accept.py for [B]. The [B] scope and criteria are unchanged.
  - Rehearsed on OG8 in a temporary HOME (rehearsal_2026-12-09.txt). `age_kit.py check` on the real OG8 install:
    14 PASS, 0 FAIL.
  - Nothing installed on BO20; OG8 not redeployed.
- 2026-12-09: the Owner approved DEC-20261209-004 at db5dd8b.
  - Before recording, MA-AGE verified that the package inside the kit has the full v1.4 SHA-256 accepted on OG8
    (a978cc1b…da70888; manifest 319b964e…4446).
  - The earlier reply's abbreviation "…0d88" was a reporting error; the records were correct.
  - The kit replaces the earlier BO20 install procedure. The pilot conditions are unchanged.
  - Nothing is installed on BO20 yet.
- 2026-12-09: [B] run on BO20 by the Owner with the kit (DEC-20261209-004); results received in the MA-AGE session
  (`records/evidence/DEC-20261209-004/bo20/bo20_results_2026-12-09.md`).
  - Passed:
    - B1 without a role: all four calls denied with `AGE GATE`;
    - ROLE: MA confirmed;
    - B1 with the role: all four calls ran, with only the graphify reminder shown;
    - /compact and resume: MA, framework 1.4.
  - `age_kit.py check` stopped on Windows with a UnicodeDecodeError: a kit defect (cp1252 decoding).
  - The Owner allowed a rerun with `-X utf8`: 15 PASS, 0 FAIL (Owner statement; full output still to be pasted).
  - Robots catchup.md created on BO20 (Owner statement).
  - Still needed before grading: install.log, the pilot record, the check report, `graphify --version` and the
    Robots project settings SHA-256.
- 2026-12-09: MA-AGE d8b728d9 verified the root cause, fixed age_kit.py minimally (UTF-8 for every subprocess call
  and for its own stdout) and proposed DEC-20261209-005: kit zip dc507d22…846f, age_kit.py a9fb5cb8…e0cf.
  - Reproduced on OG8; fix tested under Windows-like encodings and on Linux (real OG8 check 14 PASS, 0 FAIL).
  - Windows test: one `check` on BO20 with the new kit. No reinstall.
- 2026-12-09: MA-AGE d8b728d9 graded [B] from the BO20 evidence (install.log, pilot record, check report
  check_20261209T064654Z, graphify 0.9.77, Robots settings e9909636…77a4): **all 19 mandatory [B] criteria PASS**,
  B1 and B2 included (`records/evidence/DEC-20261209-004/bo20/b_grading_2026-12-09.md`).
  - Check run: helper 8674a304 under `-X utf8`, allowed by the Owner. 15 PASS, 0 FAIL.
  - SSH pilot fingerprint: SHA256:xO+sIkX0xTFtSYZY6wBsAiwxAe/+dbxgsLSjEAdOWcs; all three files removed; the
    backtest_system key kept.
  - Awaiting the Owner's acceptance of [B].
  - Separately pending: the Windows run of the fixed kit (DEC-20261209-005). The fixed kit was not yet copied to
    BO20, and MA-BO stopped correctly.
- 2026-12-09: the Owner accepted [B]: "Owner nghiệm thu [B] trên BO20 theo b_grading_2026-12-09.md".
  - [D-OG8] and [B] are both complete.
  - AGE v1.4 governs the Claude sessions of the user Administrator on BO20 (read-only, no records there).
  - Registry unchanged at the Owner's request: AGE `hosts: [OG8]`. Recording BO20 there is a separate Owner
    decision.
  - Before closing: DEC-20261209-005 (kit fix), its Windows check on BO20, and the replacement of the kit on Google
    Drive.
- 2026-12-09: Owner requests: close TASK-20261208-004 and the OG8/BO20 deployment records once the fixed kit is
  checked on BO20 and DEC-20261209-005 is approved; keep the AGE v1.4 project open; write an English as-built white
  paper and add it to the official kit; review the registry (identity versus deployment state) and propose a minimal
  option before any change; then deploy from scratch on OE (Windows) and DE (Linux) with the kit.
  - MA-AGE d8b728d9 wrote WHITE_PAPER.md and revised DEC-20261209-005 (still proposed) to include it: kit
    c3f5f781…2638.
  - Registry review, read only: `records/evidence/TASK-20261208-004/registry_review_2026-12-09.md`. Recommendation
    A: no registry change now. `AGE.hosts` stays [OG8] because it marks the primary host. OE and DE workspace
    names are to be confirmed at their acceptance, then one registry revision in the next release.
  - Not yet received: the BO20 output of the fixed-kit check and the Owner's approval sentence for
    DEC-20261209-005. The TASK stays in review until then.
- 2026-12-09: the fixed kit passed on Windows (BO20, 15 PASS, 0 FAIL, without -X utf8;
  `records/evidence/DEC-20261209-005/bo20_check_20261209T070557Z.txt`). Awaiting the Owner's decision on
  DEC-20261209-005 (a4d9170); then this TASK closes.
  - Observation, BO workspace (not AGE): Robots catchup `## Now` is 2,025 characters, over the 1,500 limit, so the
    hook points to the file instead of injecting it. MA-BO asked the Owner to trim it.
- 2026-12-09: **done.** Closed by the Owner: "Owner phê duyệt DEC-20261209-005 tại commit a4d9170: kit AGE_Install_Kit_v1.4.zip (c3f5f78194e3add79e424d520105ab7f969f54f24d85a4e868e4222241682638), gồm bản sửa encoding và WHITE_PAPER.md." "Đóng TASK-20261208-004 và hồ sơ triển khai OG8/BO20. Dự án AGE v1.4 vẫn để mở."
  - [D-OG8]: deployed (DEC-20261208-011), accepted, cleaned up (DEC-20261209-002).
  - [B]: deployed with the kit (DEC-20261209-003, -004), accepted (b_grading_2026-12-09.md).
  - Kit: fixed and integrated with the white paper (DEC-20261209-005, approved at a4d9170).
  - Open beyond this task, under the AGE v1.4 project:
    - RISK-017;
    - MA-WE trims the WE `## Now`;
    - the white paper review;
    - registry option A (approved: no change now);
    - the production-host principle;
    - deployment on OE, then DE.

