# 02 — MT4: mô hình lệnh MQL4, định danh, mã lỗi, lịch sử, thời gian, sự kiện

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn như file `00`. Mọi trích dẫn [DOC] lấy từ docs.mql4.com / metatrader4.com (bản thô).

## 1. Mô hình: *lệnh = vị thế*, không có deal

- MT4 **không có** khái niệm *deal* và *position* tách khỏi *order* như MT5. Mỗi lệnh có một `ticket` (*"The ticket number is a unique order identifier"* [DOC OrderSelect]); lệnh thị trường (`OP_BUY=0`, `OP_SELL=1`) **chính là vị thế**; lệnh chờ là `OP_BUYLIMIT=2`, `OP_SELLLIMIT=3`, `OP_BUYSTOP=4`, `OP_SELLSTOP=5` [DOC <https://docs.mql4.com/constants/tradingconstants/orderproperties>].
- `OrderSelect(index_or_ticket, SELECT_BY_POS|SELECT_BY_TICKET, MODE_TRADES|MODE_HISTORY)`: *MODE_TRADES* = lệnh mở và lệnh chờ; *MODE_HISTORY* = lệnh đã đóng và lệnh chờ đã xoá. *"If the order close time equals to 0, the order is open or pending… If the order close time does not equal to 0, the order is a closed order or a deleted pending order"*. Chọn theo vị trí **không đảm bảo thứ tự** (*"Sorting of the resulting list of orders cannot be guaranteed"*), và `OrderSelect` **sao chép dữ liệu tại thời điểm gọi** nên phải gọi lại trước khi đọc (*"strongly recommended to call the OrderSelect() function before request the order data"*) [DOC <https://docs.mql4.com/trading/orderselect>].
- Các hàm đọc: `OrderTicket, OrderType, OrderSymbol, OrderLots, OrderOpenPrice, OrderOpenTime, OrderStopLoss, OrderTakeProfit, OrderExpiration, OrderMagicNumber, OrderComment, OrderClosePrice, OrderCloseTime, OrderProfit, OrderSwap, OrderCommission` [DOC danh sách Trade Functions].
- **Hệ quả cho OF:** không có `deal.reason` (SL/TP/stop-out) như MT5; lý do đóng phải suy từ `OrderClosePrice` so với SL/TP và từ chuỗi comment mà server ghi thêm (xem §3) [SUY LUẬN + CĐ]. Một lệnh chờ khi kích hoạt chuyển loại sang `OP_BUY/OP_SELL` (ticket giữ nguyên) [CĐ/SUY LUẬN — kiểm trên demo].

## 2. `OrderSend` — tham số và quy tắc chính thức

[DOC] <https://docs.mql4.com/trading/ordersend>: `int OrderSend(symbol, cmd, volume, price, slippage, stoploss, takeprofit, comment=NULL, magic=0, expiration=0, arrow_color)` → trả **ticket** hoặc **-1** (lấy lý do bằng `GetLastError()`).
- **Giá**: *"At opening of a market order… only the latest prices of Bid (for selling) or Ask (for buying) can be used… Calculated or unnormalized price cannot be applied… error 129 (ERR_INVALID_PRICE)"*; giá đã lỗi thời hoàn toàn → `138 REQUOTE` bất kể `slippage`; giá lỗi thời nhưng còn trong luồng giá → vẫn khớp nếu giá hiện tại nằm trong `price ± slippage`.
- **SL/TP**: *"cannot be too close to the market. The minimal distance… MarketInfo() with MODE_STOPLEVEL… erroneous or unnormalized stop levels → error 130 (ERR_INVALID_STOPS)"*. `MODE_STOPLEVEL = 0` có thể nghĩa là không hạn chế **hoặc** server dùng cơ chế động ("floating") → vẫn có thể gặp 130.
- **Lệnh chờ**: *"At placing of a pending order, the open price cannot be too close to the market… the error 130 (ERR_INVALID_STOPS) will be generated."*
- **Hết hạn**: tham số `expiration` (datetime, chỉ lệnh chờ); *"Applying of pending order expiration time can be disabled in some trade servers… error 147 (ERR_TRADE_EXPIRATION_DENIED)"*. `OrderModify` với giá trị không đổi → `error 1 (ERR_NO_RESULT)` [DOC <https://docs.mql4.com/trading/ordermodify>].
- **Giới hạn số lệnh**: *"On some trade servers, the total amount of open and pending orders can be limited… error 148 (ERR_TRADE_TOO_MANY_ORDERS)"*.
- **`comment`**: *"Last part of the comment may be changed by server."* Độ dài: cộng đồng nêu tối đa **31 ký tự** và server có thể ghi đè vài ký tự cuối (có nguồn nói 6) nên chỗ an toàn khoảng **25 ký tự** [CĐ — kết quả tìm kiếm tóm tắt các thread forum.mql4.com/4483, forum.mql4.com/73482; **[CHƯA RÕ] số chính xác, đo trên demo**]. Cộng đồng cũng nói thẳng *"comments are not reliable (it can be changed by the broker)"* (<https://mql5.com/en/forum/157353/3806374>) [CĐ].
- **`magic`**: kiểu `int` (32-bit) cả ở `OrderSend` lẫn `OrderMagicNumber()` [DOC] — hẹp hơn nhiều so với 64-bit của MT5 → mã hoá (chiến lược, timeframe, leg) vào 31 bit và vẫn phải có bảng ánh xạ trong SQLite.
- **Không có `type_filling`**: MT4 chỉ có `slippage` (điểm). Chế độ thực thi (instant/request/market) do broker quy định; trên tài khoản *market execution/ECN* nhiều broker **không cho đặt SL/TP ngay trong `OrderSend`** và yêu cầu `OrderModify` ngay sau khi mở (lỗi 130 nếu đặt) [CĐ: các thread <https://www.mql5.com/en/forum/175172/4275318>, <https://forum.mql4.com/8816>] — **[CHƯA RÕ] với build/broker hiện hành**, phải thử. Với lệnh STOP (OF-combo) thì SL/TP đặt cùng lệnh chờ — **[CHƯA RÕ] có bị cấm trên tài khoản market execution không**.
- Các lệnh khác: `OrderClose(ticket, lots, price, slippage)`, `OrderDelete(ticket)`, `OrderModify(ticket, price, sl, tp, expiration)`; cho phép giao dịch chỉ khi *"Allow live trading"* bật [DOC `IsTradeAllowed`].

## 3. Định danh và chống trùng (không có `clientOrderId`)

| Công cụ | Ghi chú |
|---|---|
| `magic` (int32) | gắn với lệnh; dùng để lọc `OrderSelect` theo EA/chiến lược |
| `comment` (~25 ký tự an toàn) | **không tin** (server đổi phần cuối); đặt định danh ở đầu chuỗi |
| `ticket` | chỉ có sau khi `OrderSend` thành công |
| SQLite của OF | khoá chống trùng thật sự (id tín hiệu + leg), ghi `INTENT` **trước** khi gửi |

- **Đóng một phần = đổi ticket**: *"When closing an order partially, the order gets closed and a different order gets opened with the remaining quantity, with the comment of the 'remaining' order changing to something like 'From #51461'"* [CĐ tóm tắt tìm kiếm: <https://forum.mql4.com/62765>, <https://mql5.com/en/forum/159488>]. → OF dựa vào ticket cũ sẽ mất dấu; thiết kế multi-leg (mỗi leg là một lệnh riêng, không đóng một phần) tránh được; mọi thao tác đóng một phần phải theo dõi bằng `magic` và comment "from #". Việc `magic` có được giữ nguyên hay không không có nguồn rõ → **[CHƯA RÕ] đo trên demo**.
- Lỗi kết quả không rõ (`GetLastError()` = 128 `ERR_TRADE_TIMEOUT`, 6 `ERR_NO_CONNECTION`, hoặc EA không trả lời): **không gửi lại** — quét `OrdersTotal()` rồi lịch sử theo `magic` + loại + volume + giá trong cửa sổ thời gian vừa gửi (cùng nguyên tắc file 06 của MT5).

## 4. Mã lỗi giao dịch của MT4 (bảng chính thức) — [DOC] <https://docs.mql4.com/constants/errorswarnings/errorcodes>

| Mã | Tên | Ý nghĩa gợi ý cho OF |
|---|---|---|
| 1 | ERR_NO_RESULT | `OrderModify` không đổi gì → coi là xong |
| 4 | ERR_SERVER_BUSY / 8 ERR_TOO_FREQUENT_REQUESTS / 141 ERR_TOO_MANY_REQUESTS | lùi (backoff) |
| 6 | ERR_NO_CONNECTION | dừng gửi, chờ nối lại, đối soát |
| 128 | ERR_TRADE_TIMEOUT | **không rõ trạng thái → không gửi lại, đối soát** |
| 129 | ERR_INVALID_PRICE | giá chưa chuẩn hoá/không còn trong luồng |
| 130 | ERR_INVALID_STOPS | SL/TP/giá lệnh chờ sai hoặc quá gần (hoặc `MODE_STOPLEVEL` động) |
| 131 | ERR_INVALID_TRADE_VOLUME | sai lot/step/min/max |
| 132 | ERR_MARKET_CLOSED / 133 ERR_TRADE_DISABLED | ngoài giờ/cấm symbol |
| 134 | ERR_NOT_ENOUGH_MONEY | thiếu ký quỹ |
| 135 ERR_PRICE_CHANGED, 136 ERR_OFF_QUOTES, 138 ERR_REQUOTE | thử lại có giới hạn với giá mới |
| 139 ERR_ORDER_LOCKED, 145 ERR_TRADE_MODIFY_DENIED (quá gần thị trường) | thử lại sau |
| 146 | ERR_TRADE_CONTEXT_BUSY | luồng giao dịch bị EA khác chiếm (xem §6) |
| 147 | ERR_TRADE_EXPIRATION_DENIED | broker cấm hết hạn lệnh chờ |
| 148 | ERR_TRADE_TOO_MANY_ORDERS | chạm giới hạn lệnh |
| **149** | ERR_TRADE_HEDGE_PROHIBITED | tài khoản không cho hedging → OF không chạy được |
| **150** | ERR_TRADE_PROHIBITED_BY_FIFO | vi phạm FIFO khi đóng |
| 4106 / 4108 / 4109 / 4112 | unknown symbol / invalid ticket / trade not allowed (*"Enable checkbox 'Allow live trading'"*) / *"Automated trading by Expert Advisors/Scripts disabled by trade server"* | lỗi cấu hình/quyền — dừng + báo |

## 5. Lịch sử và đối soát

- `OrdersHistoryTotal()` = *"number of closed orders in the account history loaded into the terminal. The history list size depends on the current settings of the 'Account history' tab of the terminal."* [DOC <https://docs.mql4.com/trading/ordershistorytotal>]. Cộng đồng: chỉ thấy các lệnh nằm trong khoảng thời gian đã chọn ở tab đó (nên đặt *All History*); có thể đặt trong `terminal.ini` (`HistoryPeriod`) [CĐ qua tìm kiếm]; danh sách **lẫn cả dòng số dư/tín dụng** nên phải lọc theo `OrderType()` (chỉ giữ 0–5) [CĐ].
- **Thông tin đóng lệnh** nằm ngay trên bản ghi lệnh: `OrderCloseTime/ClosePrice/Profit/Swap/Commission` [DOC danh sách hàm]. **[THIẾT KẾ]** đối soát khi khởi động: quét `MODE_TRADES` lấy lệnh còn sống theo `magic`; quét `MODE_HISTORY` theo `OrderCloseTime` > mốc đã lưu để biết lệnh đã đóng/xoá khi OF offline; cần đảm bảo tab *Account history* là *All History*.
- Số lượng/độ trễ của lịch sử và việc có thiếu lệnh ngay sau khi đóng: **[CHƯA RÕ]**, phải đo.

## 6. Một luồng giao dịch chung

*"IsTradeContextBusy: Returns true if a thread for trading is occupied by another Expert Advisor"* [DOC]; lỗi 146. Nghĩa là **mọi EA trong cùng terminal dùng chung một hàng đợi giao dịch**. Với OF: mỗi tài khoản một terminal riêng (đã có ở thiết kế "1 process/1 account") nên chỉ cần EA bộ-thực-thi của chính OF; đồng thời EA phải tự xử lý `146` bằng thử lại ngắn. `IsTradeAllowed()` kiểm quyền giao dịch **và** luồng giao dịch rảnh [DOC].

## 7. Thời gian

- `TimeCurrent()`: *"the last known server time, time of the last quote receipt for one of the symbols selected in the 'Market Watch'… The time value is formed on a trade server and does not depend on the time settings on your computer"*. `TimeGMT()`: *"Returns the GMT, which is calculated taking into account the DST switch by the local time on the computer where the client terminal is running"* — **dựa vào đồng hồ + múi giờ + DST của máy Windows**, không lấy từ server. `TimeGMTOffset() = TimeGMT() − TimeLocal()`; `TimeDaylightSavings()` [DOC <https://docs.mql4.com/dateandtime/timecurrent>, <…/timegmt>, <…/timegmtoffset>, <…/timedaylightsavings>].
- → Trong EA: `offset_server = TimeCurrent() − TimeGMT()` là phép đo khả dụng (cần đồng hồ máy đúng và múi giờ máy cấu hình đúng); `expiration` của lệnh chờ là `datetime` giờ **server**. **[CHƯA RÕ]** hành vi cuối tuần (TimeCurrent là giờ tick cuối, không phải "bây giờ" khi thị trường đóng) — đo trên demo.

## 8. Sự kiện

Không có `OnTradeTransaction` trong MQL4 (danh sách sự kiện EA ở trang chủ tham chiếu không có sự kiện giao dịch) [DOC <https://docs.mql4.com/>]. EA phải **quét** lệnh trong `OnTimer`/`OnTick` (khuyến nghị `EventSetMillisecondTimer` để không phụ thuộc tick — **[CHƯA RÕ]** có sẵn trong build MT4 hiện hành, kiểm trên demo) và so với ảnh chụp trước để sinh sự kiện ghi ra tệp.

## 9. Kiểm chứng cần làm trên demo MT4

1. Hedging có bật không (`149`), FIFO (`150`), `MODE_STOPLEVEL`, `MODE_FREEZELEVEL`, `MODE_LOTSTEP/MIN/MAX`, `MODE_TRADEALLOWED` của 11 symbol.
2. SL/TP đặt ngay trong `OrderSend` (lệnh thị trường và lệnh STOP) có được không trên tài khoản đã chọn.
3. Độ dài `comment` thực tế và phần server ghi đè; `magic` có giữ nguyên qua đóng một phần.
4. Lịch sử: *Account history* = *All History*; thời gian lệnh vừa đóng xuất hiện trong `MODE_HISTORY`.
5. `expiration` (giờ server) và `TimeCurrent() − TimeGMT()`.
