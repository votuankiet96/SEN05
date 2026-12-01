# 14 — TỔNG HỢP THỰC TẾ về mtapi.one (2026-10-14)

> **ĐÍNH CHÍNH 2026-10-15 — đọc `16_THAY_LOP_NOI_BANG_GATEWAY_MTAPI_2026_10_15.md` mục 2.** Các số đo về `Deal.price`/`Deal.open_price` ở file này đúng với lõi ≤ 3.1.0, nhưng nhà cung cấp xác nhận đó là **lỗi đảo hai trường** (đã sửa ở lõi 3.1.1, 2026-10-13); trên lõi 3.1.2 `Deal.price` là giá khớp của chính deal và `Deal.open_price` là giá mở của vị thế. Chỗ nào ở dưới viết "không đảo"/"đã audit lại, không nhầm" là diễn giải quá tay. Lịch sử bên dưới giữ nguyên.

> Cũng đã đổi từ khi viết file này: `close()` trả bản ghi của vị thế (không phải ticket 0); `history()` có lệnh chờ không khớp (lõi ≥ 3.1.1); `connection.py` của `metatrader/` không còn `import MetaTrader5` (đã thay bằng gateway mtapi); đã đo lệnh chờ khớp thật. Chi tiết ở file 16.

Mục đích: giúp hiểu mtapi.one là gì, dùng thế nào, đã được triển khai thử ra sao và vì sao, kèm các lỗi/bất thường đã thấy.
**Nguyên tắc của file này:** chỉ ghi điều có bằng chứng. Không có phần suy đoán; điều chưa biết được tách riêng ở mục 9.

Ký hiệu nguồn:
- **[N]** = nhà cung cấp tự nói (website, tài liệu, changelog, mã Python trong gói) — tôi chưa tự kiểm, trừ khi có thêm [Đ] đi kèm.
- **[Đ]** = tôi đo hoặc quan sát trực tiếp khi chạy thật; ghi kèm file log trong `evidence/`.
- **[M]** = đọc trực tiếp từ mã nguồn (mã Python của gói `pmt5api`/`pmt4api` hoặc mã OE trong repo).
- Mọi thử nghiệm giao dịch chỉ trên **tài khoản demo** FxPro #592096639 (Hedging, USD, đòn bẩy 30, khởi đầu 100 000).

---
## 1. mtapi.one là gì

### 1.1 Theo nhà cung cấp [N]
- Website https://mtapi.one (Next.js sau Cloudflare). Tự mô tả: "MetaTrader 4 & 5 client SDKs for .NET and Python"; "the owned MetaTrader 4 & 5 client"; chạy **không cần terminal MetaTrader** ("No MetaTrader terminal is needed — the core talks to your broker directly" — README `pmt5api`).
- Tác giả gói trên PyPI: **"Sen Trading"**; website ghi người đại diện **Dong Nguyen**, điện thoại +84 916 815 679, email (Cloudflare che). README: "wmt4api/wmt5api/pmt5api are independent products of Sen Trading … not affiliated with, endorsed by or sponsored by MetaQuotes Ltd."
- Gồm 4 thành phần: `wmt5api.dll` (lõi MT5, .NET Standard 2.0), `wmt4api.dll` (lõi MT4), và hai gói Python `pmt5api`, `pmt4api` (Beta) nạp đúng hai DLL đó. Phiên bản lõi MT5 **3.1.0 (2026-10-12)**, MT4 **3.2.0 (2026-10-12)**; gói Python **1.0.0 upload PyPI ngày 2026-10-12**; lõi MT5 phát hành thương mại đầu tiên 2026-06-15 (changelog).
- Roadmap trên site: "Available today" MT4/MT5 SDK, .NET/C#, Python (Beta), account, market data, historical data, trading execution, typed API; "In development" REST interface, MCP integration, Auto-Trading System, multi-platform trading connectivity, governed execution.
- Giá (website `/pricing`): trial **15 ngày**, không cần thẻ, một lần mỗi tài khoản; **MT5 Solo $49/tháng** (tối đa 3 login broker "total"); **MT4 Solo $49/tháng** (3 login); **Dual Pro $89/tháng** (cả hai SDK, tối đa 10 login); **Enterprise** tuỳ chỉnh (login không giới hạn, tuỳ chọn tự host dịch vụ license, SLA). Trang giá ghi "Connections = concurrent authorised broker logins"; tài liệu `LICENSING.md` ghi giới hạn là số login **khác nhau** ("maximum number of distinct broker logins"; lỗi `AccountLimitReached`).
- Giấy phép (`LICENSE.txt`, "Commercial SDK License"): cấm "disassemble the SDK, or attempt to discover its source code, internal structure, or algorithms by any means", cấm phân phối lại/bán lại SDK hoặc API key; "AS IS", không bảo hành.
- Dịch vụ license: `https://auth5.mtapi.one` (MT5), `https://auth4.mtapi.one` (MT4). `LICENSING.md`: mỗi `Connect()` (kể cả mỗi lần tự nối lại) gửi một yêu cầu license; yêu cầu mang API key (header `X-Api-Key`), tên + phiên bản SDK, số login broker và dữ liệu bắt tay phiên do server broker cấp; "It does **not** carry your broker password, and it carries no trading data"; khi gói hết hạn "Open connections are unaffected until they drop; a reconnect … needs a new licence request"; mỗi key có giới hạn số yêu cầu mỗi phút (`RateLimited`), danh sách login được phép (`LoginNotAllowed`), số login tối đa (`AccountLimitReached`). Không ghi con số giới hạn.
- Nền tảng được nhà cung cấp kiểm chứng: README ghi **chỉ Linux x86-64**; "Windows, macOS, arm64 and musl-based Linux have not been verified"; tài khoản netting chưa kiểm chứng; MT4 chưa gây ra thật investor-mode và requote.

