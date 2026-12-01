# 12 — Kết quả T7: bề mặt API còn lại (2026-10-13)

Script: `metatrader/tools/mtapi_t7_surface.py` (kết nối thẳng, demo FxPro #592096639, 0,01 lot, magic 424247) + hai kiểm tra phụ chỉ-đọc/1-lot. Số liệu "server tính" lấy từ deal lịch sử (đáng tin hơn số SDK tự ước).

## 1a. Ký quỹ — ĐÃ ĐO TỪ SERVER (cập nhật cuối ngày 2026-10-13; thay thế các kết luận "chờ terminal" ở mục 1 bên dưới)

Phương pháp (script `metatrader/tools/mtapi_t7_margin_truth.py`): khi không có vị thế, free margin = equity; broker từ chối lệnh market bằng `NO_MONEY` khi ký quỹ cần > free margin. Tăng khối lượng gấp đôi tới khi bị từ chối rồi chia nhị phân ⇒ khối lượng tối đa L*; ký quỹ thật mỗi lot ≈ equity / L*. Không dùng số của mtapi hay số tự tính nào.

| Symbol | L* đo từ server | Ký quỹ thật mỗi lot | Đòn bẩy hiệu dụng | mtapi `required_margin(1 lot)` |
|---|---|---|---|---|
| **EURUSD** (đối chứng) | 26 nhận, 27 từ chối | 3 701 – 3 844 USD | 29,2 – 30,3 | 3 735,5 — **đúng** |
| **GOLD** (CFD) | 6,75 nhận, 7,0 từ chối | **13 700 – 14 207 USD** | **29,3 – 30,4** | **0,416 USD — sai khoảng 33 000–34 000 lần** |
| **#US30** (CFD) | 52 nhận, 54 từ chối (lần đo 2, bắt đầu từ 64 lot) | **1 692 – 1 757 USD** | 29,4 – 30,6 | **0,052 — sai ~33 000 lần** |
| **BITCOIN** (CFD) | 32 nhận, 33 từ chối (lần đo 2, bắt đầu từ 40 lot) | **2 748 – 2 834 USD** | 29,5 – 30,4 | **0,083 — sai ~33 000 lần** |

- **Đối chứng đạt:** forex đo ra đúng 1:30 và đúng số của mtapi ⇒ phương pháp đo tin được.
- **Cả 3 CFD USD đã đo bị server từ chối ở đúng mức ≈ notional ÷ 30** (đòn bẩy hiệu dụng ≈ 30 cho cả vàng, chỉ số, bitcoin trên tài khoản này), còn mtapi báo ≈ notional × 1e-6 (≈ 0,0004% thay vì 3,3%) — chênh ≈ 1e6/30 ≈ 33 333 lần, khớp với từng symbol. Lần đo đầu (US30/BTC "chỉ có chặn trên") đã được thay bằng lần đo 2 vượt qua L*.
- **Bản ghi tài khoản thô từ server không có trường ký quỹ/equity** (đã dò bằng phản chiếu kiểu công khai: chỉ `Balance`, `Credit`, `Leverage`, `Blocked`) ⇒ `margin`, `free_margin`, `equity`, `margin_level` của mtapi đều do SDK **tự tính**, không phải số của server (đo, không còn là suy diễn). Số `margin_level` SDK báo sau khi mở 0,10 lot vàng: 219 453 223% (thật ≈ 6 550%).
- **Chưa biết nguyên nhân** (giả thuyết, chưa kiểm: SDK đọc hệ số ký quỹ CFD mà FxPro không đặt ở các trường đặc tả — các trường này đều = 0 — và rơi về một đơn vị khác). Chưa đo symbol CFD tính bằng tiền khác USD (#Germany40 báo 0,5675 cho 0,01 lot, tỉ lệ so với notional÷30 khác ~15 lần — hành vi khác, chưa làm rõ).
- Chi phí phép đo (tiền demo): equity 99 940 → 91 376 (−8 564): giá trôi ngược khi giữ lệnh lớn + phí (EURUSD −3 474 giá − 567 phí; BITCOIN −1 947 − 630; GOLD −1 455 − 184; #US30 −213 − 95). Tôi đã ước tính thấp vì khối lượng lên tới 26 lot EURUSD (1 pip ≈ 260 USD).
- Lỗi này ảnh hưởng: `account().margin/free_margin/margin_level` và `required_margin()` **khi có vị thế CFD** (mtapi tự tính, không lấy của server). Không ảnh hưởng việc broker khớp lệnh hay lãi/lỗ.

## 1. Ký quỹ — số liệu ban đầu của mtapi (xem 1a để biết kết luận đã đo)

Mở 0,01 lot từng symbol, đọc `account(refresh=True).margin` trước/sau:

| Symbol | margin tăng (mtapi) | `required_margin()` | notional ÷ đòn bẩy 30 | Ghi chú |
|---|---|---|---|---|
| EURUSD (Forex) | 37,2913 | 37,2913 | 37,2913 | **khớp** |
| GOLD (CFD) | 0,0042 | 0,0042 | 139,47 | thấp ~33 000 lần |
| BITCOIN (CFD) | 0,0008 | 0,0008 | 27,72 | thấp ~33 000 lần |
| #US30 (CFD) | 0,0005 | 0,0005 | 17,36 | thấp ~33 000 lần |
| #Germany40 (CFD, EUR) | 0,5675 | 0,5675 | 8,45 | thấp ~15 lần |

- Hai cột đầu **luôn bằng nhau đến 4 chữ số thập phân** ⇒ `account().margin` của mtapi **cũng là số SDK tự tính phía client** (không phải số server), nên không độc lập để kiểm chứng.
- Các trường đặc tả `initial_margin` / `maintenance_margin` của mọi symbol = **0,0** ⇒ SDK không biết hệ số ký quỹ CFD của FxPro (FxPro dùng hệ số riêng, không phải 1/đòn bẩy) nên rơi về một công thức không đúng. Forex đúng vì công thức chuẩn.
- **Kết luận có điều kiện:** `margin`, `free_margin`, `margin_level`, `required_margin()` của mtapi **không dùng được cho CFD trên broker này** cho tới khi đối chiếu với terminal. Việc cần người dùng: ký quỹ 0,01 lot GOLD trong MT5 (hộp "New Order") — chỉ để xác nhận con số "đúng".
- OE chọn khối lượng theo rủi ro nên không phụ thuộc ký quỹ, nhưng mọi kiểm tra "còn đủ free margin" (nếu có) phải dùng nguồn khác.

## 2. Lãi/lỗ và đổi tiền — ĐÁNG TIN (đối chiếu với lãi/lỗ server tính)

`order_profit(symbol, entry, exit, lots, buy)` so với `profit` trong deal đóng (server): **khớp đến từng xu ở 14/14 deal**, gồm cả 1 lot trên symbol tính bằng tiền khác USD:

| Symbol | tiền | lot | điểm | server | `order_profit` |
|---|---|---|---|---|---|
| #UK100 | GBP | 1,0 | −1,25 | −1,66 | −1,66 |
| #HongKong50 | HKD | 1,0 | −11,5 | −1,47 | −1,47 |
| #France40 | EUR | 1,0 | −2,0 | −2,24 | −2,24 |
| #Spain35 | EUR | 1,0 | −6,4 | −7,16 | −7,16 |
| #Japan225, GOLD | USD | 1,0 | −2,0 / −0,36 | −2,00 / −36,00 | −2,00 / −36,00 |

`tick_value()` = giá trị mỗi 1 đơn vị giá × 1 lot (GOLD 100, BITCOIN 1, #US30 1, EURUSD 100 000) — khớp contract size. Phí: GOLD ~ −3,5 USD/lot/chiều, chỉ số 0.

## 3. Lệnh bất đồng bộ, asyncio, close-by (đo thật)

| Mục | Kết quả |
|---|---|
| `buy_async` / `close_async` / `place_order_async` / `modify_async` / `cancel_async` | Hoạt động. Mỗi request id có **2 tiến độ**: `REQUEST_ACCEPTED` rồi `REQUEST_EXECUTED` (cùng giây). `price` = giá khớp với lệnh market, 0 với lệnh chờ; `comment` rỗng; `magic` không có trong tiến độ ⇒ đối chiếu theo `request_id`. Với **đóng vị thế**, tiến độ mang ticket **lệnh đóng mới** (#…478), không phải ticket vị thế (#…434) |
| asyncio `abuy`, `aclose`, `aquote`, `aquotes` | Hoạt động (20 tick qua `aquotes`). `aclose`/`close` trả `Order` rỗng (#0) |
| Close-by (hedging) | Hoạt động: chuỗi sự kiện `Started`, `Filled` (lệnh đóng mới) rồi `MarketCloseBy` trên ticket vị thế, `close_by_ticket` = vị thế đối ứng; `positions()` rỗng sau đó |

## 4. Tài khoản, lịch sử, sizing có sẵn

| Hàm | Kết quả |
|---|---|
| `summary()` | Đúng: nạp 100 000, thực hiện −2,23, số dư 99 997,77 (0,4 s) |
| `equity_history(2 ngày, H1)` | 3 điểm, 1,0 s |
| `deal_history(năm, tháng)` | 31 deal |
| `calibrate_money_scale()` / `lots_for_risk()` | **Trên tài khoản demo này:** `calibrate` trả `False`; `lots_for_risk` từ chối ("not calibrated"). **Nguyên nhân theo chính chuỗi bằng chứng của SDK (đo lại 2026-10-14):** "no symbol qualified as a ruler. 48 deal(s); skipped 13 carrying swap/commission, 26 of the wrong shape" và mỗi symbol "n=1 … ignored: 1 deal(s), needs 5" ⇒ không symbol nào có đủ 5 deal hợp lệ. (Câu "do phí hoa hồng" tôi viết hôm 2026-10-13 là suy đoán sai; phí chỉ loại 13 deal.) **Chưa biết** hàm có hoạt động trên tài khoản có nhiều lịch sử hơn không. Lần T7 hôm 10-13 bằng chứng ghi "1 deal(s)" còn các lần chạy lại hôm 10-14 (kể cả cấu hình y hệt T7, và các lời gọi `summary`/`equity_history`/`deal_history` trước đó) luôn ghi 48 — **chênh lệch này chưa giải thích được**. |

## 5. Luồng giá (60 s, 12 symbol, 1 client)

4 628 tick (~77 tick/s): BITCOIN 844, #USNDAQ100 717, GOLD 676, #US30 392, EURUSD 304, #USSPX500 308, #Germany40 300, #France40 271, #UK100 253, #HongKong50 199, #Japan225 190, #Spain35 174. Tiến trình: CPU **2,6%** một nhân, RAM 144→137 MB (phẳng), luồng 23→24, `events_dropped`=0. Độ trễ tick so với đồng hồ OE10: trung vị −0,77 s (âm ⇒ đồng hồ OE10 lệch hoặc dấu thời gian tick làm tròn lên; **không đo được độ trễ thật bằng cách này**).

## 6. Nến

M1, M5, H1, H4 × 12 symbol, `count=200`: đều OK và đúng thứ tự thời gian; M1/M5 ~0,3 s, H1 ~0,7 s, H4 2–3 s (dựng từ M1). **D1 với `count=200` bị `RequestTimeout` ở cả 12 symbol** (và 1 lần M1 #USSPX500) vì mặc định `bars_timeout` ngắn; đặt `timeout=90`: D1 ×30 nến 2,5 s, ×100 nến 9–11 s, đủ nến, đúng khoảng ngày. ⇒ nếu OE cần D1/ATR phải đặt `bars_timeout` lớn và chia nhỏ yêu cầu, gọi ngoài vòng giao dịch (mỗi lần tải blocking).

Spread khi đo: GOLD 0,15; EURUSD 0,2 pip; #Germany40 2,0; #UK100 1,25; #France40 1,5; #Spain35 6,5; #Japan225 8,0; #HongKong50 12,2; BITCOIN, #US30 = 0 (Raw+: spread thô + phí). Cả 12 symbol `trade_session_now=True`.
