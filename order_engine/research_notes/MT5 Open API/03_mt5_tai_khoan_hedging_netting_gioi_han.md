# 03 — MT5: tài khoản netting/hedging, giới hạn, và tài khoản/broker ứng viên để thử

> Ngày nghiên cứu: 2026-10-02. **Chưa code.** Nhãn như file 02: **[DOC]** chính thức (metatrader5.com help/release notes; FTMO), **[GÓI]** đo/đọc trên `MetaTrader5 5.0.6231`, **[CĐ]**, **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**.

## 1. Vì sao hedging là điều kiện CỨNG của OF

OF hiện tại (cTrader) yêu cầu tài khoản `HEDGED` (đã kiểm cho cả 8 tài khoản OF10+OF11) vì: cùng một symbol có thể có nhiều vị thế đồng thời — khác timeframe (US30/H1 và US30/H2), cùng chiều, và (thiết kế OF12) nhiều "leg" chốt lời cho cùng một tín hiệu. MT5 có hai cách kế toán vị thế và **chọn ở cấp tài khoản** (*"A position accounting system is set at an account level"* — [DOC] <https://www.metatrader5.com/en/releasenotes/terminal/1325>):

- **Netting** — *"you can have only one common position for a symbol at the same time"*; deal cùng chiều làm tăng volume vị thế, deal ngược chiều giảm/đóng/đảo vị thế. [DOC] <https://www.metatrader5.com/en/terminal/help/trading/general_concept>.
- **Hedging** — *"you can have multiple open positions of one and the same symbol, including opposite positions. If you have an open position for a symbol, and execute a new deal (or a pending order triggers), a new position is additionally opened. Your current position does not change."* [DOC cùng trang].

**Trên netting, thiết kế của OF không chạy được** — bằng chứng chính thức (quy tắc kế thừa SL/TP ở netting): *"When a position volume is increased or the position is reversed, Take Profit and Stop Loss are placed according to its latest order… stop levels in each subsequent order of the same position replace previous ones."* [DOC general_concept]. Tức là một tín hiệu H2 cùng chiều sẽ **ghi đè SL/TP** của vị thế H1 trên cùng symbol, và không có cách nào đóng riêng từng timeframe/leg.

## 2. Nhận biết loại tài khoản lúc chạy

- `account_info().margin_mode`: `ACCOUNT_MARGIN_MODE_RETAIL_NETTING = 0`, `ACCOUNT_MARGIN_MODE_EXCHANGE = 1`, `ACCOUNT_MARGIN_MODE_RETAIL_HEDGING = 2` [GÓI, đo ngày 2026-10-02]. **Chỉ chấp nhận `== 2`**; 0 hoặc 1 → OF không khởi động (tương đương kiểm `HEDGED` ở OF-cTrader).
- Phòng thủ thêm: `retcode 10046 TRADE_RETCODE_HEDGE_PROHIBITED` — bảng chính thức có mã này (file 01 §8): nếu gặp ở lúc chạy nghĩa là tài khoản/ symbol không cho giữ vị thế đối lập (**[CHƯA RÕ]** mức độ gặp thực tế).
- Trường khác của `AccountInfo` cần đọc lúc khởi động [GÓI]: `login`, `server`, `company`, `currency`, `currency_digits`, `leverage`, `trade_mode` (`DEMO=0`, `CONTEST=1`, `REAL=2`), `trade_allowed` (tài khoản được giao dịch), `trade_expert` (EA/robot được phép giao dịch trên tài khoản — cờ này tắt thì mọi tự động hoá bị cấm), `limit_orders` (số lệnh chờ tối đa), `fifo_close` (buộc đóng theo FIFO), `margin_so_mode`/`margin_so_call`/`margin_so_so` (ngưỡng cảnh báo/stop-out), `balance`, `equity`, `margin`, `margin_free`, `margin_level`.

## 3. Hệ quả của hedging đối với OF (ánh xạ khái niệm từ cTrader)

| Khái niệm cTrader (OF hiện tại) | Khái niệm MT5 hedging | Ghi chú |
|---|---|---|
| `positionId` | `position.ticket` = `position.identifier` | `identifier` (POSITION_IDENTIFIER) là số **không đổi suốt vòng đời** và bằng ticket của lệnh mở ra vị thế; `ticket` thường trùng nhưng *"except when the ticket is changed as a result of service operations on the server, for example, when charging swaps with position re-opening"* — [DOC qua tìm kiếm, trích tài liệu] <https://www.mql5.com/en/forum/464502>. → **Dùng `identifier`, không dùng `ticket`, làm khoá lâu dài** [THIẾT KẾ]. |
| `orderId` của lệnh STOP | `order.ticket` của lệnh chờ | khi lệnh chờ kích hoạt, deal vào (`DEAL_ENTRY_IN`) mang `order` = ticket lệnh chờ và `position_id` = định danh vị thế mới |
| `dealId` | `deal.ticket` | mỗi deal mang cả ticket lệnh (`order`) và `position_id` — *"Each deal receives a ticket of an order, by which it was concluded… each of the deals feature the position's ticket"* [DOC general_concept] |
| `label` (`combo_<TF>_L<n>`) | `magic` + `comment` | file 06 §7; `magic` gắn vào lệnh, vị thế và deal |
| Đóng vị thế | `TRADE_ACTION_DEAL` ngược chiều + `position=<ticket>` | hedging: phải chỉ rõ vị thế; *"To close a position in the hedging system, explicitly select the Close Position"* [DOC] |
| Đảo vị thế | **Không tồn tại** | *"A position cannot be reversed in the hedging system. In this case, the current position is closed and a new one with the remaining volume is opened."* [DOC] |
| Đóng hai vị thế đối lập | `TRADE_ACTION_CLOSE_BY` (`position` + `position_by`) | chỉ ở hedging; ít liên quan OF |

Kế thừa SL/TP ở hedging [DOC general_concept]: đóng một phần không đổi SL/TP; đóng hết thì SL/TP bị xoá cùng vị thế. Vị thế mới sinh từ lệnh chờ mang SL/TP của lệnh chờ đó (file 06 §1). Ký quỹ ở hedging: các lệnh/vị thế cùng chiều được **cộng volume và lấy giá mở trung bình có trọng số**; cặp đối lập được coi là "hedged" và tính theo **một trong hai cách do broker chọn** (cơ bản: phần không bù + phần bù theo "Hedged margin"; hoặc "tính theo chân lớn hơn") [DOC] <https://www.metatrader5.com/en/terminal/help/trading_advanced/margin_forex> (mục *Calculation in the hedging system*) → **mức ký quỹ khi OF giữ cả BUY và SELL cùng symbol (khác timeframe) phụ thuộc cấu hình hedged-margin của broker**; `SymbolInfo.margin_hedged`/`margin_hedged_use_leg` đọc được [GÓI] — nhưng cách chắc chắn là gọi `order_calc_margin`/`order_check` (file 05).

## 4. Các quy tắc có thể chặn thao tác

- **FIFO**: `account_info().fifo_close = true` nghĩa là buộc đóng theo thứ tự vào trước ra trước → `retcode 10045 FIFO_CLOSE` khi đóng sai thứ tự. FTMO cho biết khi chuyển sang hedging *"execution will no longer be limited by the FIFO (First-In, First-Out) rule"* [DOC] <https://ftmo.oanda.com/blog/trading-updates/trading-update-jan-28-2026/>. **[THIẾT KẾ]** kiểm `fifo_close` lúc khởi động; nếu true thì phải xử lý riêng (hoặc từ chối).
- **Giới hạn số lệnh chờ**: `account_info().limit_orders`; `retcode 10033 LIMIT_ORDERS`; broker có thể giới hạn tổng lệnh+vị thế (`10040 LIMIT_POSITIONS`). **Giới hạn volume theo symbol/chiều**: `SymbolInfo.volume_limit` — *"maximum allowable total volume of an open position and pending orders at the same symbol and in the same direction"* [DOC] <https://www.metatrader5.com/en/terminal/help/trading/market_watch> → `10034 LIMIT_VOLUME`. Quan trọng với OF vì lệnh chờ (chưa khớp) **cũng tính vào** giới hạn này.
- **Prop firm (FTMO) — nếu chọn**: *"Platform servers have 200 orders at a time and 2000 max positions per day limitation, just as the limited acceptance of the server messages (orders and order modifications such as updates of TP/SL and updates of limit orders)"*; *"If your EA causes hyperactivity to a platform server, we might alert you…"*; EA/thuật toán được phép nếu giao dịch "hợp lệ" [DOC] <https://ftmo.com/en/faq/which-instruments-can-i-trade-and-what-strategies-am-i-allowed-to-use/>. Giờ nền tảng MetaTrader của FTMO là **GMT+2** [DOC blog FTMO]. FTMO chuyển tài khoản mới (mua sau 2026-01-30 01:00) sang Hedging và chuyển tài khoản cũ vào 2026-02-13 23:00 [DOC cùng blog; trang không nêu rõ nền tảng nào bị ảnh hưởng → **[CHƯA RÕ] riêng cho MT5; kiểm bằng `margin_mode` trên tài khoản thật**]. Với 44 cặp × nhiều leg, mức 200 lệnh cùng lúc sẽ là ràng buộc thật — cần thiết kế số lệnh chờ tối đa (OF10 acc4 FULL hiện có tới 44 cặp).

## 5. Tài khoản/broker ứng viên để THỬ (người dùng cần chọn — chưa quyết định)

Mục tiêu thử khác nhau nên có thể dùng hai tầng:

1. **Tầng "cơ chế" — máy chủ demo của MetaQuotes (`MetaQuotes-Demo`)**: mọi terminal đều mở được demo mà không cần broker; từ build 1281/1325 khi mở demo có thể **chọn khả năng hedging** (*"Simply specify basic data and select trading parameters: account type, deposit, leverage, and hedging ability."* [DOC] <https://www.metatrader5.com/en/releasenotes/terminal/1325>; cộng đồng nêu cần kết nối `MetaQuotes-Demo` để chọn hedging [CĐ] <https://www.metatrader5.com/en/news/709.md>). Phù hợp để thử *cơ chế* (retcode, hết hạn, magic, comment, order_check). **Hạn chế: bộ symbol và đặc tả (tick value, tên chỉ số/vàng, lịch phiên) KHÔNG giống broker thật** → không đủ để chốt công thức lot/quy đổi.
2. **Tầng "broker thật (demo)"**: 
   - **FxPro** — cùng broker với OF10; FxPro có tài khoản MT5 với lựa chọn *Hedging/Netting* [CĐ qua kết quả tìm kiếm — tiêu đề "FxPro Launches New MT5 Account Types", <https://FXPro.com/press-releases/fxpro-launches-new-mt5-account-types>; tôi chưa đọc được nội dung đầy đủ trang này (kết nối bị đóng) → **[CHƯA RÕ] chi tiết**]. Ưu điểm: so sánh trực tiếp với kết quả cTrader cùng broker (giá, spread, tên symbol).
   - **FTMO (demo/free trial)** — có MT5 và MT4, cho phép EA, hedging như trên; hạn chế quy tắc prop (200 lệnh/2000 vị thế, hyperactivity) và tài khoản demo free trial có thời hạn [CHƯA RÕ].
3. **Việc cần người dùng quyết định**: broker nào, loại tài khoản (hedging bắt buộc), có OTP không (file 02 §6), và server/tên symbol. **Không cài MT5 hay mở tài khoản ở máy production khi chưa được đồng ý.**

## 6. Việc phải kiểm chứng trên tài khoản demo (đưa vào file 10)

1. `margin_mode` thực tế của tài khoản đã chọn (== 2) và `fifo_close`, `limit_orders`, `trade_expert`, `trade_allowed`, `leverage`, `currency`.
2. Đặt 2 lệnh STOP cùng symbol, cùng chiều, khác `magic`: khi kích hoạt có thành 2 vị thế độc lập với SL/TP riêng không (hedging đúng nghĩa).
3. `identifier` vs `ticket` của vị thế sau qua đêm/swap (broker có "re-open" vị thế khi tính swap không).
4. Giới hạn lệnh chờ thực tế (thử đặt nhiều lệnh chờ tới khi gặp 10033) và `volume_limit` của từng symbol.
5. Hành vi ký quỹ khi giữ BUY và SELL cùng symbol (so `order_calc_margin`/`order_check` với `margin` thực thu).
