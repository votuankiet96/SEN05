# 01 — MT5: gói Python `MetaTrader5` — kiến trúc kết nối và bề mặt API

> Ngày nghiên cứu: 2026-10-02. Chưa code gì. Mọi điểm gắn nhãn mức tin cậy:
> **[GÓI]** = đọc trực tiếp từ file phát hành của MetaQuotes trên PyPI (wheel `metatrader5-5.0.6231-cp312-cp312-win_amd64.whl`, SHA256 khớp PyPI `b94b1f8f…31d4`);
> **[DOC]** = trang tài liệu chính thức của MetaQuotes (mql5.com / metatrader5.com), có trích dẫn;
> **[CĐ]** = cộng đồng (diễn đàn mql5.com, GitHub, bài viết) — ghi rõ nguồn;
> **[SUY LUẬN]** = tôi suy ra từ bằng chứng, chưa có tài liệu nói thẳng — cần kiểm chứng trên terminal demo;
> **[CHƯA RÕ]** = nguồn mâu thuẫn/không nói — phải thử trên demo trước khi tin.
> Ghi chú về công cụ: mql5.com chặn truy cập tự động một phần (nhiều trang trả HTTP 403), nên nhiều trích dẫn tài liệu lấy qua bản tóm tắt của công cụ; mục nào quan trọng đều đối chiếu thêm bằng chính gói Python hoặc nguồn thứ hai.

## 1. Gói và phát hành

| Mục | Giá trị | Nguồn |
|---|---|---|
| Tên / tác giả / giấy phép | `MetaTrader5`, MetaQuotes Ltd. (`plugins@metaquotes.net`), MIT | [GÓI] METADATA |
| Mô tả chính thức | "API Connector to MetaTrader 5 Terminal" | [GÓI] |
| Hệ điều hành | `Platform: Windows`; **chỉ có wheel `win_amd64`** (không có Linux/macOS, không có sdist) | [GÓI] + PyPI JSON |
| Python | `Requires-Python >=3.6,<4`; wheel cp36 → cp314 (9 wheel cho bản 5.0.6231) | [GÓI] |
| Phụ thuộc | `numpy>=1.7` (dữ liệu nến/tick trả về dạng mảng numpy có cấu trúc) | [GÓI] |
| Bản mới nhất lúc nghiên cứu | **5.0.6231 — 2026-09-27** | PyPI JSON thô |
| Nhịp phát hành gần đây | 5.0.6231 (09-27), 6180 (09-05), 6162 (09-03), 6147 (08-27), 6090 (08-01), 6070 (07-28), 5735 (2026-04-04), 5640 (02-20), 5572 (01-31), 5509 (01-20), 5488 (01-05), 5430 (2025-11-14); tổng 39 bản | PyPI JSON thô |
| Tài liệu | `https://www.mql5.com/en/docs/integration/python_metatrader5` (đường dẫn mới; đường cũ `…/docs/python_metatrader5` vẫn còn) | [GÓI] Project-URL |

**Kết luận:** gói đang được MetaQuotes duy trì tích cực (nhiều bản mỗi tháng). Số hiệu phiên bản `5.0.NNNN` có vẻ trùng với số build của terminal [SUY LUẬN — cần xác nhận bằng `mt5.version()` so với `mt5.__version__` trên máy thật].

## 2. Cơ chế kết nối (đây là điểm khác cTrader lớn nhất)

- **Không có kết nối mạng trực tiếp tới broker.** Gói Python nói chuyện với **một terminal MT5 đang chạy trên cùng máy Windows**; terminal mới là bên nối tới server broker. Trích tài liệu [DOC]: *"MetaTrader package for Python is designed for convenient and fast obtaining of exchange data via interprocessor communication directly from the MetaTrader 5 terminal."*
- Cơ chế IPC: các import Windows trong lõi `_core.cp312-win_amd64.pyd` gồm `CreateProcessW`, `CreateToolhelp32Snapshot/Process32FirstW/Process32NextW`, `OpenProcess`, `QueryFullProcessImageNameW`, `WaitNamedPipeW`, `CreateFileW`, `ReadFile/WriteFile`, `SHGetKnownFolderPath`, `FindFirstFileW`, `CryptCreateHash…` **[GÓI — suy luận từ import]**: module dò process terminal đang chạy (theo đường dẫn exe), nếu cần thì tự khởi chạy terminal, và giao tiếp qua **named pipe** cục bộ. Hệ quả: terminal và process Python phải ở **cùng máy, cùng phiên Windows tương thích** (xem file 02).
- `initialize()` — [DOC] signature `initialize(path, login=…, password=…, server=…, timeout=…, portable=False)`:
  - `path`: *"Path to the metatrader.exe or metatrader64.exe file. Optional unnamed parameter."* — mặc định tự tìm.
  - `login`: *"If not specified, the last trading account is used."*
  - `password`: *"If the password is not set, the password for a specified trading account saved in the terminal database is applied automatically."*
  - `server`: tương tự (lấy server đã lưu).
  - `timeout`: *"Connection timeout in milliseconds"*, mặc định **60 000 ms**.
  - `portable`: chạy terminal ở chế độ portable, mặc định False.
  - Trả `True/False`. *"If required, the MetaTrader 5 terminal is launched to establish connection when executing the initialize() call."*