### 1.2 Những gì tôi mở ra xem thật [Đ]/[M]
- Gói `pmt5api-1.0.0-py3-none-any.whl` (195 KB, SHA256 `ad4cfbe6…9d44f`, khớp giá trị lưu ngày 2026-10-12) gồm **mã Python đọc được** (~3 100 dòng, các file `client.py`, `_session.py`, `_trading.py`, `_market.py`, `_account.py`, `_risk.py`, `_events.py`, `_streams.py`, `models.py`, `errors.py`, `_runtime.py`…) **và** `_native/wmt5api.dll` (249 344 byte, SHA256 `96dda864…caae5ea`). Mã Python nạp .NET bằng `pythonnet` và gọi các lớp `MT5API` trong DLL ([M] `_runtime.py`, `client.py`).
- **Tôi không dịch ngược DLL** (giấy phép cấm). Mọi điều về bên trong DLL ở dưới là từ tài liệu [N] hoặc từ hành vi quan sát được [Đ], không phải từ việc đọc mã của DLL.
- Quan sát mạng khi chạy [Đ]: SDK mở kết nối TCP tới `host:port` của server broker (ví dụ `103.188.80.16:443`) và gửi **một `POST /v1/token`** tới dịch vụ license sau bước đăng nhập broker (xem mục 5.2).

---
## 2. Cách dùng (đúng như tôi đã chạy)

Cài (trong môi trường riêng): `pip install pmt5api` + `pythonnet` + .NET 8 runtime. Biến môi trường: `WMTAPI_KEY` (MT4: `WMT4API_KEY`), `DOTNET_ROOT`.
Khung code tối giản đã chạy (rút từ `metatrader/tools/mtapi_probe.py`, `mtapi_t4_orders.py`):

```python
import pmt5api
c = pmt5api.Client(login, password, host, 443, connect_timeout=30, auto_reconnect=True)   # api_key lấy từ WMTAPI_KEY
c.connect()                                   # đăng nhập broker + 1 request license
a = c.account()                               # balance, equity, margin... (xem mục 6 về margin)
c.subscribe("GOLD"); q = c.quote("GOLD", timeout=10)
o = c.place_order("GOLD", "buy_stop", 0.01, price, sl=..., tp=..., expiration="gtc", magic=424242, comment="x")
c.modify(o.ticket, sl=...); c.cancel(o.ticket)
p = c.buy("GOLD", 0.01, sl=..., tp=..., magic=424242, comment="x"); c.close(p.ticket)
c.positions(); c.orders(); c.history(start, end)   # history trả .orders và .deals
c.on_order_update(callback); c.on_quote(callback)    # sự kiện đẩy, chạy trên 1 luồng/1 client
c.disconnect()
```
Địa chỉ server phải là `host:port` cụ thể. Tên hiển thị "FxPro-MT5 Demo" **không** dùng được; địa chỉ lấy từ `servers.dat` bằng `pmt5api.load_servers_dat(...)` ([Đ] `evidence/rerun_2026-10-14_servers_dat_parse.log`: 7 server, `FxPro-MT5 Demo` có 11 điểm truy cập, cổng 443).

---
## 3. Đã triển khai như thế nào, theo thứ tự, và vì sao

