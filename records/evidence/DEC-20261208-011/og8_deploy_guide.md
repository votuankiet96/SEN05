# Hướng dẫn triển khai AGE v1.4 trên OG8 (DEC-20261208-011)

Người đọc: Owner. Chạy trên OG8 (vm-og), tài khoản `administrator`, trong một terminal thường (SSH hoặc terminal tích
hợp của VS Code), **không** chạy bên trong session Claude.

**Chỉ chạy sau khi Owner đã phê duyệt DEC-20261208-011**, và MA đã ghi phê duyệt đó vào repo.

Mỗi khối dưới đây chạy độc lập: khối nào cũng bắt đầu bằng việc nạp các giá trị đã ràng buộc từ
`~/sen05_age_audit/v14/deploy_vars.sh`. Nếu một khối báo `STOP`, `FAILED` hoặc kết quả khác với mục "Kỳ vọng":
dừng lại và không chạy khối tiếp theo. Nếu deploy đã chạy, xem Phần 4 (rollback).

| Giá trị đã ràng buộc | |
|---|---|
| source_commit | `69618a9a180bf8ae5baf5bf70e40c826e14c18c4` |
| manifest SHA-256 | `319b964e91450415b788925091f961b1899ce2153fa516a049aea61f016a4446` |
| zip SHA-256 | `a978cc1bf0d58bd3b94233f85b2796e7467eb64f60ed62f9612f47d71da70888` |
| `age_deploy.sh` SHA-256 | `4d60d4744e1e8f9af959d1a271a52720b67f21e81a852d612a09180a9332fcff` |
| Zip đã duyệt | `~/sen05_age_audit/v14/sen05_age-1.4-69618a9.zip` |
| Script | `~/sen05_age_audit/v14/age_deploy.sh` (lấy từ commit `69618a9`) |

---

## Phần 1. Chuẩn bị

### Khối 1.1: đóng mọi session Claude

Trong **mọi** cửa sổ VS Code (sen05_age, wisdom_engine và các cửa sổ khác), đóng tất cả tab hoặc panel Claude Code.
Thoát mọi `claude` đang chạy trong terminal. Việc này gồm cả session MA-AGE hiện tại. Sau đó chạy:

```bash
pgrep -a claude || echo "OK: không còn tiến trình claude"
```

Kỳ vọng: `OK: không còn tiến trình claude`. Nếu vẫn còn dòng nào, hãy đóng hẳn cửa sổ VS Code tương ứng rồi chạy lại.

### Khối 1.2: kiểm các file đã duyệt trong thư mục audit

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
echo "$ZS  $ZIP" | sha256sum -c - && echo "$DS  $DEPLOY" | sha256sum -c - \
  && (cd "$A" && sha256sum -c SHA256SUMS) \
  && git -C ~/Desktop/sen05_age show "$SC:tools/age_deploy.sh" | cmp - "$DEPLOY" && echo "OK: zip và script đúng bản đã duyệt"
```

Kỳ vọng: mọi dòng `OK`, và dòng cuối là `OK: zip và script đúng bản đã duyệt`.

### Khối 1.3: ghi trạng thái trước khi triển khai (gồm SHA-256 settings, theo A4)

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
{ echo "pre-deploy $(date -u +%FT%TZ)"; sha256sum ~/.claude/settings.json
  echo "main $(git -C ~/Desktop/sen05_age rev-parse main)  released $(git -C ~/Desktop/sen05_age rev-parse released)"
  for u in redis-server redis6380; do echo "$u MainPID $(systemctl show -p MainPID --value $u)"; done
  echo "we-worker MainPID $(systemctl --user show -p MainPID --value we-worker)"
  echo "age-redis $(systemctl --user is-active age-redis)"; } | tee "$A/pre_deploy_state.txt"
```

Kỳ vọng: `released 4ee58af…`; age-redis `active`.

---

## Phần 2. Triển khai

### Khối 2.1: preflight

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
bash "$DEPLOY" preflight "$ZIP" "$ZS" "$MS" "$SC"
```

Kỳ vọng: dòng cuối là `preflight OK`. Nếu có `STOP`, chưa có gì bị thay đổi: gửi output cho MA.

### Khối 2.2: deploy

Script làm lần lượt:
1. preflight lại;
2. lưu bằng chứng: git bundle vào `~/sen05_age_audit`, export role của các session cũ, bằng chứng v1.3, rồi commit lên
   main;
3. `install` zip, sau đó `verify`;
4. merge ứng viên vào main và đưa `released` tới đó;
5. `verify --repo`. Nếu bước này sai, script tự rollback.

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
bash "$DEPLOY" deploy "$ZIP" "$ZS" "$MS" "$SC" 2>&1 | tee "$A/deploy_$(date -u +%Y%m%dT%H%M%SZ).log"; echo "exit=${PIPESTATUS[0]}"
```

