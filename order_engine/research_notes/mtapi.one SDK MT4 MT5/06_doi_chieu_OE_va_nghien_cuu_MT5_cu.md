# 06 — Đối chiếu với OE (cTrader) và với nghiên cứu MT5 cũ; rủi ro; thí nghiệm

Bối cảnh: OE (order_engine) đang chạy LIVE trên OE10 bằng cTrader Open API (`ctrader/`), ledger trên Redis :6380 (`L_OE_*`), 4 tài khoản, Windows Server 2022. Đã có nghiên cứu MT5/MT4 (`research_notes/MT5 Open API`, `MT4 Automation`) và mã `metatrader/` viết cho gói **`MetaTrader5` chính thức** (chưa từng chạy với terminal thật).
Mọi so sánh dưới đây là **[suy]** trừ khi ghi [nêu].

## 1. mtapi so với gói `MetaTrader5` chính thức (nghiên cứu cũ)

| Nút thắt của gói chính thức (`MT5 Open API/00 §2`) | mtapi |
|---|---|
| Cần **terminal MT5 Windows** chạy cùng máy, cùng phiên Windows; 1 tiến trình = 1 terminal | **Không cần terminal** [nêu]; nhiều `Client` (nhiều login) trong một tiến trình [suy — mỗi Client 1 kết nối; chưa thấy giới hạn trong tài liệu] |
| **Không có sự kiện đẩy** → listener phải polling lịch sử | **Có sự kiện đẩy**: `on_order_update`, `on_order_progress`, `on_quote` [nêu] |
| Không thread-safe | gọi được từ nhiều luồng, nhưng lệnh không tự tuần tự hoá [nêu] |
| Chỉ Windows | lõi .NET portable; **chỉ Linux được kiểm chứng** [nêu] |
| Cập nhật terminal không tắt được, lệch phiên bản gói gây `-5` | Không có terminal; thay vào đó là rủi ro **build giao thức server** (2.6.1) |
| Không có lịch phiên trong Python | Có `sessions()`, `is_trade_session()` [nêu] |
| Không có `clientOrderId` → magic + comment | MT5: **magic + comment** (giống); MT4: **chỉ comment** |
| Thời gian: epoch theo giờ server tuỳ broker | naive datetime giờ server + `server_utc_offset` [nêu] |
| Lot/quy đổi: `order_calc_profit` | `tick_value`, `order_profit`, `lots_for_risk` có bằng chứng [nêu] |
| Miễn phí (MIT) | **Trả phí theo login**, phụ thuộc dịch vụ license mỗi lần kết nối |

## 2. Ánh xạ khái niệm OE/cTrader → mtapi

| OE hôm nay (cTrader Open API) | mtapi MT5 | mtapi MT4 |
|---|---|---|
| Kết nối TCP+protobuf tới Spotware, OAuth access/refresh token (file lock refresh) | login + mật khẩu broker trực tiếp; **không OAuth**; cộng license key | như MT5 |
| Heartbeat do OE tự gửi (`connection.py`) | lõi tự ping (`ping_interval`) + phát hiện im lặng [nêu] | ping 4 s, im lặng 30 s [nêu] |
| Vòng retry/reconnect của OE | `auto_reconnect=True` trong lõi — **không được** chồng thêm vòng connect của OE (connect-storm, tốn license) [nêu] | `reconnect()` thủ công có sẵn |
| `ProtoOAExecutionEvent` | `on_order_update` (MarketOpen, OnStopLoss, OnTakeProfit, Expired, Rejected…) + `on_order_progress` (request id) | tương tự |
| `clientOrderId` / label (một chiều, posman) | `magic` (số) + `comment` | **chỉ `comment` ≤31 ASCII** |
| Lệnh STOP (combo) với SL/TP tuyệt đối + expiration | `place_order(kind="buy_stop", price, sl, tp, expiration=datetime)` [nêu] | `place_order(..., expiration=timedelta)` |
| Lệnh MARKET (ma_cross) | `buy/sell(sl=, tp=)` theo **giá tuyệt đối** — không có SL/TP tương đối như cTrader → tính từ quote trước khi gửi, hoặc `modify` sau khi khớp | như MT5; requote nếu instant-execution |
| Volume cTrader (đơn vị ×100) | lot (float, theo `lots_step` của symbol) | bội số 0,01 lot |
| Map symbolId FxPro | tên symbol, `find_symbol` xử lý hậu tố | như MT5 |
| Đối soát sau restart: `OrderDetails`, `DealListByPositionId` | `orders()` + `history(start, end)` (deals có `position_ticket`, `magic`) | `history()` (mỗi lần = 1 lượt license) |
| Floating P&L từ server `UnrealizedPnL` | tính phía client từ quote cache: `account(refresh=True)`, `Order.profit` (cần subscribe) | như MT5 |
| Partial close (scale-out nhiều leg) | `close(ticket, lots)` | `close(ticket, lots)` — phần còn lại **có thể đổi ticket** |
| Rate limit cTrader (req/s) | rate limit broker + **license/phút** cho connect | + mỗi history |
| Không phụ thuộc bên thứ ba ngoài broker/Spotware | **thêm phụ thuộc auth5/auth4.mtapi.one** | như MT5 |

