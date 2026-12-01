# 05 — So sánh MT4 và MT5 theo yêu cầu của OF, và khuyến nghị

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Mỗi ô trong bảng trỏ về file có bằng chứng và nhãn mức tin cậy. `M5-xx` = file trong `..\MT5 Open API\`; `M4-xx` = file trong thư mục này.

## 1. Bảng so sánh

| Tiêu chí của OF | MT4 | MT5 | Nguồn |
|---|---|---|---|
| API Python chính thức | **Không có** (chỉ EA MQL4 + cầu nối bên thứ ba) | **Có** — gói `MetaTrader5` (MetaQuotes, MIT, 5.0.6231 ngày 2026-09-27, chỉ Windows) | M4-00/01, M5-01 |
| Nối Redis từ phía terminal | Không (MQL4 không có socket; chỉ `WebRequest`) | EA có socket TCP client (không có thư viện Redis); nhánh Python dùng `redis-py` | M4-01, M5-09 |
| Cách tự động hoá | EA trong terminal + Python qua **tệp** (DWX-like) | Python gọi terminal qua IPC (1 tiến trình/1 terminal) hoặc EA | M4-01, M5-01/09 |
| Mô hình lệnh | lệnh = vị thế, `ticket` (int), không có deal | order / deal / position tách bạch; `position.identifier` ổn định, deal có `reason` (SL/TP/SO…) | M4-02, M5-07 |
| Định danh chống trùng | `magic` **int32**; `comment` ~31 ký tự (an toàn ~25), server đổi phần cuối; đóng một phần → ticket mới | `magic` **uint64**; `comment` ≤29 ký tự ở Python, server có thể đổi; `position.identifier` bất biến | M4-02, M5-06 |
| Kiểm tra trước khi gửi | `AccountFreeMarginCheck` (chỉ ký quỹ) | **`order_check`** (hợp lệ + ký quỹ), `order_calc_margin` | M4-03, M5-05/06 |
| Tính lỗ/1 lot & quy đổi tiền | `MODE_TICKVALUE` (1 giá trị, "không đáng tin" với phi-FX theo cộng đồng); không có hàm tính lợi nhuận | **`order_calc_profit`** + tick value lãi/lỗ riêng; đối chiếu 3 cách | M4-03, M5-05 |
| Kiểu khớp lệnh (filling) | Không có (chỉ `slippage`) — **đơn giản hơn** | `type_filling` FOK/IOC/RETURN phải chọn đúng theo symbol (nguồn `10030`) | M4-02, M5-06/04 |
| SL/TP trong lệnh | Ở tài khoản market-execution/ECN có broker bắt đặt SL/TP **sau** bằng `OrderModify` [CĐ, CHƯA RÕ] | Đặt cùng lệnh; chưa rõ với market execution [CHƯA RÕ] | M4-02, M5-06 |
| Lệnh chờ có SL/TP + hết hạn | `OrderSend` với `expiration` (broker có thể cấm: 147) | `TRADE_ACTION_PENDING` + `type_time/expiration` | M4-02, M5-06 |
| Chế độ GTC/“hết ngày xoá SL/TP” của symbol | Không có khái niệm trong `MarketInfo` | `order_gtc_mode` — **bẫy xoá SL/TP cuối ngày** phải kiểm | M5-04 |
| Sự kiện giao dịch | Không có; quét `OrdersTotal` | Python: không; EA: `OnTradeTransaction` (không đảm bảo) | M4-02, M5-07/09 |
| Lịch sử | `OrdersHistoryTotal` phụ thuộc tab *Account history*; lẫn dòng số dư | `history_orders_get/history_deals_get` theo khoảng thời gian; deal có `reason`, `profit`, `commission`, `swap` | M4-02, M5-07 |
| Thời gian | `TimeCurrent` (server), `TimeGMT` (từ đồng hồ máy) | Python: epoch có thể là giờ server (phụ thuộc broker) → phải đo offset | M4-02, M5-07 |
| Lịch phiên giao dịch | Không có trong `MarketInfo` | Không có trong Python | M4-01, M5-04 |
| Loại tài khoản | hedging mặc định (broker có thể cấm: 149/FIFO 150) | netting/hedging ở cấp tài khoản (`margin_mode`) | M4-02, M5-03 |
| Ghép phiên bản | không có gói pip | gói pip ↔ build terminal (`-5`) | M5-02 |
| Cập nhật terminal | không tắt được; cần khởi động lại để áp dụng | không tắt được; có thể làm gói pip lệch | M4-04, M5-02 |
| VPS MetaQuotes | chỉ EA (DLL cấm) — không chạy được Python | giống | M4-04, M5-02 |
| Tình trạng sản phẩm | **bảo trì**, không cấp license mới cho broker từ 2022 | **đang phát triển tích cực** | M4-04, M5-01 |
| Thư viện cộng đồng | cũ (2018–2023), DWX Connect (2025-05) | gói chính thức được cập nhật hằng tháng | M4-01, M5-09 |
| Độ tương thích với module OF hiện có | Python còn nguyên nhưng **phải thêm EA MQL4 + giao thức tệp** (thành phần mới, phải kiểm thử kỹ) | Python gần như nguyên vẹn, không cần EA ở bản thử đầu | M4-01, M5-09/10 |

## 2. Khuyến nghị [THIẾT KẾ]

1. **Thử nghiệm OF-MT5 trước (nhánh Python + gói chính thức)**: ít bộ phận chuyển động hơn, có `order_check`/`order_calc_profit`, lịch sử có cấu trúc, định danh 64-bit, và được MetaQuotes duy trì tích cực.
2. **MT4 chỉ là phương án dự phòng, dùng khi bắt buộc** (broker/tài khoản của người dùng chỉ có MT4). Khi đó: kiến trúc *Python + EA MQL4 mỏng + trao đổi bằng tệp* (file 01, R2) với các điều kiện: tài khoản cho phép hedging (không gặp `149`), `Account history = All History`, SL/TP ở lệnh STOP được chấp nhận, và đã đo xong các mục "phải thử trên demo" của file 02–04.
3. Lý do chính để không ưu tiên MT4: **không có API Python chính thức, không có socket, không có sự kiện giao dịch, định danh yếu (magic 32-bit, comment bị server sửa, đóng một phần đổi ticket), không có công cụ tính trước (`order_calc_*`, `order_check`)**, và sản phẩm đã vào giai đoạn bảo trì.
4. Điểm **MT4 tốt hơn** MT5 đáng ghi nhận: không có `type_filling` (ít nguồn lỗi), không có ràng buộc "cùng phiên IPC" giữa Python và terminal (nhánh tệp), và không có lệch phiên bản gói–terminal.

## 3. Câu hỏi cần người dùng trả lời để chốt (không cần trả lời ngay)

1. Broker/tài khoản dự định thử cho nhánh MT là gì (FxPro như OF10, FTMO, hay MetaQuotes-Demo cho phần cơ chế)? Có MT5 không, hay chỉ MT4?
2. Tài khoản có hedging, không OTP bắt buộc không?
3. Host Windows nào sẽ chạy (máy cục bộ OF10, VM `10.11.12.12`, hoặc máy mới) và có với tới `10.11.12.8:6379` (Redis) không?