- **Một process Python = một terminal.** [CĐ — nhiều nguồn, gồm tài liệu của các thư viện bao ngoài, ví dụ bbstrader/MT5 multi-account MCP]: *"The official MetaTrader5 Python package is a singleton per process: one initialize() connects to exactly one terminal."* Muốn nhiều tài khoản đồng thời → mỗi tài khoản **một terminal cài ở thư mục riêng (portable)** + **một process Python riêng** — đúng mô hình "1 process/1 account" của OF hiện tại.
- Phiên bản phải tương thích: lõi có chuỗi lỗi **`Terminal: Incompatible versions, please install the latest version of Terminal and Python module`** [GÓI] (ứng với `last_error()` = `-5 RES_E_INVALID_VERSION`). Terminal MT5 mặc định tự cập nhật build, còn gói pip chỉ đổi khi ta nâng → **rủi ro vận hành 24/7: terminal tự lên build mới làm gói cũ không tương thích** (hoặc ngược lại). Phải có quy trình: cố định/kiểm soát việc cập nhật terminal và nâng gói đồng bộ; OF phải log `version()` + `__version__` lúc khởi động và báo lỗi rõ ràng. [SUY LUẬN từ thông báo lỗi; mức độ xảy ra thực tế — CHƯA RÕ]

## 3. Mã lỗi của gói (`last_error()`) — [GÓI]

`RES_S_OK=1`, `RES_E_FAIL=-1`, `RES_E_INVALID_PARAMS=-2` ("Invalid params"), `RES_E_NO_MEMORY=-3`, `RES_E_NOT_FOUND=-4` ("no history"), `RES_E_INVALID_VERSION=-5`, `RES_E_AUTH_FAILED=-6` ("Terminal: Authorization failed"), `RES_E_UNSUPPORTED=-7`, **`RES_E_AUTO_TRADING_DISABLED=-8`**, và nhóm IPC: `-10000` (lỗi IPC chung), `-10001` send failed, `-10002` recv failed, `-10003` init failed ("IPC initialize failed"), `-10004` "No IPC connection", `-10005` "IPC timeout".
Hàm nhận tham số sai trả `None` + `last_error()` kiểu `Invalid "action" argument`, `Invalid "magic" argument`, `Invalid "order" argument`, `Invalid "symbol" argument`… (lõi tự kiểm tra từng khoá của dict request).

## 4. Bề mặt hàm (lõi `_core`) — [GÓI]

`initialize, shutdown, version, last_error, terminal_info, account_info, symbols_total, symbols_get, symbol_info, symbol_info_tick, symbol_select, market_book_add/get/release, copy_rates_from, copy_rates_from_pos, copy_rates_range, copy_ticks_from, copy_ticks_range, orders_total, orders_get, positions_total, positions_get, history_orders_total, history_orders_get, history_deals_total, history_deals_get, order_calc_margin, order_calc_profit, order_check, order_send` (+ `login` theo tài liệu).
**Không có**: hàm đẩy sự kiện (callback) cho lệnh khớp/đóng; hàm lấy lịch phiên giao dịch của symbol; hàm lấy giờ máy chủ. → OF phải **polling** (xem file 07).

## 5. Cấu trúc trả về — tên trường (xác nhận có trong lõi [GÓI]; phân nhóm theo tài liệu)

