# 08 — MT5: độ tin cậy vận hành, giới hạn tốc độ, thread-safety, bài học cộng đồng

> Ngày nghiên cứu: 2026-10-02. **Chưa code, chưa chạy thử trên terminal nào.** Nhãn: **[DOC]** chính thức (metatrader5.com help, docs.mql4.com, FTMO), **[GÓI]** đo/đọc trên `MetaTrader5 5.0.6231`, **[CĐ]** (GitHub/diễn đàn — có URL; mql5.com chặn nên nhiều thread chỉ đọc được tiêu đề/tóm tắt), **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**.

## 1. Thread-safety: gói là singleton, KHÔNG an toàn đa luồng

- Dự án `mt5-httpapi` (chạy nhiều terminal MT5 + gói Python 24/7, GitHub, giấy phép WTFPL) viết: *"The MT5 Python SDK is single-connection-per-process and not threadsafe… concurrent calls into `mt5.*` corrupt internal state (notably `last_error`)"* và bắt buộc *"process-wide mutex around all SDK calls, held for the entire duration of a request handler"* [CĐ] <https://github.com/szlaufai/mt5-httpapi> (README đọc ngày 2026-10-02; dự án mới — tạo 2026-07, 0 sao: **bằng chứng của một nguồn nhỏ, chưa có xác nhận từ MetaQuotes** → **[SUY LUẬN hợp lý, kiểm bằng thử nghiệm đồng thời trên demo]**).
- Hệ quả thiết kế **[THIẾT KẾ]**: (a) mọi lời gọi `mt5.*` đi qua **một khoá toàn tiến trình** (hoặc chỉ một luồng được phép gọi SDK); (b) **cặp "gọi hàm + đọc `last_error()`" phải nằm trong cùng một đoạn giữ khoá** vì `last_error` là trạng thái toàn cục; (c) đúng mô hình đang có: **một tiến trình OF cho một tài khoản/terminal**.

## 2. Gọi treo (wedge) và cách phục hồi

- Gói không có tham số timeout cho các hàm (file 06 §8). Dự án trên tự bọc *"Every `mt5.*` call has a hard 30s timeout"*; khi quá hạn trả lỗi nhưng *"The orphaned C-thread is still spinning inside the SDK"* → chỉ phục hồi bằng cách có *health monitor* phát hiện terminal chết rồi `restart_terminal` [CĐ cùng nguồn].
- Lỗi IPC cộng đồng báo ngắt quãng: `initialize()` trả `(-10005, 'IPC timeout')`, kể cả khi *"terminal launches/logs in fine"* và có báo cáo hồi phục chỉ sau nhiều giờ — các thread: <https://www.mql5.com/en/forum/517169>, <https://www.mql5.com/en/forum/428075>, <https://mql5.com/en/job/211247> [CĐ — tôi chỉ đọc được tiêu đề/tóm tắt tìm kiếm]. Mã lỗi theo gói [GÓI, đo 2026-10-02]: `-10003 "IPC initialize failed, MetaTrader 5 x64 not found"` (không thấy terminal), `-10004 "No IPC connection"`, `-10005 "IPC timeout"`.
- **[THIẾT KẾ] Chính sách hồi phục đề xuất** (khớp quy tắc Scheduled Task của OF hiện tại — `RestartCount 999`, `PT1M`, quy tắc exit-code):
  1. Mỗi lời gọi SDK chạy dưới một **deadline** (luồng làm việc + chờ có hạn). Quá hạn ⇒ kết quả = **KHÔNG RÕ**, **không gửi lại** (file 06 §5).
  2. Lỗi IPC thoáng qua: thử lại có giới hạn với lùi thời gian (backoff); `shutdown()` rồi `initialize()` lại.
  3. Lỗi kéo dài hoặc SDK treo ⇒ **thoát tiến trình với mã lỗi khác 0** để Task Scheduler khởi động lại; trước khi thoát có thể kết thúc `terminal64.exe` đúng đường dẫn đã cài cho tài khoản này (tiến trình mới sẽ `initialize(path=…)` và tự mở lại terminal) rồi **đối soát khi khởi động** (file 07 §5).
  4. Báo Discord ở mọi bước (đã có sẵn kênh/ định dạng).

