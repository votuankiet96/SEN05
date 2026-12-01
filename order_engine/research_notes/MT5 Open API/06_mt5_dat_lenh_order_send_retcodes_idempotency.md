# 06 — MT5: đặt lệnh bằng `order_send` — quy tắc tham số, retcode, idempotency, lệnh STOP

> Ngày nghiên cứu: 2026-10-02. **Chưa code gì.** Nhãn mức tin cậy như file 01:
> **[GÓI]** đọc/đo trực tiếp trên gói phát hành `MetaTrader5 5.0.6231` (không terminal, không mạng, không tài khoản — chỉ kiểm tra bước phân tích tham số);
> **[DOC]** tài liệu chính thức MetaQuotes (trang trợ giúp metatrader5.com lấy bản thô; tài liệu mql5.com chỉ qua bản tóm tắt tìm kiếm vì bị chặn 403);
> **[CĐ]** cộng đồng (diễn đàn/GitHub/bài viết) — có URL; **[SUY LUẬN]** tôi suy ra; **[CHƯA RÕ]** phải thử trên demo; **[THIẾT KẾ]** đề xuất của tôi cho OF, không phải sự thật về nền tảng.

## 1. Ba loại yêu cầu OF cần (ánh xạ từ tín hiệu OG)

OG phát hai loại lệnh (xem memory OF): `orderType=STOP` (combo: có `stopPrice`, SL/TP tuyệt đối tin cậy) và `orderType=MARKET` (ma_cross: SL/TP chưa tin cậy). Trên MT5 chúng thành:

| Việc cần làm | `action` | `type` | Trường giá | Ghi chú |
|---|---|---|---|---|
| Đặt BUY/SELL STOP có SL/TP tuyệt đối + hết hạn | `TRADE_ACTION_PENDING` (=5) | `ORDER_TYPE_BUY_STOP` (4) / `SELL_STOP` (5) | `price`=stopPrice, `sl`, `tp` | `type_time=ORDER_TIME_SPECIFIED`, `expiration`=epoch int, **`type_filling=ORDER_FILLING_RETURN`** |
| Vào thị trường | `TRADE_ACTION_DEAL` (=1) | `ORDER_TYPE_BUY`(0)/`SELL`(1) | `price`=ask (mua)/bid (bán) | `deviation` (điểm), `type_filling` chọn theo symbol (xem §6) |
| Sửa SL/TP vị thế đang mở | `TRADE_ACTION_SLTP` (=6) | — | `sl`,`tp`, `position`=ticket vị thế | |
| Sửa lệnh chờ | `TRADE_ACTION_MODIFY` (=7) | — | `order`=ticket, `price`,`sl`,`tp`,`expiration` | |
| Huỷ lệnh chờ | `TRADE_ACTION_REMOVE` (=8) | — | `order`=ticket | |
| Đóng vị thế (hedging) | `TRADE_ACTION_DEAL` | ngược chiều | `position`=ticket, volume ≤ volume vị thế | đóng một phần = volume nhỏ hơn |

Nguồn hằng số: [GÓI] (`TRADE_ACTION_*`, `ORDER_TYPE_*`; xem file 01 §6). Tài liệu chính thức nói rõ: *"Stop Loss and Take Profit can also be specified in a pending order. They will be set for the position that opens based on the order."* — [DOC] <https://www.metatrader5.com/en/terminal/help/trading/performing_deals> (mục *Placing of Pending Orders*). Tức là **MT5 giữ được đúng mô hình cTrader của OF: SL/TP tuyệt đối gắn vào lệnh STOP lúc đặt**, vị thế sinh ra tự mang SL/TP đó.

## 2. Quy tắc tham số lớp Python — ĐO TRỰC TIẾP trên `MetaTrader5 5.0.6231` [GÓI]

