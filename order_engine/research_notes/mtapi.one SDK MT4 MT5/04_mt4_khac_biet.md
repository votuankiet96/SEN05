# 04 — MT4 (`pmt4api` ⇄ `wmt4api.MT4API`) khác MT5 ở đâu

Nguồn: `nguon/pmt4api/README.md`, `docs/API.md`, `docs/FROM-CSHARP.md` (138 thành viên C# của `MT4API` + `OrderClient`), `core_docs/*`. Hai gói cố ý dùng chung quy ước — phần giống nhau không nhắc lại.

| Chủ đề | MT5 (`pmt5api`) | MT4 (`pmt4api`) |
|---|---|---|
| Biến môi trường key | `WMTAPI_KEY` | `WMT4API_KEY`, rơi về `WMTAPI_KEY` |
| Dịch vụ license | `auth5.mtapi.one` | `auth4.mtapi.one` |
| Lượt license | mỗi `Connect()`/tự nối lại | như MT5 **+ mỗi `history()`, `summary()`, `equity_history()`** (mỗi cái mở kết nối broker ngắn riêng) → "tải một lần rồi dùng lại" |
| **Magic number** | có, đi vòng qua Order và Deal | **KHÔNG** — lõi nhận nhưng **không truyền**; `magic≠0` → `InvalidRequestError` để chiến lược không tưởng nhầm là đã gắn thẻ. Dùng `comment` |
| Comment | (MT5 giới hạn theo server) | **ASCII, ≤31 ký tự** (đọc lại bằng parser ASCII); `comment_encoding` mặc định latin-1 |
| Khối lượng | theo symbol | **bội số 0,01 lot** (giao thức chở phần trăm lot); lẻ hơn bị từ chối trước khi gửi |
| Lệnh chờ | limit, stop, stop-limit | limit, stop (**không có stop-limit**); `expiration=timedelta(...)` hoặc datetime |
| Close-by | `close(ticket, close_by=)` | `close_by(a, b)`, `close_all_by(symbol)` |
| Requote | `ServerError` code `REQUOTE` | `RequoteError(.bid, .ask)` cho symbol instant-execution; market-execution bỏ qua `price`/`slippage` |
| Timeout lệnh | `execution_timeout` | `trade_timeout` **đếm theo giây nguyên** (lõi cắt phần lẻ), phải ≥1; `ServerError TRADE_TIMEOUT (128)` = server tự timeout, kết quả **không biết** |
| Sau đóng một phần | ticket giữ | **phần còn lại có thể mang ticket mới** → đọc lại `positions()` |
| Mô hình bản ghi | Order + Deal tách | **một loại bản ghi** cho vị thế, lệnh chờ, lệnh đã đóng và bút toán (Balance/Credit); `is_market`, `is_pending`, `is_capital_flow` |
| Lịch sử | `history()` → orders + deals | `history()` → `list[Order]` đã đóng + bút toán, theo giờ đóng; `cancel=threading.Event` |
| Failover | cụm server do broker công bố | thêm `servers=[(host, port), …]`; **failover được từ primary chết** sang backup (đã thử) |
| `history/summary/equity_history` | failover như phiên | **chỉ dùng primary**, không failover |
| Proxy | SOCKS4/5, HTTPS | **không có proxy** |
| Sizing | cần `calibrate_money_scale` (đo từ deal đã đóng) | dựa `tick_value()` + quy tắc lot của group; **không xử lý tài khoản cent** — đối chiếu kết quả đầu với terminal |
| Sự kiện | `on_connect_progress` | `on_connect`, `on_disconnect` (`error=None` khi tự đóng), `order_progress()` iterator; `reconnect()` thủ công trả bool |
| Giờ server | offset theo phiên | offset đọc **1 lần/phiên** → lệch 1 h qua mốc DST cho tới khi nối lại |
| File server | `servers.dat` | `servers.ini` |
| Lỗi riêng | — | `LoginRejectedError` (code 65 `INVALID_ACCOUNT`), `RequoteError`, `RequestCancelled`, `ProtocolError`, `LicenseError.status` |
| Feed mặc định | — | server tự stream một tập symbol mặc định cho tới khi ta subscribe; từ lõi 3.2.0 `GetQuote` tự subscribe và chờ tick mới (trước đó có thể trả giá cũ mà không báo) |
| Đã thử trên broker | (không nêu tên) | Exness, ICMarkets, DPrime (market-execution) |

Hệ quả cho OE [suy]: OE hiện nhận diện lệnh bằng `clientOrderId`/label (cTrader) và ledger Redis `L_OE_*`. Trên MT4 chỉ còn `comment` 31 ký tự ASCII (server có thể sửa comment) + ticket → khoá đối soát phải dựa vào ledger của ta + ticket trả về, và trường hợp `RequestTimeout`/`TRADE_TIMEOUT` phải đối soát bằng `orders()` + `comment`. MT5 an toàn hơn nhờ `magic`.
