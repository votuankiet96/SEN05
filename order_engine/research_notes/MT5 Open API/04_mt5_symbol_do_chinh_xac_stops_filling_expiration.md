# 04 — MT5: symbol, độ chính xác giá/khối lượng, stops level, kiểu khớp, hết hạn, phiên giao dịch

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn: **[DOC]** chính thức (help metatrader5.com bản thô; docs.mql4.com bản thô; bài viết/sách mql5.com qua tóm tắt vì bị chặn), **[GÓI]** đo/đọc trên `MetaTrader5 5.0.6231`, **[CĐ]**, **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**.

## 1. Ánh xạ symbol OG → symbol của broker

- Tín hiệu OG dùng tên ngắn (`US30`, `GOLD`, …) — cần bảng ánh xạ do chính ta khai báo sang tên **trong terminal đích** (ví dụ dạng `US30.cash`, `#US30`, `XAUUSD` tuỳ broker). Đây đúng bài học của OF-cTrader ("broker_symbol mismatch"): **không đoán tên**, khai báo tường minh trong cấu hình, kiểm lúc khởi động, symbol không có thì bỏ qua tín hiệu + báo (không được làm sập OF — mục "crash-on-unknown-symbol" trong audit trước).
- Terminal chỉ cung cấp giá/giao dịch cho symbol **đã chọn trong Market Watch**; có hàm `symbol_select(symbol, True)` (gói có `symbol_select`, `symbols_get(group=…)` hỗ trợ mặt nạ `*US30*`) [GÓI]. *"Some symbols (mostly, these are cross rates required for calculation of margin requirements or profits in deposit currency) are selected automatically, but generally are not visible in Market Watch."* [DOC MQL4 `SYMBOL_VISIBLE`, <https://docs.mql4.com/constants/environment_state/marketinfoconstants>] — cặp quy đổi tiền tệ được tự chọn ngầm; quan trọng cho sizing (file 05).
- **[CHƯA RÕ]** `symbol_info_tick`/`order_check` có trả `None` khi symbol chưa `select` không — thử trên demo. **[THIẾT KẾ]** lúc khởi động: với mỗi symbol trong cấu hình gọi `symbol_select`, đọc `symbol_info()`, kiểm các điều kiện ở §8, ghi "đặc tả đã dùng" vào log để đối chiếu sau.

## 2. `digits`, `point`, `trade_tick_size` — chuẩn hoá giá

Định nghĩa chính thức [DOC] <https://www.metatrader5.com/en/terminal/help/trading/market_watch> (mục Specification): *Digits — number of decimal places in the price*; *Tick size — minimum price change step*; *Tick value — cost of a single price change point*. Từ điển trường của gói: `digits`, `point`, `trade_tick_size`, `trade_tick_value(_profit/_loss)`, `trade_contract_size` [GÓI].

- `point` (điểm) **không nhất thiết bằng** `trade_tick_size`; với CFD chỉ số tick có thể là 0.1, 0.5, 1… trong khi `point` theo số chữ số báo giá. Quy tắc cộng đồng để tránh `10015 INVALID_PRICE`: `price = round(price / tick_size) * tick_size`, rồi làm tròn theo `digits` [CĐ — tổng hợp từ tìm kiếm; nguồn đơn lẻ chưa mở được, **cần kiểm chứng trên symbol thật**]. MT4 có mô tả chính thức tương đương: *"If there has not been the requested open price in the price thread or it has not been normalized according to the amount of digits after decimal point, the error 129 (ERR_INVALID_PRICE) will be generated."* [DOC MT4] <https://docs.mql4.com/trading/ordersend>.
- **[THIẾT KẾ]** Hàm chuẩn hoá giá duy nhất cho toàn OF (stopPrice, SL, TP): làm tròn theo bước tick bằng số học thập phân (không dùng `float` thô để chia), rồi ép về `float`; hướng làm tròn của giá STOP/SL/TP là **quyết định thiết kế** cần ghi rõ. OF-cTrader hiện làm tròn bằng `round(price, digits)` (`converter.round_price`, vì server cTrader *"từ chối chứ không tự làm tròn"*); với MT5 phải làm tròn theo **tick size** chứ không chỉ theo `digits` (§2), nên không dùng lại nguyên hàm. Kết quả sau chuẩn hoá phải được kiểm lại với `stops_level` (§4).

## 3. Khối lượng: min/max/step/limit — MT5 dùng LOT (float), không có "đơn vị khối lượng" như cTrader

- Trường: `volume_min`, `volume_max`, `volume_step`, `volume_limit` [GÓI]. Định nghĩa: *Volume limit — maximum allowable total volume of an open position and pending orders at the same symbol and in the same direction* [DOC market_watch]. Bài viết chính thức của MetaQuotes về kiểm tra robot (<https://www.mql5.com/en/articles/2555>) yêu cầu: khối lượng nằm trong `[min, max]`, là bội của `step` (mã mẫu chuẩn hoá theo tỉ lệ `ratio*volume_step`), không vượt `SYMBOL_VOLUME_LIMIT`, và **kiểm đủ ký quỹ trước khi gửi** (`OrderCalcMargin` so với `ACCOUNT_MARGIN_FREE`) [DOC qua tóm tắt].
- Khác cTrader: không có phép đổi lot ↔ "volume field (đơn vị × 100)"; volume gửi vào `order_send` **đã là lot** (kiểu `float`, đo ở file 06 §2: `int`/`Decimal`/`float32` bị từ chối). Cái cần cẩn thận là **sai số dấu phẩy động** khi làm tròn xuống bội của `volume_step` (ví dụ `0.07/0.01 = 7.000000000000001`) → dùng số học thập phân rồi mới ép `float`. **[THIẾT KẾ]** tái dùng đúng quy tắc đã có ở OF-cTrader (đọc từ `src/engine/converter.py: units_to_volume` và `src/engine/sizing.py`, 2026-10-02): làm tròn **xuống** bội của bước tính từ mức tối thiểu; **dưới `min` ⇒ KHÔNG đặt lệnh** (log `SIZE_TOO_SMALL` + Discord), **không** nâng lên min vì như vậy là âm thầm đặt rủi ro lớn hơn mức `risk%` đã định (đúng hành vi bot gốc *"No order sent."*); **trên `max` ⇒ cắt xuống max** (log `SIZE_CAPPED` + Discord).
- Mã lỗi liên quan: `10014 INVALID_VOLUME`, `10034 LIMIT_VOLUME`, `10019 NO_MONEY`, `10038 INVALID_CLOSE_VOLUME` (file 01 §8).

## 4. `trade_stops_level` và `trade_freeze_level`

- *"Stops level — channel of prices (in points) from the current price, inside which one can't place Stop Loss, Take Profit and pending orders. When placing an order inside the channel, the server will return message 'Invalid Stops' and will not accept the order."* [DOC market_watch] — nên một lệnh chờ đặt **trong kênh** quanh giá hiện tại bị từ chối với "Invalid Stops" (`10016`). Còn lệnh STOP đã nằm **hẳn sai phía** thì mã trả về chưa rõ (file 06 §3).
- Công thức khoảng cách (bài viết 2555, <https://www.mql5.com/en/articles/2555>) [DOC qua tóm tắt]: lệnh thị trường mua: `TakeProfit − Bid ≥ StopsLevel` và `Bid − StopLoss ≥ StopsLevel`; bán: `Ask − TakeProfit ≥ StopsLevel` và `StopLoss − Ask ≥ StopsLevel`. Lệnh chờ (BuyLimit/BuyStop): `TakeProfit − Open ≥ StopsLevel`, `Open − StopLoss ≥ StopsLevel`; (SellLimit/SellStop) ngược lại. **Đóng băng** (`trade_freeze_level`): không được sửa/huỷ lệnh chờ nếu giá hiện tại nằm trong khoảng đóng băng quanh giá lệnh (ví dụ Buy Stop: `OpenPrice − Ask ≥ FreezeLevel`), tương tự cho TP/SL của vị thế.
- `stops_level` và `freeze_level` tính **theo điểm** (`point`), nên khoảng cách giá = `stops_level × point`. *"A zero value of MODE_STOPLEVEL means either absence of any restrictions … or the fact that a trade server utilizes some external mechanisms for dynamic level control, which cannot be translated in the client terminal. In the second case, GetLastError() can return error 130, because MODE_STOPLEVEL is actually 'floating' here."* [DOC MT4 <https://docs.mql4.com/trading/ordersend>] → **giá trị 0 không đảm bảo không bị từ chối "Invalid Stops"**; OF phải coi `10016` là kết quả hợp lệ phải xử lý chứ không phải lỗi hiếm.
- Quy tắc kiểm SL/TP: điều kiện SL/TP của vị thế mua dùng **Bid**, vị thế bán dùng **Ask** [DOC general_concept] — khi đối chiếu SL/TP tuyệt đối từ OG (ATR-based) với `stops_level` cần dùng đúng phía giá.
- **[THIẾT KẾ]** trước khi gửi lệnh STOP: lấy `symbol_info_tick`, tính khoảng cách giá STOP so với Ask/Bid, khoảng cách SL/TP so với giá STOP; nếu vi phạm → áp dụng chính sách "đã bị vượt/quá gần" (quyết định ở file 10) thay vì đợi server từ chối. Vì OG tính SL/TP từ ATR (rất lớn so với `stops_level`) vi phạm SL/TP hiếm; vi phạm giá STOP (giá chạy qua) mới thực tế.

## 5. Kiểu khớp lệnh (filling)

Chi tiết và bảng chính thức ở file 06 §6. Bổ sung ở đây về **mặt nạ của symbol**:
- `SymbolInfo.filling_mode` là mặt nạ bit: bit 1 (=1) cho phép FOK, bit 2 (=2) cho phép IOC [DOC qua tìm kiếm: `SYMBOL_FILLING_FOK = 1`, `SYMBOL_FILLING_IOC = 2`; có thể gộp `FOK|IOC`]. RETURN không có bit riêng trong mặt nạ này (được cho phép tuỳ chế độ thực thi — file 06).
- **Gói Python KHÔNG định nghĩa hằng `SYMBOL_FILLING_*` hay `SYMBOL_EXPIRATION_*` hay `SYMBOL_ORDER_*`** (đã liệt kê toàn bộ 41 hằng `SYMBOL_*` của gói 5.0.6231 ngày 2026-10-02: chỉ có nhóm `SYMBOL_CALC_MODE_*` (14), `SYMBOL_CHART_MODE_*` (2), `SYMBOL_OPTION_MODE_*` (2), `SYMBOL_OPTION_RIGHT_*` (2), `SYMBOL_ORDERS_*` (3: GTC/DAILY/DAILY_NO_STOPS), `SYMBOL_SWAP_MODE_*` (9), `SYMBOL_TRADE_EXECUTION_*` (4), `SYMBOL_TRADE_MODE_*` (5)) [GÓI]. → code phải **tự khai báo hằng bit**, và đây là nơi dễ nhầm với hằng `ORDER_FILLING_*` (FOK=0, IOC=1, RETURN=2, BOC=3) mà gói có.

## 6. Hết hạn lệnh chờ và chế độ "GTC" của symbol

- Các kiểu hết hạn mà symbol cho phép: `SymbolInfo.expiration_mode` là mặt nạ bit: GTC=1, DAY=2, SPECIFIED=4, SPECIFIED_DAY=8 [DOC qua tìm kiếm — sách/tài liệu MQL5; **gói không có hằng này**]. OF dùng `ORDER_TIME_SPECIFIED` ⇒ cần bit 4; kiểm lúc khởi động, thiếu thì không dùng được hết hạn "chính xác" (giao diện/ MT4 cũng nêu *"Applying of pending order expiration time can be disabled in some trade servers… error 147"* [DOC MT4]).
- **BẪY NGHIÊM TRỌNG — `order_gtc_mode`** [GÓI hằng: `SYMBOL_ORDERS_GTC=0`, `SYMBOL_ORDERS_DAILY=1`, `SYMBOL_ORDERS_DAILY_NO_STOPS=2`]. Giải thích chính thức trong đặc tả symbol [DOC market_watch, mục *Type of orders*]:
  - *Good till today including SL/TP* (DAILY): *"orders that are valid only during one trading day. With the end of the day, all of the Stop Loss and Take Profit levels, as well as pending orders are deleted."*
  - *Good till canceled* (GTC): lệnh chờ được giữ sang ngày sau.
  - *Good till today excluding SL/TP* (DAILY_NO_STOPS): chỉ lệnh chờ bị xoá cuối ngày, SL/TP được giữ.
  → Nếu symbol ở chế độ DAILY thì **SL/TP của vị thế mở có thể bị xoá cuối ngày giao dịch** (vị thế mất bảo vệ), và lệnh chờ "GTC" cũng chết cuối ngày. OF-cTrader không có khái niệm này. **[THIẾT KẾ] Điều kiện bắt buộc lúc khởi động: `order_gtc_mode == 0` cho mọi symbol được giao dịch; khác 0 ⇒ từ chối symbol đó + báo** (hoặc thiết kế riêng đặt lại SL/TP mỗi ngày — phức tạp, không khuyến nghị cho bản thử). **[CHƯA RÕ]** cách các broker thực tế (FxPro/FTMO) đặt giá trị này.
- `ORDER_TIME_SPECIFIED` dùng giờ máy chủ (file 07); `ORDER_TIME_SPECIFIED_DAY` bị hai tài liệu mô tả khác nhau (00:00 hay 23:59:59, file 06 §4) → tránh.

## 7. Loại lệnh, chế độ giao dịch, thực thi của symbol

- `SymbolInfo.order_mode` — mặt nạ bit loại lệnh được phép: MARKET=1, LIMIT=2, **STOP=4**, STOP_LIMIT=8, SL=16, TP=32 (CLOSEBY=64) [DOC qua tìm kiếm; gói không có hằng]. OF cần bit STOP (4) cho combo; MARKET (1) cho ma_cross.
- `trade_mode`: `DISABLED=0`, `LONGONLY=1`, `SHORTONLY=2`, `CLOSEONLY=3`, `FULL=4` [GÓI]; `trade_exemode`: `REQUEST=0`, `INSTANT=1`, `MARKET=2`, `EXCHANGE=3` [GÓI] → quyết định kiểu khớp hợp lệ (file 06 §6). Điều kiện bắt buộc để đặt lệnh: `trade_mode == FULL` (hoặc đúng chiều cho phép).
- `trade_calc_mode` (FOREX=0, FUTURES=1, CFD=2, CFDINDEX=3, CFDLEVERAGE=4, …) quyết định công thức lợi nhuận/ký quỹ (file 05).

## 8. Lịch phiên giao dịch: Python KHÔNG có

- Giao diện hiển thị phiên báo giá/phiên giao dịch từng ngày ("Sessions" trong Specification) [DOC market_watch], nhưng **gói Python không có hàm hay trường nào cho lịch phiên** (đã đối chiếu toàn bộ hàm và `SymbolInfo` ở file 01 §4–5: chỉ có thống kê phiên `session_*`, không có giờ mở/đóng). (MQL5 có hàm lấy phiên cho EA [CĐ, chưa kiểm].)
- Hệ quả cho OF: tín hiệu H1–H4 đến đúng lúc đóng nến; với chỉ số có giờ nghỉ hằng ngày hoặc cuối tuần, lệnh chờ bị từ chối `10018 MARKET_CLOSED` hoặc `10017 TRADE_DISABLED`. OF-cTrader có `ProtoOASymbol.schedule` (file memory cTrader); MT5-Python phải tự giải bằng một trong các cách: (a) bảng lịch trong cấu hình theo symbol (đơn giản, dễ sai khi broker đổi giờ/DST); (b) suy ra "đang đóng cửa" từ tuổi tick `symbol_info_tick().time` + `trade_mode`; (c) xử lý `10018`/`10017` như kết quả bình thường (bỏ lệnh hoặc thử lại tới hạn hết hạn); (d) một EA phụ ghi lịch phiên ra file/Redis. **[THIẾT KẾ] Bản thử dùng (c) + (b), ghi lại tần suất để quyết định có cần (a)/(d).**

## 9. "Bản chụp đặc tả" cần đọc cho mỗi symbol lúc khởi động (và log lại)

`digits`, `point`, `trade_tick_size`, `trade_tick_value`, `trade_tick_value_profit`, `trade_tick_value_loss`, `trade_contract_size`, `volume_min/max/step/limit`, `trade_stops_level`, `trade_freeze_level`, `trade_mode`, `trade_exemode`, `filling_mode`, `order_mode`, `expiration_mode`, `order_gtc_mode`, `trade_calc_mode`, `currency_base`, `currency_profit`, `currency_margin`, `spread`, `spread_float`, `select`, `visible`, `time` (thời điểm tick cuối). Mọi trường đã xác nhận có trong lõi của gói (file 01 §5).

## 10. Việc phải kiểm chứng trên terminal demo (đưa vào file 10)

1. Tên symbol thật của 11 symbol OG trên broker được chọn và đặc tả từng cái (bảng 11 symbol × các trường ở §9).
2. `order_gtc_mode`, `expiration_mode`, `filling_mode`, `order_mode`, `trade_stops_level` thực tế từng symbol.
3. `trade_tick_size` so với `point` ở chỉ số/vàng; thử đặt giá không là bội tick bằng `order_check` để xem retcode.
4. Hành vi tick/`order_check` của symbol chưa `select`.
5. Lịch phiên: ghi lại giờ tick cuối trước nghỉ và `retcode` khi gửi lệnh chờ ngoài giờ (`order_check`).