| # | Việc đã làm | Vì sao làm như vậy (lý do của tôi lúc đó) |
|---|---|---|
| 1 | 2026-10-12: đọc website, `/docs`, `/pricing`, tải gói PyPI, đọc README/API.md/changelog/mã Python; **không chạy gì**. Lưu bản sao nguyên văn vào `nguon/`; viết ghi chú 00–07; dựng đồ thị graphify cho thư mục này | Yêu cầu của bạn: nghiên cứu toàn bộ và lưu vào `research_notes`; bạn cũng dặn "Chưa chạy gì" ở các lần trước nên tôi chỉ đọc |
| 2 | Bạn đồng ý chạy thử trên OE10 ("triển khai trên nhánh metatrader"), tài khoản demo #592096639, cho phép dùng API key trial | Cần bằng chứng thật thay cho điều chỉ đọc được trong tài liệu |
| 3 | Dựng môi trường **riêng**: `C:\Users\Administrator\mtapi_env\` gồm .NET 8.0.31 (script `dotnet-install.ps1` có chữ ký Microsoft, cờ `-NoPath`), venv Python 3.12.7, `pmt5api` 1.0.0 (SHA256 khớp), `pythonnet` 3.2.1, `psutil` | Không động tới Python và cấu hình của 4 bot OE đang chạy thật |
| 4 | Viết `metatrader/tools/mtapi_probe.py` (chỉ đọc) và thử kết nối | Kiểm chứng điều nhà cung cấp ghi "chưa kiểm chứng": chạy trên Windows |
| 5 | Kết nối lần đầu **thất bại** vì chưa có địa chỉ server thật. Tôi thử đoán 3 địa chỉ FxPro (`demo5-london`, `demo5`, `demo6-london`): kết nối TCP được nhưng không có phản hồi đăng nhập MT5 | Tên "FxPro-MT5 Demo" không phải địa chỉ; tôi tìm trên web và đoán theo mẫu tên đã thấy |
| 6 | Lấy `servers.dat`: bộ cài MT5 chạy trên OE10 hiện hộp "Proxy Server" (xem mục 7.1). Bạn báo tải được bộ cài khi chuyển sang 3G, cài MT5 trên thiết bị của bạn, đưa `servers.dat` vào `Downloads` của OE10; tôi đọc bằng `load_servers_dat` | Chỉ có file này mới cho địa chỉ thật |
| 7 | Chạy các thử nghiệm T1–T7 (mục 4), mỗi thử nghiệm là một script trong `metatrader/tools/` | Mỗi script kiểm một điều cụ thể và có chốt an toàn (chỉ demo, 0,01 lot, magic riêng, tự dọn cuối) |
| 8 | T5 dùng **proxy SOCKS5 và trạm license cục bộ** thay vì đổi tường lửa | Để giả lập mất license/rớt mạng mà không thay đổi cấu hình bảo mật máy OE10 đang chạy thật |
| 9 | Đo ký quỹ bằng cách tăng khối lượng tới khi server từ chối `NO_MONEY` | Muốn có số **từ chính server** thay vì tin số của SDK hay số tự tính |
| 10 | 2026-10-14: chạy lại các phần chỉ-đọc, lưu log; lưu lại nguyên văn các script phụ đã chạy rồi xoá; kiểm lại nguyên nhân hiệu chuẩn | Bạn yêu cầu tổng hợp hoàn toàn dựa trên code và quá trình đã làm |

**Chưa tích hợp vào OE.** Không có dòng mã nào của `ctrader/` hay `metatrader/src/` bị sửa trong phiên này [Đ]: tìm các file `.py/.yaml/.bat/.md/.csv` dưới `ctrader/` mới hơn 2026-10-12 12:00 → không có; dưới `metatrader/` chỉ có thư mục `tools/` (mới). Các file đổi dưới `ctrader/` chỉ là log và nhật ký do bot đang chạy ghi.

---
## 4. Các thử nghiệm và kết quả đo được

(Chi tiết số liệu ở `evidence/`; mã ở `metatrader/tools/` và `metatrader/tools/adhoc/`.)

### T1–T2. Nạp lõi trên Windows và đăng nhập chỉ-đọc [Đ] — `rerun_2026-10-14_t1_t2_probe_read_only.log`
- Windows Server 2022 + Python 3.12.7 + .NET 8.0.31: lõi `wmt5api` 3.1.0.0 nạp trong 0,6–1,5 s.
- Đăng nhập tới `103.188.80.16:443`: lần đầu 2,81 s, các lần sau 0,84–2,5 s (T3 0,84–1,2 s; T5 qua proxy 2,53 s; T6 0,8–1,7 s). `trade_build`=`symbol_build`=5830, `server_utc_offset`=+3:00, `account_method`=Hedging, `can_trade`=True.
- 2 110 symbol; quote đẩy về; nến; lịch sử 30 ngày.
- Từ OE10 kết nối TCP được cả 11 điểm truy cập của `FxPro-MT5 Demo` (28–353 ms).

### T3. Dịch vụ license [Đ] — `rerun_2026-10-14_t3_licence_relay.log`
Cách đo: `token_url` trỏ vào trạm cục bộ 127.0.0.1, trạm ghi request rồi chuyển tiếp nguyên vẹn tới `https://auth5.mtapi.one`; không in giá trị key hay dữ liệu bắt tay, chỉ in tên trường và độ dài.
- **Đúng 1 request mỗi `connect()`**, và 0 request khác trong suốt phiên (3 chu kỳ connect/disconnect → 3 request).
- `POST /v1/token`, thân JSON 1 277 byte với các trường `loginhash` (416 ký tự), `loginhashEx` (736 ký tự), `signData` (16 byte base64, đổi mỗi lần), `user` (số login), `clientBuild`=5500, `tradeBuild`=5830; tiêu đề `X-Api-Key`, `X-Wmt-Sdk`, `Content-Type`; **không có `User-Agent`**.
- Mật khẩu broker thô **không có** trong request (kiểm tra bằng tìm chuỗi); số login có. Nội dung hai khối `loginhash*` không kiểm chứng được.
- Phản hồi `200`, 55 byte JSON hai giá trị hex 64-bit (`v58`, `v86`), 250–300 ms. Khi license từ chối/không tới được thì `connect()` thất bại (mục 5.2).
- Lần chạy đầu của trạm trả 403: do chính trạm của tôi thêm `User-Agent: Python-urllib`; sau khi đổi sang `http.client` (không thêm nhãn này) thì 200 (lỗi của công cụ thử, không phải của mtapi).

### T4/T4b. Đặt lệnh trên demo [Đ] — `orig_2026-10-13_t4_run.log`, `orig_2026-10-13_t4b_run.log`
- BUY/SELL STOP có SL, TP, hạn (`datetime` và `"gtc"`) được nhận; đọc lại đúng giá, SL, TP, `magic`, `comment`.
- Hạn lệnh bị server làm tròn **xuống phút** (yêu cầu 13:49:06,632 → lưu 13:49:00); lệnh hết hạn đúng: sự kiện `Expired`.
- Kiểu khớp lệnh chờ: mặc định và `"any"` → `FlashFill` (được nhận); `"fok"`, `"ioc"` → `ServerError UNSUPPORTED_FILLING_MODE` (10030). Lệnh market mặc định → `FillOrKill`.
- STOP sai phía (BUY STOP dưới giá) → `INVALID_PRICE` (10015).
- Sửa lệnh chờ (`modify`) và huỷ (`cancel`) được; `modify()` trả `None`.
- Market 0,02 lot + SL/TP tuyệt đối: khớp; vị thế hiện trong `positions()` ngay trong cùng giây; sửa SL được; **đóng một phần giữ nguyên ticket**; đóng hết được; `close()` trả một `Order` có ticket 0.
- ~13 yêu cầu trong ~9 s → broker trả `TOO_MANY_TRADE_REQUESTS` (10024) ở yêu cầu thứ 13; giãn ≥3 s thì không gặp.
- **Chuỗi sự kiện (T4b, bật `all_order_updates`):**
  - Lệnh chờ: `Started`, `PendingOpen` → (sửa) `PendingModify` → (huỷ) `Cancelling`, `PendingClose`. Hết hạn: `PendingModify` rồi `Expired`; lúc đó `comment` của lệnh bị ghi đè thành `expired [2026.10.13 13:52]`.
  - Market: BUY ra `Started, Filled, MarketOpen`; SELL ra `Started, MarketOpen, Filled` (thứ tự khác nhau giữa hai lần).
  - SL/TP chạm: `MarketModify`, hai lệnh đóng do broker tạo (ticket mới, comment `[sl 4180.72]`/`[tp 4180.72]`: `Started`, `Filled`), rồi `OnStopLoss`/`OnTakeProfit` trên ticket vị thế. SELL bị SL ở 4180,72 nhưng đóng ở 4180,89.
