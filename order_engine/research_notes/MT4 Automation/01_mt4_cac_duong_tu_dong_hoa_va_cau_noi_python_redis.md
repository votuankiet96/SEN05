# 01 — MT4: các đường tự động hoá và cầu nối Python/Redis

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn như file `00`. Số liệu GitHub/PyPI lấy bằng API thô cùng ngày.

## 1. Ràng buộc nền của MT4 (bằng chứng chính thức)

| Ràng buộc | Bằng chứng |
|---|---|
| Chương trình giao dịch tự động = **EA/script MQL4** chạy *trong* terminal | [DOC] <https://docs.mql4.com/> — *"An Expert Advisor can both inform you about a possibility to trade and automatically trade on an account sending orders directly to a trade server."* |
| **Không có `Socket*`**; kênh mạng duy nhất là `WebRequest` (HTTP/HTTPS) | [DOC] danh sách Common Functions và trang `WebRequest`: <https://docs.mql4.com/common/webrequest>; `docs.mql4.com/network/socketcreate` → HTTP 404 (đã thử 2026-10-02) |
| `WebRequest` **đồng bộ**: *"its breaks the program execution and waits for the response from the requested server"*; chỉ EA/script (chỉ báo → lỗi 4060); không chạy trong Strategy Tester; URL phải khai trong *Options → Expert Advisors → Allow WebRequest for listed URL* (cổng tự chọn theo giao thức: 80/443) | [DOC] cùng trang |
| **DLL**: chỉ khi bật *Allow DLL imports* (*"potentially dangerous"*); trên VPS của MetaQuotes **bị cấm hoàn toàn** — *"During the first attempt to call a function from DLL, the launched program is stopped with the critical error"* | [DOC] <https://www.metatrader4.com/en/trading-platform/help/setup/setup_experts>, <…/virtual_hosting/virtual_hosting_migration> |
| **Sandbox tệp**: EA chỉ đọc/ghi tệp trong `MQL4\Files` | [DOC] <https://www.metatrader4.com/en/trading-platform/help/userguide/start_comm> (bảng cấu trúc thư mục: *"Special 'file sandbox'. MQL4 applications are allowed to execute file operations only within this directory"*) |
| EA chạy theo **sự kiện**: khởi tạo/kết thúc, tick mới, **timer**, độ sâu thị trường, biểu đồ, tuỳ chỉnh | [DOC] <https://docs.mql4.com/> |
| Không có API Python của MetaQuotes cho MT4 phía trader | gói `MetaTrader5`: *"API Connector to MetaTrader 5 Terminal"* [GÓI]; "MetaTrader 4 API" chỉ thuộc mục *For Brokers* [DOC help index] |

## 2. Các đường dựng OF trên MT4

### R1 — EA MQL4 thuần (nhận tín hiệu bằng HTTP)
- EA không nối Redis được. Chỉ có thể gọi HTTP: cần một **dịch vụ HTTP trung gian** (Python) đứng giữa Redis và EA; EA dùng `OnTimer` gọi `WebRequest` định kỳ để lấy tín hiệu mới. Hệ quả: (a) EA bị **chặn** trong lúc chờ HTTP (đồng bộ) — timer/tick khác phải chờ; (b) polling thay vì Pub/Sub (độ trễ = chu kỳ timer); (c) vẫn phải có Python → thực chất là R2 với kênh HTTP thay vì tệp. **[SUY LUẬN]** Không có lợi thế rõ so với R2.
- Dùng DLL (Winsock) để EA tự nối Redis: phá vỡ khả năng chạy trên VPS MetaQuotes (DLL cấm) và buộc phải viết/kiểm soát DLL 32/64-bit khớp terminal — **không khuyến nghị** [SUY LUẬN từ ràng buộc DLL].

### R2 — Python (Redis + logic) + EA mỏng làm bộ thực thi, nói chuyện bằng tệp ★ (khả thi nhất)
Mẫu tham khảo hiện có: **DWX Connect** (`github.com/darwinex/dwxconnect`, BSD-3-Clause, 232 sao, lần đẩy cuối 2025-05-25) — README [CĐ, đọc bản thô 2026-10-02]:
- *"DWX Connect enables anyone to write trading strategies in any programming language and trade them at Darwinex… via MetaTrader 4 or 5 without having to code algorithms in MQL. However, this library cannot be used for backtesting."* Cơ chế: *"simple, file-based communication mechanism"* giữa Python và EA phía MQL (`dwx_server_mt4.mq4` / `dwx_server_mt5.mq5`), qua thư mục `MQL4\Files`.
- Phía Python kiểm tệp mỗi `sleep_delay` (mặc định 5 ms); phía EA kiểm bằng timer `MILLISECOND_TIMER`; tham số `MaximumOrders`, `MaximumLotSize`, `SlippagePoints`, `lotSizeDigits`; hàm: `open_order(symbol, order_type, lots, price, stop_loss, take_profit, magic, comment, expiration)` với loại `buy/sell/buylimit/selllimit/buystop/sellstop`, `modify_order`, `close_order`, `close_orders_by_magic`, … và các sự kiện `on_message`, trạng thái `open_orders` (khoá = ticket).
- **Cảnh báo ngay trong README:** *"If you send multiple commands in a short time, it could happen that the Python side is not able to write to the command file when the mql side is just reading it"* (tranh chấp tệp → cần thử lại); *"If the mql server EA is turned off during order operations, it would only notice them when both are turned on again"*; thông điệp phản hồi lưu trong tệp có giới hạn `numLastMessages` — nếu nhỏ quá *"the Python side misses a message"*.
- **Đánh giá:** độ trưởng thành vừa phải (không phải sản phẩm của MetaQuotes, ít cập nhật); nên dùng như **mẫu thiết kế** (giao thức lệnh/phản hồi bằng tệp), không nên chạy thẳng cho tiền thật mà không có lớp kiểm chứng riêng (idempotency, đối soát). Ưu điểm: **không có biên giới "phiên Windows"** của IPC (hai bên chỉ chia sẻ thư mục — **[SUY LUẬN]** miễn cùng quyền truy cập) và EA nằm trong terminal nên vòng đời gắn với terminal.