## 3. Mất kết nối tới broker

- Terminal là bên nối tới server broker; trạng thái đọc qua `terminal_info().connected`, `ping_last` [GÓI]. Cơ chế nối lại là của terminal (**[SUY LUẬN]**: MetaQuotes không nêu thời gian/số lần thử nối lại trong tài liệu tôi đọc được).
- Khi `connected == False` hoặc lệnh trả `10031 CONNECTION`: **dừng đặt lệnh mới**, giữ tín hiệu đến trong hàng đợi (hoặc bỏ nếu hết hạn), và khi nối lại phải **đối soát** (file 07). Lệnh chờ đã nằm ở server vẫn hoạt động dù terminal tắt (*"the broker will perform it, even if the trading platform is closed"* [DOC performing_deals]).
- Phân biệt với "đóng cửa thị trường": tick đứng (tuổi tick lớn) nhưng `connected == True` thường là giờ nghỉ (file 04 §8).

## 4. Tài nguyên (RAM) và số terminal

- Cộng đồng: *"MT5 terminals cache every loaded chart in process RAM and never release it"*; tải lịch sử sâu làm terminal phình nhiều GB; họ chạy 4 terminal (RoboForex, 2×TeleTrade, FTMO) trên 2 vCPU với 512 MB RAM thật và **chỉ ổn ở tải nhẹ** [CĐ <https://github.com/szlaufai/mt5-httpapi>]. OF không cần tải biểu đồ/lịch sử giá: chỉ thông tin symbol, tick và lịch sử giao dịch (deal).
- Khuyến nghị chính thức của MetaQuotes để giảm tải (cho môi trường chạy lâu): *"remove all unnecessary symbols [from Market Watch] to decrease the tick traffic received by the platform"* và đặt *Max bars in chart* nhỏ [DOC <https://www.metatrader5.com/en/terminal/help/virtual_hosting/virtual_hosting_migration>] → **Market Watch chỉ giữ 11 symbol OG + cặp quy đổi**; không mở biểu đồ thừa.
- **[THIẾT KẾ]** Đo trên demo: RAM/CPU của 1 terminal sau 24–72 giờ, rồi nhân với số tài khoản định chạy (OF10 hiện có 4 tài khoản ⇒ 4 terminal + 4 tiến trình OF).

## 5. Giới hạn tốc độ

- **Không có con số chính thức chung**. `10024 TRADE_RETCODE_TOO_MANY_REQUESTS` do server/broker quyết định: *"the exact server rate policy is broker-controlled, so the repair is request coordination rather than a fixed universal delay"* [CĐ <https://pineify.app/mql5-error/10024>].
- FTMO (nếu chọn) nêu rõ giới hạn của họ: *200 lệnh cùng lúc, 2000 vị thế tối đa mỗi ngày, và "limited acceptance of the server messages (orders and order modifications such as updates of TP/SL…)"*; EA gây "hyperactivity" có thể bị cảnh báo [DOC <https://ftmo.com/en/faq/which-instruments-can-i-trade-and-what-strategies-am-i-allowed-to-use/>].
- **Rủi ro đặc thù của OF**: đóng nến H1 trùng giờ nên có thể có hàng chục tín hiệu cùng lúc (FULL = 44 cặp, mỗi tín hiệu nhiều leg ở bản multi-leg) ⇒ hàng chục–hàng trăm `order_send` trong vài giây. **[THIẾT KẾ]** hàng đợi gửi có nhịp (pacing) cấu hình được, đo độ trễ mỗi `order_send`, lùi khi gặp 10024; log số lệnh/giây thực tế để chốt ngưỡng sau khi có số đo trên demo.

## 6. Quản lý phiên bản

Xem file 02 §4: không tắt được cập nhật tự động; lệch phiên bản gói–terminal cho `-5`. Ngoài ra gói đang phát hành nhiều bản mỗi tháng (file 01 §1) — **ghim phiên bản gói** trong môi trường chạy và nâng có chủ đích sau khi kiểm hồi quy các quy tắc đo ở file 06 §2 (đã thấy một changelog bên thứ ba báo hành vi nhận tham số thay đổi giữa 5.0.5735 và bản sau — file 06 §2.5).

## 7. Nhật ký và quan sát [THIẾT KẾ]

- Giữ định dạng nhật ký key=value hiện có (module-level logger, che bí mật). Mỗi `order_send` ghi **nguyên request**, `retcode`, `comment`, `order`, `deal`, `request_id`, `last_error()`, và độ trễ.
- Mỗi lần khởi động ghi: `version()`, `__version__`, `terminal_info()` (build, connected, trade_allowed, tradeapi_disabled, path, data_path), `account_info()` (login, server, margin_mode, currency, leverage), và bảng đặc tả symbol (file 04 §9).
- Vòng giám sát: `connected`, tuổi tick, ping, và nhịp tim OF lên Discord; kèm đối chiếu định kỳ `positions_get()`/`orders_get()` so với SQLite (phát hiện lệch trạng thái).

## 8. Danh mục lỗi/bẫy hay gặp (tổng hợp, trỏ về file chi tiết)

| Triệu chứng | Nguyên nhân thường gặp | Chi tiết |
|---|---|---|
| `initialize()` → `-10003 … not found` | không có terminal/đường dẫn sai/khác phiên Windows (Session 0 vs tương tác) | file 02 §5 |
| `initialize()` → `-10005 IPC timeout` / `-10004` | terminal đang khởi động/treo, nhiều terminal, quyền | §2 |
| `-5` "Incompatible versions" | lệch build terminal ↔ gói | file 02 §4 |
| `order_send` → `None`, `last_error -2 Invalid "<khoá>" argument` | sai kiểu/giá trị tham số (comment >29, expiration không int, volume int…) | file 06 §2 |
| `retcode 10027` / `last_error -8` | nút AutoTrading tắt hoặc tuỳ chọn Python API | file 02 §2 |
| `retcode 10030 INVALID_FILL` | `type_filling` không hợp lệ cho symbol (nhầm hằng `ORDER_FILLING_*` với mặt nạ `filling_mode`) | file 04 §5, file 06 §6 |
| `retcode 10015/10016` | giá/SL/TP sai phía hoặc trong kênh `stops_level`; giá không bội tick | file 04 §2/§4, file 06 §3 |
| `retcode 10018/10017` | ngoài giờ giao dịch/symbol bị cấm | file 04 §8 |
| `retcode 10046` | tài khoản không phải hedging | file 03 §2 |
| lệnh chờ biến mất không có vị thế | bị REJECTED lúc kích hoạt/EXPIRED/CANCELED | file 07 §3 |
| lệnh hết hạn sớm/muộn bất thường | sai trục thời gian của `expiration` | file 07 §6 |
| SL/TP biến mất qua đêm | symbol có `order_gtc_mode` = DAILY | file 04 §6 |

## 9. Bảo mật

- `initialize(login, password, server)` truyền mật khẩu tài khoản lúc chạy; terminal có thể lưu mật khẩu (`KeepPrivate`, [DOC start]). **[THIẾT KẾ]** giữ nguyên nguyên tắc dự án: bí mật chỉ ở biến môi trường/tệp bị loại khỏi repo; không ghi vào log (module log hiện có đã che bí mật); thư mục dữ liệu portable của từng terminal nằm ngoài thư mục mã nguồn và ngoài repo.
- Tài khoản OTP không dùng được cho chạy không người (file 02 §6). Cân nhắc dùng mật khẩu *investor* (chỉ đọc) cho tiến trình giám sát/chẩn đoán.

## 10. Việc phải đo/thử trên demo (đưa vào file 10)

1. Gọi SDK đồng thời từ 2 luồng (có/không khoá) để xem `last_error` có sai thật không — chỉ trên demo, bằng lệnh đọc.
2. Kill terminal giữa chừng khi Python đang `order_send` và khi đang polling; kill Python giữa lúc có lệnh chờ; kiểm hồi phục theo §2.
3. Thời gian treo thật của `order_send`/`history_*` khi rút mạng khỏi máy host (chặn đường tới broker) — không có timeout trong SDK.
4. RAM/CPU của terminal theo thời gian với Market Watch 11–15 symbol.
5. Số `order_send`/giây tối đa trước khi nhận `10024` trên broker được chọn (thử nhẹ, trên demo, có kiểm soát).
