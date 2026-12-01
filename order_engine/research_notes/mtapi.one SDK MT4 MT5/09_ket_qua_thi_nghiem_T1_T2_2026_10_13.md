# 09 — Kết quả thí nghiệm thật T1–T2 (2026-10-13)

Môi trường: OE10 (Windows Server 2022, Python 3.12.7), nằm ngoài repo tại `C:\Users\Administrator\mtapi_env\` (.NET 8.0.31 + venv `pmt5api` 1.0.0 + `pythonnet` 3.2.1). Script chỉ-đọc: `metatrader/tools/mtapi_probe.py` (không có lời gọi đặt/sửa/đóng/huỷ lệnh). Tài khoản: FxPro-MT5 Demo #592096639 (Hedging, USD, 1:30, 100 000). Mật khẩu và API key chỉ qua biến môi trường của đúng tiến trình, đầu ra đã che.

## 1. Đạt (đo thật)

| Mục | Kết quả |
|---|---|
| T1: nạp lõi trên Windows | **Đạt.** `wmt5api.dll` 3.1.0 nạp trên .NET 8.0.31, 0,6–1,5 s. Trước đây là "họ chưa kiểm chứng" |
| T2: đăng nhập | **Đạt.** `connect()` 2,81 s tới `103.188.80.16:443`; các bước SendLogin → SendAccountPassword → AcceptAuthorized → RequestTradeInfo. API key trial được dịch vụ license chấp nhận (không `LicenseError`) |
| Phiên | `company=FxPro Markets Ltd.`, Hedging, `trade_build=symbol_build=5830`, `server_utc_offset=+3:00`, `is_investor=False`, `can_trade=True`, `is_confirmed=True` |
| Tài khoản | USD, đòn bẩy 30, balance=equity=100 000, `account_type=demo` |
| Symbol | 2 110 symbol; `find_symbol` xử lý đúng; chi tiết bảng mục 2 |
| Giá, nến | quote đẩy về < 3 s sau kết nối; nến H1 GOLD đúng; phiên giao dịch có |
| Lịch sử | 30 ngày: 1 order + 1 deal (deal nạp tiền 100 000, type=Balance) |
| Đóng gọn | `disconnect()` chạy, tổng 5,3 s |

Điểm truy cập của `FxPro-MT5 Demo` (đọc từ `servers.dat` bằng `pmt5api.load_servers_dat`): `191.235.80.125, 52.143.145.97, 20.71.196.166, 52.230.0.234, 169.239.21.202, 103.188.80.16, 103.23.170.39, 103.217.160.82, 195.189.123.161 (443 và 1950), 103.84.169.36` — cổng 443. Từ OE10 cả 11 đều kết nối TCP được (28–353 ms; nhanh nhất `103.188.80.16` 28 ms). Cách lấy: `servers.dat` do người dùng tải bằng 3G rồi chép sang OE10 (Downloads), bản sao ở `mtapi_env\servers.dat`. Server khác trong file: `FxPro-MT5` (live ECN, `ecn-london.fxpro.com`), `FxPro-MT5 Live02/Live03`, `FxPro.Global-MT5 Live02`, `EFXPro-Live`.

## 2. Tên symbol FxPro MT5 so với cTrader của OE

| OE (symbol) | cTrader `broker_symbol` | **MT5 (đo)** | digits | stops tối thiểu | tiền lãi/lỗ |
|---|---|---|---|---|---|
| XAUUSD | XAUUSD | **GOLD** (`XAUUSD` không tồn tại) | 2 | 0 | USD |
| BTCUSD | BITCOIN | BITCOIN | 2 | 20 000 | USD |
| US30 | #US30 | #US30 | 2 | 100 | USD |
| US100 | #USNDAQ100 | #USNDAQ100 | 2 | 75 | USD |
| US500 | #USSPX500 | #USSPX500 | 2 | 50 | USD |
| GER40 | #Germany40 | #Germany40 | 2 | 100 | EUR |
| UK100 | #UK100 | #UK100 (còn #UK100_U26, _Z26) | 2 | 100 | GBP |
| JP225 | #Japan225 | #Japan225 | 2 | 10 | USD |
| FR40 | #France40 | #France40 | 2 | 100 | EUR |
| SP35 | #Spain35 | #Spain35 | 2 | 1000 | EUR |
| HK50 | #HongKong50 | #HongKong50 | 2 | 2000 | HKD |

Tất cả: lot 0,01 / bước 0,01 / tối đa 500, thực thi Market, `trade_mode=FullAccess`, `gtc="Cancelled"` (nhãn của mtapi — **chưa rõ có nghĩa là GTC thật hay "huỷ cuối ngày"**; nghiên cứu cũ yêu cầu từ chối symbol kiểu DAILY → phải đo bằng lệnh chờ thật ở T4).

## 3. Khẳng định trước đây nay đã có bằng chứng

- **#10 xác nhận cả ở lõi, không chỉ ở lớp Python:** đối tượng thô `wmt5api.Deal` chỉ có `Comment, Commission, ContractSize, Digits, Direction, ExpertId, Lots, OpenPrice, OrderTicket, PositionTicket, Price, Profit, StopLoss, Swap, Symbol, TakeProfit, Ticket, Time, Type` → **không có lý do đóng (SL/TP/stop-out) và không có phí (`fee`)** trong deal. `wmt5api.Order` có `Fee`, `CloseComment`, `FillPolicy`, `PlacedType`, `RequestId`, `ExpertId`, `StopLimitPrice` nhưng cũng không có trường "reason". Lý do đóng chỉ có thể lấy từ sự kiện `OrderUpdate.type` (OnStopLoss/OnTakeProfit/OnStopOut) hoặc `CloseComment`/`Comment` của order — **chưa kiểm** (cần một lệnh đóng thật, T4).
- Lõi khai báo sự kiện: `core_log` chỉ ghi vài dòng kết nối; **không thấy dòng nào về dịch vụ license** — số lượt gọi license chưa đo được bằng log (cần theo dõi kết nối mạng hoặc trỏ `WMTAPI_TOKEN_URL`, T3).

## 4. Điểm nghi ngờ mới (ĐÃ ĐƯỢC THAY THẾ: ký quỹ CFD đã đo từ server ở file 12 §1a và 14; "cần so với terminal" không còn cần)

- **`required_margin()` của CFD có vẻ sai theo cấp số 10^4.** Forex đúng: EURUSD 0,01 lot = 37,29 USD (tính tay: 0,01×100 000×1,11857/30 = 37,29). CFD thì nhỏ vô lý: GOLD 0,01 lot = **0,0042** USD (tính tay theo 1/30: ≈139), BITCOIN 0,0008 (≈27,8), #US30 0,0005 (≈17,3) — tỉ lệ ≈ 33 333 lần. Giá trị = `giá × contract × lots × 1e-6`. Có thể FxPro tính ký quỹ CFD theo hệ số riêng (không phải 1/đòn bẩy) nên **chưa chắc SDK sai**; tài liệu của họ ghi "a reference figure, not a sizing input". Cách kiểm: so với ký quỹ MT5 thật của 0,01 lot GOLD (hộp "New Order" hoặc `Symbol → Specification`) — người dùng có terminal MT5 đang đăng nhập đúng tài khoản này.
- `tick_value` (đơn vị "mỗi 1,0 giá × 1 lot") đúng với contract size: GOLD 100, BITCOIN 1, #US30 1, EURUSD 100 000.

## 5. Chưa kiểm chứng (cần các bước sau)

- T3: số lượt gọi license mỗi lần connect/nối lại, `RateLimited`, hành vi khi cắt mạng, nội dung request tới `auth5.mtapi.one`.
- T4: đặt lệnh chờ BUY/SELL STOP có SL/TP + expiration, market, đóng một phần, huỷ; `magic`/`comment` quay về; "gtc=Cancelled" nghĩa là gì; `fill_policy` "any" với lệnh STOP; lý do đóng.
- T5: chặn `auth5.mtapi.one` khi đang kết nối.
- T6: chạy dài, 4 login (vượt gói Solo 3 login).
- T7: so ký quỹ/P&L với terminal MT5.
- Đã dùng 1 suất login của trial (592096639). Chưa thử login thứ hai.
- Dùng mật khẩu **giao dịch** (không phải investor) cho bài thử chỉ-đọc; script không gọi hàm giao dịch nào.
