# 13 — Kết quả T6 và tổng kết: rủi ro nào đã được kiểm chứng (2026-10-13)

> **ĐÍNH CHÍNH 2026-10-15 — đọc `16_THAY_LOP_NOI_BANG_GATEWAY_MTAPI_2026_10_15.md` mục 2.** Các số đo về `Deal.price`/`Deal.open_price` ở file này đúng với lõi ≤ 3.1.0, nhưng nhà cung cấp xác nhận đó là **lỗi đảo hai trường** (đã sửa ở lõi 3.1.1, 2026-10-13); trên lõi 3.1.2 `Deal.price` là giá khớp của chính deal và `Deal.open_price` là giá mở của vị thế. Chỗ nào ở dưới viết "không đảo"/"đã audit lại, không nhầm" là diễn giải quá tay. Lịch sử bên dưới giữ nguyên.

## 1. T6 — 4 kết nối trong một tiến trình, 30 phút (đo thật)

Script `metatrader/tools/mtapi_t6_soak.py`. 4 `Client` vào **cùng 1 login** demo (chỉ có 1 tài khoản; chưa kiểm 4 login khác nhau), mỗi client đăng ký 12 symbol, `auto_reconnect=True`, kết nối thẳng.

| Chỉ số | Kết quả |
|---|---|
| Kết nối | Cả 4 vào được (0,8–1,7 s mỗi cái); FxPro cho phép ≥4 phiên đồng thời trên 1 tài khoản |
| Ổn định | **30/30 phút không rớt lần nào**, 0 sự kiện `Disconnect`, `events_dropped`=0 cả 4 client |
| Tick | ~4 300–5 000 tick/phút **mỗi client** (~75 tick/s); cả 4 nhận giống hệt nhau; tổng ~134 000 tick/client |
| Tài nguyên (cả tiến trình) | RAM 216 → 231 MB (tăng ~15 MB ở phút đầu rồi **phẳng**, ±1 MB suốt 29 phút sau), luồng 28–37 (không tăng), CPU ~8–11% **một nhân** (OE10 có 2 nhân) |
| Fan-out sự kiện | Lệnh chờ đặt/huỷ và lệnh market mở/đóng bởi **client 0** → cả 4 client nhận đủ `PendingOpen/PendingClose` và `MarketOpen/MarketClose`. Nghĩa là sự kiện của một phiên (kể cả thao tác tay trên terminal, theo cùng cơ chế) tới được mọi phiên cùng tài khoản |

Giới hạn: 30 phút, không phải 24/7; cùng một login; chưa gây `AccountLimitReached` (cần >3 login khác nhau, cần thêm tài khoản demo); tải này không có bot OE nào chạy cùng trong tiến trình.

## 2. Các "rủi ro" đã nêu từ đầu — trạng thái sau kiểm chứng