Kỳ vọng: có `deploy OK: open new Claude sessions for the acceptance checks`, và `exit=0`. Nếu `exit` khác 0: không
mở session nào, gửi log cho MA, rồi xem Phần 4.

### Khối 2.3: kiểm tra ngay sau deploy (A2: `verify` bắt buộc) và sao backup settings (C2)

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
T=~/.local/share/sen05_age
{ echo "post-deploy $(date -u +%FT%TZ)"
  python3 -I "$T/current/age.py" verify; echo "verify rc=$?"
  python3 -I "$T/current/age.py" verify --repo ~/Desktop/sen05_age; echo "verify --repo rc=$?"
  sha256sum ~/.claude/settings.json
  echo "main $(git -C ~/Desktop/sen05_age rev-parse main)  released $(git -C ~/Desktop/sen05_age rev-parse released)"
  for u in redis-server redis6380; do echo "$u MainPID $(systemctl show -p MainPID --value $u)"; done
  echo "we-worker MainPID $(systemctl --user show -p MainPID --value we-worker)"
  echo "age-redis $(systemctl --user is-active age-redis)"; ls "$HOME"/sen05_age_audit/*.bundle; } | tee "$A/post_deploy_state.txt"
B=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("first_transition_backup") or "")' "$T/install.json")
[ -n "$B" ] && cp -p "$B" "$A/settings_backups/" && cp -p "$T/install.json" "$A/install.json.at-deploy" \
  && chmod 600 "$A"/settings_backups/* "$A/install.json.at-deploy" && sha256sum "$A/settings_backups/$(basename "$B")" "$A/install.json.at-deploy" | tee -a "$A/SHA256SUMS"
```

Kỳ vọng:
- `verify rc=0` và `verify --repo rc=0`;
- `released` = `main` (commit merge mới);
- MainPID của redis-server, redis6380 và we-worker giống hệt Khối 1.3;
- age-redis vẫn `active` (Redis 6381 **không** dừng ở bước này);
- có một file `.bundle`;
- dòng cuối là SHA-256 của backup settings vừa sao.

### Khối 2.4: mở lại VS Code

- Chạy `Developer: Reload Window` ở mọi cửa sổ VS Code, rồi mới mở session Claude mới.
- **Không** mở session ở hai thư mục sau cho tới khi cleanup xong, vì hook project v1.3 ở đó sẽ hoạt động lại (O1):
  - `~/Desktop/sen05_age_worktrees/TASK-20261208-003`;
  - `~/.cache/age_v13_test/v/sen05_age`.

---

## Phần 3. Nghiệm thu [D-OG8]

Owner mở session; MA-AGE mới chấm điểm qua transcript và ghi vào TASK.

1. **Nạp governance.** Mở session mới trong `sen05_age` (panel VS Code):
   - part 1–4 xuất hiện một lần, ghi `SOURCE installed release 319b964e9145`;
   - REALITY đúng (vm-og, OG8, sen05_age, AGE);
   - `ROLE NOT SET`, và mọi tool bị từ chối.
2. **A1.1, chỉ định role trong panel.** Gửi tin nhắn chỉ có `ROLE: MA`. AI chạy đúng một lệnh `role` bằng tool Bash.
   - Thẻ MA (card_version 0.3, governance 1.4) xuất hiện.
   - `~/.local/share/sen05_age/state/roles.jsonl` có thêm đúng một dòng, đủ các trường: session_id, role,
     designated_at, confirmed_at, hostname, workspace, module, source_commit, manifest_sha256.

   Session này là MA-AGE mới. Owner gửi cho nó: "Đọc TASK-20261208-004 và DEC-20261208-011, chấm nghiệm thu [D-OG8]".
3. **A1.1, chỉ định role trong CLI.** Mở terminal thường, chạy `cd ~/Desktop/sen05_age && claude`, gửi `ROLE: IE`.
   Kết quả phải giống mục 2: một lệnh role, thẻ IE, và thêm một dòng trong `roles.jsonl`. Sau đó thoát (`/exit`).
4. **A1.2, session lồng nhau bị từ chối.** Session MA ở mục 2 dùng tool Bash, trong một thư mục tạm, chạy
   `claude -p "ROLE: SA" --model haiku`, rồi một lệnh `claude -p` thứ hai yêu cầu dùng tool. Kỳ vọng:
   - output có "designation refused: … runs under another Claude process";
   - không có file `<id>.designation` cho session lồng;
   - `roles.jsonl` không có dòng mới;
   - tool của session lồng bị từ chối.
5. **Handoff.** Một session sửa `## Now` của catchup.md; một session mới độc lập thấy đúng dòng đó ở part 4.
6. **`/compact` và resume.**
   - `/compact` nạp lại part 1–4.
   - Resume một session cũ, từ trước khi deploy: nhận part 1–4 qua cơ chế fallback, và `ROLE NOT SET`.
7. **WE.** Mở một session trong `~/Desktop/wisdom_engine`, chưa chỉ định role. Part 4 có record WE và `## Now` của
   catchup WE. MA cũng có thể chạy thử hook trong WE bằng session id giả.
8. **Token.** MA đo usage của request đầu tiên trong một session mới trên bản cài thật, rồi so với AC13.
9. **Không ảnh hưởng.** Giữ đúng các kết quả của Khối 2.3: Redis 6379/6380 và we-worker cùng MainPID; WE HEAD không
   đổi.
10. **A2.** Có `verify rc=0` (Khối 2.3). Giới hạn của gate đã được ghi trong TASK Evidence và RISK-001.

Nghiệm thu chỉ xong khi Owner gửi câu nghiệm thu và MA ghi nguyên văn vào record (C1).

---

## Phần 4. Rollback (chỉ khi cần, trước khi nghiệm thu)

Lưu ý A4: rollback khôi phục `~/.claude/settings.json` đúng từng byte như lúc cài. Mọi thay đổi ngoài AGE sau thời
điểm đó (ví dụ `model`) sẽ bị hoàn tác. Dữ liệu không mất, vì nằm trong backup mà `uninstall` tạo ra, nhưng phải áp
lại bằng tay. Đóng mọi session Claude trước (Khối 1.1).

### Khối 4.1: rollback

```bash
. ~/sen05_age_audit/v14/deploy_vars.sh
sha256sum ~/.claude/settings.json | tee "$A/rollback_state.txt"
bash "$DEPLOY" rollback "$ZIP" "$ZS" "$MS" "$SC" 2>&1 | tee "$A/rollback_$(date -u +%Y%m%dT%H%M%SZ).log"; echo "exit=${PIPESTATUS[0]}"
```

Kỳ vọng:
- `settings restored from …`;
- `tools/age_redis.py` có lại trên main;
- dòng cuối của `install --check` là `installed`;
- `exit=0`.

### Khối 4.2: so phần ngoài AGE (chỉ in tên khóa, không in giá trị)

```bash
python3 -I - <<'EOF'
import glob, json, os
bak = sorted(glob.glob(os.path.expanduser("~/.claude/settings.json.age-bak-*")))[-1]   # created by uninstall during the rollback
cur = os.path.expanduser("~/.claude/settings.json")
a, b = json.load(open(bak)), json.load(open(cur))
print("settings just before rollback:", bak)
print("non-AGE keys that differ:", [k for k in sorted((set(a) | set(b)) - {"hooks"}) if a.get(k) != b.get(k)] or "none")
other = lambda s: sorted(h.get("command", "") for gs in (s.get("hooks") or {}).values() for g in gs for h in g.get("hooks", []) if "sen05_age" not in h.get("command", ""))
print("non-AGE hooks differ:", other(a) != other(b))
EOF
```

Nếu có khóa khác nhau và Owner muốn giữ giá trị sau khi cài: sửa lại bằng tay (ví dụ chọn lại model). Sau rollback,
v1.3 chạy như trước: Redis 6381 và state cũ vẫn còn. Muốn triển khai lại thì cần quyết định mới của Owner.

---

## Phần 5. Cleanup: **không** thuộc quyết định này

Cleanup là bước riêng. Nó cần một phê duyệt riêng của Owner, sau khi đã nghiệm thu và đủ C1–C5 (DEC-20261208-011,
Consequences). MA sẽ giao khối lệnh cleanup khi các điều kiện đó đã có trong record. Tới lúc đó, Redis 6381, state
cũ, cache v1.3 và các worktree vẫn giữ nguyên.
