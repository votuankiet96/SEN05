# Trade journal (OF10, nhánh ctrader) — thiết kế 2026-10-03

## Mục đích

Ghi trọn chuỗi **tín hiệu → quyết định → lệnh → khớp → đóng** vào một database có cấu trúc (SQLite), giữ vĩnh viễn, để truy vấn và phân tích.
Trước đây dữ liệu này chỉ nằm trong log text: log xoay vòng ~60 MB mỗi account (khoảng 1 tháng), còn `of.sqlite` chỉ có 1 dòng/lệnh với trạng thái bị ghi đè.

## Cấu trúc file

```
ctrader/src/engine/record/
├── log.py        (chuyển từ engine/log.py, nội dung không đổi ngoài đường import)
├── discord.py    (chuyển từ engine/discord.py, nội dung không đổi ngoài đường import)
└── journal.py    (MỚI)
```

- `record/` = mọi đầu ra ghi nhận/báo cáo. Ba file chỉ import lẫn nhau, không gọi ra ngoài `record/`.
- Đã kiểm bằng đồ thị import (AST): không có vòng.
- DB: `ctrader/src/state/<account>/journal.sqlite`, nằm cạnh `of.sqlite`, WAL mode (đọc/copy được lúc OF đang ghi).
- `PRAGMA user_version = 1`.

## Nguyên tắc

1. Không bao giờ cản giao dịch: mọi hàm công khai tự bắt lỗi của chính nó, chỉ log `JOURNAL_WRITE_FAILED`. Mở DB không được thì log `JOURNAL_UNAVAILABLE` và OF chạy tiếp, không có nhật ký.
2. Engine không đọc lại journal để ra quyết định. Xoá `journal.sqlite` đi thì OF vẫn chạy như cũ.
3. Chỉ chế độ chạy thật ghi nhật ký. `--check` (không được sửa gì) và `--close-all` không ghi.
4. Thời gian dạng ISO 8601 UTC có mili-giây.
   - `*_at`: đồng hồ OF.
   - `server_*_at`, `filled_at`, `closed_at`: đồng hồ server cTrader (timestamp ms trong proto).
5. Tiền theo tiền tệ tài khoản, đã chia `moneyDigits`. `volume` là đơn vị wire (1/100 unit), `units = volume / 100`.

## Bảng

| Bảng | Một dòng | Ghi bởi |
|---|---|---|
| `signals` | 1 tín hiệu OF theo dõi (đã qua lọc chiến lược + instrument). Gồm nguyên HASH OG (`raw_json`), độ trễ so với nến đóng, config lúc đó (risk%, ksl, legs_ktp, trần), kết luận luật vị thế + số nhóm đang mở, quyết định cuối + lý do, kế hoạch sizing (số dư, ngân sách, SL, pip value, tỷ giá, khối lượng, thông số symbol) | og_signal, posman |
| `orders` | 1 lệnh (leg), tóm tắt cả đời lệnh: giá/SL/TP **đúng như đã gửi** (sau làm tròn), TIF, hạn, thời gian phản hồi server (ms), mã lỗi; khớp (giờ server, giá, trượt giá, rủi ro thật, ký quỹ); đóng (giờ server, giá, lý do, pips, lãi gộp/phí/swap/phí quy đổi/ròng, số dư sau); `superseded_by` | orders, listener, posman, main |
| `deals` | 1 lần khớp/đóng trên server, giữ nguyên số liệu server: giờ tạo/khớp, giá, khối lượng, phí, `marginRate`, `baseToUsdConversionRate`; deal đóng thêm `closePositionDetail` (entry, gross, swap, commission, pnlConversionFee, balance, balanceVersion, `quoteToDepositConversionRate`) | listener |
| `events` | Dòng thời gian, chỉ thêm. Các loại: STARTUP, CONNECTION_LOST, SIGNAL_RECEIVED (+duplicate), EXPOSURE_DECISION, PLAN_COMPUTED, ORDER_SENT, ORDER_ACCEPTED/REJECTED, SIGNAL_PLACED/PARTIAL/REJECTED/SKIPPED/INTERRUPTED, REVERSAL_REQUESTED, ORDER_FILLED, POSITION_PARTIAL_CLOSE, POSITION_CLOSED, ORDER_EXPIRED/CANCELLED, ORDER_REJECTED_LATE, STARTUP_RECONCILED | tất cả |
| `snapshots` | Ảnh chụp tài khoản mỗi kỳ báo cáo (mặc định 1 giờ): số dư, lãi/lỗ đang treo (chỉ các vị thế của chiến lược), equity, số vị thế/lệnh chờ/nhóm | main |
| view `trades` | `orders` nối `signals`: thêm timeframe, ATR, độ trễ, số dư trước lệnh, risk%, ksl, kết luận luật vị thế | — |

Chuỗi khoá xuyên suốt: `signals.signal_id` (= clientOrderId của OG) → `orders.client_order_id` (+`:L<n>`) → `order_id` → `position_id` → `deals.deal_id`.

