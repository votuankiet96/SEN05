# 08 — Mức độ bằng chứng của từng rủi ro; mtapi thay phần nào; kế hoạch triển khai & kiểm chứng

Ngày: 2026-10-12. Lý do có file này: người dùng hỏi "chưa chạy thì sao biết rủi ro là thật". Đúng — file 00/06 trộn lẫn nhiều mức bằng chứng. File này tách rõ, và nêu cách kiểm chứng từng điểm.

## 1. Bốn mức bằng chứng

| Mức | Nghĩa | Đáng tin tới đâu |
|---|---|---|
| **Đo** | tôi đo trực tiếp trên máy/mạng hôm nay | chắc chắn cho thời điểm đo |
| **Mã** | đọc trong mã Python wrapper của chính họ (`nguon/*/src`) | chắc chắn cho lớp Python; lõi DLL có thể khác |
| **Họ khai** | tài liệu/changelog của nhà cung cấp, chưa ai kiểm | tin được tới mức tin nhà cung cấp |
| **Suy** | tôi suy luận | giả thuyết, phải thí nghiệm |

## 2. Từng rủi ro đã nêu — mức bằng chứng và cách kiểm

| # | Khẳng định | Mức | Bằng chứng / cách kiểm |
|---|---|---|---|
| 1 | Mỗi `Connect()`/tự nối lại gọi dịch vụ license | **Họ khai** | LICENSING.md. Kiểm: bật `enable_core_logging()` + theo dõi kết nối mạng tới `auth5.mtapi.one` trong lúc connect/reconnect (T2) |
| 2 | mtapi.one sập ⇒ **không nối lại được** broker | **Suy** (từ 1) | Họ khai "phiên đang mở không bị ảnh hưởng tới khi rớt". Kiểm: T5 (chặn auth host bằng firewall trên máy thử, rồi cắt kết nối broker) |
| 3 | Gửi số login, **không** gửi mật khẩu | **Họ khai** | SECURITY.md. Kiểm một phần: trỏ `WMTAPI_TOKEN_URL` tới listener cục bộ với key giả, xem nội dung request (T3b) |
| 4 | Windows chưa được kiểm chứng | **Họ khai** (README "Known limitations") | Rủi ro thật chỉ biết khi chạy: T1 |
| 5 | OE10 chưa có .NET, chưa có pythonnet | **Đo** | `dotnet` không có; `%ProgramFiles%\dotnet` không có; `import clr` thất bại; Python 3.12.7 |
| 6 | Cài được trên Windows Python 3.12 | **Đo** (một phần) | PyPI: `pythonnet 3.2.1` (cp311–cp315, none-any), `clr_loader 0.3.1`; `dotnet-install.ps1` tải được (HTTP 200) → cài .NET runtime **vào thư mục riêng, không cần admin** được |
| 7 | Tài nguyên OE10 | **Đo** | 2 CPU (đã bão hoà theo ghi nhớ 2026-10-12), RAM trống 2,75 GB, ổ C trống 14,7 GB. Họ khai ~150–200 MB RAM/tiến trình |
| 8 | Dịch vụ license sau Cloudflare, chứng chỉ hợp lệ | **Đo** | `auth5/auth4.mtapi.one` → Cloudflare, `/` = 404; cert CN=mtapi.one, Google Trust Services WE1, hạn 2026-08-17 → 2026-11-15 |
| 9 | MT4 không có magic | **Mã** | `pmt4api/_trading.py`: `_check_magic` ném `InvalidRequestError` khi `magic≠0`; lý do ghi trong `_NO_MAGIC` |
| 10 | `Deal` **không có lý do đóng (SL/TP/stop-out) và không có `fee`** | **Mã** (mới phát hiện) | `pmt5api/models.py` `Deal._from_core` chỉ đọc Ticket, OrderTicket, PositionTicket, Symbol, Type, Direction, Time, Price, OpenPrice, StopLoss, TakeProfit, Lots, Profit, Commission, Swap, ContractSize, Digits, Comment, ExpertId. Lý do đóng chỉ có trong **sự kiện** `OrderUpdate.type` (OnStopLoss/OnTakeProfit/OnStopOut). Đối tượng lõi (`client.raw`) có thể có thêm trường — kiểm bằng phản chiếu .NET lúc chạy (T4), không cần dịch ngược |
| 11 | Kiểu khớp không có `RETURN` | **Mã** | `pmt5api/_trading.py` `_FILL = {fok, ioc, flash, any}`; "Any" = mặc định của symbol (họ khai). `metatrader/` dùng `ORDER_FILLING_RETURN` cho lệnh chờ → kiểm "any" có được broker nhận cho buy_stop/sell_stop không (T4) |
| 12 | Không bao giờ tự gửi lại lệnh; timeout = có thể đã khớp | **Mã** + Họ khai | docstring `_trading.py` |
| 13 | Một tiến trình chỉ nạp một lõi | **Mã** | `_runtime.load` |
| 14 | Lỗi đụng tiền trong lịch sử (cent ×100, FillPolicy→FOK…) | **Họ khai** (changelog) | Đã sửa theo họ; kiểm lại trên tài khoản của ta: T7 |
| 15 | Giao thức tự hiện thực, rủi ro theo build server | **Suy** (từ changelog 2.6.1 + câu "not affiliated with MetaQuotes") | Kiểm được một phần: đọc `trade_build`/`symbol_build` của server thử |
| 16 | Rate limit license chưa biết con số | **Đo** (tài liệu không ghi số) | Hỏi nhà cung cấp (T0) hoặc đo có kiểm soát (T2) |
| 17 | `LICENSE.txt` của MT4 trùng bản MT5 | **Đo** (`cmp` giống từng byte) | — |
| 18 | Điều khoản broker có cho client không chính thức không | **Suy** | Hỏi broker (T0) |

