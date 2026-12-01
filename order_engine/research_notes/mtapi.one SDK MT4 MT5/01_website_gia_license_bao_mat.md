# 01 — Website, bảng giá, cơ chế license, bảo mật

Nguồn: `nguon/website/*.txt` (text trích từ https://mtapi.one, /docs, /pricing, tải 2026-10-12), `nguon/pmt5api/core_docs/LICENSING.md`, `SECURITY.md`, `ERRORS.md`, `nguon/pmt4api/core_docs/LICENSING.md`, `nguon/*/LICENSE.txt`.

## 1. Website (Next.js sau Cloudflare)

| Trang | Nội dung chính |
|---|---|
| `/` | Định vị: "Trading connectivity & execution infrastructure · .NET and Python · Built for AI agents". Thông điệp: *model đề xuất, mtapi thực thi*. Ví dụ code .NET + Python (connect, đọc, đặt lệnh, sizing, lỗi license). Roadmap. |
| `/docs` | Hướng dẫn tích hợp 3 bước (tham chiếu DLL, đặt key, connect), Python Beta, "Staying connected", bảng API map. |
| `/pricing` | 4 gói (bảng dưới). |
| `/dashboard` | **Cần đăng nhập** (307 → `/login`). Tab: Overview, API keys, Downloads, Billing. |
| `/login`, `/signup` | Tài khoản bằng email. |
| `robots.txt`, `sitemap.xml`, `/api/*` | 404 — không có API REST công khai [đo]. |

Roadmap [nêu]: **có sẵn** — MT4 SDK, MT5 SDK, .NET/C#, Python (Beta), account, market data, historical data, trading execution, typed API. **Đang phát triển** — REST interface, MCP integration, Auto-Trading System, multi-platform connectivity, governed execution, thêm nền tảng giao dịch khác.

Liên hệ [nêu]: email (bị Cloudflare che), +84 916 815 679 (Viber), LinkedIn công ty `linkedin.com/company/mtapi`, người đại diện "Dong Nguyen" (`linkedin.com/in/dong-nguyen-van`). PyPI author: "Sen Trading".

## 2. Bảng giá (USD/tháng) [nêu]

| Gói | Giá | Nội dung |
|---|---|---|
| Trial | 0 — 15 ngày | "full MT4 + MT5 execution", không cần thẻ, mỗi tài khoản 1 lần |
| MT5 Solo | $49 | `wmt5api.dll`, tối đa **3 login broker (tổng)**, dịch vụ license hosted, IntelliSense + Sample, email support |
| MT4 Solo | $49 | `wmt4api.dll`, tối đa 3 login |
| Dual Pro | $89 | cả hai SDK, tối đa **10 login**, priority support |
| Enterprise | tuỳ chỉnh | login không giới hạn, **tự host dịch vụ license**, SLA, volume licensing |

"Connections = concurrent authorised broker logins" ở trang giá, nhưng LICENSING.md nói "maximum number of **distinct** broker logins" (`AccountLimitReached` khi thêm login mới) — [suy] nghĩa là login đã "ghi danh" chiếm suất, không chỉ login đang kết nối đồng thời. **Cần hỏi lại nhà cung cấp.**

Áp vào ta [suy]: OE10 có 4 tài khoản (acc1..acc4). Nếu chuyển sang MT5 với 4 login → vượt gói Solo (3) → cần Dual Pro ($89) hoặc Enterprise.

## 3. API key

- Dạng `wk_` + 48 ký tự hex. Docs ví dụ ghi `wk_live_…`, key thật trong dashboard là `wk_<hex>` [nêu/quan sát].
- **Hiển thị một lần** khi cấp; coi như mật khẩu [nêu].
- **Một key cho cả MT4 và MT5**, không có `wk4_` riêng [nêu].
- Cung cấp: thuộc tính `ApiKey` (ưu tiên) hoặc biến môi trường. MT5: `WMTAPI_KEY`. MT4: `WMT4API_KEY`, nếu không có thì đọc `WMTAPI_KEY` [nêu].
- URL dịch vụ: `TokenServiceUrl` / `WMTAPI_TOKEN_URL` (MT4: `WMT4API_TOKEN_URL`), mặc định `https://auth5.mtapi.one` / `https://auth4.mtapi.one`; nhà cung cấp dặn **để nguyên** [nêu]. Timeout mỗi request `TokenServiceTimeout` mặc định 10 000 ms [nêu].
- Xoay key: cấp key mới → cập nhật triển khai → thu hồi key cũ. Huỷ gói → key bị thu hồi ở lần connect sau [nêu].

## 4. Cơ chế cấp phép từng kết nối [nêu]

- **Mỗi `Connect()`** = 1 request license qua HTTPS. MT4 còn tính thêm: mỗi lần `Reconnect()` (kể cả tự động) **và mỗi lần `DownloadOrderHistory`** (vì nó mở một kết nối broker ngắn riêng) — nên `history()`, `summary()`, `equity_history()` của pmt4api đều tốn lượt license.
- Dịch vụ kiểm: key hợp lệ, thời hạn, **rate limit theo phút (cửa sổ trượt)**, danh sách login được phép, số login tối đa.
- Lỗi license xảy ra **sau khi đã bắt tay đăng nhập broker xong**, trước khi đọc dữ liệu tài khoản.
- Hết hạn/huỷ: kết nối đang mở **không bị ảnh hưởng cho tới khi rớt**; lần nối lại cần license mới.
- Dịch vụ không tới được (mạng, timeout, trả lời hỏng): lõi thử lại vài lần trong ngân sách `ConnectTimeout` rồi ném `TokenServiceException` — "không phải quyết định license, hãy thử lại".
- Từ 3.0.0 (MT5) / 3.1.1 (MT4): khi license **từ chối** vì lý do không chữa được (hết hạn, thu hồi, login không được phép, vượt số login, MT4 thêm: sai mật khẩu) thì watchdog tự nối lại **dừng hẳn**; `Connect()`/`Reconnect()` mới khởi động lại.

| `LicenseReason` | Nghĩa | Xử lý |
|---|---|---|
| `NoKey` | chưa cung cấp key | đặt `ApiKey`/biến môi trường |
| `Invalid` | key không nhận ra | kiểm tra key |
| `Expired` | hết hạn | gia hạn |
| `Revoked` | huỷ/thu hồi | đăng ký lại/key mới |
| `RateLimited` | quá số request/phút | chờ, thử lại |
| `LoginNotAllowed` | login không trong allow-list của key | dùng login được phép |
| `AccountLimitReached` | đã đủ số login khác nhau của gói | dùng login đã ghi danh/nâng gói |
| `Unknown` | lý do mới | đọc `ServerError`, `HttpStatus` |

## 5. Bảo mật — cái gì rời khỏi máy [nêu, SECURITY.md]

| Tới | Cái gì | Khi nào |
|---|---|---|
| Dịch vụ license | API key; tên + phiên bản SDK (vd `wmt5api/3.1.0`); **số login broker**; dữ liệu bắt tay phiên (không bí mật) do server broker cấp | mỗi `Connect()` và mỗi lần tự nối lại |
| Broker | login + mật khẩu (bắt tay MT5 chuẩn), các yêu cầu giao dịch | trong phiên |

- SDK cam kết không ghi key ra log/đĩa; mật khẩu broker không bao giờ gửi tới dịch vụ license.
- Khuyên dùng **mật khẩu investor (chỉ đọc)** cho tích hợp chỉ-đọc.
- Hỗ trợ proxy SOCKS4/SOCKS5/HTTPS (MT5; MT4 **không** có proxy). Host proxy phải là IP.
- `Account` chứa thông tin chủ tài khoản (tên, địa chỉ, liên hệ nếu broker trả) — dữ liệu cá nhân.

[suy] Điểm cần cân nhắc: nhà cung cấp biết **số login** của ta và **thời điểm/tần suất kết nối**; không biết mật khẩu hay lệnh (theo tài liệu — không kiểm chứng được vì DLL cấm dịch ngược; có thể kiểm chứng gián tiếp bằng proxy HTTPS bắt gói nếu cần, nhưng TLS tới auth host thì chỉ thấy được nếu chặn TLS).

## 6. Giấy phép sử dụng [nêu, LICENSE.txt]

- "Licensed, not sold"; quyền không độc quyền, không chuyển nhượng.
- **Cấm**: dịch ngược / tìm hiểu mã nguồn, cấu trúc, thuật toán bằng mọi cách; phân phối lại, cho thuê, bán lại SDK hoặc API key; xoá thông báo bản quyền.
- "AS IS", không bảo hành.
- PyPI classifier: `License :: Other/Proprietary License`.
- Hệ quả cho nghiên cứu: tôi **không** decompile/strings DLL; chỉ đọc tài liệu và mã Python wrapper (mã Python phân phối công khai trong sdist).
