# 11 — Kết quả T5 / T5b: mất license, rớt mạng, lệnh "không rõ kết quả" (2026-10-13)

Cách làm: **không đụng tường lửa.** Hai "van" cục bộ trên OE10: (1) proxy SOCKS5 127.0.0.1 đứng giữa SDK và broker (`proxy=Proxy("socks5", …)` của `pmt5api`), chế độ `pass` / `refuse` / `blackhole` (giữ socket nhưng nuốt dữ liệu) / `drop_down` (chỉ nuốt chiều broker→SDK) và `cut()`; (2) trạm license 127.0.0.1 chuyển tiếp tới `https://auth5.mtapi.one`, chế độ `pass` / `unreachable` / `refuse403` / `hang`. Script: `metatrader/tools/mtapi_t5_chaos.py`, `mtapi_t5b_inflight.py`. Timeout thu ngắn để chạy nhanh: connect 8 s, token 5 s, im lặng 10 s, backoff 3→15 s, execution 8 s (mặc định thật dài hơn: im lặng 30 s, execution 30 s).
Mọi lệnh chỉ trên demo FxPro #592096639, GOLD 0,01 lot. Cuối mỗi bài tài khoản sạch.

## 1. T5 — license và broker (đo thật)

| Kịch bản | Kết quả đo |
|---|---|
| **PA. License "mất" khi phiên đang mở** | Phiên **không bị ảnh hưởng**: 20 s liền, `connected=True`, giá vẫn chảy (~12 tick/s), lệnh canh còn, **0 request license** trong lúc đó |
| **PB. Rớt broker + license mất** | `connected` thành `False` ngay (0,0 s; sự kiện `Disconnect(ConnectionLostError)`). Watchdog tự thử nối lại ở +4,2 s, +15,8 s, +34,5 s (khoảng cách tăng dần). **Mỗi lần thử = 1 lần đăng nhập broker (THÀNH CÔNG) + 4 request license** (cách nhau 0,5/1/2 s) rồi `TokenServiceError`. 40 s ⇒ 12 request license + 3 lần đăng nhập broker. Trong lúc đó mọi gọi API báo `NotConnectedError` |
| **PC. License hồi phục** | Tự nối lại sau **17,0 s** (chờ lần thử kế tiếp của watchdog), chỉ 1 request license. Sau nối lại: đăng ký giá được khôi phục tự động (38 tick/5 s), lệnh canh còn nguyên, đúng 1 bản (không nhân đôi), số dư đúng |
| **PD. Broker từ chối kết nối** | Mỗi vòng thử, SDK mở **11 kết nối cùng lúc** (toàn bộ điểm truy cập của cụm server — nên đi tới 11 IP broker trong cùng một giây), 22 kết nối trong 25 s. **Không gọi license** khi chưa đăng nhập được broker. Hồi phục sau 4,5 s khi broker trở lại |
| **PE. Đường truyền im lặng (socket mở, không dữ liệu)** | `connected=False` sau đúng **10,0 s** = `no_message_timeout` đã đặt (mặc định 30 s) → vòng thử nối lại lúc +14 s, quá hạn kết nối 8 s (`RequestTimeout`); hồi phục 2,5 s sau khi mở lại |
| **PF. License trả 403 khi đang tự nối lại** | `LicenseError(reason=Unknown)`, **1 request/lần thử (không retry khi bị từ chối)**, 3 lần thử trong 40 s; **watchdog KHÔNG dừng** (vẫn thử ở +31 s) — changelog 3.0.0 nói watchdog dừng khi license từ chối vì Expired/Revoked/LoginNotAllowed/AccountLimit; ở đây phản hồi là 403 trống (`reason=Unknown`) và không giả lập được nội dung các lỗi kia, **nên chưa kiểm chứng được câu của changelog**; việc 403 trống không làm watchdog dừng là điều đo được, còn lý do vì sao thì chưa biết. License trở lại → **tự hồi phục trong 25 s**, không cần gọi `connect()` |
| **PG. License treo** | `TokenServiceError "timed out after 4999ms"` sau 6,1 s, chỉ 1 request. License "unreachable": `TokenServiceError`, 4 request (retry 0,5/1/2 s) trong 4,5 s |