| # | Khẳng định ban đầu | Trạng thái | Bằng chứng |
|---|---|---|---|
| 1 | Mỗi `connect` gọi dịch vụ license | **Xác nhận (đo)** | T3: đúng 1 `POST /v1/token` mỗi connect, 0 request trong phiên (T5-PA) |
| 2 | mtapi.one sập ⇒ không nối lại được | **Xác nhận có điều kiện (đo, giả lập)** | Phiên đang mở **không** bị ảnh hưởng; chỉ khi rớt broker *đúng lúc* license mất thì offline tới khi cả hai trở lại (+ ≤ một chu kỳ backoff, ~17 s ở cấu hình test) — file 11 |
| 3 | Gửi số login, không gửi mật khẩu | **Xác nhận phần "không mật khẩu thô" (đo)**; 2 khối mờ ~1,2 KB dẫn xuất từ bắt tay **không kiểm chứng được** | T3 |
| 4 | Windows chưa được kiểm chứng | **Thực tế chạy được (đo)**: Windows Server 2022, Python 3.12, .NET 8.0.31; 30 phút × 4 client ổn | T1, T6. Chưa kiểm 24/7 |
| 5 | OE10 thiếu .NET/pythonnet | **Giải quyết được không đụng hệ thống**: cài riêng vào `C:\Users\Administrator\mtapi_env\` (.NET zip + venv) | T1 |
| 6 | Deal thiếu lý do đóng/phí | **Có cách thay thế (đo)**: sự kiện `OnStopLoss/OnTakeProfit` + comment `[sl x]`/`[tp x]` ở deal đóng và `close_comment` | T4b. Chưa thấy `[so …]`/đóng tay |
| 7 | Kiểu khớp không có RETURN | **Không phải vấn đề (đo)**: lệnh chờ chạy với mặc định/`any` (=FlashFill); `fok`/`ioc` bị từ chối 10030 | T4 |
| 8 | `magic` MT4 không truyền; MT5 có | **MT5 xác nhận (đo)**: `magic` giữ trên cả deal vào và ra; MT4 chưa thử (không có tài khoản MT4) | T4, T4b |
| 9 | Lỗi liên quan tiền trong lịch sử phiên bản | **Lãi/lỗ và đổi tiền: đúng (đo)** — khớp server đến từng xu ở 14/14 deal, kể cả EUR/GBP/HKD. **Ký quỹ CFD: sai nặng, ĐÃ ĐO từ server cho GOLD** (thật ≈ 13 950 USD/lot vs mtapi 0,416 ≈ 33 500 lần; EURUSD đối chứng đúng; #US30 và BITCOIN cũng đã đo: ~33 000 lần; bản ghi tài khoản thô của server không có trường ký quỹ ⇒ SDK tự tính); `calibrate_money_scale`/`lots_for_risk` chưa dùng được trên demo này (SDK ghi: không symbol nào đủ 5 deal hợp lệ; chưa thử trên tài khoản có lịch sử) | file 12 §1a |
| 10 | Giao thức tự hiện thực dễ lệch build server | **Chưa đo.** Hiện chạy trên trade build 5830; không có cách kiểm trước thay đổi tương lai | — |
| 11 | Rate limit license chưa biết | **Chưa biết con số.** Đã đo: 1 request/connect; khi license hỏng, watchdog gửi ~15–20 request/phút (4 request mỗi lần thử) | T5. Cần hỏi nhà cung cấp |
| 12 | Điều khoản broker về client không chính thức | **Chưa kiểm** (không phải kỹ thuật) | — |
| 13 | Giới hạn 3 login của gói Solo; OE10 có 4 tài khoản | **Chưa kiểm trên trial**; cần Dual Pro nếu >3 login khác nhau | — |
| 14 | Mã đóng, cấm dịch ngược | **Xác nhận** (LICENSE.txt); không mổ DLL | — |
| 15 | (mới) Broker giới hạn tốc độ lệnh | **Đo**: `TOO_MANY_TRADE_REQUESTS` (10024) ở ~13 yêu cầu/9 s | T4 |
| 16 | (mới) Sự kiện không được phát bù khi offline | **Đo**: 0 sự kiện bù; phải đối soát bằng `history()`; `closed_orders()` không đáng tin | T5b |
| 17 | (mới) `RequestTimeout` không phân biệt "lệnh mất" và "xác nhận mất" | **Đo**: cả hai báo giống hệt sau 8 s; đối soát bằng `orders()` theo `magic`+`comment` hoạt động | T5b |
| 18 | (mới) `Deal.price` không phải giá khớp | **Đo**: dùng `Deal.open_price` (file 10 §4) | T4b |

## 3. Nếu tích hợp vào `metatrader/` — thay đổi cần biết (dựa trên bằng chứng ở trên)

| File hiện có | Thay đổi cần thiết |
|---|---|
| `engine/connection.py` | Thay hoàn toàn bằng gateway mtapi (không còn terminal, không còn khoá toàn tiến trình/luồng có hạn chót — gọi được từ nhiều luồng nhưng lệnh phải tự tuần tự hoá). Bỏ `initialize()` và `terminal_info` |
| `engine/listener.py` | Từ **polling** sang **sự kiện**; thêm bước **đối soát bằng `history()` + con trỏ deal sau mỗi lần nối lại** (vì không có sự kiện bù). Lý do đóng: `OnStopLoss/OnTakeProfit` + comment `[sl]/[tp]`. **Giá khớp = `Deal.open_price`** (listener cũ dùng `deal.price`). Thứ tự sự kiện không cố định |
| `engine/orders.py` | Fill policy: mặc định (FlashFill) cho lệnh chờ; bắt `ServerError` mã 10015 (STOP sai phía), 10030, 10024 (giãn cách ≥3 s giữa các lệnh); `RequestTimeout` = không rõ → đối soát bằng `orders()`, **không gửi lại** (đã đúng nguyên tắc cũ) |
| `engine/sizing.py` | Thay `order_calc_profit` bằng `order_profit()` / `tick_value()` (đã kiểm khớp server); `lots_for_risk` chưa kiểm chứng được (cần ≥5 deal hợp lệ mỗi symbol); **không** dùng `required_margin`/`margin` cho CFD |
| `engine/converter.py` | Tên symbol FxPro MT5 ≈ cTrader trừ `GOLD` (không phải `XAUUSD`); hạn lệnh làm tròn xuống phút; `datetime` là giờ server (UTC+3, naive) |
| `main.py`, config | Cấu hình `auto_reconnect=True` + `reconnect_max_backoff` đủ lớn; thêm `api_key` (biến môi trường), host:port server broker; tách thông tin license khỏi log; đếm đăng nhập/giờ |
| `posman.py`, `state.py`, `discord.py`, `log.py`, `adapter.py` | Gần như giữ nguyên |
| **Cấu trúc** | `metatrader/` là bản đông cứng 2026-10-03 (SQLite, chỉ `combo`); `ctrader/` đã có ledger Redis `L_OE_*`, `de_signal`, `macross`, journal. Muốn chạy MT5 với logic mới nhất cần đồng bộ trước (phương án C trong file 08) |

## 4. Còn mở (đã chuẩn bị, chờ điều kiện)

- **T4c** (chờ đến sau 00:00 giờ server, UTC+3): 2 lệnh GTC có SL/TP (#358498472 BuyStop, #358498502 SellStop, magic 424244) đang để trên demo. Kiểm tra bằng `python -I metatrader/tools/mtapi_t4c_gtc.py check`, dọn bằng `... clean`.
- Ký quỹ thật của 0,01 lot GOLD từ terminal MT5 (để chốt mức sai của ký quỹ CFD).
- Nhiều login **khác nhau** (cần thêm tài khoản demo): `AccountLimitReached`, `LoginNotAllowed`.
- MT4 (cần tài khoản MT4 demo): không có `magic`, comment 31 ký tự.
- Câu hỏi cho nhà cung cấp: rate limit license (số/phút), SLA, giới hạn login của trial, `wmt5api.xml`, ý nghĩa `price`/`open_price` của `Deal`, lý do license từ chối cụ thể (`Expired`, …).
- Chạy 24–72 h, netting, stop-out, đóng tay trên terminal.
