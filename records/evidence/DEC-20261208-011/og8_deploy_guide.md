# Triển khai AGE v1.4 trên OG8: 5 bước cho Owner (DEC-20261208-011)

Toàn bộ phần kỹ thuật nằm trong `~/sen05_age_audit/v14/` và do MA chuẩn bị:
- zip và `age_deploy.sh` đã duyệt;
- `deploy_vars.sh`;
- `run_deploy.sh`, `run_rollback.sh` và `run_cleanup.sh`.

Mỗi khối lệnh tự kiểm tra, tự ghi log, và dừng ngay khi có lỗi. Khi dừng, nó in `DỪNG ở bước … / Nguyên nhân …`;
Owner gửi output đó cho MA.

## 1. Phê duyệt triển khai

Owner gửi câu phê duyệt DEC-20261208-011. MA ghi phê duyệt vào repo.

## 2. Đóng các session Claude

Đóng mọi panel và tab Claude trong mọi cửa sổ VS Code, kể cả session MA. Thoát mọi `claude` đang chạy trong terminal.
Nếu còn sót, khối lệnh ở bước 3 sẽ tự dừng và liệt kê tiến trình còn chạy.

## 3. Chạy một khối lệnh

Chạy trong terminal thường trên OG8, không chạy bên trong Claude:

```bash
f=~/sen05_age_audit/v14/run_deploy.sh; echo "68e1300517a4b99b106d2ef5311f5797c7ea01e4264afe91d67b06c1bdc579c5  $f" | sha256sum -c --quiet - && bash "$f"
```

Khối này lần lượt:
1. kiểm không còn session Claude;
2. kiểm zip và script đúng bản đã duyệt;
3. ghi trạng thái trước khi triển khai;
4. chạy `age_deploy.sh deploy` (preflight, git bundle, export bằng chứng, cài đặt, merge, `verify --repo`);
5. chạy `verify` (A2), kiểm `released` = `main`, MainPID của Redis 6379/6380 và we-worker không đổi, Redis 6381 vẫn
   chạy, có bundle;
6. sao backup settings vào thư mục audit (C2).

Kết quả đúng: dòng `DEPLOY OK`.

## 4. Mở lại Claude và nghiệm thu

Chạy `Developer: Reload Window` ở mọi cửa sổ VS Code. Mở session mới trong `sen05_age` và gửi `ROLE: MA`.
MA-AGE mới hướng dẫn và chấm các mục nghiệm thu (TASK-20261208-004, tiêu chí [D-OG8], gồm A1 và A2). Phần việc
của Owner gồm:
- gửi `ROLE: …` trong panel và một lần trong CLI;
- xem kết quả;
- gửi câu nghiệm thu.

Cho tới khi cleanup xong, không mở session trong `~/Desktop/sen05_age_worktrees/TASK-20261208-003` hoặc
`~/.cache/age_v13_test`.

**Nếu cần quay lại v1.3 trước khi nghiệm thu** (đóng mọi session Claude trước):

```bash
f=~/sen05_age_audit/v14/run_rollback.sh; echo "f7a5fdee243ae6f37b0249811b95098bdb46b209bbaba43cbb83d213b9a8c3a5  $f" | sha256sum -c --quiet - && bash "$f"
```

Rollback khôi phục settings đúng như lúc cài (A4). Khối này in tên các khóa ngoài AGE đã đổi sau khi cài, để Owner đặt
lại bằng tay nếu muốn.

## 5. Phê duyệt cleanup và chạy một khối lệnh

Bước này chỉ làm sau khi nghiệm thu. MA ghi biên bản nghiệm thu (C1); Owner gửi câu phê duyệt cleanup, trong đó ghi
đã sao thư mục audit ra ngoài VM hoặc chấp nhận không sao (C4). MA giao khối lệnh có dạng:

```bash
f=~/sen05_age_audit/v14/run_cleanup.sh; echo "<SHA-256 do MA ghi trong phê duyệt cleanup>  $f" | sha256sum -c --quiet - && bash "$f"
```

`run_cleanup.sh` tự dừng nếu:
- chưa có biên bản nghiệm thu (C1);
- bản sao trong thư mục audit sai lệch (C2, C3);
- `verify` không đạt hoặc còn session Claude (C5);
- MainPID giao dịch thay đổi.

Bằng chứng kiểm toán giữ lại trong `~/sen05_age_audit`.

---

**Áp dụng cho các VM sau** (nguyên tắc Owner, 2026-12-09): mỗi lần triển khai, Owner làm đúng 5 bước trên. MA chuẩn
bị một thư mục audit có các file đã duyệt và các script chạy một lần, tự kiểm tra và tự dừng khi có lỗi. Mỗi script
đều được diễn tập trên HOME tạm trước khi giao.