Cách đo: gọi `order_send()` với dict mẫu (BUY_STOP EURUSD) khi **không có terminal**. Nếu tham số hợp lệ, lõi đi tiếp tới tầng IPC và dừng với `last_error() == (-10004, 'No IPC connection')`; nếu sai, lõi dừng sớm với `(-2, 'Invalid "<khoá>" argument')`. Không có lệnh nào có thể đến server. Kết quả đã chạy lại và đối chiếu ngày 2026-10-02. **Tập lệnh tái hiện nằm ở `evidence\` (kèm README) — nên chạy lại mỗi khi nâng phiên bản gói.**

| Tham số | Chấp nhận | Từ chối |
|---|---|---|
| `comment` | `str` **≤ 29 ký tự** (đếm KÝ TỰ, không đếm byte: 16×"é" = 32 byte vẫn qua; 29×"a" qua; 30×"a" bị `Invalid "comment" argument`) | ≥ 30 ký tự; `None`; `123` (không phải str) |
| `expiration` | **chỉ `int`** (epoch) — kể cả âm/rất lớn (tầng Python không kiểm giá trị) | `float`, `datetime` (naive/aware), `str`, `None` → `Invalid "expiration" argument` |
| `volume` | `float`, `numpy.float64` | `int` (kể cả `1`), `str`, `Decimal`, `bool`, `numpy.float32`, `numpy.int64` |
| `price`, `sl`, `tp` | `float`, `numpy.float64`, **`0.0` (= không đặt)** | `int`, `str`, `Decimal`, `None` |
| `action`, `type`, `magic`, `deviation` | `int` (và `bool`, vì là con của `int`) | `numpy.int64`, `float 5.0` |
| `magic` | `0 … 2^64−1` | **số âm hoặc ≥ 2^64 KHÔNG trả `None` mà ném ngoại lệ** `SystemError` (nguyên nhân `OverflowError`) |
| `deviation`, `position`, `order` | số nguyên không âm | số âm → cùng loại ngoại lệ `SystemError` |
| `symbol` | `str` (rỗng, có dấu chấm `US30.cash`, có `#US30`, unicode đều qua tầng Python — server mới quyết định) | `None`, `bytes` → `Invalid "symbol" argument` |
| khoá lạ (`foo`) / thiếu khoá / `{}` | lõi **bỏ qua im lặng**, đi tiếp tới IPC | — |

Hệ quả thiết kế **[THIẾT KẾ]** (không phải code, là yêu cầu cho bước viết code sau này):
1. Mọi giá trị trước khi gửi phải ép đúng kiểu: `float(...)` cho volume/price/sl/tp (lot kiểu `Decimal` hay `numpy.float32` sẽ bị từ chối), `int(...)` cho epoch.
2. Vì **khoá sai chính tả bị bỏ qua im lặng** (ví dụ `"type_fillling"`), cần có test đơn vị kiểm tra danh sách khoá của request builder so với tập khoá hợp lệ (action, magic, order, symbol, volume, price, stoplimit, sl, tp, deviation, type, type_filling, type_time, expiration, comment, position, position_by).
3. `order_send` có thể **ném ngoại lệ** (`SystemError`) chứ không chỉ trả `None` → khối gọi SDK phải bắt `Exception` và quy về lỗi "không rõ trạng thái".
4. `comment` giới hạn 29 ký tự ở lớp Python, trong khi giao diện nói 31 ([DOC] *"The maximum comment length is limited to 31 characters"* — trang Executing Trades). **Dùng 29 làm trần.**
5. Dạng gọi: `order_send(dict)`, `order_send(**dict)` và `order_send(request=dict)` đều qua được tầng phân tích ở 5.0.6231 (cả `order_check`). Một changelog bên thứ ba (GitLab `psyb0t/mt5-httpapi`, tag v4.3.1) nói với bản **5.0.5735** dạng dict vị trí lỗi `(-2, 'Unnamed arguments not allowed')` và phải dùng `**dict` — **không tái hiện được trên 5.0.6231** [CĐ → không xác nhận cho bản hiện hành]. Nguồn: <https://gitlab.com/psyb0t/mt5-httpapi/-/tags/v4.3.1>. Quy tắc an toàn: dùng `order_send(**request)`/test hồi quy khi nâng gói.
6. Bộ lọc của `positions_get/orders_get` **chỉ nhận tham số có tên**: `positions_get('EURUSD')` → `(-2, 'Unnamed arguments not allowed')`; `positions_get(symbol='EURUSD')` đúng. Ngược lại `history_deals_get(date_from=..., date_to=...)` (có tên) → `(-2, 'Invalid arguments')`, còn **dạng vị trí** `history_deals_get(from, to)` mới đúng; `position=`/`ticket=` có tên mới đúng. `order_calc_profit(...)` **không nhận tham số có tên** (`TypeError`). `initialize()` khi không có terminal: `(-10003, 'IPC initialize failed, MetaTrader 5 x64 not found')`.

## 3. Lệnh STOP: đúng phía thị trường, khoảng cách tối thiểu, và điều gì xảy ra khi lệch phía