### R3 — ZeroMQ qua DLL (Python ↔ EA)
- `dingmaotu/mql-zmq` (Apache-2.0, 699 sao, đẩy lần cuối 2023-12-19): *"ZMQ binding for the MQL language (both 32bit MT4 and 64bit MT5)"* — tức MT4 khi đó là terminal 32-bit; cần kiểm bitness build hiện hành [CHƯA RÕ]. `darwinex/dwx-zeromq-connector` (374 sao, đẩy lần cuối 2022-05-25). `dingmaotu/mt4-server` (*"Turn MetaTrader Terminal into a Redis compatible server with ZMQ sockets"*, đẩy lần cuối 2018-02-12).
- Tất cả cần **DLL** → không chạy được trên VPS MetaQuotes; thư viện đã cũ. **Không khuyến nghị** làm nền cho tiền thật.

### R4 — Dịch vụ đám mây MetaApi
- `metaapi-cloud-sdk` (PyPI 29.1.1, 2025-11-20): *"professional cloud forex API which includes MetaTrader REST API and MetaTrader websocket API. Supports both MetaTrader 5 (MT5) and MetaTrader 4 (MT4)"* [CĐ PyPI]. Bên thứ ba giữ và vận hành tài khoản (phải đưa thông tin đăng nhập cho họ), tính phí; **không khuyến nghị** ở giai đoạn thử đầu.

## 3. Nối Redis (nhu cầu cốt lõi của OF) trên MT4 — tóm lại

| Cách | Khả thi? | Ghi chú |
|---|---|---|
| EA nối Redis trực tiếp (TCP) | **Không** (MQL4 không có socket) | [DOC] |
| EA gọi HTTP tới cầu nối Python | Được, nhưng đồng bộ/polling | R1 |
| Python tự nối Redis, đẩy lệnh cho EA qua tệp | **Được, đơn giản nhất** | R2 |
| ZeroMQ/DLL | Được ở máy riêng, không ở VPS MetaQuotes | R3 |

## 4. Ánh xạ module OF-cTrader → MT4 (theo R2)

| Module OF hiện tại | Trên MT4 (R2) |
|---|---|
| `connection.py` (TCP/Protobuf, heartbeat, token) | **Không còn**: thay bằng *kênh tệp* tới EA + giám sát sống/chết của EA (heartbeat ghi vào tệp) |
| `converter.py` (symbol, digits, volume, lịch/holiday) | Python đọc đặc tả symbol qua EA (`MarketInfo`) hoặc cấu hình; **không có lịch phiên** trong `MarketInfo` [DOC bảng MODE_* — không có phiên giao dịch] |
| `sizing.py` | Python tính lot dùng `MODE_TICKVALUE`, `MODE_TICKSIZE`, … do EA báo về (file 03) |
| `orders.py` | Python gửi lệnh → EA gọi `OrderSend` → EA trả kết quả; **idempotency** bằng `magic` (int32) + `comment` + SQLite (file 02) |
| `listener.py` (sự kiện đẩy) | **EA quét** `OrdersTotal()`/lịch sử theo timer và ghi sự kiện ra tệp; Python đọc (file 02) |
| `state.py`, `posman.py`, `discord.py`, `log.py`, `adapter.py`, `main.py`, cấu hình | Giữ nguyên (Python) |
| Nhận tín hiệu Redis Pub/Sub | Giữ nguyên (Python + `redis-py`) |

## 5. Việc phải kiểm chứng nếu đi tiếp MT4 (kế hoạch thử, chưa làm)

1. Tài khoản MT4 demo (broker do người dùng chọn), có hedging và EA hay không (`ERR 149/150`, file 02).
2. Dựng thử giao thức tệp **trên demo** với một EA tối thiểu (không phải DWX nguyên xi) và đo: độ trễ khứ hồi, tranh chấp tệp, hành vi khi EA/Python chết giữa chừng.
3. Xác nhận bitness terminal MT4 hiện hành (ảnh hưởng đến DLL nếu cần).