**Suy ra cho OE (dựa trên các số trên):**
- Mất license **không** làm rớt phiên đang mở. Rủi ro chỉ xảy ra nếu **rớt broker trong lúc license mất**: khi đó bot offline cho tới khi cả hai trở lại + tối đa ~một chu kỳ backoff (≤17 s ở cấu hình test; cấu hình `reconnect_max_backoff` quyết định trần).
- Trong lúc license mất mà watchdog cứ thử: ~4 request license + 1 đăng nhập broker mỗi 12–19 s ≈ 15–20 request license/phút. Giới hạn license theo phút chưa biết; nếu thấp, chính watchdog có thể tự gây `RateLimited`. **Đặt `reconnect_max_backoff` đủ lớn** (ví dụ 60 s) và cần theo dõi đếm đăng nhập broker (broker có thể chặn đăng nhập dồn dập).
- Cụm 11 kết nối đồng thời mỗi vòng cũng cần được tính nếu đi qua firewall/proxy có giới hạn.

## 2. T5b — hai tình huống khó nhất của bot giao dịch

| Tình huống | Kết quả đo |
|---|---|
| **S1. Vị thế chạm SL/TP trong lúc SDK offline (70 s)** | Broker tự đóng cả hai vị thế. Sau khi nối lại (9,0 s): **KHÔNG có sự kiện nào được phát bù** (0 sự kiện). Nhưng `positions()` đúng ngay (rỗng). `closed_orders()` (cache ~10 lệnh) **chỉ có 1 trong 2** lệnh đã đóng ⇒ không đáng tin. `history()` đủ cả hai lệnh với `close_comment` `[sl 4183.94]` / `[tp 4183.94]` và hai deal đóng (comment `[sl …]`/`[tp …]`, `open_price` = giá đóng, lãi/lỗ đúng). **Kết luận: đối soát sau nối lại phải dựa vào `history()` (con trỏ deal), không dựa vào sự kiện hay `closed_orders()`** — đúng nguyên tắc của OE hiện nay (con trỏ deal trong ledger) |
| **S2. Yêu cầu đặt lệnh mất giữa đường** | `RequestTimeout: Trade timeout after 8.0s` (đúng `execution_timeout`); broker **không có** lệnh (`orders()` không thấy) |
| **S3. Lệnh ĐÃ được đặt nhưng xác nhận mất** | **Cùng** `RequestTimeout after 8.0s`, nhưng lệnh **có thật** (#358490146, state `Placed`), tìm lại được bằng `magic` + `comment` sau khi nối lại. Hai tình huống S2/S3 **không phân biệt được từ ngoại lệ** ⇒ quy tắc "không bao giờ gửi lại sau RequestTimeout; đối soát bằng `orders()` theo magic+comment" là bắt buộc, và mtapi **hỗ trợ được** quy tắc đó |
| **S4. Gửi lệnh khi offline** | `NotConnectedError` tức thì (0,00 s) cho `buy`, `quote`, `orders` — không treo |

## 3. Chưa kiểm
- Phản hồi license cho các lý do cụ thể (`Expired`, `Revoked`, `LoginNotAllowed`, `AccountLimitReached`, `RateLimited`) — không giả lập được nếu không biết định dạng thân phản hồi; cần thật sự gặp hoặc hỏi nhà cung cấp.
- Hành vi khi dịch vụ license sập **thật** (khác giả lập: DNS, TLS) — giả lập `unreachable` mô phỏng tốt nhưng không đồng nhất.
- Đường truyền hỏng nhưng không im lặng hoàn toàn (mất gói lẻ), độ trễ cao.
