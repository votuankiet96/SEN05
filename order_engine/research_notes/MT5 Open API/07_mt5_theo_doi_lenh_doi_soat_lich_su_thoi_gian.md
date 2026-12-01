# 07 — MT5: theo dõi lệnh/vị thế, đối soát sau khởi động lại, lịch sử, và MÚI GIỜ

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn: **[DOC]** chính thức (help metatrader5.com bản thô; hằng số/trường lấy từ gói), **[GÓI]** đọc/đo trên `MetaTrader5 5.0.6231`, **[CĐ]** (diễn đàn/blog — có URL), **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**.

## 1. Python KHÔNG có sự kiện đẩy — phải polling

Bề mặt hàm của gói (file 01 §4) chỉ có truy vấn: `orders_get`, `positions_get`, `history_orders_get`, `history_deals_get`, `orders_total`, `positions_total`, … **Không có callback/stream cho lệnh khớp, lệnh đóng, SL/TP chạm** [GÓI]. Khác OF-cTrader (nhận `ExecutionEvent` đẩy về). Hệ quả: toàn bộ listener (`ORDER_ACCEPTED/FILLED/CANCELLED/EXPIRED`, `POSITION_CLOSED`, …) phải được **suy ra từ polling**. (Nhánh EA có `OnTradeTransaction` đẩy sự kiện thật — xem file 09.)

## 2. Quan hệ lệnh – deal – vị thế (cơ sở để suy ra sự kiện) — [DOC]