- **TradePosition** (`positions_get`): ticket, time, time_msc, time_update, time_update_msc, type, magic, identifier, reason, volume, price_open, sl, tp, price_current, swap, profit, symbol, comment, external_id.
- **TradeOrder** (`orders_get`, `history_orders_get`): ticket, time_setup(_msc), time_done(_msc), time_expiration, type, type_time, type_filling, state, magic, position_id, position_by_id, reason, volume_initial, volume_current, price_open, sl, tp, price_current, price_stoplimit, symbol, comment, external_id.
- **TradeDeal** (`history_deals_get`): ticket, order, time(_msc), type, entry, magic, position_id, reason, volume, price, commission, swap, profit, fee, symbol, comment, external_id.
- **TradeRequest** (đầu vào `order_send/order_check`): action, magic, order, symbol, volume, price, stoplimit, sl, tp, deviation, type, type_filling, type_time, expiration, comment, position, position_by.
- **OrderSendResult**: retcode, deal, order, volume, price, bid, ask, comment, request_id, retcode_external, request.
- **OrderCheckResult**: retcode, balance, equity, profit, margin, margin_free, margin_level, comment, request.
- **TerminalInfo**: community_account, community_connection, **connected**, dlls_allowed, **trade_allowed**, **tradeapi_disabled**, email_enabled, ftp_enabled, notifications_enabled, build, maxbars, codepage, **ping_last**, community_balance, retransmission, company, name, language, path, data_path, commondata_path.
- **AccountInfo**: login, trade_mode, leverage, limit_orders, margin_so_mode, trade_allowed, trade_expert, **margin_mode**, currency_digits, fifo_close, balance, credit, profit, equity, margin, margin_free, margin_level, margin_so_call, margin_so_so, margin_initial, margin_maintenance, assets, liabilities, commission_blocked, name, server, currency, company.
- **SymbolInfo**: custom, chart_mode, select, visible, session_deals, session_buy_orders, session_sell_orders, volume, volumehigh, volumelow, time, digits, spread, spread_float, ticks_bookdepth, trade_calc_mode, trade_mode, start_time, expiration_time, trade_stops_level, trade_freeze_level, trade_exemode, swap_mode, swap_rollover3days, margin_hedged_use_leg, expiration_mode, filling_mode, order_mode, order_gtc_mode, option_mode, option_right, bid/ask/last (+high/low), volume_real…, point, **trade_tick_value, trade_tick_value_profit, trade_tick_value_loss, trade_tick_size, trade_contract_size**, trade_accrued_interest, trade_face_value, trade_liquidity_rate, **volume_min, volume_max, volume_step, volume_limit**, swap_long, swap_short, margin_initial, margin_maintenance, session_* (thống kê phiên, KHÔNG phải lịch), margin_hedged, price_*, category, **currency_base, currency_profit, currency_margin**, description, exchange, formula, isin, name, path…
  - **Nhận xét quan trọng [GÓI]:** `SymbolInfo` KHÔNG có trường nào mô tả **lịch phiên giao dịch** (giờ mở/đóng theo ngày). Khác cTrader (`ProtoOASymbol.schedule` + `holiday`). Xem file 04 để biết cách xử lý.

## 6. Hằng số của gói — những điều cần nhớ [GÓI]

- **Kiểu khớp lệnh của lệnh (`type_filling`)**: `ORDER_FILLING_FOK=0`, `ORDER_FILLING_IOC=1`, `ORDER_FILLING_RETURN=2`, **`ORDER_FILLING_BOC=3`** (Book Or Cancel — mới). Lưu ý: giá trị này KHÁC với cờ bit trong `SymbolInfo.filling_mode` (xem file 04 — chọn `type_filling` phải dựa vào `filling_mode`/`trade_exemode` của symbol).
- **Hết hạn lệnh (`type_time`)**: `ORDER_TIME_GTC=0`, `ORDER_TIME_DAY=1`, `ORDER_TIME_SPECIFIED=2`, `ORDER_TIME_SPECIFIED_DAY=3` — chú thích của MetaQuotes: *"The order will be effective till 23:59:59 of the specified day. If this time is outside a trading session, the order expires in the nearest trading time."*
- **`order_gtc_mode`**: `SYMBOL_ORDERS_GTC=0`, `SYMBOL_ORDERS_DAILY=1`, `SYMBOL_ORDERS_DAILY_NO_STOPS=2` → trên một số symbol lệnh "GTC" thực chất bị xoá cuối ngày (chi tiết file 04).
- **Loại tài khoản**: `ACCOUNT_MARGIN_MODE_RETAIL_NETTING=0`, `ACCOUNT_MARGIN_MODE_EXCHANGE=1`, `ACCOUNT_MARGIN_MODE_RETAIL_HEDGING=2` (file 03).
- **Loại lệnh**: `ORDER_TYPE_BUY=0, SELL=1, BUY_LIMIT=2, SELL_LIMIT=3, BUY_STOP=4, SELL_STOP=5, BUY_STOP_LIMIT=6, SELL_STOP_LIMIT=7, CLOSE_BY=8`; **trạng thái lệnh** `ORDER_STATE_STARTED…EXPIRED(6)…REQUEST_CANCEL(9)`.
- **Hành động**: `TRADE_ACTION_DEAL=1, PENDING=5, SLTP=6, MODIFY=7, REMOVE=8, CLOSE_BY=10`.
- **Deal**: `DEAL_ENTRY_IN=0, OUT=1, INOUT=2 (đảo vị thế), OUT_BY=3`; **`DEAL_REASON_*`**: CLIENT, MOBILE, WEB, EXPERT, **SL=4, TP=5, SO=6 (stop-out)**, ROLLOVER=7, VMARGIN=8, SPLIT=9; `DEAL_TYPE_*` gồm BALANCE, CREDIT, CHARGE, CORRECTION, BONUS, COMMISSION…, INTEREST, BUY_CANCELED, SELL_CANCELED, DIVIDEND, TAX.
- **Chế độ tính toán symbol** `SYMBOL_CALC_MODE_*`: FOREX=0, FUTURES=1, CFD=2, **CFDINDEX=3**, CFDLEVERAGE=4, FOREX_NO_LEVERAGE=5, EXCH_STOCKS=32, … (liên quan công thức lot — file 05).
- **Chế độ giao dịch symbol** `SYMBOL_TRADE_MODE_DISABLED=0, LONGONLY=1, SHORTONLY=2, CLOSEONLY=3, FULL=4`; **kiểu thực thi** `SYMBOL_TRADE_EXECUTION_REQUEST=0, INSTANT=1, MARKET=2, EXCHANGE=3`.