Kết luận phần này: chắc chắn được 9 điểm (đo/mã); số còn lại là họ khai hoặc suy luận, và **rủi ro lớn nhất (#2) vẫn là giả thuyết** cho tới khi làm T5.

## 3. mtapi thay phần nào trong repo?

**Không thay `ctrader/`.** cTrader là nền tảng khác (Spotware Open API, protobuf, OAuth). mtapi chỉ nói giao thức MT4/MT5 [họ khai]. Tài khoản cTrader (FxPro cTrader của OE10) không đăng nhập được qua mtapi. "Thay cTrader bằng mtapi" thực chất là **đổi sang tài khoản MT5 ở broker** — quyết định kinh doanh, không phải đổi thư viện. `ctrader/` vẫn là hệ thống của các tài khoản cTrader.

**Thay đúng một lớp trong `metatrader/`** [đo, đọc mã 2026-10-12]:
- `metatrader/` là OF-MT5 viết cho gói `MetaTrader5` chính thức (cần terminal). Gói đó **chỉ được import ở `src/engine/connection.py`** (447 dòng): lớp `Connection` bọc các hàm trùng tên SDK — `account_info`, `symbol_info`, `symbol_info_tick`, `order_calc_profit`, `order_send(request)`, `orders_get`, `positions_get`, `history_orders_get`, `history_deals_get` — và trả **nguyên kết quả của SDK**.
- Nhưng các module khác dùng **hằng số và hình dạng dữ liệu của gói chính thức**: `orders.py` (260 dòng: request dict, `TRADE_ACTION_*`, `ORDER_FILLING_RETURN`, `TRADE_RETCODE_*`), `listener.py` (341 dòng: **polling** deal từ con trỏ, `DEAL_ENTRY_IN/OUT`, `DEAL_REASON_SL/TP/SO…`), `converter.py` (294: trường `symbol_info`, `SYMBOL_FILLING_*`, `SYMBOL_EXPIRATION_*`), `sizing.py` (195: `order_calc_profit`).
- Giữ nguyên được: `posman.py`, `state.py`, `discord.py`, `log.py`, phần lớn `configuration.py`, `main.py`, `strategies/combo/adapter.py`.

**Lưu ý quan trọng** [đo]: `metatrader/` là bản đông cứng ~2026-10-03 — state SQLite, chỉ có `combo`. Còn `ctrader/` đã tiến xa hơn: ledger Redis `L_OE_*`, `de_signal.py`, `macross`, journal, alerts. Muốn chạy MT5 với logic **hiện tại** của OE thì phải đồng bộ phần đó sang trước, hoặc dựng gateway MT5 vào cấu trúc của `ctrader/`.

## 4. Ba cách tích hợp

| | Cách | Ưu | Nhược |
|---|---|---|---|
| A | Viết `connection_mtapi.py` giả lập đúng bề mặt `MetaTrader5` mà `metatrader/` đang dùng (hàm cùng tên, trả namedtuple cùng trường, hằng số cùng giá trị) | Giữ nguyên 535 test + các module; thay nhỏ nhất | Phải **giả lập** thứ mtapi không có: `DEAL_REASON` (lấy từ sự kiện hoặc comment `[sl …]`/`[tp …]` — cần kiểm), `fee` của deal, `ORDER_FILLING_RETURN`→`any`, epoch↔datetime giờ server; vẫn polling (bỏ phí lợi thế sự kiện) |
| B | Viết lại `listener` theo sự kiện `on_order_update` + đối soát bằng `history()` khi khởi động | Dùng đúng thế mạnh mtapi; đóng-khi-offline vẫn bắt được qua history | Mất lý do đóng cho deal xảy ra lúc tắt (mục 2 #10) trừ khi raw có; viết + test lại listener |
| C | Gateway MT5-mtapi cắm vào cấu trúc `ctrader/` (Redis ledger, de_signal, posman mới) | Một codebase, logic mới nhất | Việc lớn nhất; đụng thư mục LIVE |

Đề xuất [suy]: **làm thí nghiệm T1–T5 trước, chưa viết mã**. Kết quả T4 (raw có lý do đóng không, "any" có chạy cho lệnh STOP không) quyết định A hay B. C chỉ nên làm khi đã chốt dùng MT5 cho tiền thật.

## 5. Thí nghiệm — cần gì từ người dùng

| # | Việc | Cần |
|---|---|---|
| T0 | Hỏi nhà cung cấp: rate limit, số login của trial, SLA auth, đã có ai chạy Windows chưa, LICENSE MT4; hỏi broker về client không chính thức | người dùng hoặc tôi soạn email |
| T1 | Môi trường cô lập: .NET 8 runtime cài vào **thư mục riêng** (`dotnet-install.ps1 -Runtime dotnet -InstallDir …`), venv riêng `pip install pythonnet pmt5api`, chạy `python -m pmt5api` | chọn host; cho phép chạy binary đóng của nhà cung cấp |
| T2 | Connect bằng **mật khẩu investor (chỉ đọc)** tới demo MT5: account, symbols, quote, bars; đếm lượt license, đo thời gian | tài khoản demo MT5 (login, investor password, host:port); dùng 1 suất login của trial |
| T3 | (a) đổi tham số `connect_timeout`, cắt mạng → xem auto-reconnect; (b) `WMTAPI_TOKEN_URL` → listener cục bộ, key giả → xem request chứa gì | như T2 |
| T4 | Mật khẩu trading trên demo: buy_stop/sell_stop + SL/TP + expiration, fill `any`; market + SL/TP; partial close; cancel; xem `magic`/`comment` quay về; xem trường của `client.raw` deal (có `Reason`/`Fee` không) | password trading của demo |
| T5 | Chặn `auth5.mtapi.one` bằng firewall khi đang kết nối → phiên có sống không; cắt broker → nối lại có bị chặn không; mở chặn → hồi phục | quyền admin trên máy thử (không làm trên OE10 LIVE) |
| T6 | Chạy 24–72 h, 4 login trong 1 tiến trình | 4 suất login (vượt gói Solo) |
| T7 | So `tick_value`/`order_profit`/`account()` với terminal MT5 thật | có terminal MT5 để đối chiếu |

Chọn host [suy]:
- **OE10** — có sẵn, nhưng là máy LIVE (cTrader token, mật khẩu Redis), 2 CPU đã bão hoà; chạy binary đóng ở đây là rủi ro bảo mật; T5 cần firewall → không làm ở đây.
- **VM OF12 (10.11.12.12)** — đang dừng từ 2026-10-06, có SSH/WinRM, tách khỏi OE LIVE → phù hợp nhất cho T1–T6 trên Windows.
- **Linux** (nền tảng duy nhất họ kiểm chứng) — nếu có máy; hữu ích để tách "lỗi do Windows" khỏi "lỗi do SDK".
