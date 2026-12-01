# 00 — mtapi.one: tổng quan theo 5W1H, kết luận, việc còn mở

> **LƯU Ý (2026-10-14):** file này viết TRƯỚC khi có thử nghiệm thật; mọi mục đánh dấu `[suy]` là giả thuyết lúc đó. Các mục đã được đo/kiểm lại và có chỗ bị sửa — **bản đối chiếu chỉ gồm sự thật là file 14_TONG_HOP_THUC_TE.md** (đọc file đó trước). **Cập nhật 2026-10-15: `metatrader/` đã được chuyển sang nối bằng mtapi.one; sự thật mới nhất + các đính chính (nhất là `Deal.price`/`open_price`) nằm ở file `16_THAY_LOP_NOI_BANG_GATEWAY_MTAPI_2026_10_15.md`.**


Ngày nghiên cứu: 2026-10-12. Người đọc: chính chúng ta khi làm sâu với hệ thống này.
Quy ước: **[nêu]** = nhà cung cấp viết ra (có nguồn trong `nguon/`); **[suy]** = tôi suy ra, chưa kiểm chứng.

## 1. Bản đồ thư mục

| File | Nội dung |
|---|---|
| 00 (file này) | 5W1H, kết luận, câu hỏi mở, cách tiếp tục |
| 01 | Website, bảng giá, cơ chế license (API key), bảo mật — cái gì rời khỏi máy |
| 02 | Kiến trúc kỹ thuật: lõi .NET `wmt5api.dll`/`wmt4api.dll`, gói Python `pmt5api`/`pmt4api`, runtime, luồng/sự kiện |
| 03 | Bản đồ API MT5 (pmt5api): kết nối, dữ liệu, tài khoản, sizing, đặt lệnh, sự kiện, lỗi |
| 04 | MT4 (pmt4api) khác MT5 ở đâu — quan trọng nhất: **không có magic number** |
| 05 | Lịch sử phiên bản lõi (changelog) và đánh giá độ trưởng thành |
| 06 | Đối chiếu với OE (cTrader) và với nghiên cứu MT5 cũ (`research_notes/MT5 Open API`) — rủi ro, thí nghiệm cần làm |
| 07 | Nguồn tham khảo, SHA256 các gói đã tải |
| **13** | **TỔNG KẾT SAU KIỂM CHỨNG**: kết quả T6 (4 kết nối × 30 phút), bảng 18 "rủi ro" với trạng thái đo/xác nhận/chưa biết, và danh sách thay đổi nếu tích hợp vào `metatrader/`. **Đọc file này đầu tiên** |
| **11, 12** | 11 = T5/T5b mất license, rớt mạng, vị thế đóng khi offline, lệnh "không rõ kết quả" (giả lập lỗi cục bộ, không đụng tường lửa); 12 = T7 ký quỹ CFD đáng ngờ, lãi/lỗ đổi tiền đúng, async/asyncio/close-by, nến, luồng giá |
| **09, 10** | **Kết quả đo thật 2026-10-13** trên demo FxPro: 09 = đăng nhập chỉ-đọc, symbol, địa chỉ server (T1–T2); 10 = đếm license, đặt lệnh, chuỗi sự kiện, lý do đóng, bẫy dữ liệu (T3–T4). **Đọc 09–10 trước 00/06 khi có mâu thuẫn** |
| **08** | **Mức bằng chứng của từng rủi ro (đo / mã / họ khai / suy)**, mtapi thay phần nào (`metatrader/connection.py`, không phải `ctrader/`), 3 cách tích hợp, thí nghiệm T0–T7 và chọn host — **đọc file này trước khi tin các "rủi ro" ở 00/06** |
| `nguon/` | Bản sao nguyên văn tài liệu nhà cung cấp: text website, README, API.md, FROM-CSHARP.md, changelog, LICENSING/SECURITY/ERRORS, ví dụ, mã Python wrapper (không có DLL, không có .NET runtime, không có API key) |

## 2. 5W1H

**What — nó là gì?**
Một **SDK thương mại** cho phép chương trình của mình **nói chuyện thẳng với server MetaTrader 4/5 của broker mà không cần cài terminal MT4/MT5** [nêu]. Ví von: thay vì phải mở app MetaTrader rồi "điều khiển từ xa" nó (cách của gói `MetaTrader5` chính thức), SDK này *tự đóng vai app MetaTrader* — nó tự nói giao thức của MetaTrader với broker.
- Lõi: thư viện .NET `wmt5api.dll` (MT5) và `wmt4api.dll` (MT4), .NET Standard 2.0 [nêu].
- Vỏ Python: `pmt5api` và `pmt4api` trên PyPI (bản 1.0.0, Beta), nạp đúng DLL đó vào tiến trình Python qua `pythonnet` [nêu].
- Làm được: đăng nhập, đọc tài khoản/vị thế/lịch sử, nhận giá đẩy (tick), tải nến, tính lot theo rủi ro, đặt/sửa/đóng/huỷ lệnh (đồng bộ, không đồng bộ, asyncio), tự kết nối lại [nêu].
- Ví dụ cụ thể: `Client(login, password, host, 443, api_key=...)` → `c.buy("EURUSD", 0.10, sl=..., tp=..., magic=424242)` → lệnh đi thẳng tới server broker; kết quả về qua `on_order_update` (sự kiện đẩy, không phải polling).