## 7. Mẫu xử lý do chính MetaQuotes viết (hàm `Buy/Sell/Close` trong `__init__.py` của gói) — [GÓI]

- Mỗi lệnh thị trường dựng dict `{action: TRADE_ACTION_DEAL, symbol, volume, type, price, deviation: 10}` (+ `comment`, + `position` khi đóng) rồi gọi `order_send`.
- Nếu không truyền giá: **lặp tối đa 10 lần**, mỗi lần lấy `symbol_info_tick`, gửi lệnh; **chỉ thử lại khi `retcode` là `TRADE_RETCODE_REQUOTE` hoặc `TRADE_RETCODE_PRICE_OFF`**; mã khác thì dừng (thành công khi `TRADE_RETCODE_DONE`).
- `order_send` hoặc `symbol_info_tick` trả `None` → hàm trả `None` (caller phải tự xem `last_error()`).
- Đóng vị thế = lệnh ngược chiều có `position=<ticket>` ở giá bid (đóng BUY) / ask (đóng SELL). **Không có `type_filling` trong các helper này** → dùng mặc định của terminal; trên nhiều broker/symbol phải đặt tường minh (xem file 04/06).

## 8. Mã trả về của server (`retcode`) — [DOC] bảng chính thức (đã lấy nguyên văn)

10004 REQUOTE · 10006 REJECT · 10007 CANCEL · **10008 PLACED** (lệnh chờ đã đặt) · **10009 DONE** · 10010 DONE_PARTIAL · 10011 ERROR · **10012 TIMEOUT** (yêu cầu bị huỷ do hết thời gian) · 10013 INVALID · 10014 INVALID_VOLUME · 10015 INVALID_PRICE · 10016 INVALID_STOPS · 10017 TRADE_DISABLED · 10018 MARKET_CLOSED · 10019 NO_MONEY · 10020 PRICE_CHANGED · 10021 PRICE_OFF · 10022 INVALID_EXPIRATION · 10023 ORDER_CHANGED · **10024 TOO_MANY_REQUESTS** · 10025 NO_CHANGES · 10026 SERVER_DISABLES_AT · **10027 CLIENT_DISABLES_AT** · 10028 LOCKED · 10029 FROZEN · **10030 INVALID_FILL** · **10031 CONNECTION** · 10032 ONLY_REAL · 10033 LIMIT_ORDERS · 10034 LIMIT_VOLUME · 10035 INVALID_ORDER · 10036 POSITION_CLOSED · 10038 INVALID_CLOSE_VOLUME · 10039 CLOSE_ORDER_EXIST · 10040 LIMIT_POSITIONS · 10041 REJECT_CANCEL · 10042 LONG_ONLY · 10043 SHORT_ONLY · 10044 CLOSE_ONLY · 10045 FIFO_CLOSE · **10046 HEDGE_PROHIBITED**.
Nguồn: `https://www.mql5.com/en/docs/constants/errorswarnings/enum_trade_return_codes`. (Bản trong gói Python dừng ở 10045; 10046 có trong tài liệu hiện hành.)

## 9. Việc còn phải kiểm chứng trên terminal demo (đưa vào file 10)

1. Quan hệ số phiên bản gói ↔ build terminal; hành vi khi lệch phiên bản (`-5`).
2. Tên pipe/cách module chọn terminal khi có nhiều terminal cùng chạy mà không truyền `path`.
3. Thời gian `order_send` bị treo tối đa khi mất kết nối (không có tham số timeout) — xem file 08.