- Định nghĩa chính thức: *"Buy Stop — … buy at the "Ask" price equal to or greater than the one specified in the order. The current price level is lower than the value specified in the order."* và Sell Stop ngược lại ("current price level is higher than the value in the order") — [DOC] <https://www.metatrader5.com/en/terminal/help/trading/general_concept> (mục Pending Order).
- Khoảng cách tối thiểu: giao diện kiểm *"Available distance between the selected and current price for the symbol is additionally checked ("Stops level")"* [DOC performing_deals]. Công thức từng loại lệnh (SL/TP so với giá mở lệnh chờ, và `FREEZE_LEVEL` cho sửa/huỷ): bài viết chính thức MetaQuotes <https://www.mql5.com/en/articles/2555> — BuyStop/BuyLimit: `TakeProfit − Open ≥ SYMBOL_TRADE_STOPS_LEVEL` và `Open − StopLoss ≥ SYMBOL_TRADE_STOPS_LEVEL`; SellStop/SellLimit đối xứng; đóng băng: Buy Stop `OpenPrice − Ask ≥ SYMBOL_TRADE_FREEZE_LEVEL` [DOC qua bản tóm tắt].
  - Khoảng cách của **chính giá lệnh chờ** so với giá thị trường: giao diện MT5 nói có kiểm tra ("Stops level", trích ở trên). Dạng công thức cụ thể cho MT5 (`BuyStop: OpenPrice − Ask ≥ StopLevel`) tôi gặp trong kết quả tìm kiếm tổng hợp nhưng **không tìm được trang nguồn kiểm chứng được** (mql5.com bị chặn; trang alfatactix tôi đã mở lại và KHÔNG chứa công thức này) → **[CHƯA RÕ cho MT5 — đo bằng `order_check` trên demo]**. Bằng chứng gián tiếp chính thức từ MT4 (cùng họ nền tảng): *"At placing of a pending order, the open price cannot be too close to the market. The minimal distance of the pending price from the current market one in points can be obtained using the MarketInfo() function with the MODE_STOPLEVEL parameter. In case of false open price of a pending order, the error 130 (ERR_INVALID_STOPS) will be generated."* — <https://docs.mql4.com/trading/ordersend> [DOC, MT4].
- Khi giá lệnh STOP **đã nằm sai phía** (vd. Buy Stop thấp hơn Ask hiện tại, vì giá đã chạy qua trong lúc OF xử lý): lệnh **không được đặt**. Mã trả về cộng đồng báo cả `10015 INVALID_PRICE` lẫn `10016 INVALID_STOPS` tuỳ trường hợp/broker — ví dụ diễn đàn <https://www.mql5.com/en/forum/278174> (*"Pending stop order, Invalid price, error 4756, retcode=10015"*) [CĐ]. **[CHƯA RÕ] mã chính xác trên broker thật → kiểm bằng `order_check` trên demo (không tác dụng phụ).** Cách xử lý phổ biến của cộng đồng: so giá hiện tại với giá stop trước khi gửi; nếu giá đã chạm/vượt thì đổi sang lệnh thị trường hoặc bỏ qua.
- **Điểm cần quyết định cho thiết kế OF-MT5 [THIẾT KẾ]:** chính sách "stop đã bị giá vượt" (bỏ qua / vào market nếu trượt giá ≤ ngưỡng / đặt lại ở mức hợp lệ gần nhất). **Phía OF-cTrader hiện tại tôi KHÔNG tìm thấy xử lý riêng cho trường hợp này** (grep `src/` không có mã nào xử lý lệch phía; log OF10 hiện có không chứa `TRADING_BAD_STOPS`) nên không thể khẳng định cTrader xử lý khác hay giống — **cần đối chiếu hành vi thật của cTrader** trước khi coi đây là "khác biệt".
- Lệnh chờ bị **từ chối lúc kích hoạt** (ví dụ thiếu margin): *"If during pending order activation the corresponding market operation cannot be executed (for example, the free margin on the account is not enough), the pending order will be canceled and moved to history with the "Rejected" status."* [DOC general_concept]. → vị thế KHÔNG xuất hiện dù lệnh chờ biến mất; OF phải xem `history_orders_get` (state REJECTED/CANCELED/EXPIRED/FILLED) để biết số phận thật (xem file 07).
- Lệnh STOP đã kích hoạt: *"When such an order triggers, a request to execute a corresponding market order is sent to a broker. The order is executed at the price equal to the specified one or worse… the execution of stop orders is guaranteed."* [DOC performing_deals] — tức trượt giá bất lợi là có thể xảy ra (khác lệnh LIMIT).
- SL/TP của lệnh chờ chỉ có tác dụng với vị thế mở ra: *"Stop Loss and Take Profit orders only trigger for open positions, not for pending orders."* [DOC]. Điều kiện SL/TP kiểm bằng **Bid cho vị thế mua, Ask cho vị thế bán** [DOC general_concept] (quan trọng khi đối chiếu SL/TP với spread rộng).