**Who — ai làm, ai dùng?**
- Tác giả gói PyPI: **"Sen Trading"**; giấy phép ghi "Copyright © Sen Trading (mtapi.one)" [nêu]. Website ghi người đại diện **Dong Nguyen** (LinkedIn `dong-nguyen-van`), điện thoại/Viber +84 916 815 679 → đội ngũ ở Việt Nam [nêu/suy].
- [suy] Tên "Sen Trading" trùng tiền tố repo của chúng ta (`sen05_repo`) — **cần người dùng xác nhận** đây có phải cùng tổ chức/mentor không; điều này đổi hẳn cách ta đánh giá rủi ro nhà cung cấp.
- Khách hàng mục tiêu: lập trình viên .NET/Python, hệ thống tự động, "AI agent" muốn giao dịch trên MT4/MT5 [nêu].
- Tài khoản dashboard trong ảnh người dùng gửi đã kích hoạt **trial 15 ngày, đủ tính năng** [nêu trong ảnh].

**When — khi nào?**
- Lõi MT5 `wmt5api` 1.0.0 phát hành thương mại **2026-06-15**; hiện tại **3.1.0 (2026-10-12)**. Lõi MT4 `wmt4api` hiện **3.2.0 (2026-10-12)** [nêu, changelog].
- Gói Python `pmt5api`/`pmt4api` 1.0.0 upload PyPI **2026-10-12** (đúng ngày nghiên cứu) [nêu, PyPI].
- → Sản phẩm **rất mới**: ~4 tháng tuổi, 2 lần đổi phiên bản lớn (2.0.0, 3.0.0), nhiều bản sửa lỗi tiền tệ/cent (file 05).
- Trial của người dùng: kích hoạt 2026-10-12 → hết khoảng **2026-10-27** [suy từ "15 days"].

**Where — chạy ở đâu, dữ liệu đi đâu?**
- Chạy **trong tiến trình của mình** (in-process), không cần terminal, không cần dịch vụ phụ [nêu].
- Nền tảng **đã kiểm chứng: chỉ Linux x86-64** (glibc ≥ 2.28). Windows, macOS, arm64 **chưa kiểm chứng** [nêu]. Lõi .NET thì "Linux/Windows-portable" [nêu].
- Kết nối mạng: (1) tới **server truy cập của broker** (host:port, giao thức MT4/MT5); (2) tới **dịch vụ license** `https://auth5.mtapi.one` (MT5) / `https://auth4.mtapi.one` (MT4) **mỗi lần Connect và mỗi lần tự kết nối lại** [nêu]. Hai host này đứng sau Cloudflare, trả 404 ở `/` [đo 2026-10-12].
- Gửi tới dịch vụ license: API key (header `X-Api-Key`), tên+phiên bản SDK, **số login broker**, và "dữ liệu bắt tay phiên do server broker cấp". **Không** gửi mật khẩu broker, **không** gửi dữ liệu giao dịch [nêu].

**Why — tại sao tồn tại / tại sao ta quan tâm?**
- Lý do nhà cung cấp nêu: một "lớp thực thi tất định, có kiểu dữ liệu rõ ràng" giữa logic quyết định (kể cả AI agent) và MetaTrader; không screen-scraping, không cần terminal [nêu].
- Lý do với ta [suy]: nghiên cứu MT5 cũ (`MT5 Open API/00`) kết luận gói chính thức `MetaTrader5` buộc phải có **terminal Windows chạy cùng phiên**, **không có sự kiện đẩy** (phải polling), **không thread-safe**, cập nhật terminal không tắt được. mtapi **gỡ đúng các nút thắt đó** (không terminal, có sự kiện đẩy, kết nối trực tiếp, chạy được trên Linux) — nên nó là ứng viên cho "đầu thực thi" OE-MT5/MT4.

