# 05 — Lịch sử phiên bản và độ trưởng thành

Nguồn: `nguon/pmt5api/core_docs/CHANGELOG_wmt5api.md`, `nguon/pmt4api/core_docs/CHANGELOG_wmt4api.md`, `nguon/*/CHANGELOG.md`, PyPI JSON (2026-10-12).

## 1. Dòng thời gian lõi MT5 (`wmt5api`) [nêu]

| Bản | Ngày | Điểm chính |
|---|---|---|
| 1.0.0 | 2026-06-15 | Phát hành thương mại đầu tiên: connect, account, positions, deal history, quotes, bars, specs, trading sync/async/await, sự kiện, license qua API key |
| 1.0.1–1.0.2 | 06-15 | `Connect()` ném đúng kiểu lỗi (không bọc `AggregateException`); symbol lạ → `ArgumentException` |
| 1.1.0 | 06-17 | `LicenseReason.AccountLimitReached` |
| **2.0.0** | 06-20 | **Breaking**: tick value/profit/margin trả `NaN` khi chưa có giá (trước trả 0) |
| 2.1.x | 06-23 → 07-16 | `ComputeTickValueFromDeal`; `TokenServiceUrl` mặc định hosted; tài liệu AutoReconnect |
| 2.2.x | 07-24 → 08-14 | log lõi; **2.2.1 nhân sai ×100 cho tài khoản cent** ("Do not use 2.2.1 on a cent account"), sửa ở 2.2.2/2.2.3; margin level |
| 2.3.x | 08-14 → 08-16 | `servers.dat`; IPv6; equity curve |
| 2.4.0 | 08-22 | `GetAccountSummary`, `InvestorModeException` |
| 2.5.0 | 08-28 | Sizing đo bằng deal (`CalibrateMoneyScale`, `CalculateLots`); sửa P/L sai dấu/độ lớn trên cent; giá bị cộng nhầm vào commission |
| 2.6.0 | 08-28 | Quy đổi tiền theo cặp broker công bố; sửa tick value lần đầu **gấp 100 lần** trên symbol chéo lạnh |
| 2.6.1 | 09-10 | **Server MT5 build < 4852 không kết nối được** → sửa |
| **3.0.0** | 10-11 | **Breaking**: bỏ `Broker.Search` (danh bạ broker); license nằm trong ngân sách connect; watchdog dừng khi license từ chối; trade timeout → `TimeoutException`; gửi tên+phiên bản SDK cho dịch vụ license |
| 3.1.0 | 10-12 | Ticket close-by 64-bit (broker có ticket > 2^31 bị kẹt vị thế ảo); proxy không user; CRLF proxy trên Linux; **`FillPolicy` khác `Any` trước đây bị bỏ qua, gửi thành FOK**; `OnOrderHistory` thiếu deals; đổi tên licensor thành mtapi.one |

## 2. Dòng thời gian lõi MT4 (`wmt4api`) [nêu]

1.1.0 (06-17) `LoginRejectedException`, `AccountLimitReached` → 2.0.0 (06-20) NaN → 2.1.0 (07-24) sự kiện + async trading → 2.2–2.4 (08) margin, servers.ini, summary, sửa NaN cho CFD/futures → **3.0.0 (09-11) đổi tên lớn cho giống MT5** (`QuoteClient`→`MT4API`, `OrderDelete`→`OrderCancel`, `Op`→`OrderType`, `MagicNumber`→`ExpertId`…) → 3.1.0 (09-11) `CalculateLots`, quy tắc lot theo symbol → 3.1.1 (10-11) **`ReconnectMaxAttempts` không phải trần — lỗi cũ: thất bại vĩnh viễn = 1 login broker + 1 request license mỗi vài giây, vô hạn** → 3.1.2 (10-12) đổi licensor → **3.2.0 (10-12)**: `GetSymbolNames`, `NoServerMessagesTimeout`, quote cũ không báo, vị thế mới không được subscribe (equity "đóng băng"), `IsInvestor` chưa từng được đặt, `Disconnect` không huỷ connect đang chạy, ping 4 s, handshake treo vô hạn…

## 3. Gói Python

`pmt5api` 1.0.0 và `pmt4api` 1.0.0 — **bản đầu tiên, upload PyPI 2026-10-12** (23:27–23:32 UTC theo PyPI), "Development Status :: 4 - Beta".

## 4. Đánh giá [suy]

Điểm tốt:
- Changelog **rất trung thực và chi tiết**: nêu rõ bug, hậu quả, phiên bản nên tránh; có "Known limitations" và "What has been verified" kèm số đo (tick, RAM, thời gian phục hồi).
- Có kỷ luật kỹ thuật: semver, ánh xạ C#↔Python có test tự kiểm, ví dụ có chốt an toàn (`PMT5_ALLOW_TRADE=1`), nguyên tắc "không bao giờ tự gửi lại lệnh".
- Thiết kế đúng hướng cho bot: lỗi có kiểu, phân biệt "đã gửi chưa xác nhận" vs "chưa gửi", watchdog chống connect-storm.

Điểm đáng lo:
- **Tuổi đời ~4 tháng**, 2 lần breaking (mỗi nền tảng), nhịp phát hành dày (nhiều bản cùng ngày) → API còn đang chuyển động.
- Nhiều lỗi **đụng tiền** đã xảy ra gần đây: sai ×100 trên cent (2.2.1), tick value ×100 lần đầu (2.6.0), FillPolicy âm thầm thành FOK (tới 3.1.0), vị thế "ma" sau close-by (tới 3.1.0), quote cũ không báo/equity đóng băng (MT4 tới 3.2.0), `IsInvestor` không hoạt động (MT4 tới 3.2.0).
- Lỗi vận hành nghiêm trọng mới sửa hôm qua: watchdog MT4 không có trần (3.1.1) → có thể bị broker cấm login.
- Giao thức MetaTrader tự hiện thực → phụ thuộc vào việc theo kịp build server của MetaQuotes (bằng chứng: 2.6.1).
- Windows — nơi OE đang chạy — **chưa kiểm chứng**; netting MT5 chưa kiểm chứng.
- Lỗi đóng gói: `LICENSE.txt` trong `pmt4api` 1.0.0 **giống hệt từng byte** bản của `pmt5api` (tiêu đề "wmt5api — Commercial SDK License", nhắc `wmt5api.dll`) [đo 2026-10-12, `cmp`] → giấy phép riêng cho MT4 chưa có trong gói; nên hỏi nhà cung cấp.

Kết luận: dùng được cho **thử nghiệm demo có kiểm soát**; chưa nên đặt tiền thật chỉ dựa vào nó cho tới khi ta tự kiểm chứng trên đúng broker/symbol/hạ tầng của mình (file 06 §4).