## 4. Hết hạn lệnh chờ (`type_time`, `expiration`)

- Các kiểu (giao diện): GTC (đến khi huỷ), **Today** (chỉ trong ngày giao dịch hiện tại), **Specified** (đến ngày-giờ chỉ định), **Specified day** (*"valid until 00:00 of the specified day. If this time appears to be out of a trade session, the expiration will be processed at the nearest trading time"*) [DOC performing_deals]. Chú thích hằng số trong gói: `ORDER_TIME_SPECIFIED_DAY` = *"effective till 23:59:59 of the specified day"* [GÓI]. → **Hai tài liệu của MetaQuotes mâu thuẫn nhau về `SPECIFIED_DAY` (00:00 hay 23:59:59) [CHƯA RÕ]; OF nên chỉ dùng `ORDER_TIME_SPECIFIED` (thời điểm chính xác).**
- `expiration` ở lớp Python bắt buộc là `int` (đo ở §2). Múi giờ của số epoch này **không được tài liệu Python nói rõ**; lịch sử hiển thị theo *"the time zone of the broker's trading server"* [DOC]. Hướng xử lý (đo offset máy chủ, quy đổi giờ UTC của OG) ở file 07 — **[CHƯA RÕ] phải thử trên demo.**
- Một số symbol cho phép/không cho phép từng kiểu hết hạn (`SymbolInfo.expiration_mode` là mặt nạ bit) và có thể biến "GTC" thành lệnh trong ngày (`order_gtc_mode`): file 04. Server trả `10022 INVALID_EXPIRATION` nếu sai.

## 5. Mã trả về `retcode` và cách OF nên phân loại — [DOC] bảng chính thức (file 01 §8) + [THIẾT KẾ]

Bảng ý nghĩa: <https://www.mql5.com/en/docs/constants/errorswarnings/enum_trade_return_codes>. Phân loại đề xuất:

| Nhóm | retcode | Việc nên làm |
|---|---|---|
| Thành công | **10008** PLACED (lệnh chờ), **10009** DONE (thị trường) — cả hai đều là OK | lưu `result.order`/`result.deal`; một số broker trả 10009 cho cả lệnh chờ → coi cả hai là OK rồi xác minh bằng `orders_get`/`positions_get` |
| Thành công một phần | 10010 DONE_PARTIAL | ghi `result.volume` thực khớp |
| Có thể thử lại với giá mới | 10004 REQUOTE, 10020 PRICE_CHANGED, 10021 PRICE_OFF | helper chính thức của gói chỉ thử lại REQUOTE/PRICE_OFF, tối đa 10 lần [GÓI]; OF nên giới hạn theo ngưỡng trượt giá |
| **Không rõ trạng thái — TUYỆT ĐỐI không gửi lại ngay** | **10012 TIMEOUT**, **10031 CONNECTION**, `order_send` trả `None`, hoặc ném ngoại lệ | tra `orders_get`/`positions_get`/`history_*` theo `magic`+symbol+loại+volume trong cửa sổ thời gian vừa gửi, rồi mới quyết định (§7) |
| Lỗi tham số/logic của OF | 10013 INVALID, 10014 INVALID_VOLUME, 10015 INVALID_PRICE, 10016 INVALID_STOPS, 10022 INVALID_EXPIRATION, **10030 INVALID_FILL** | ghi nguyên request + retcode + comment; 10030 → thử 1 lần với kiểu khớp khác (§6); 10015/10016 → chính sách "stop bị vượt" (§3) |
| Thị trường/tài khoản không cho | 10017 TRADE_DISABLED, 10018 MARKET_CLOSED, 10019 NO_MONEY, 10042 LONG_ONLY, 10043 SHORT_ONLY, 10044 CLOSE_ONLY, 10045 FIFO_CLOSE | bỏ qua tín hiệu + báo; **10018 xuất hiện ở lệnh chờ ngoài giờ** là tình huống cần xử lý riêng (xem file 04) |
| Giới hạn | 10033 LIMIT_ORDERS, 10034 LIMIT_VOLUME, 10040 LIMIT_POSITIONS, **10024 TOO_MANY_REQUESTS** | báo + lùi (backoff); FTMO ghi rõ giới hạn 200 lệnh cùng lúc/2000 vị thế mỗi ngày (file 03) |
| **Nghiêm trọng — dừng đặt lệnh, báo ngay** | **10027 CLIENT_DISABLES_AT** (nút AutoTrading tắt), 10026 SERVER_DISABLES_AT, **10046 HEDGE_PROHIBITED** (tài khoản không phải hedging), `last_error() == -8` | dừng vòng đặt lệnh, báo khẩn |
| Trạng thái lỗi thời | 10035 INVALID_ORDER, 10036 POSITION_CLOSED, 10025 NO_CHANGES, 10028 LOCKED, 10029 FROZEN | đối soát lại rồi mới thao tác tiếp; `NO_CHANGES` khi sửa SL/TP = không có gì để làm |

