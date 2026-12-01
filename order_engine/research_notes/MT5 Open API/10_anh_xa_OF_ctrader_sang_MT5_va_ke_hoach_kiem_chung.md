# 10 — Bài toán triển khai OF-MT5: ánh xạ từ OF-cTrader, rủi ro, kế hoạch kiểm chứng, câu hỏi mở, go/no-go

> Ngày: 2026-10-02. **Chưa code.** File này gom các file 01–09 thành *bài toán triển khai hoàn chỉnh*. Ký hiệu `M5-xx` = file cùng thư mục; `M4-xx` = thư mục `..\MT4 Automation\`. Mọi khẳng định về hành vi nền tảng đều có nhãn và nguồn ở file con; ở đây chỉ trỏ lại. **[OF]** = đã đọc từ code OF-cTrader hiện tại (2026-10-02).

## 1. Bài toán (không đổi so với OF-cTrader)

Đầu vào: tín hiệu OG qua Redis DB1 @`10.11.12.8` — Pub/Sub `og:events:signals` (JSON `{symbol, timeframe, strategy, stamp}`) → `HGETALL <prefix>_<symbol>_<tf>_COMBO:<stamp>` với các trường `tradeSide`, `orderType=STOP`, `stopPrice`, `atr`, `ksl/ktp`, `expirationTimestamp` (epoch giây), `valid_from`, `clientOrderId`, `comment`. Đầu ra: lệnh STOP có SL/TP tuyệt đối, hết hạn đúng `expirationTimestamp`, khối lượng theo `risk%`, không đặt trùng, đối soát được sau khi khởi động lại, báo Discord. **Mô hình rủi ro, chống trùng, Discord, SQLite, Redis không đổi; chỉ thay "đầu thực thi" từ cTrader Open API sang MT5.**

## 2. Kiến trúc đề xuất (phương án A — M5-09)

```
Redis DB1 (10.11.12.8) ──Pub/Sub──► OF-MT5 (1 process / 1 tài khoản) ──IPC cục bộ──► terminal64.exe (portable, 1 thư mục/1 tài khoản) ──► broker MT5
                                       │  SQLite state, log key=value, Discord
                                       └─ cùng một máy Windows, cùng một phiên đăng nhập (M5-02)