**How — hoạt động thế nào?**
1. Cài: `pip install pmt5api` (Linux x86-64: wheel kèm sẵn .NET 9 runtime; nơi khác: wheel thuần cần .NET 8+ cài sẵn) [nêu].
2. Đặt key: `api_key=` hoặc biến môi trường `WMTAPI_KEY` (MT4: `WMT4API_KEY`, rơi về `WMTAPI_KEY`). **Một key `wk_` dùng cho cả MT4 lẫn MT5** [nêu].
3. `connect()`: SDK đăng nhập broker bằng login/mật khẩu → gọi dịch vụ license (key + login + dữ liệu bắt tay) → được phép thì tải tài khoản; bị từ chối thì `LicenseError(reason=NoKey|Invalid|Expired|Revoked|RateLimited|LoginNotAllowed|AccountLimitReached)` [nêu]. [suy] Tên thuộc tính `TokenServiceUrl` + việc dịch vụ cần "dữ liệu bắt tay phiên" gợi ý dịch vụ license **tham gia vào việc hoàn tất phiên** — tức là **không có mtapi.one thì không kết nối/kết nối lại được**.
4. Dùng: đọc/stream/đặt lệnh; sự kiện chạy trên **một luồng dispatcher mỗi client**, tuần tự; tụt sau >20.000 sự kiện thì bỏ cái cũ nhất [nêu].
5. Rớt mạng: `auto_reconnect=True` → watchdog trong lõi tự nối lại (backoff + jitter, chuyển sang server khác trong cụm, đăng ký lại symbol); **mỗi lần nối lại tốn 1 lượt license** (bị giới hạn theo phút) [nêu].
6. Tính tiền: theo **số login broker khác nhau** — MT5 Solo/MT4 Solo $49/tháng (3 login), Dual Pro $89/tháng (10 login, cả hai nền tảng), Enterprise tuỳ chỉnh (có tuỳ chọn **tự host dịch vụ license**) [nêu].

## 3. Kết luận ngắn

1. **Về chức năng, mtapi phủ đủ những gì OE cần** từ một đầu thực thi: market/pending (limit, stop, stop-limit), SL/TP, sửa, đóng một phần, close-by, huỷ, expiration, magic (MT5), sự kiện đẩy lệnh/giá, lịch sử deal, sizing có bằng chứng (file 03).
2. **Nó gỡ các nút thắt kiến trúc của gói `MetaTrader5` chính thức** (terminal, polling, Windows-only, IPC đơn luồng) — đây là giá trị lớn nhất (file 06).
3. **Đổi lại là 4 rủi ro lớn** (file 06 §3):
   - **Phụ thuộc dịch vụ license bên ngoài cho mỗi lần kết nối/kết nối lại** — với bot 24/7, mtapi.one sập = không nối lại được broker.
   - **Giao thức MetaTrader do bên thứ ba tự hiện thực** (không phải MetaQuotes; README ghi rõ không liên kết với MetaQuotes) → rủi ro broker/MetaQuotes đổi build giao thức; changelog 2.6.1 đã có lỗi "server build < 4852 không kết nối được".
   - **Sản phẩm non**: 4 tháng tuổi, bản Python 1.0.0 ra hôm nay, Windows **chưa kiểm chứng** — mà VM OE10 là **Windows Server 2022, chưa có .NET, chưa có pythonnet** [đo 2026-10-12].
   - **MT4 không có magic number** (lõi không truyền) → nhận diện lệnh chỉ dựa vào `comment` ≤31 ký tự ASCII.
4. **Giấy phép cấm dịch ngược DLL** → ta chỉ được dựa vào tài liệu + hành vi quan sát được; tôi không mổ DLL.
5. **Chưa chạy gì thật**: chưa kết nối broker, chưa gọi dịch vụ license, chưa dùng API key.

## 4. Câu hỏi mở (cần người dùng / mentor / nhà cung cấp trả lời)

1. "Sen Trading" có phải cùng tổ chức với chúng ta/mentor không? Ai quyết định dùng mtapi?
2. Mục tiêu: thay cTrader cho OE, hay chạy song song một OE-MT5/MT4? Broker MT4/MT5 nào, tài khoản demo nào?
3. Trial cho phép bao nhiêu login? Giới hạn rate (lượt license/phút) là bao nhiêu? (Tài liệu không ghi số.)
4. Có SLA/uptime cho `auth5/auth4.mtapi.one` không? Phiên đang mở có bị ngắt khi license hết hạn không (tài liệu: "không bị ảnh hưởng cho tới khi rớt")?
5. Host chạy: Linux (đã kiểm chứng) hay Windows OE10 (chưa kiểm chứng, cần cài .NET 8+ và pythonnet)?
6. Tài liệu chỉ có trong dashboard (cần đăng nhập): `wmt5api.xml` (IntelliSense), `Sample.cs`, `sizing.cs`, `MIGRATION.md`, README của gói .NET — người dùng tải giúp nếu muốn ghi chú đầy đủ.

## 5. Nếu phiên làm việc bị gián đoạn — cách tiếp tục

- Đọc 00 → 06. Mọi trích dẫn có trong `nguon/` (tài liệu gốc). Gói gốc tải lại từ PyPI (`pip download pmt5api==1.0.0 --no-deps`), đối chiếu SHA256 ở file 07.
- **API key** người dùng gửi trong chat **không được ghi vào bất kỳ file nào** (quy tắc không lưu credential); khi cần chạy thử, truyền qua biến môi trường `WMTAPI_KEY` của đúng tiến trình đó.
- Bước tiếp theo hợp lý: thí nghiệm T1–T6 ở file 06 §4 (trên demo, chỉ khi người dùng cho phép chạy).
- Đồ thị tri thức của thư mục này: `graphify-out/` ngay trong thư mục này (tách biệt với đồ thị `order_engine/graphify-out/` của Codex).
