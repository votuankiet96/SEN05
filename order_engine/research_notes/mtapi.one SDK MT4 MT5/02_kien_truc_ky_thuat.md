# 02 — Kiến trúc kỹ thuật: lõi .NET + vỏ Python

Nguồn: `nguon/pmt5api/README.md`, `pyproject.toml`, `src/_runtime.py`, `src/client.py`, `src/_events.py`, `src/_streams.py`, `src/_session.py`, `src/_trading.py`, `core_docs/*`, `nguon/website/docs_mtapi.one.txt`.

## 1. Hình dung bằng một câu

`Chương trình của ta (Python)` → `pmt5api` (lớp dịch tên/kiểu/lỗi, ~3.100 dòng Python) → `pythonnet` → **.NET runtime (CoreCLR)** → `wmt5api.dll` (lõi kín, nói giao thức MT5) → TCP tới **server broker**; kèm 1 request HTTPS tới **auth5.mtapi.one** mỗi lần kết nối.

```
 bot Python ──► pmt5api.Client ──► pythonnet ──► CoreCLR ──► wmt5api.dll ──TCP (giao thức MT5)──► server broker
                                                                  │
                                                                  └─HTTPS X-Api-Key──► auth5.mtapi.one (license)
```

So sánh với gói `MetaTrader5` chính thức (nghiên cứu cũ, `MT5 Open API/01`): `bot ──IPC──► terminal64.exe (cùng máy, cùng phiên Windows) ──► broker`. mtapi **thay thế chính terminal**.

## 2. Lõi .NET [nêu]

| | MT5 | MT4 |
|---|---|---|
| DLL | `wmt5api.dll` (249 344 byte trong wheel) | `wmt4api.dll` (89 088 byte) |
| Namespace / lớp chính | `wmt5api` / `MT5API` | `wmt4api` / `MT4API` (+ `OrderClient`) |
| Phiên bản trong wheel 1.0.0 | 3.1.0 (LICENSING.md "Applies to wmt5api 3.1.0") | 3.2.0 (đầu changelog) |
| Target | .NET Standard 2.0, "pure-IL, Linux/Windows-portable" | như MT5 |
| Tài liệu đi kèm (dashboard) | `wmt5api.xml` (IntelliSense), `Sample.cs`, `sizing.cs`, `MIGRATION.md` | `wmt4api.xml`, Sample |
| Thành phần bên thứ ba biên dịch vào | ProxySocket (SOCKS), SHA-256, MD5 (RSA), AsyncAutoResetEvent; một hiện thực **LZO1X** cho bản ghi nén của giao thức | (xem THIRD-PARTY-NOTICES của MT4) |

Tích hợp .NET: tải DLL từ dashboard, `<Reference Include="wmt5api"><HintPath>wmt5api.dll</HintPath></Reference>`, đặt `wmt5api.xml` cạnh DLL [nêu].

Lõi tự làm (theo tài liệu): bắt tay đăng nhập MT4/MT5, failover sang các máy trong cụm server của broker (chỉ **sau khi** đã tới được host đầu tiên — không cứu được host chính chết), ping giữ kết nối, phát hiện "im lặng" (`NoServerMessagesTimeout`, ~30 s), watchdog tự nối lại (backoff + jitter, MT4 trần 60 s), đăng ký lại symbol, cache tài khoản/lệnh/quote, chuyển đổi tiền tệ (tick value, margin, P/L kể cả tài khoản cent), sizing có bằng chứng, dựng nến khung lớn từ nến M1.

## 3. Gói Python [nêu, pyproject + _runtime.py]

- Build bằng `hatchling`; phụ thuộc duy nhất **`pythonnet>=3.0.3`**; tuỳ chọn `pandas`.
- Python ≥3.9 (đã thử 3.9, 3.12, 3.13). Classifier OS: chỉ `POSIX :: Linux`.
- Ba dạng phát hành mỗi gói:
  - `py3-none-manylinux_2_28_x86_64.whl` (~33,7 MB): mã Python + DLL + **.NET 9.0.16 runtime** (`_dotnet/`) → không cần cài gì thêm trên Linux.
  - `py3-none-any.whl` (~195 KB MT5 / 135 KB MT4): mã Python + DLL, **cần .NET 8+ cài sẵn**.
  - sdist `.tar.gz`: mã Python + ví dụ, **không có DLL** (bị loại khỏi sdist).
- Thứ tự tìm DLL: `dll_path=` → biến `WMTAPI_DLL` (MT4: `WMT4API_DLL`) → DLL kèm wheel (`_native/`). Đường dẫn được chỉ định mà không tồn tại = lỗi (không âm thầm thay) [nêu, `find_dll`].
- Thứ tự tìm .NET: `DOTNET_ROOT` → runtime kèm wheel → `dotnet` trên PATH, `~/.dotnet`, `/usr/share/dotnet`…, `%ProgramFiles%\dotnet`. Linux không có ICU → tự bật `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1` [nêu, `_ensure_dotnet_root`].
- Nạp: `pythonnet.load("coreclr")` → `Assembly.LoadFrom(dll)` → `clr.AddReference("wmt5api")` → `import wmt5api`. **Một tiến trình chỉ nạp được một lõi**; nạp DLL khác sau đó = `CoreNotFoundError` [nêu, `load`].
- Né xung đột tên: nếu thư mục làm việc có folder tên `wmt5api` thì tạm gỡ khỏi `sys.path` khi import [nêu].
- `python -m pmt5api` in ra những gì đã cài và vị trí tài liệu lõi; MT4 có thêm `--connect` để thử đọc tài khoản.