- **Lý do đóng:** có ở sự kiện `OnStopLoss`/`OnTakeProfit`, ở `Order.close_comment` (`[sl x]`/`[tp x]`) và ở `comment` của deal đóng. Đối tượng `Deal` thô của lõi không có trường lý do và không có `fee` (liệt kê thuộc tính công khai bằng phản chiếu .NET: `Comment, Commission, ContractSize, Digits, Direction, ExpertId, Lots, OpenPrice, OrderTicket, PositionTicket, Price, Profit, StopLoss, Swap, Symbol, TakeProfit, Ticket, Time, Type`). Chưa quan sát `[so …]` (stop-out) hay đóng tay trên terminal.
- `magic` giữ trên cả deal vào, deal ra và deal do broker tạo khi SL/TP chạm.
- **T4c** [Đ] `rerun`: 2 lệnh GTC có SL/TP đặt 2026-10-13 14:26 (giờ server) vẫn ở trạng thái `Placed`, SL/TP nguyên vẹn khi kiểm tra 2026-10-14 14:13 (đã qua 00:00 giờ server); tôi đã huỷ cả hai sau khi kiểm.

### T5/T5b. Mất license, rớt mạng, lệnh "không rõ kết quả" [Đ] — `orig_2026-10-13_t5_run.log`, `orig_2026-10-13_t5b_run.log`
Cách làm: proxy SOCKS5 127.0.0.1 giữa SDK và broker (chế độ `pass`/`refuse`/`blackhole`/`drop_down`, `cut()`) + trạm license cục bộ (`pass`/`unreachable`/`refuse403`/`hang`). **Timeout được rút ngắn** (connect 8 s, token 5 s, im lặng 10 s, backoff 3→15 s, execution 8 s) — các thời gian tuyệt đối dưới đây là ở cấu hình này, không phải mặc định.
| Kịch bản | Quan sát |
|---|---|
| Mất license khi phiên đang mở (20 s) | `connected=True`, giá vẫn chảy, **0 request license** |
| Rớt broker + license không tới được | `connected=False` ngay; thử nối lại ở +4,2, +15,8, +34,5 s; **mỗi lần thử: đăng nhập broker thành công rồi 4 request license** (cách nhau 0,5/1/2 s) rồi `TokenServiceError`; 40 s ⇒ 12 request license, 3 lần đăng nhập broker; gọi API trong lúc đó → `NotConnectedError` |
| License trở lại | Tự nối lại sau 17,0 s; 1 request license; đăng ký giá được khôi phục (38 tick/5 s); lệnh canh còn đúng 1 bản |
| Broker từ chối kết nối mới (proxy `refuse`) | 22 kết nối tới proxy trong 25 s (11 kết nối đầu trong khoảng 0,1 s ở +3,8–3,9 s, các kết nối còn lại từ +11,8 s); không gọi license; hồi phục 4,5 s sau khi mở lại. (Lỗi ghi nhận là `ProxyError` do cách giả lập này) |
| Đường truyền im lặng (`blackhole`) | `connected=False` sau đúng 10,0 s (= giá trị `no_message_timeout` đặt); vòng nối lại bắt đầu +14 s; hồi phục 2,5 s sau khi mở lại |
| License trả 403 khi đang tự nối lại | `LicenseError(reason=Unknown)`, 1 request mỗi lần thử, 3 lần thử/40 s (+4,8, +14,1, +31,0 s), **watchdog không dừng**; license trở lại → tự hồi phục trong 25 s không cần gọi `connect()` |
| License treo / không tới được (kết nối thủ công) | Treo: `TokenServiceError "timed out after 4999ms"` sau 6,1 s, 1 request. Không tới được: `TokenServiceError`, 4 request trong 4,5 s |
| **T5b-S1** vị thế chạm SL/TP trong lúc SDK offline 70 s | **Không có sự kiện nào được phát bù** khi nối lại (9,0 s). `positions()` đúng ngay. `closed_orders()` chỉ có 1 trong 2 lệnh đã đóng. `history()` có đủ cả hai lệnh (`close_comment` `[sl …]`/`[tp …]`) và hai deal đóng |
| **T5b-S2** yêu cầu đặt lệnh bị nuốt giữa đường | `RequestTimeout: Trade timeout after 8.0s`; broker **không** có lệnh |
| **T5b-S3** lệnh đã đặt nhưng xác nhận bị nuốt | Cũng `RequestTimeout after 8.0s`, nhưng lệnh **có thật** (state `Placed`); tìm lại được bằng `magic` + `comment` sau khi nối lại |
| **T5b-S4** gửi lệnh khi offline | `NotConnectedError` tức thì (0,00 s) cho `buy`, `quote`, `orders` |

### T6. 4 kết nối × 30 phút [Đ] — `orig_2026-10-13_t6_run.log`
4 `Client` vào **cùng 1 login** (chỉ có 1 tài khoản), 12 symbol mỗi client, `auto_reconnect=True`: cả 4 kết nối được (0,8–1,7 s); 30/30 phút không rớt lần nào; `events_dropped`=0; 3 668–6 443 tick/phút/client; RAM 216→231 MB (tăng ~15 MB ở phút đầu rồi ±1 MB), luồng 28–37, CPU ~8–11% một nhân (OE10 có 2 nhân). Lệnh đặt/huỷ và mở/đóng từ client 0 → cả 4 client nhận sự kiện (`PendingOpen/PendingClose`, `MarketOpen/MarketClose`).