## 6. Kiểu khớp lệnh (`type_filling`) — nguồn gây `10030 INVALID_FILL` phổ biến nhất

- Hằng số trong **gói Python**: `FOK=0`, `IOC=1`, `RETURN=2`, `BOC=3` [GÓI]. Mặt nạ trong **`SymbolInfo.filling_mode`**: bit 1 = FOK, bit 2 = IOC (và 4 = BOC) — **giá trị khác hẳn nhau**, đây là lỗi cộng đồng hay mắc: lấy `filling_mode` làm thẳng `type_filling` → 10030.
- Bảng chính thức (loại thực thi × kiểu khớp) — [DOC] <https://www.metatrader5.com/en/terminal/help/trading/general_concept> (mục Fill Policy): Instant/Request execution: chỉ FOK; **Market execution: FOK, IOC, Return (BOC không)**; Exchange execution: cả bốn. Chú thích kèm theo trong cùng trang nói Return với lệnh thị trường *"is used only in the Exchange Execution mode, while for limit and stop limit ones, it is applied in the Market Execution and Exchange Execution modes"* — **mâu thuẫn nội bộ nhỏ với bảng (Market execution có dấu + ở cột Return) [CHƯA RÕ]**.
- Lệnh chờ: trang trợ giúp chỉ nêu ô *Fill policy* cho **limit và stop limit** (FOK/IOC/Return), không nêu cho STOP thuần; nguồn MQL5 (sách/bài viết, qua tìm kiếm) kết luận **lệnh `TRADE_ACTION_PENDING` dùng `ORDER_FILLING_RETURN`** bất kể `SYMBOL_FILLING_MODE`, và RETURN không cho phép với lệnh thị trường ở Market execution — <https://www.mql5.com/en/book/automation/experts/experts_execution_filling> [CĐ/DOC qua tóm tắt]. Mã mẫu của MetaQuotes/cộng đồng đặt `ORDER_FILLING_RETURN` cho BUY_STOP.
- Lệnh thị trường: cộng đồng chọn FOK nếu bit1 bật, else IOC nếu bit2 bật, else RETURN. **[THIẾT KẾ] OF phải dò bằng `order_check` cho từng symbol lúc khởi động** (không có tác dụng phụ), lưu kiểu khớp hợp lệ vào cấu hình runtime, và có đường lùi khi gặp 10030 (thử kiểu kế tiếp đúng 1 lần).

## 7. Idempotency — MT5 KHÔNG có `clientOrderId`

Khác cTrader (`clientOrderId` + `label` do OF tự đặt), MT5 chỉ có:

| Trường | Ai đặt | Giới hạn/độ tin cậy |
|---|---|---|
| `magic` | OF (uint64 ở tầng Python, đo ở §2) | gắn vào lệnh, vị thế và deal; là "ID của chuyên gia" [DOC history: *Magic — the value specified by a trading robot when opening orders and positions (Expert Advisor ID)*]. **[CHƯA RÕ]** server/gateway có giữ đủ 64 bit không — kiểm bằng đặt `magic = 2^40` trên demo rồi đọc lại |
| `comment` | OF | **≤ 29 ký tự ở Python**; *"A comment to an order can be changed by a broker or server. For example, if a position is closed by Stop Loss or Take Profit, the corresponding information is displayed in the comment."* [DOC performing_deals] → **không được dựa vào khớp chính xác chuỗi comment**; đặt phần định danh ở ĐẦU chuỗi, và đối chiếu bằng tiền tố |
| `request_id` (trong `OrderSendResult`) | server | chỉ để tương quan phản hồi ↔ yêu cầu; **không** phải khoá idempotency |
| `ticket`/`order`/`deal`/`position_id` | server | có sau khi thành công; `position_id` của vị thế = ticket của lệnh mở ra nó và không đổi trong suốt vòng đời [DOC] <https://www.mql5.com/en/forum/464502> (trích tài liệu `POSITION_IDENTIFIER`) |
| `external_id` | sàn/nhà cung cấp thanh khoản | chỉ đọc |