```
- Host: máy Windows riêng, **trong cùng mạng với Redis** (M5-09 §3), phiên đăng nhập tự động (M5-02 §5). Không dùng VPS MetaQuotes (không chạy được Python, M5-02 §7).
- Số process = số tài khoản (như `OF-OrderFollower-acc1..4`); mỗi tài khoản một terminal ở thư mục riêng.
- Ghép phiên bản: ghim gói `MetaTrader5` và kiểm lúc khởi động (M5-02 §4).

## 3. Ánh xạ module-by-module (OF-cTrader → OF-MT5)

| Module OF hiện tại [OF] | Việc đang làm | Trên MT5 | Mức thay đổi | Tham chiếu |
|---|---|---|---|---|
| `strategies/combo/adapter.py` | Pub/Sub → lọc strategy/instrument → `HGETALL` → parse → `_handle_signal` (dedupe sớm, `unavailable_reason`, exposure, sizing, đặt lệnh) | **Giữ nguyên** luồng; đổi enum `ProtoOATradeSide` thành chuỗi/int trung tính; thay `unavailable_reason` bằng kiểm `trade_mode` + (tuổi tick/`10018`) | nhỏ | M5-04 §8 |
| `engine/connection.py` (TCP+Protobuf, heartbeat, token OAuth, `wait_for`, cắt phiên) | kết nối, xác thực, refresh token, heartbeat | **Thay bằng `gateway` MT5**: `initialize/shutdown`, **khoá toàn tiến trình** + deadline cho mọi lời gọi, kiểm `terminal_info`/`account_info`, phát hiện `connected=False`, thoát mã≠0 khi SDK treo; **bỏ hẳn** chuỗi token/refresh/heartbeat | **lớn (viết mới)** | M5-01, 02, 08 |
| `engine/converter.py` (`SymbolConverter`) | nạp symbol, `round_price`, `units_to_volume`, `unavailable_reason`, chuỗi quy đổi tiền tệ | **Bản chụp đặc tả symbol** (digits, point, tick size/value, contract, volume min/max/step/limit, stops/freeze level, trade_mode/exemode, filling/order/expiration/gtc mode, calc mode, currency_*) + kiểm điều kiện bắt buộc; làm tròn giá theo **tick size**; lot floor/skip<min/cap>max (quy tắc cũ); **bỏ** chuỗi quy đổi (dùng `order_calc_profit`) | trung bình | M5-04, 05 |
| `engine/sizing.py` | `risk%×balance / (SL_pips × pip_value)` | `lots = risk_amount / loss_per_lot`, `loss_per_lot = max(A: order_calc_profit, B: tick value)` + kiểm lệch; kiểm `volume_limit`, margin (`order_check`) | trung bình | M5-05 |
| `engine/exposure.py` (+ `posman.py` ở OF12) | sổ vị thế/lệnh chờ theo (symbol, timeframe), seed từ reconcile | Dựng từ `positions_get()`+`orders_get()` lọc `magic`; khoá `position.identifier`; timeframe lấy từ `magic`/`comment` | trung bình | M5-03 §3, M5-06 §7 |
| `engine/orders.py` (`place_stop_order`, `close_all`, `cancel_order`, `close_position`) | dựng `ProtoOANewOrderReq`, gửi, chờ phản hồi khớp `clientMsgId`, ghi `mark_sending/accepted/rejected` | dựng dict `TRADE_ACTION_PENDING` (BUY_STOP/SELL_STOP, sl/tp, `ORDER_TIME_SPECIFIED`+`expiration`, `RETURN`, magic, comment), **`order_check` trước**, `order_send(**req)`, phân loại `retcode` (M5-06 §5), kết quả không rõ → đối soát, không gửi lại; `close_all` lọc theo `magic` | lớn (viết mới phần gửi) | M5-06 |
| `engine/listener.py` (`ExecutionEvent` đẩy) | cập nhật trạng thái khi filled/dropped/closed, tính net profit | **Listener polling**: mốc `deal.ticket` + ảnh chụp `orders_get/positions_get`, tra `history_orders_get/history_deals_get`; net = `profit+commission+swap+fee` | lớn (viết mới) | M5-07 |
| `engine/state.py` (SQLite `OrderRecord`: `client_order_id`, `order_id`, `position_id`, trạng thái) | chống trùng + trạng thái | **Giữ gần nguyên** (`order_id`→ticket lệnh chờ, `position_id`→`identifier`); giữ nguyên tắc ghi `sending` **trước** khi gửi | nhỏ | M5-06 §7 |
| `main.py` (`--check`, `--close-all`, `_reconcile`, `_resolve_pending`, `_recover_from_order_history`, vòng lặp, snapshot Discord) | khởi động, đối soát, snapshot | Giữ khung; thay các lời gọi cTrader bằng gateway MT5; snapshot dùng `positions_get().profit` thay RPC lãi/lỗ chưa thực hiện | trung bình | M5-07 §5 |
| `engine/discord.py`, `engine/log.py`, `configuration.py` | báo/ghi log/cấu hình | **Giữ**; cấu hình thêm khối `mt5` (đường dẫn terminal, login/server qua biến môi trường, bảng ánh xạ symbol OG→MT5, nền `magic`), bỏ khối `ctrader` | nhỏ | M5-02 §3 |
| Scheduled Task `OF-OrderFollower-accN` (RestartCount 999, PT1M, quy tắc exit-code) | giữ process sống | Giữ; **thêm** khởi động terminal đúng thư mục + đúng phiên (Task "At log on") | nhỏ–trung bình | M5-02 §5 |

Ước lượng phạm vi mã **mới** (không phải cam kết): ~6–8 tệp theo đúng tinh thần "gọn, nhóm theo khái niệm giao dịch" của dự án: `gateway` (IPC+khoá+sức khoẻ), `symbols` (bản chụp đặc tả, làm tròn, sizing), `orders` (gửi/hủy/đóng), `listener` (polling/đối soát), và sửa `state/main/configuration/adapter`. Không đề xuất mô hình 30+ tệp (đã bị từ chối trước đó).

## 4. Luồng một tín hiệu STOP trên MT5 (các nhánh lỗi gắn với bằng chứng)

1. Nhận trigger → lọc `strategy`/instrument → `HGETALL` (không đổi).
2. `state.has_sent(clientOrderId)`? → bỏ (không đổi).
3. Kiểm symbol: có trong bản chụp, `trade_mode==FULL`, `order_gtc_mode==0`, `expiration_mode` có bit SPECIFIED(4), `order_mode` có bit STOP(4) (M5-04) → sai thì bỏ + báo.
4. Lấy `symbol_info_tick`: tuổi tick; đo khoảng cách `stopPrice` với Ask/Bid; **chính sách "stop bị vượt/quá gần stops_level"** (M5-06 §3 — *quyết định thiết kế còn mở*).
5. Exposure: như OF-cTrader nhưng nguồn là `positions_get/orders_get` theo `magic`.
6. Sizing: `loss_per_lot` (A,B) → `lots`; skip<min / cap>max; kiểm `volume_limit`, `order_check` (margin) (M5-05).
7. Chuẩn hoá giá theo tick size (stop, SL, TP); dựng `expiration` **tương đối theo trục thời gian của tick** (M5-07 §6.2) — *cần E4 xác nhận*.
8. Ghi `state.mark_sending` **trước** → `order_check` (retcode, margin) → `order_send(**request)` dưới khoá + deadline.
9. Kết quả: `10008/10009` → `mark_accepted(order ticket)` + Discord; lỗi tham số/logic → `mark_rejected` + log đủ request; **kết quả không rõ → không gửi lại, đối soát** (M5-06 §5, §7); `10027/10046` → dừng + báo khẩn.
10. Listener polling thấy lệnh chờ khớp/hết hạn/bị huỷ/từ chối → cập nhật state, exposure, Discord (M5-07 §3).
11. Khởi động lại: đối soát từ `positions_get/orders_get` + lịch sử từ mốc đã lưu (M5-07 §5).

## 5. Sổ rủi ro (rủi ro → mức → bằng chứng → xử lý → trạng thái)

| # | Rủi ro | Mức | Bằng chứng | Xử lý đề xuất | Trạng thái |
|---|---|---|---|---|---|
| R1 | Tài khoản netting/không hedging làm hỏng multi-timeframe/multi-leg | Cao | M5-03 §1 [DOC] | kiểm `margin_mode==2` lúc khởi động, từ chối chạy | Biết rõ |
| R2 | AutoTrading/tuỳ chọn Python API tắt → `10027`/`-8` | Cao | M5-02 §2 [DOC+GÓI] | kiểm `terminal_info`, báo khẩn | Biết rõ; mặc định **chưa rõ** (E1) |
| R3 | Lệch phiên bản gói↔terminal (`-5`); không tắt được auto-update | Cao | M5-02 §4 [DOC+GÓI] | ghim gói, cửa sổ bảo trì, báo khi `-5` | Biết rõ; mức độ xảy ra **chưa rõ** (E7) |
| R4 | Sai phiên Windows (Session 0 vs tương tác) → `-10003` | Cao | M5-02 §5 [CĐ+GÓI] | auto-logon + Task "At log on" cho cả hai | **Cần E8** |
| R5 | Sai trục thời gian của `expiration`/lịch sử (server vs UTC) | **Rất cao** | M5-07 §6 [CĐ mâu thuẫn tài liệu] | `expiration` tương đối theo tick; đo offset | **Chặn code — E4** |
| R6 | `10030 INVALID_FILL` (nhầm hằng filling) | Cao | M5-06 §6 [DOC+CĐ] | dò bằng `order_check` mỗi symbol, đường lùi 1 lần | **Cần E3** |
| R7 | Symbol `order_gtc_mode` DAILY → SL/TP bị xoá cuối ngày | **Rất cao** | M5-04 §6 [DOC] | từ chối symbol khác GTC | **Cần E2** (giá trị thực từng symbol) |
| R8 | STOP bị giá vượt/trong kênh stops_level (`10015/10016`) | Cao | M5-06 §3 [DOC+CĐ] | chính sách rõ ràng + tiền kiểm | **Cần E3**; chính sách chờ quyết định |
| R9 | `comment`/`magic` bị đổi/cắt → đối soát sai | Cao | M5-06 §7 [DOC+GÓI] | định danh ở đầu comment + SQLite + `magic` | **Cần E4** (đọc lại) |
| R10 | SDK treo / IPC timeout / không thread-safe | Cao | M5-08 §1–2 [CĐ] | khoá toàn tiến trình, deadline, thoát mã≠0 | **Cần E7** |
| R11 | Lịch sử trễ/thiếu → bỏ sót đóng lệnh | Cao | M5-07 §4 [CĐ] | trạng thái `CLOSING_UNCONFIRMED` + thử lại | **Cần E6** |
| R12 | Giới hạn tốc độ/“hyperactivity” khi nhiều tín hiệu cùng giờ | Trung bình | M5-08 §5 [CĐ+DOC FTMO] | hàng đợi có nhịp | **Cần E9** |
| R13 | Sizing sai do tick value/quy đổi (rủi ro thực ≠ dự kiến) | Cao | M5-05 §4 [CĐ] | A/B/C, ngưỡng lệch, đo sai lệch sau SL | **Cần E2/E5** |
| R14 | Ánh xạ symbol sai/thiếu | Trung bình | M5-04 §1 | bảng khai tường minh + kiểm khởi động | Biết rõ |
| R15 | Lệnh bị từ chối vì thị trường đóng (không có lịch phiên) | Trung bình | M5-04 §8 | xử lý `10018/10017`, đo tần suất | **Cần E3/E4** |
| R16 | Tài khoản OTP/2FA, chứng chỉ | Cao | M5-02 §6 [DOC] | chọn tài khoản không OTP bắt buộc | Biết rõ (phụ thuộc tài khoản) |
| R17 | Terminal tự cập nhật/khởi động lại giữa lúc đang giao dịch | Trung bình | M5-02 §4 [DOC] | giám sát + đối soát sau khởi động | Biết rõ |
| R18 | Host không với tới Redis `10.11.12.8` | Cao | M5-09 §3 | chọn host cùng mạng | **Cần người dùng xác nhận** |
| R19 | Mất tín hiệu khi OF/terminal chết (Pub/Sub) | Trung bình | memory `of_redis_signal_mechanism` | **chấp nhận** như OF-cTrader | Đã chấp nhận |
| R20 | Terminal phình RAM theo thời gian | Thấp–TB | M5-08 §4 [CĐ] | Market Watch tối thiểu, đo, restart định kỳ | **Cần E7** |
| R21 | Broker khác (spread/giá/trượt giá) cho kết quả khác cTrader | — | — | không phải lỗi build; so sánh có kiểm soát | Biết rõ |

## 6. Kế hoạch kiểm chứng trên demo (CHƯA thực hiện — cần sự đồng ý của người dùng)

Điều kiện chung: **một máy Windows không phải production** (hoặc VM OF12 nếu người dùng cho phép), terminal cài **portable** vào thư mục riêng, **tài khoản demo hedging**; các tập lệnh thăm dò chỉ là **mã dùng một lần**, không phải mã OF; E1–E3 chỉ **đọc / `order_check`** (không đặt lệnh), từ E4 mới có lệnh thật (khối lượng tối thiểu, xa giá).

| ID | Mục tiêu | Việc làm | Tiêu chí đạt | Mở khoá quyết định |
|---|---|---|---|---|
| **E0** | Quy tắc tham số lớp Python | *(đã làm, offline, 2026-10-02)* — kết quả ở M5-06 §2 | — | thiết kế request builder; test offline bằng chính gói |
| **E1** | Cài đặt + kết nối đầu tiên | cài terminal portable, mở demo hedging, đặt tuỳ chọn, `initialize()`, đọc `terminal_info`, `account_info`, `version()` | `margin_mode==2`; `trade_allowed`, `tradeapi_disabled` đúng; ghi build/gói | R1, R2, R3; mặc định các công tắc |
| **E2** | Bảng đặc tả 11 symbol + so sánh A/B/C | `symbol_select`, `symbol_info`, `order_calc_profit` (BUY/SELL), tick value lãi/lỗ | có đủ 11 symbol, `order_gtc_mode==0`, `expiration_mode` có SPECIFIED, `order_mode` có STOP; độ lệch A↔B nằm trong ngưỡng | R7, R13, R14 |
| **E3** | Ma trận `order_check` | với mỗi symbol: BUY_STOP/SELL_STOP đúng/sai phía/gần giá; giá không bội tick; FOK/IOC/RETURN; hết hạn; ngoài giờ | ghi bảng `retcode` thật | R6, R8, R15; chính sách "stop bị vượt"; chọn filling |
| **E4** | Đặt/huỷ lệnh chờ thật, đọc lại | đặt lệnh chờ xa giá với `magic` lớn (kể cả >2^32), nhiều dạng `comment`, `expiration` ở hai trục thời gian; `orders_get`; huỷ; `history_orders_get` | đọc lại đúng `magic`; xác định trục `expiration`; xác định phần comment bị sửa | **R5, R9**; công thức `expiration`; mã hoá `magic` |
| **E5** | Kích hoạt lệnh, SL/TP, deal | lệnh chờ gần giá cho khớp; SL/TP thật chạm (lot tối thiểu); đọc `identifier`, deal IN/OUT, `reason`, `profit/commission/swap` | position mang SL/TP của lệnh chờ; deal đủ trường | listener, net profit, R13 (tổn thất thực vs dự kiến) |
| **E6** | Polling và đối soát | kill/khởi động lại Python và terminal giữa chừng; đóng lệnh khi offline; đo độ trễ lịch sử | khôi phục đúng; độ trễ lịch sử có giới hạn | R11; thiết kế `CLOSING_UNCONFIRMED` |
| **E7** | Lỗi và tuổi thọ | kill terminal khi gọi, cắt mạng, gọi SDK đồng thời, chạy 24–72 giờ đo RAM, một lần cập nhật build | hồi phục theo chính sách; không rò RAM bất thường | R3, R10, R17, R20 |
| **E8** | Phiên Windows | auto-logon + Task "At log on", reboot không người, RDP disconnect vs sign out, chính sách phiên | OF + terminal tự lên sau reboot, cùng phiên | R4 |
| **E9** | Nhịp gửi lệnh | loạt `order_send` có nhịp (demo, lệnh chờ xa giá) | độ trễ mỗi lệnh; ngưỡng trước `10024` | R12 |
| **E10** | (Có điều kiện) EA mỏng | chỉ khi E4–E6 không đạt: EA xuất offset giờ/lịch phiên/sự kiện | — | quyết định chuyển phương án C |

## 7. Câu hỏi mở cho người dùng (cần quyết định trước khi vào giai đoạn thử nghiệm)

1. **Broker/tài khoản thử**: FxPro (cùng broker OF10), FTMO demo, hay MetaQuotes-Demo (cơ chế)? Có MT5 hedging không? Có OTP bắt buộc không? (M5-03 §5)
2. **Host Windows**: máy cục bộ OF10, VM `10.11.12.12`, hay máy mới? Có với tới `10.11.12.8:6379`? (và có cho phép cài MT5 lên đó để thử không)
3. **MT4**: có bắt buộc không (broker chỉ có MT4)? Nếu không, bỏ MT4 khỏi lộ trình. (M4-05)
4. **Chính sách "stop đã bị giá vượt"**: bỏ qua / vào market nếu trượt ≤ ngưỡng / đặt lại ở mức hợp lệ gần nhất? (M5-06 §3) — và **hành vi tương ứng của OF-cTrader hiện tại cần được đối chiếu** (code hiện không có xử lý riêng; log OF10 không có `TRADING_BAD_STOPS`).
5. **Phạm vi bản thử**: chỉ combo (STOP) hay cả ma_cross (MARKET)? Một tài khoản hay nhiều? Một chiến lược mỗi instance (câu hỏi đang hoãn ở memory `of_open_decisions`).
6. **Nguồn kSL/kTP**: giữ như OF-cTrader (cấu hình/OG) — câu hỏi đã hoãn sẵn.

## 8. Điều kiện Go/No-Go để bắt đầu viết code OF-MT5

**Cập nhật 2026-10-03:** người dùng đã cho phép viết MÃ OF-MT5 (từ 2026-10-02, "việc tài khoản và trade bàn sau") — mã + test offline đã xong ở `..\..\metatrader\`; không có gì được chạy với terminal/Redis thật. Phần dưới giữ nguyên làm điều kiện cho việc **CHẠY thật**.
**Kết luận (theo bản gốc 2026-10-02): NO-GO cho viết mã OF-MT5 [đã được người dùng nới cho riêng phần MÃ]; GO cho giai đoạn thử nghiệm cơ chế (E1–E5) nếu người dùng đồng ý máy + tài khoản.**
Lý do: nghiên cứu đã mô tả đầy đủ bài toán, kiến trúc, ánh xạ module và rủi ro; nhưng **các điểm sau ảnh hưởng thẳng tới "hợp đồng" của hàm đặt lệnh và chỉ đo được trên terminal thật** — phải xong trước khi code:
- [ ] E1: `margin_mode`, hai công tắc AutoTrading/Python API, build/gói.
- [ ] E2: `order_gtc_mode`, `expiration_mode`, `order_mode` của 11 symbol; độ lệch A/B/C.
- [ ] E3: `retcode` thật cho STOP sai phía/gần giá/không bội tick; kiểu filling hợp lệ.
- [ ] E4: trục thời gian của `expiration`; đọc lại `magic` (64-bit) và `comment`.
- [ ] E5: SL/TP kế thừa từ lệnh chờ; deal/`reason`/phí; tổn thất thực vs dự kiến.
- [ ] Người dùng chốt: broker/tài khoản, host, chính sách "stop bị vượt", phạm vi bản thử.
Sau đó mới khoá thiết kế và code; E6–E9 chạy song song với phát triển (kiểm thử tích hợp) chứ không chặn bước viết mã nền.