### T7. Bề mặt API [Đ] — `orig_2026-10-13_t7_run.log`, `rerun_2026-10-14_adhoc_order_profit_check.log`
- **Lệnh bất đồng bộ** (`buy_async`, `close_async`, `place_order_async`, `modify_async`, `cancel_async`): mỗi request id có `REQUEST_ACCEPTED` rồi `REQUEST_EXECUTED`; `comment` rỗng, không có `magic` trong tiến độ; với đóng vị thế, ticket trong tiến độ là ticket **lệnh đóng mới**. **asyncio** (`abuy`, `aclose`, `aquote`, `aquotes`) chạy; `aquotes` nhận 20 tick. **Close-by** (hedging) chạy: `MarketCloseBy` trên vị thế, `close_by_ticket` = vị thế đối ứng.
- `summary()` đúng (nạp 100 000, thực hiện −2,23, số dư 99 997,77 lúc đó); `equity_history(2 ngày, H1)` 3 điểm; `deal_history` 31 deal.
- **Luồng giá** 12 symbol/60 s: 4 628 tick; CPU 2,6% một nhân; RAM 144→137 MB; `events_dropped`=0.
- **Nến** M1/M5/H1/H4 × 12 symbol (200 nến) đúng thứ tự thời gian (H4 mất 2–3 s); **D1 với 200 nến bị `RequestTimeout` ở cả 12 symbol** (và 1 lần M1 `#USSPX500`); với `timeout=90`: D1 30 nến 2,5–2,7 s, 100 nến 9–11 s.
- **`order_profit()` so với lãi/lỗ do server tính** (deal đóng): khớp đến từng xu ở 7/7 deal 0,01 lot và 7/7 deal 1 lot trên symbol tính bằng EUR, GBP, HKD, USD (ví dụ #UK100 −1,25 điểm → −1,66 USD; #HongKong50 −11,5 điểm → −1,47 USD; #France40 −2 điểm → −2,24 USD; #Spain35 −6,4 điểm → −7,16 USD). Log: lần 1 (0,01 lot) `rerun_…order_profit_check.log`; lần 2 (1 lot) chỉ có trong ghi chú file 12 (script `adhoc_order_profit_1lot.py` đặt lệnh thật nên không chạy lại).
- Phí quan sát: ở deal đóng 1 lot, GOLD và EURUSD −3,5 USD; #UK100, #HongKong50, #France40, #Spain35, #Japan225, #Germany40 ghi phí 0,000 ở deal đóng. Tổng phí của phép đo ký quỹ (nhiều lot, nguồn: ghi chú file 12; script thống kê không lưu): EURUSD −567, GOLD −183,76, #US30 −94,50, BITCOIN −630. (Chưa giải thích vì sao #US30/BITCOIN có phí ở khối lượng lớn.)

### Ký quỹ — đo từ server [Đ] — `orig_2026-10-13_t7m_run.log`, `orig_2026-10-13_t7m2_run.log`
Cách đo: khi không có vị thế, free margin = equity; server từ chối lệnh market bằng `NO_MONEY` khi ký quỹ cần > free margin; tăng khối lượng gấp đôi rồi chia nhị phân để tìm khối lượng lớn nhất được nhận (L*); ký quỹ thật mỗi lot ≈ equity ÷ L*.

| Symbol | Server nhận / từ chối | Ký quỹ thật mỗi lot (suy từ L*) | Đòn bẩy hiệu dụng | SDK `required_margin(1 lot)` |
|---|---|---|---|---|
| EURUSD (đối chứng) | 26 / 27 lot | 3 701–3 844 | 29,2–30,3 | 3 735,5 |
| GOLD | 6,75 / 7,0 | 13 700–14 207 | 29,3–30,4 | **0,416** |
| #US30 | 52 / 54 | 1 692–1 757 | 29,4–30,6 | **0,052** |
| BITCOIN | 32 / 33 | 2 748–2 834 | 29,5–30,4 | **0,083** |

- Bản ghi tài khoản thô từ server (`wmt5api.Account`, liệt kê thuộc tính công khai bằng phản chiếu) chỉ có `Balance`, `Credit`, `Leverage`, `Blocked` — **không có trường ký quỹ hay equity**. `account().margin/free_margin/margin_level/equity` là các thuộc tính `AccountMargin…` của SDK. Sau khi mở 0,10 lot GOLD (log chạy 2026-10-13, nguyên văn trong ghi chú 12): `AccountMargin=0.0416`, `AccountMarginLevel=219 453 223`; số ký quỹ đo từ server cho 0,10 lot ≈ 1 395.
- Các trường đặc tả `initial_margin`, `maintenance_margin` của mọi symbol đều = 0,0.
- Tài liệu của nhà cung cấp [N] viết `required_margin`: "computed as the terminal does". **Số đo trên không khớp câu này cho 3 symbol CFD ở tài khoản này.**
- Chi phí đo (tiền demo): equity 99 940 → 91 376 (lần 1) → 90 673,61 (lần 2).

---
## 5. Chi tiết cơ chế đã quan sát

### 5.1 Quy trình kết nối [Đ] (`rerun_…probe`, `orig_…t5`)
Các bước SDK phát: `SendLogin` → `SendAccountPassword` → `AcceptAuthorized` → `RequestTradeInfo` → `Connected`. Request license xuất hiện ngay sau `AcceptAuthorized` (cùng thời điểm `RequestTradeInfo`: +0,4 s ở lần kết nối đầu của T5; +4,5 s trong vòng thử đầu của kịch bản mất license). Lỗi license xảy ra **sau** bước đăng nhập broker thành công (T5: mỗi lần thử nối lại khi license hỏng đều thấy `AcceptAuthorized` trước `Exception(TokenServiceError)`).

### 5.2 Quan hệ với dịch vụ license [Đ]
- Có license thành công → kết nối được. License từ chối (403), không tới được hoặc treo → `connect()` thất bại với `LicenseError`/`TokenServiceError`; ở chế độ tự nối lại, vòng thử lặp lại như bảng T5.
- Phiên đang mở không gọi license và không bị ảnh hưởng khi license mất (T5-PA).

### 5.3 Phát hiện sự kiện/đối soát [Đ]
- Sự kiện đẩy tới mọi phiên cùng tài khoản (T6).
- Không phát bù sự kiện đã lỡ khi offline; `history()` có dữ liệu đầy đủ (T5b-S1).

---
## 6. Lỗi và bất thường đã thấy

### 6.1 Ở phía mtapi/SDK
> **Đã phân loại lại ở file 15:** trong 13 điểm dưới đây chỉ **ký quỹ (#1)** là lỗi thật (mâu thuẫn với lời nhà cung cấp và với số đo từ server; đo thêm ngày 2026-10-14: cả 11 symbol CFD đã thử đều bị SDK báo thấp hơn server) và **#12** là lỗi đóng gói nhỏ. #2–#4 là hành vi không có tài liệu/tên trường dễ hiểu lầm; #4 `closed_orders()` đúng như tài liệu (cache 10, đo lại đúng 10); #6 thứ tự sự kiện chỉ khi bật `all_order_updates` (mặc định cố định); #8 D1 do mặc định 10 s; #10, #13 theo đúng lời họ/SDK tự ghi lý do.

| # | Hiện tượng | Bằng chứng |
|---|---|---|
| 1 | `margin`, `free_margin`, `margin_level`, `required_margin()` của SDK cho CFD lệch so với server khoảng 33 000 lần ở GOLD, #US30, BITCOIN; Forex đúng | mục 4 (ký quỹ) |
| 2 | `Deal.price` = 0,0 ở deal vào và = giá mở của vị thế ở deal ra; giá khớp của chính deal nằm ở `Deal.open_price` (cả vào lẫn ra). Kiểm bằng số học 5/5 deal ra: giả định `open_price` là giá ra khớp lãi/lỗ do server tính; giả định ngược lại cho đúng số tiền nhưng trái dấu. Giá đóng trong `Order.close_price` khớp `open_price` của deal đóng một lần | `rerun_…adhoc_deal_audit.log` |
| 3 | `close()` trả `Order` ticket 0; `modify()` trả `None`; `cancel()` trả Order | T4 log |
| 4 | `closed_orders()` sau 70 s offline chỉ có 1 trong 2 lệnh đã đóng | T5b-S1 |
| 5 | Không có sự kiện phát bù sau khi nối lại | T5b-S1 |
| 6 | Thứ tự sự kiện không cố định; `Started` có `open=0.0`; comment của lệnh hết hạn bị ghi đè | T4b |
| 7 | `Order.state` của vị thế đã đóng vẫn là `Started` trong lịch sử; `Order.close_price` của vị thế đóng làm hai lần = trung bình hai lần đóng (4 180,43 = (4 180,36 + 4 180,50)/2) và có nhiễu dấu phẩy động (`4180.429999999999`) | `rerun_…adhoc_deal_audit.log`, T4 log |
| 8 | `bars(…, "D1", count=200)` quá thời gian chờ mặc định ở cả 12 symbol; M1 của `#USSPX500` 1 lần | T7 log |
| 9 | Tiến độ `close_async` mang ticket lệnh đóng mới, `comment` rỗng, không có `magic` | T7 log |
| 10 | Watchdog vẫn thử lại sau 403 trống (`reason=Unknown`); khi license hỏng mỗi lần thử = 1 đăng nhập broker + 4 request license | T5 |
| 11 | Khi broker từ chối kết nối: 11 kết nối trong ~0,1 s ở đợt đầu (11 = số điểm truy cập của server trong `servers.dat`), tổng 22 trong 25 s | T5-PD |
| 12 | Gói MT4 `pmt4api` 1.0.0 chứa `LICENSE.txt` **giống hệt từng byte** bản của MT5 (tiêu đề "wmt5api — Commercial SDK License") | `cmp` ngày 2026-10-12 |
| 13 | `calibrate_money_scale()` thất bại, `lots_for_risk()` từ chối. Chuỗi bằng chứng của SDK: "no symbol qualified as a ruler. 48 deal(s); skipped 13 carrying swap/commission, 26 of the wrong shape … n=1 … ignored: 1 deal(s), needs 5" | `rerun_…adhoc_calibrate.log` |

### 6.2 Ở phía broker FxPro (không phải lỗi mtapi)
`TOO_MANY_TRADE_REQUESTS` (10024) khi gửi dồn; `INVALID_PRICE` (10015) cho STOP sai phía; `UNSUPPORTED_FILLING_MODE` (10030) cho `fok`/`ioc` trên lệnh chờ; hạn lệnh làm tròn xuống phút; trượt giá khi SL chạm (đặt 4 180,72, đóng 4 180,89); phí GOLD/EURUSD 3,5 USD/lot/chiều.

### 6.3 Lỗi của chính công cụ thử/cách làm của tôi (đã nêu để không bị nhầm là lỗi của mtapi)
1. Trạm license lần đầu (T3) thêm `User-Agent: Python-urllib` → Cloudflare trả 403; sửa bằng `http.client`.
2. Lần chạy T4 đầu: phần in sự kiện bị lỗi bảng mã (`UnicodeEncodeError`, cp1252) nên **mất danh sách sự kiện**; tôi viết lại T4b chỉ in ASCII.
3. Đoán sai địa chỉ server FxPro 3 lần (mục 3 #5).
4. Lần chạy đo ký quỹ đầu dừng vì kiểm tra "không có lệnh nào" chặn bởi 2 lệnh GTC của T4c; sửa thành chỉ yêu cầu không có vị thế.
5. Khi chạy lại `adhoc_read_servers_dat.py` hôm 2026-10-14 tôi quên đặt `DOTNET_ROOT` nên ra `RuntimeNotFoundError` (message của gói đúng như tài liệu: "No .NET runtime was found…"); chạy lại đúng thì OK.
6. Một lệnh shell nhiều heredoc bị lỗi cú pháp và không chạy gì; tôi lưu các script bằng công cụ ghi file.
7. Ước tính chi phí đo ký quỹ thấp hơn thực tế (ước vài trăm USD demo; thực tế mất khoảng 9 300 USD demo).
8. Các script phụ chạy trực tiếp rồi bị xoá theo quy tắc dọn dẹp, nên mã gốc không còn trên đĩa; tôi lưu lại **nguyên văn** vào `metatrader/tools/adhoc/` (chỉ thêm biến `WINDOW_HOURS` cho 2 script đọc-lịch-sử).

### 6.4 Những điều tôi đã nói trước đây và phải sửa
| Điều đã nói | Sự thật sau khi kiểm |
|---|---|
| "Giá trong deal đóng bị **đảo tên**" | Không đảo: `Deal.open_price` là giá khớp của chính deal; `Deal.price` = 0 (deal vào) hoặc giá mở vị thế (deal ra) |
| "Ký quỹ sai 33 000 lần" (lúc đầu) | Con số lúc đó tính từ giả định "giá trị ÷ 30" của tôi; sau đó **đo từ server** thì ra 33 000–34 000 lần cho 3 CFD |
| "SDK tự ước tính ký quỹ" | Lúc đầu là suy diễn; sau đo được: bản ghi tài khoản thô của server không có trường ký quỹ/equity |
| "`lots_for_risk` không dùng được vì phí hoa hồng" | Sai: chuỗi bằng chứng của SDK nói mỗi symbol chỉ có 1 deal hợp lệ, cần 5; phí chỉ loại 13 deal |
| "Phản hồi license dùng để hoàn tất phiên" (ghi như đã biết trong một ghi nhớ) | Chỉ là giả thuyết; đo được: phản hồi là hai giá trị hex 64-bit và `connect()` thất bại nếu license không thành công |
| "Cả Việt Nam bị MetaQuotes chặn" | Đo được: từ IP VNPT này `download.mql5.com` trả 403/quá thời gian chờ, bạn tải được qua 3G. Không có bằng chứng về nguyên nhân hay phạm vi |
| T5 "11 kết nối mỗi vòng = toàn bộ cụm server" | Chỉ đo được: hai đợt 11 kết nối; con số trùng với số điểm truy cập trong `servers.dat` |

---
## 7. Điều kiện thử nghiệm có thể làm lệch kết quả (không hiệu chỉnh, chỉ nêu)
- **Một tài khoản demo** (FxPro-MT5 Demo, Raw+, Hedging); đa số lệnh trên **GOLD**; khối lượng 0,01–0,02 lot (trừ phép đo ký quỹ và kiểm tra đổi tiền dùng 1–52 lot).
- **T5 dùng timeout rút ngắn** và đi qua proxy SOCKS5 cục bộ + trạm license cục bộ (đường mã proxy của SDK được kích hoạt, địa chỉ license là `http://127.0.0.1`); thời gian tuyệt đối không phải mặc định.
- **T6 dùng cùng một login ×4**, không phải 4 tài khoản khác nhau; 30 phút, không phải 24/7.
- Mạng: IP đi ra `113.185.85.206` (VNPT, TP.HCM); máy OE10: 2 nhân, Windows Server 2022.
- Thời điểm thử: 2026-10-13 (Thứ Ba) và 2026-10-14; thị trường các symbol đang mở (`trade_session_now=True`).
- Các thử nghiệm đo độ trễ tick so với đồng hồ OE10 cho giá trị âm (trung vị −0,77 s) nên **không** kết luận được về độ trễ.

### 7.1 Chặn mạng gặp phải khi cố cài MT5 [Đ]
Từ OE10 (IP VNPT): `download.mql5.com` trả `403` với tiêu đề `X-Service: MQL5 API` (cả hai tên miền tải, nhiều đường dẫn, IPv4 và IPv6); `203.29.60.248:443` (địa chỉ DNS trả cho máy 10.11.12.5) quá thời gian chờ từ OE10; `metatrader5.com` bị ngắt kết nối; `fxpro.com` trả 403; `web.archive.org` trả 429; bộ cài `mt5setup.exe` (chữ ký MetaQuotes Ltd. hợp lệ, bản 5.0.0.6257) hiện hộp thoại "Proxy Server" rồi tôi đóng. Bạn báo tải được qua 3G. Máy chủ giao dịch của FxPro (`149.5.86.x`, `103.188.80.16`…) vẫn kết nối được từ OE10.

---
## 8. Đối chiếu với mã OE hiện có (đọc từ repo, [M])
- `metatrader/src/engine/connection.py` là **file duy nhất** `import MetaTrader5`; các module khác dùng kết quả và hằng số của gói chính thức (`TRADE_RETCODE_*`, `DEAL_REASON_*`, `ORDER_FILLING_*`…).
- `metatrader/src/engine/listener.py` dùng `deal.price` cho giá khớp vào (dòng 178–205) và giá đóng (dòng 232–246).
- Tìm `margin` trong `metatrader/src` và `ctrader/src`: không có chỗ nào đọc ký quỹ/free margin của tài khoản để ra quyết định; `ctrader/src/engine/record/journal.py` có các cột `used_margin`, `margin_rate` ghi lại từ dữ liệu cTrader.
- `metatrader/` là bản đông cứng 2026-10-03 (SQLite, chỉ `combo`); `ctrader/` có thêm ledger Redis `L_OE_*`, `de_signal`, `macross`, journal.

---
## 9. Chưa biết / chưa kiểm
1. **Vì sao** SDK tính ký quỹ CFD sai; vì sao `Deal.price`/`open_price` mang nghĩa như đo được. (Cần tài liệu `wmt5api.xml` trong dashboard hoặc hỏi nhà cung cấp; tôi không dịch ngược.)
2. Giới hạn license theo phút (con số), SLA của `auth5/auth4.mtapi.one`, hành vi khi dịch vụ license sập **thật** (khác giả lập cục bộ).
3. Phản hồi license cho các lý do cụ thể (`Expired`, `Revoked`, `LoginNotAllowed`, `AccountLimitReached`, `RateLimited`) và việc watchdog có dừng đúng như changelog 3.0.0 ghi hay không.
4. Nhiều login **khác nhau** (giới hạn 3 login của gói Solo/trial), MT4 (`pmt4api`: không `magic`, comment 31 ký tự ASCII — chỉ có trong tài liệu [N]), tài khoản netting, tài khoản thật.
5. Chạy 24–72 giờ; hành vi qua mốc đổi giờ mùa hè của server.
6. Deal vào do **lệnh chờ** khớp (chưa có lệnh chờ nào khớp trong các thử nghiệm); stop-out (`[so …]`); đóng tay trên terminal.
7. Ký quỹ thật chính xác của #USNDAQ100, #USSPX500, #Germany40, #UK100, #Japan225, #France40, #Spain35 (chỉ có chặn dưới: lệnh lớn đều bị `NO_MONEY`) và #HongKong50 (chưa kiểm); ý nghĩa trường `Account.Blocked` (= −7 140,26, không đổi trước/sau khi mở vị thế).
8. `calibrate_money_scale()`: ở T7 ngày 2026-10-13 chuỗi bằng chứng ghi "1 deal(s)", còn mọi lần chạy ngày 2026-10-14 (kể cả tái tạo đúng thứ tự gọi và cấu hình của T7) ghi 48 — chưa giải thích được chênh lệch.
9. Việc `lots_for_risk` có chạy được trên tài khoản có nhiều lịch sử hơn không.
10. Hành vi khi broker/MetaQuotes đổi build server trong tương lai (hiện `trade_build`=5830).
11. "Sen Trading" có liên quan tới tổ chức của bạn không (chỉ trùng tiền tố tên `sen05_repo`; chưa có xác nhận).

---
## 10. Trạng thái hiện tại (2026-10-14)
- **Bot OE:** 4 task `OE-OrderEngine-acc1..4` đều `Running`; 4 tiến trình `python.exe` có giờ khởi động 2026-10-13 02:52; CPU tổng 1% lúc đo. Tôi không sửa mã/cấu hình của chúng.
- **Tài khoản demo #592096639:** 0 vị thế, 0 lệnh chờ (hai lệnh GTC của T4c đã huỷ); số dư 90 673,61 (khởi đầu 100 000).
- **Đã tạo trên OE10:** `C:\Users\Administrator\mtapi_env\` gồm `dotnet\` (72 MB), `venv\` (18 MB), `wheels\`, `mt5_installer\mt5setup.exe` (22 MB, chưa cài), `mt5_terminal\` (rỗng), `servers.dat` (bản sao), các log; `C:\Users\Administrator\Downloads\servers.dat` (bạn đặt). **Không** đổi PATH (kiểm: PATH không chứa `mtapi_env`), **không** tạo luật tường lửa nào (đếm luật có tên chứa mtapi/dotnet/python đang bật: 0).
- **Dấu vết bộ cài MT5 đã xoá:** `AppData\Roaming\MetaQuotes\` (`dnsperf.dat` 264 KB và thư mục `WebInstall` rỗng, tạo 2026-10-13 03:11–03:15 bởi bộ cài tôi chạy rồi đóng). Không có MetaTrader nào được cài (không có `Program Files\MetaTrader*`, không có khoá gỡ cài đặt).
- **Mã trong repo (mới):** `metatrader/tools/` (10 script) và `metatrader/tools/adhoc/` (6 script).
- **Ghi chú:** `research_notes/mtapi.one SDK MT4 MT5/` (file 00–14, `nguon/`, `evidence/`, `graphify-out/` — đồ thị graphify chưa cập nhật các file 08–14).
- **Phiên Claude:** hai tác vụ nền cũ của phiên trước (`be2k81ttc`, `btyze1wbo`, chỉ là vòng chờ log) bị đánh dấu dừng khi phiên kết thúc; không ảnh hưởng.

---
## 11. Chỉ mục bằng chứng
- `evidence/orig_2026-10-13_*.log` — log gốc ngày thử: `t4_run` (T4), `t4b_run` (T4b), `t5_run`, `t5b_run`, `t6_run`, `t7_run`, `t7m_run` + `t7m2_run` (ký quỹ), `mt5_installer_exit` (mã thoát bộ cài sau khi tôi đóng).
- `evidence/rerun_2026-10-14_*.log` — chạy lại phần chỉ-đọc từ script đã lưu: `t1_t2_probe_read_only`, `t3_licence_relay`, `adhoc_deal_audit`, `adhoc_order_profit_check`, `adhoc_calibrate`, `servers_dat_parse`.
- Không còn log gốc trên đĩa cho: T1–T3 lần đầu, đo `order_profit` 1 lot, dump tài khoản thô, thống kê chi phí; kết quả của chúng nằm trong ghi chú 09, 10, 12 và các script tương ứng đã lưu.
- Mã: `metatrader/tools/mtapi_probe.py` (T1–T2), `mtapi_t3_licence.py`, `mtapi_t4_orders.py`, `mtapi_t4b_events.py`, `mtapi_t4c_gtc.py`, `mtapi_t5_chaos.py`, `mtapi_t5b_inflight.py`, `mtapi_t6_soak.py`, `mtapi_t7_surface.py`, `mtapi_t7_margin_truth.py` (bản cuối có thêm biến `MARGIN_FIRST`, `MARGIN_LO`, `MARGIN_CAP` sau lần chạy ký quỹ đầu); `metatrader/tools/adhoc/adhoc_*.py`.
- Tài liệu nhà cung cấp nguyên văn: `nguon/`. Mã băm của gói và DLL: file 07.