## 4. Cấu trúc mã Python (MT5) — `nguon/pmt5api/src/`

| File | Dòng | Vai trò |
|---|---|---|
| `client.py` | 129 | `Client` ghép từ các mixin; `Proxy`; nhận mọi tham số cấu hình, đổi giây→ms, đặt lên đối tượng lõi |
| `_session.py` | 175 | `connect`/`disconnect` (+ async, context manager), thông tin phiên (`server_time`, `server_utc_offset`, `account_method`, `can_trade`…) |
| `_market.py` | 296 | symbol, phiên giao dịch, quote, subscribe, tick value, bars |
| `_account.py` | 146 | account, orders/positions, history, summary, equity curve |
| `_risk.py` | 116 | calibrate money scale, lots_for_risk, required_margin, order_profit |
| `_trading.py` | 367 | buy/sell/place_order/modify/close/cancel (sync, `_async` + request id, `a*` awaitable); kiểm tra đầu vào (`finite`), map fill policy, expiration; `magic` → tham số lõi `expertID` |
| `_events.py` | 147 | đăng ký callback lên sự kiện .NET, iterator sync/async |
| `_streams.py` | 238 | `_Dispatcher` (1 luồng/1 client, hàng đợi, bỏ cũ nhất khi >20 000), `_QueueIterator`, `_AsyncQueueIterator` |
| `models.py` | 522 | dataclass bất biến: `Quote`, `SymbolInfo`, `AccountInfo`, `Order`, `Deal`, `OrderUpdate`, `OrderProgress`, `LotSizing`… (`_from_core` chụp lại giá trị từ đối tượng .NET) |
| `errors.py` | 150 | cây lỗi `WmtError` + `translate()` từ ngoại lệ .NET |
| `_util.py` | 78 | decorator `@translated`, chuyển thời gian, kiểm tra số hữu hạn, enum |
| `_runtime.py` | 154 | tìm/nạp .NET + DLL (mục 3) |
| `_coverage.py` | 216 | `COVERAGE`: bảng từng thành viên C# → Python (test fail nếu lõi thêm thành viên chưa ánh xạ) |
| `bars.py`, `frames.py`, `servers.py`, `diagnostics.py` | | dựng nến, pandas, `servers.dat`, chuyển log lõi sang `logging` |

MT4 (`nguon/pmt4api/src/`) cùng bố cục, ~2.990 dòng.

## 5. Mô hình luồng và sự kiện [nêu]

- Callback **chạy trên luồng worker của lõi** được chụp lại thành snapshot rồi giao cho **một luồng dispatcher duy nhất mỗi client**, tuần tự, đúng thứ tự đến → không cần khoá giữa các callback; callback chậm không làm nghẽn kết nối.
- Tụt sau >20 000 sự kiện → bỏ cái cũ nhất, ghi warning, đếm ở `events_dropped`. Exception trong callback bị log và nuốt.
- Iterator (`quotes()`, `order_updates()`, bản async) gắn ngay khi tạo, bỏ phần tử cũ nhất khi đầy (`maxsize` 10 000 quote / 1 000 order update).
- Một `Client` = một kết nối broker. Gọi từ nhiều luồng được, **nhưng lệnh giao dịch không được xếp hàng/tuần tự hoá** — hai luồng cùng thao tác một ticket là trách nhiệm của ta.
- asyncio: các hàm `a*` chạy bản đồng bộ trên thread pool; huỷ `await` **không thu hồi** request đã gửi.

## 6. Thời gian [nêu]

- Mọi `datetime` là **naive, theo giờ server broker**. `server_utc_offset` cho độ lệch UTC.
- MT4: độ lệch UTC đọc **một lần mỗi phiên** → qua mốc đổi giờ mùa hè, `server_time`/`bars(end=now)`/expiration tương đối lệch 1 giờ cho tới khi kết nối lại.
- Nến: server gửi M1; khung lớn dựng từ M1 theo lịch server (ngày bắt đầu 00:00 server, H4 ở 00/04/08…, tuần từ Chủ nhật). Không look-ahead; nến cuối có thể đang hình thành.

## 7. Kiểm chứng nhà cung cấp tự công bố [nêu]

- MT5: chạy trên demo thật từ container sạch không .NET: connect + license (cả đường HTTPS production), account, symbols, quotes, bars, history, sizing, summary, equity, đặt lệnh đủ loại (market, pending, stop-limit+expiration, modify, partial close, close-by, cancel, async), magic đi vòng qua mọi deal, lệnh bị từ chối, proxy SOCKS5/HTTPS, rớt mạng 2 lần, broker từ chối một lúc, link im lặng. **Chạy 3 giờ không người**: 5 symbol, 147 732 tick, 179 lần đọc tài khoản, 17 lần tải nến + 17 lịch sử, 17 lệnh chờ đặt/huỷ, cắt kết nối 4 lần (phục hồi 2,0–2,5 s), không lỗi; RAM ~200 MB ổn định.
- MT4: 3 broker (Exness, ICMarkets, DPrime, đều market-execution), failover từ primary chết sang backup; chạy 3 giờ (212 333 tick, cắt 3 lần phục hồi 3,7–4,0 s, im lặng 2 lần) + 90 phút bản phát hành (7 vị thế thật mở/đóng, 10 lệnh bị `TRADE_DISABLED`), RAM ~145 MB.
- **Chưa kiểm chứng**: Windows, macOS, arm64, musl; **tài khoản netting** (MT5); chứng chỉ client, common key, `request_demo_account`; MT4: investor mode và requote chưa gây ra thật.