[DOC] <https://www.metatrader5.com/en/terminal/help/trading/general_concept>: *"Each trading operation has its unique ID called a 'ticket'. Each order and deal receive a ticket relating to their relevant position. Each deal receives a ticket of an order, by which it was concluded. If a position was affected by multiple deals, for example in the case of a partial closing or increasing volumes, each of the deals feature the position's ticket."* và *"A deal can be opened as a result of market order execution or pending order triggering. Note that in some cases, execution of an order can result in several deals."*
- **Vị thế**: `position.ticket` / `position.identifier` — `identifier` cố định suốt vòng đời, bằng ticket của lệnh mở ra vị thế; `ticket` thường trùng trừ khi server đổi (ví dụ tính swap bằng cách mở lại vị thế) [DOC trích qua <https://www.mql5.com/en/forum/464502>]. **Khoá lâu dài = `identifier`.**
- **Lệnh** (`TradeOrder`): có `position_id` (gán khi lệnh được thực thi), `state`, `reason`, `volume_initial`, `volume_current`, `time_setup`, `time_done`, `time_expiration`, `magic`, `comment` [GÓI].
- **Deal** (`TradeDeal`): `ticket`, `order` (ticket lệnh đã khớp), `position_id`, `entry` (`IN=0`, `OUT=1`, `INOUT=2`, `OUT_BY=3`), `reason` (`CLIENT=0, MOBILE=1, WEB=2, EXPERT=3, SL=4, TP=5, SO=6 (stop-out), ROLLOVER=7, VMARGIN=8, SPLIT=9`), `volume`, `price`, `profit`, `commission`, `swap`, `fee`, `symbol`, `magic`, `comment` [GÓI — hằng số in từ gói ngày 2026-10-02].
- Trạng thái lệnh [GÓI]: `STARTED=0, PLACED=1, CANCELED=2, PARTIAL=3, FILLED=4, REJECTED=5, EXPIRED=6, REQUEST_ADD=7, REQUEST_MODIFY=8, REQUEST_CANCEL=9`. Ý nghĩa chính thức: *Started — kiểm tra đúng nhưng chưa được broker nhận; Placed — dealer đã nhận; Partially filled; Filled; Canceled — bị khách huỷ; Rejected — bị dealer từ chối; Expired — bị huỷ do hết hạn* [DOC general_concept].

## 3. Ánh xạ sự kiện cTrader → quan sát trên MT5

| Sự kiện OF-cTrader | Quan sát trên MT5 (polling) |
|---|---|
| `ORDER_ACCEPTED` (lệnh chờ đã đặt) | kết quả `order_send`: `retcode 10008 PLACED` (hoặc 10009); sau đó thấy trong `orders_get()` |
| `ORDER_FILLED` (STOP kích hoạt thành vị thế) | lệnh biến mất khỏi `orders_get()`; **`history_orders_get(ticket=…)` có `state=FILLED`**; có vị thế mới trong `positions_get()` với `identifier == order ticket`; deal `IN` trong `history_deals_get(position=…)` |
| `ORDER_CANCELLED` | `history_orders_get`: `state=CANCELED` |
| `ORDER_EXPIRED` | `history_orders_get`: `state=EXPIRED` |
| `ORDER_REJECTED` (kể cả bị từ chối lúc kích hoạt vì thiếu ký quỹ) | `history_orders_get`: `state=REJECTED` — [DOC] *"If during pending order activation the corresponding market operation cannot be executed (for example, the free margin on the account is not enough), the pending order will be canceled and moved to history with the 'Rejected' status."* |
| `POSITION_CLOSED` bởi SL/TP | vị thế biến mất khỏi `positions_get()`; deal `OUT` với `reason = SL (4)` hoặc `TP (5)`; kèm `profit`, `commission`, `swap` |
| Đóng thủ công / bởi EA khác | deal `OUT` với `reason = CLIENT/MOBILE/WEB/EXPERT` |
| Stop-out | deal `OUT` với `reason = SO (6)` |
| Đóng một phần | deal `OUT` có `volume` nhỏ hơn volume vị thế; vị thế còn lại giảm `volume` |

**Điểm khác mô hình cTrader:** lệnh chờ đã khớp **không biến thành "vị thế mới" qua một sự kiện**, mà qua *lịch sử*: dựa vào `state=FILLED` + deal. Một lệnh chờ biến mất khỏi `orders_get()` mà không có `FILLED` trong lịch sử nghĩa là đã huỷ/hết hạn/bị từ chối — **nên tra lịch sử theo ticket ngay khi thấy mất, không suy đoán**.

## 4. Thiết kế polling [THIẾT KẾ] (chưa code)

1. **Hai nguồn, một nguồn chính**: *nguồn chính* = lịch sử có **mốc (watermark)** — lưu ticket deal lớn nhất đã xử lý (`deal.ticket` tăng theo thời gian; thread cộng đồng: *"deals are sorted by ticket numbers… for deals this automatically means sorted by time, but not for orders"* [CĐ] <https://www.mql5.com/en/forum/454011>); mỗi chu kỳ gọi `history_deals_get(from, to)` cho khoảng gần đây rồi lấy deal có ticket > mốc, **xử lý idempotent theo `deal.ticket`**. *Nguồn phụ* = ảnh chụp `orders_get()`/`positions_get()` so với trạng thái cục bộ để thấy lệnh chờ mới biến mất và vị thế mới xuất hiện (rồi xác minh bằng lịch sử).
2. **Lệnh `history_orders_get` không được giả định theo thứ tự thời gian** [CĐ cùng thread] → luôn tra theo `ticket=` hoặc lọc theo `time_done`, không dựa vào vị trí trong danh sách.
3. **Chu kỳ**: hàm chỉ là IPC cục bộ tới terminal, không có giới hạn tốc độ nào được tài liệu nêu cho các hàm đọc [CHƯA RÕ]; chu kỳ khởi điểm 1 giây cho ảnh chụp và 2–5 giây cho lịch sử, **đo trên demo** (độ trễ mỗi lần gọi, tải CPU). Cửa sổ lịch sử nhỏ (vài phút gần đây + mốc), tránh quét nhiều ngày mỗi vòng.
4. **Độ trễ của lịch sử**: có thread báo `history_deals_get` trả chậm/thiếu ngay sau khi đóng lệnh (<https://www.mql5.com/en/forum/469195>, tiêu đề *"mt5.history_deals_get problem (delayed)"*) — tôi chưa đọc được nội dung nên **[CHƯA RÕ] — phải đo**; thiết kế phải chịu được "vị thế vừa biến mất nhưng deal OUT chưa có": giữ trạng thái `CLOSING_UNCONFIRMED` và thử lại tới khi có deal (kèm thời hạn và cảnh báo).
5. **Lọc deal**: bỏ deal không có `symbol`/loại `BALANCE`, `CREDIT`, `COMMISSION`, … (nạp rút tiền, điều chỉnh) — chỉ giữ `DEAL_TYPE_BUY/SELL` thuộc `magic`/symbol của OF. Tổng P&L đóng = `profit + commission + swap + fee` trên các deal của vị thế (hoa hồng có thể thu lúc vào và/hoặc lúc ra theo broker [DOC giao diện lịch sử]).
6. **Báo cáo "floating P&L"**: `positions_get()` đã có `profit` và `swap` theo tiền tài khoản — thay cho `ProtoOAGetPositionUnrealizedPnLReq` của cTrader (không cần đăng ký giá).

## 5. Đối soát khi khởi động lại (so với "restart fallback" của OF-cTrader)

OF-cTrader đã vá hai lỗ hổng: *UNRESOLVED giả* và *lệnh đóng khi OF offline* (memory `of_restart_fallback_gaps`, sửa 2026-09-28), còn lỗ hổng **mất tín hiệu khi offline** (Pub/Sub, đã chấp nhận rủi ro) vẫn mở. Với MT5:
- **Đóng khi offline**: lịch sử MT5 chứa đầy đủ deal `OUT` kèm `reason`/`profit`; khôi phục bằng `history_deals_get(from=mốc đã lưu, to=now)` rồi lọc `magic` — **dễ hơn cTrader** (không cần hai RPC phụ), *với điều kiện* lịch sử đã được terminal đồng bộ (xem §6.4).
- **Lệnh chờ biến mất khi offline**: `history_orders_get` theo `ticket` đã lưu trong SQLite → biết `FILLED/EXPIRED/CANCELED/REJECTED`.
- **Dựng lại sổ**: `positions_get()` + `orders_get()` lọc `magic` của OF; so với SQLite theo `identifier`/`ticket`; mục "trong SQLite nhưng không còn trên server và không có trong lịch sử" ⇒ đánh dấu UNRESOLVED + báo (tương đương cơ chế hiện tại).
- **Khoảng trống không thể bù**: tín hiệu OG phát lúc OF/terminal/Python chết không được replay (Pub/Sub) — **y như OF-cTrader**; MT5 không làm điều này tốt hơn hay tệ hơn.

## 6. THỜI GIAN — phần dễ sai nhất

### 6.1 Tài liệu chính thức mâu thuẫn với thực tế quan sát
- **Tài liệu Python của MetaQuotes** nói thời gian là **UTC**: *"MetaTrader 5 stores tick and bar open time in UTC time zone… 'datetime' should be created in UTC time"* (trích qua tóm tắt tìm kiếm các thread: <https://www.mql5.com/en/forum/369602>, <https://www.mql5.com/en/forum/375461>) [DOC qua tóm tắt].
- **Thực tế cộng đồng**: các trường thời gian trả về là **giờ treo tường của máy chủ broker nhưng mã hoá như epoch UTC** (*"Server time and deal times represent the broker's wall clock stored as if it were UTC"*). Bằng chứng mới nhất: thread ngày 2026-09-10 *"MetaQuotes-Demo build 6182: Python timestamps appear 3 hours ahead of UTC"* — tick của cả 16 symbol thử *"10,787–10,791 seconds ahead of capture UTC"*, trả lời trong thread gợi ý mã hoá theo giờ broker dù tài liệu nói UTC [CĐ] <https://www.mql5.com/en/forum/515951>; các thread tương tự: <https://www.mql5.com/en/forum/497637> (nến ngày lệch +3h), <https://www.mql5.com/en/forum/462107>, <https://www.mql5.com/en/forum/485630>, <https://www.mql5.com/en/forum/472828> (*"History data is not in utc but aligned with live chart which is EET"*). Có thread riêng tên *"MetaTrader5 Python history_orders_get/history_deals_get — authoritative time semantics"* <https://www.mql5.com/en/forum/516531> (tôi không đọc được nội dung do chặn 403).
- Giao diện terminal: *"Time — deal execution time. Specified according to the time zone of the broker's trading server."* [DOC] <https://www.metatrader5.com/en/terminal/help/trading/performing_deals>.
- Một tài liệu cộng đồng của dự án mã nguồn mở `mt-data-mcp` mô tả đúng sắc thái này: *"MetaTrader5 documents UTC request datetimes and UTC Unix epochs. Most terminals follow that contract, but some broker terminals expose Unix-shaped values on their server-clock axis."* — tức **hành vi phụ thuộc terminal/broker** (có nơi trả epoch UTC thật, có nơi trả epoch theo đồng hồ server); họ phát hiện bằng cách so tick tươi với UTC và cấu hình `MT5_SERVER_TZ`. Họ cũng chỉ ra bẫy DST: *"A server-clock epoch does not contain the daylight-saving `fold` bit"* — giờ lặp lại lúc lùi giờ hoặc giờ không tồn tại lúc tiến giờ làm phép đổi **không xác định**. [CĐ] <https://github.com/emerzon/mt-data-mcp/blob/main/docs/TIMESTAMPS.md> (bản thô đã đọc ngày 2026-10-02). Một dự án khác (`mt5-httpapi`) ghi nhận *"every timestamp it returns … is the broker server's wall-clock time"* với RoboForex/FTMO ở UTC+3 và TeleTrade ở UTC+2, và phải đặt `utc_offset` riêng cho từng terminal [CĐ] <https://github.com/szlaufai/mt5-httpapi>.
- **Kết luận [CHƯA RÕ → cần đo]:** coi mọi `time`, `time_msc`, `time_setup`, `time_expiration`, `tick.time` là **giờ máy chủ broker**; **chỉ tin sau khi đo trên chính broker/tài khoản được chọn** (đo xem `tick.time − UTC` ≈ 0 hay bằng số giờ nguyên).

### 6.2 Phép đo offset máy chủ [THIẾT KẾ]
- Python **không có** `TimeTradeServer()`/`TimeGMT()`. Cách cộng đồng dùng: `offset = symbol_info_tick(symbol).time − time.time()` khi thị trường đang mở (tick tươi) rồi làm tròn về bội 15 phút (ví dụ script phát hiện offset của dự án `mt-data-mcp`: <https://glama.ai/mcp/servers/@emerzon/mt-data-mcp/blob/ca6ff3420c94f01801ae89756953cd33a81d55e4/scripts/detect_mt5_time_offset.py> [CĐ]).
- Cần: đồng hồ máy Windows đồng bộ chính xác (NTP) — sai số đồng hồ cộng vào offset; chỉ đo khi tick vừa đến (tuổi tick vài giây); đo lại định kỳ vì **DST** của server có thể đổi offset hai lần mỗi năm (FTMO ghi giờ nền tảng **GMT+2** [DOC blog FTMO]; MetaQuotes-Demo ≈ UTC+3 lúc báo cáo thread trên); log offset mỗi lần đo; nếu hai lần đo liên tiếp lệch > ngưỡng (ngoài DST) → cảnh báo.
- Dùng offset cho: (a) đổi `expirationTimestamp` (UTC epoch của OG) → số `expiration` (nếu xác nhận `order_send` nhận giờ server); (b) đổi mọi thời gian đọc về (vị thế/deal/lệnh) sang UTC để ghi log/Discord và so với SQLite; (c) dựng cửa sổ `from/to` cho `history_*`.
- **Cách né phụ thuộc offset cho `expiration` [THIẾT KẾ]:** thay vì cộng offset, tính **tương đối theo trục thời gian của chính tick**: `expiration = tick_time_hiện_tại + (expirationTimestamp_UTC_của_OG − utc_hiện_tại)`, với `tick_time_hiện_tại` là `symbol_info_tick().time` vừa đọc (tươi). Cách này đúng dù terminal dùng epoch UTC hay epoch giờ-server và không cần biết DST, **miễn là** `order_send(expiration=…)` dùng cùng trục thời gian với `tick.time` — điều này **[CHƯA RÕ] phải xác nhận trên demo** (§6.3). Phần chênh `expirationTimestamp_UTC − utc_hiện_tại` phụ thuộc đồng hồ máy Windows (NTP), nên phải đồng bộ giờ.

### 6.3 `expiration` của lệnh chờ
- Cộng đồng: *"expiration should be counted from server time"* (MQL5 `TimeCurrent()+2*3600`); với Python: *"Calculate expiration as: server_time + duration_seconds … pass as an integer"* [CĐ qua tìm kiếm: <https://www.mql5.com/en/forum/43794>, <https://www.mql5.com/en/forum/164549>]. Gói chỉ nhận **`int`** (file 06 §2).
- **[CHƯA RÕ]** `order_send` nhận epoch "giờ server" hay UTC thật — **thử trên demo**: đặt lệnh chờ xa giá với `expiration = now_server + 600`, đọc lại `orders_get()[0].time_expiration`, đối chiếu thời điểm lệnh thực sự biến mất với đồng hồ thật; thử cả hai cách mã hoá và chọn cách khớp.

### 6.4 Truy vấn lịch sử
- Gói [GÓI, đo offline]: `history_deals_get(from, to)` / `history_orders_get(from, to)` **nhận tham số vị trí** (dạng có tên `date_from=`/`date_to=` → `Invalid arguments`); chấp nhận `datetime` (naive/aware) hoặc `int` epoch ở tầng phân tích; `position=` và `ticket=` là từ khoá. `datetime` naive dễ bị hiểu theo múi giờ cục bộ của Windows ⇒ **[THIẾT KẾ] luôn truyền `int` epoch đã tính theo giờ server** (từ offset đo ở §6.2).
- Tài liệu: <https://www.mql5.com/en/docs/python_metatrader5/mt5historydealsget_py>, <https://www.mql5.com/en/docs/python_metatrader5/mt5historyordersget_py> và chương sách <https://www.mql5.com/en/book/advanced/python/python_history_deals> (tôi chỉ thấy tiêu đề/tóm tắt qua tìm kiếm).
- **[CHƯA RÕ]** lịch sử có sẵn ngay sau `initialize()` hay cần "làm nóng"; thử gọi một khoảng rộng lúc khởi động và đo.

## 7. Những điều cần kiểm chứng trên demo (đưa vào file 10)

1. Offset máy chủ thực tế của broker được chọn (tick − UTC) và hành vi qua DST; xác nhận mã hoá giờ-server cho `tick.time`, `position.time`, `deal.time`, `order.time_setup`, `time_expiration`.
2. `expiration` nhận giờ server hay UTC (§6.3).
3. Thứ tự và độ trễ: sau khi vị thế đóng bởi SL/TP, mất bao lâu thì `history_deals_get(position=…)` thấy deal OUT; `history_orders_get(ticket=…)` có `FILLED` ngay sau khi lệnh chờ kích hoạt không.
4. Lệnh chờ bị `REJECTED` lúc kích hoạt (thử với ký quỹ không đủ): tra được `state` và `comment` lý do không.
5. Đo độ trễ và tải của chu kỳ polling với ~44 lệnh/vị thế (kịch bản FULL).
6. Lịch sử có đầy đủ ngay sau khởi động lại terminal không (đối soát đóng-khi-offline).