## Lý do đóng (`close_reason`)

Server không gửi lý do đóng. OF suy ra từ lệnh đóng (`event.order`) theo thứ tự:

1. `orderType = STOP_LOSS_TAKE_PROFIT` → `stop_loss` hoặc `take_profit`, tuỳ giá đóng gần mức SL hay mức TP đã gửi hơn. Không có mức đã gửi thì ghi `sl_or_tp`.
2. `isStopOut` → `stop_out`.
3. Lệnh MARKET mà OF đã ghi là đóng để đảo chiều (`superseded_by`) → `reversal`.
4. Còn lại → `manual_or_other` (đóng tay hoặc `--close-all`).

Bước 1 được xét trước đảo chiều, vì vị thế có thể tự chạm SL/TP đúng lúc OF định đóng nó (`close_position` coi `POSITION_NOT_FOUND` là thành công).

## Những gì KHÔNG ghi (có chủ đích)

- Tín hiệu bị lọc vì không thuộc chiến lược/instrument của account (acc4: 289/368 trigger). Đây là nhiễu và vẫn có trong log.
- Lệnh bảo vệ SL/TP do server tự tạo rồi tự huỷ.
- Vị thế mở **trước** khi bật journal (acc1 2, acc2 1, acc4 11 lúc triển khai): khi đóng chỉ có dòng `deals` + event, không có dòng `orders`. Lấy lại lịch sử cũ là việc riêng, chưa làm.
- Giá bid/ask của symbol lúc nhận tín hiệu: cần thêm request lên server, để sau.

## Truy vấn mẫu

```sql
-- Tỉ lệ chạm TP / SL theo symbol + timeframe
SELECT symbol, timeframe, close_reason, COUNT(*) n, ROUND(SUM(net_profit), 2) net
FROM trades WHERE status = 'CLOSED' GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

-- Trượt giá và rủi ro thật so với ngân sách
SELECT symbol, COUNT(*) n, ROUND(AVG(slippage_pips), 2) avg_slip,
       ROUND(AVG(real_risk_amount / risk_amount), 3) real_vs_budget
FROM orders WHERE fill_price IS NOT NULL GROUP BY symbol;

-- Tín hiệu bị bỏ, theo lý do
SELECT decision, reason, COUNT(*) FROM signals GROUP BY 1, 2 ORDER BY 3 DESC;

-- Thời gian chờ khớp, thời gian giữ vị thế (phút)
SELECT client_order_id,
       ROUND((julianday(filled_at) - julianday(sent_at)) * 1440, 1) wait_min,
       ROUND((julianday(closed_at) - julianday(filled_at)) * 1440, 1) hold_min
FROM orders WHERE closed_at IS NOT NULL;

-- Đường vốn
SELECT at, balance, equity FROM snapshots ORDER BY at;
```

## Kiểm định (staging, 2026-10-03)

- 241 test pass: 222 cũ + 19 mới trong `tests/test_journal.py`.
- Test chính đi đúng đường production: trigger giả → combo → og_signal → posman → sizing → orders (broker giả trả protobuf thật) → listener. Dùng số liệu lệnh thật US30 H4 acc2 ngày 2/10:
  - Ngân sách 495,64; volume 105; SL 51.011,21; TP 52.246,38.
  - Khớp 51.506,87, trượt 23,87; rủi ro thật 520,44.
  - Đóng ở SL 51.010,02, lỗ ròng −521,69, số dư 98.606,13.
  - `of.sqlite` và `journal.sqlite` cho cùng một con số.
- Các test khác bao phủ:
  - Tín hiệu bị bỏ: trùng chiều, hết hạn, ATR = 0, HASH mất, OG phát lại.
  - Broker từ chối.
  - Đảo chiều với vị thế và với lệnh chờ.
  - Hết hạn GTD.
  - Đóng tay và đóng từng phần.
  - SL/TP gần mức nào hơn.
  - Journal hỏng giữa phiên: lệnh vẫn được đặt.
  - Không mở được DB; journal chưa cấu hình.
  - Ảnh chụp tài khoản, khởi động, mất kết nối (che secret).
  - Schema version, WAL, mở lại không mất dữ liệu.
- pyflakes: không có cảnh báo mới.
- Đồ thị import: không có vòng.
- Diễn tập trên bản sao không chứa secret của cây live: cây code khớp staging từng byte, 4 account nạp config được, `import main` được, 241 test pass.

## Khác biệt so với OF12 (cộng dồn với manifest sync 2026-10-03)

`engine/log.py` và `engine/discord.py` → `engine/record/`. Thêm `engine/record/journal.py`, `tests/test_journal.py` và trường `Config.journal_db_path`. Có lời gọi `journal.*` trong og_signal, posman, orders, listener và main. Lần đồng bộ từ OF12 về sau phải áp lại các thay đổi này, hoặc đưa chúng sang OF12.