**[THIẾT KẾ] Mô hình chống trùng đề xuất (tương đương bộ ba `clientOrderId + label + SQLite` của OF-cTrader):**
1. Khoá chống trùng nằm ở OF (đã có ở OF-cTrader: id tín hiệu + leg trong SQLite): ghi trạng thái `INTENT` TRƯỚC khi gọi `order_send`, ghi `SENT` sau khi có kết quả.
2. Gắn `magic` = mã hoá (chiến lược, timeframe, leg) và `comment` = tiền tố định danh ngắn ≤ 29 ký tự (đặt phần quan trọng ở đầu).
3. Kết quả không rõ (`None`, ngoại lệ, 10012, 10031): **không gửi lại**; duyệt `orders_get(symbol=…)`, `positions_get(symbol=…)` rồi `history_orders_get(from, to)` của khoảng thời gian vừa gửi, lọc theo `magic` + loại lệnh + volume + giá; chỉ khi chắc chắn không có mới gửi lại (vẫn với cùng `INTENT`).
4. Khi khởi động lại: dựng lại sổ từ `positions_get()`/`orders_get()` lọc theo `magic` (tương đương đối soát nhãn của OF-cTrader), kết hợp lịch sử để tìm lệnh chờ đã biến mất (khớp/huỷ/hết hạn/từ chối).

## 8. Tính chất gọi hàm

- `order_send` là hàm **đồng bộ** (không async) [CĐ: tài liệu pymt5 so sánh với gói chính thức <https://pymt5.readthedocs.io/en/latest/python_api_detailed_comparison.html>]. Gói **không có tham số timeout** cho `order_send`; thời gian treo tối đa khi mất kết nối **[CHƯA RÕ]** — phải đo (file 08, kế hoạch thử nghiệm).
- `order_check(request)` là bước **tiền kiểm không tác dụng phụ**: *"The OrderCheck() function is intended for the primary check of a request … performed directly by the server"*; trả `OrderCheckResult` (`retcode`, `balance`, `equity`, `profit`, `margin`, `margin_free`, `margin_level`, `comment`, `request`) [DOC qua tóm tắt tìm kiếm; trường: GÓI]. Mã `retcode == 0` thường là "kiểm tra đạt" theo các ví dụ cộng đồng [CĐ] — **[CHƯA RÕ] xác nhận trên demo** (có thể là 0 hoặc 10009 tuỳ build).
- Lỗi "AutoTrading bị tắt" hiện ở 2 lớp: `last_error() == -8` (`RES_E_AUTO_TRADING_DISABLED`) từ gói và `retcode 10027` từ terminal; bảng điều khiển nằm ở file 02.

## 9. Việc phải kiểm chứng trên terminal demo (đưa vào file 10)

1. Mã `retcode` thật của BUY_STOP/SELL_STOP sai phía (10015 hay 10016) trên broker được chọn — dùng `order_check`.
2. Kiểu khớp hợp lệ cho từng symbol (`order_check` với FOK/IOC/RETURN, cả lệnh chờ lẫn lệnh thị trường); xác nhận RETURN cho BUY_STOP/SELL_STOP.
3. `magic` 64-bit có giữ nguyên khi đọc lại từ `positions_get`/`history_deals_get` không.
4. Comment bị server sửa thế nào ở lệnh chờ, vị thế mở ra và deal đóng (SL/TP).
5. Thời gian `order_send` treo tối đa; hành vi khi rút mạng giữa chừng (gọi `order_send` rồi ngắt mạng tới broker).
6. SL/TP đính kèm ngay trong lệnh thị trường (`TRADE_ACTION_DEAL`) có được chấp nhận ở chế độ Market execution không, hay phải đặt sau bằng `TRADE_ACTION_SLTP`.
7. `retcode` của `order_check` khi hợp lệ (0 hay 10009).