Phần OE tái dùng nguyên vẹn (theo nghiên cứu cũ `MT5 Open API/10 §3`): adapter Redis tín hiệu (`L_CHANNEL_*`, `L_DE_*`), ledger `L_OE_*`, posman (luật exposure), Discord, log, cấu hình, Scheduled Task. Phần phải thay: **gateway/connection + listener** (đổi từ polling — như mã `metatrader/` đang viết — sang sự kiện), **sizing**, **khoá nhận diện lệnh**.

## 3. Rủi ro (xếp theo mức ảnh hưởng tới bot 24/7)

1. **Dịch vụ license là điểm chết đơn lẻ cho kết nối lại.** Phiên đang mở sống tiếp khi license hỏng [nêu], nhưng mọi lần rớt broker (OE10 từng thấy 2 sự cố Spotware/ngày) cần license để nối lại. Enterprise có tự host license [nêu] — giảm rủi ro này.
2. **Giao thức tự hiện thực bởi bên thứ ba**, không được MetaQuotes chứng thực (README: "not affiliated with, endorsed by or sponsored by MetaQuotes"). Rủi ro kỹ thuật (đổi build) và rủi ro điều khoản broker/MetaQuotes với client không chính thức — cần hỏi broker.
3. **Windows chưa kiểm chứng**; OE10 chưa có .NET và pythonnet → hoặc cài .NET 8+ & pythonnet lên OE10 (thay đổi hạ tầng LIVE — cần người dùng cho phép), hoặc dựng host Linux riêng.
4. **Sản phẩm non + lỗi đụng tiền gần đây** (file 05) → phải tự kiểm sizing/P&L với terminal trên đúng tài khoản.
5. **Lộ thông tin cho nhà cung cấp**: số login + nhịp kết nối (không lộ mật khẩu/lệnh theo tài liệu; không kiểm chứng được nội dung do cấm dịch ngược).
6. **Chi phí và giới hạn login**: 4 tài khoản OE10 > 3 login gói Solo.
7. **Rate limit license chưa biết con số** → watchdog + restart Scheduled Task có thể chạm `RateLimited`.
8. MT4: không magic, comment 31 ASCII, đổi ticket sau đóng một phần, history tốn license, offset DST.
9. **Khoá (lock-in) mã đóng**: không có mã nguồn lõi, giấy phép cấm dịch ngược, không bảo hành.

## 4. Thí nghiệm đề xuất (chỉ chạy khi người dùng cho phép; demo trước)

| # | Mục tiêu | Đạt khi |
|---|---|---|
| T0 | Xác nhận câu hỏi mở (file 00 §4): tổ chức, số login trial, rate limit, SLA, điều khoản broker | có câu trả lời bằng văn bản |
| T1 | Nơi chạy: thử `pmt5api` trên Windows (cài .NET 8 runtime + `pythonnet` vào venv riêng, **không** đụng Python của OE LIVE) hoặc host Linux | `python -m pmt5api` báo OK; `connect()` + `account()` chạy |
| T2 | License: đếm lượt/kết nối, đo thời gian connect, gây `RateLimited` có kiểm soát | biết con số rate limit; connect < N s |
| T3 | Đặt lệnh như OE: buy_stop/sell_stop với SL/TP + expiration, market với SL/TP, partial close, cancel trên các symbol của universe | `magic`/`comment` quay về đúng trong Order và Deal; sự kiện đúng loại |
| T4 | Độ bền: rút mạng giữa lúc đặt lệnh → `RequestTimeout`; đối soát bằng `orders()` | không lệnh trùng, không mất lệnh |
| T5 | License sập: chặn `auth5.mtapi.one` (hosts/firewall) khi đang kết nối, rồi cắt broker | phiên mở sống; nối lại báo `TokenServiceError` và hồi phục khi mở chặn |
| T6 | Chạy liền 24–72 h, nhiều login trong một tiến trình | RAM/luồng phẳng, `events_dropped`=0, số lượt license trong ngưỡng |
| T7 | Sizing/P&L: so `tick_value`, `order_profit`, `account()` với terminal MT5 thật cùng tài khoản | sai lệch ≤ ngưỡng đặt trước |

Go/no-go [suy]: T1+T3+T4+T5 đạt → đáng làm "OE-mtapi" thử trên demo; T5 trượt hoặc nhà cung cấp không có SLA → chỉ dùng nếu có gói Enterprise tự host license.
