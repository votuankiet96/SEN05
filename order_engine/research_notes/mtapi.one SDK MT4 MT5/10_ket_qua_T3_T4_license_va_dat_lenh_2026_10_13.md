# 10 — Kết quả T3 (license) và T4 (đặt lệnh trên demo), 2026-10-13

> **ĐÍNH CHÍNH 2026-10-15 — đọc `16_THAY_LOP_NOI_BANG_GATEWAY_MTAPI_2026_10_15.md` mục 2.** Các số đo về `Deal.price`/`Deal.open_price` ở file này đúng với lõi ≤ 3.1.0, nhưng nhà cung cấp xác nhận đó là **lỗi đảo hai trường** (đã sửa ở lõi 3.1.1, 2026-10-13); trên lõi 3.1.2 `Deal.price` là giá khớp của chính deal và `Deal.open_price` là giá mở của vị thế. Chỗ nào ở dưới viết "không đảo"/"đã audit lại, không nhầm" là diễn giải quá tay. Lịch sử bên dưới giữ nguyên.

Môi trường như file 09. Script: `metatrader/tools/mtapi_t3_licence.py`, `mtapi_t4_orders.py`, `mtapi_t4b_events.py`. Tài khoản FxPro-MT5 Demo #592096639, chỉ GOLD, 0,01–0,02 lot, magic 424242/424243. Cuối mỗi lần chạy tài khoản sạch (0 vị thế, 0 lệnh chờ); số dư 100 000 → 99 999,52 (phí + trượt giá).

## 1. T3 — dịch vụ license (đo thật, qua trạm trung chuyển cục bộ)

Cách đo: `token_url` của `pmt5api` trỏ vào một trạm HTTP trên 127.0.0.1; trạm ghi lại rồi chuyển tiếp nguyên vẹn tới `https://auth5.mtapi.one` (không in giá trị key, dữ liệu bắt tay hay phản hồi). Lần chạy đầu trả 403 vì **trạm dùng `urllib` tự thêm `User-Agent: Python-urllib` mà Cloudflare chặn** — lỗi của trạm, không phải của mtapi; sửa bằng `http.client` thì chuyển tiếp trung thực và thành công.

| Điều đo | Kết quả |
|---|---|
| Số request mỗi `connect()` | **Đúng 1** (3 chu kỳ connect/disconnect → 3 request). Không có request nào khác trong phiên |
| Request | `POST /v1/token`, thân JSON ~1,3 KB, tiêu đề `X-Api-Key` (khớp key trial) + `X-Wmt-Sdk` + `Content-Type`; **không có User-Agent** |
| Thân request (tên trường) | `loginhash` (416 ký tự), `loginhashEx` (736 ký tự), `signData` (16 byte base64, đổi mỗi lần), `user` (số login), `clientBuild`=5500, `tradeBuild`=5830 |
| Mật khẩu broker có trong request? | **Không** (mật khẩu thô không xuất hiện ở đường dẫn, tiêu đề hay thân). Nhưng `loginhash`/`loginhashEx` là hai khối ~1,2 KB dẫn xuất từ bắt tay đăng nhập — nội dung không kiểm chứng được nếu không dịch ngược (bị cấm) |
| Phản hồi | `200`, ~55 byte JSON hai giá trị hex 64-bit (`v58`, `v86`), 250–300 ms |
| Thời gian connect | 0,9–1,2 s (lần lạnh đầu 2,8 s) |

**Ý nghĩa — CHỈ LÀ GIẢ THUYẾT (phần đo được: phản hồi gồm hai giá trị hex 64-bit và `connect()` thất bại khi license từ chối/không tới được, xem file 11; chưa đo rằng hai giá trị đó được dùng để hoàn tất phiên):** phản hồi license là hai số dùng để **hoàn tất phiên đăng nhập** chứ không chỉ "được phép / không được phép" (đủ nhỏ để là khoá/dấu xác nhận). Nghĩa là **dịch vụ mtapi.one nằm trong đường xác thực: không có nó thì không thể kết nối hoặc kết nối lại.** Giả thuyết "mtapi.one sập ⇒ không nối lại được" nay có cơ sở mạnh hơn nhưng **vẫn chưa được thử trực tiếp** (T5).

## 2. T4 — đặt lệnh trên demo (đo thật)

| Việc | Kết quả |
|---|---|
| BUY/SELL STOP + SL/TP + expiration `datetime` / `"gtc"` | Nhận. Đọc lại đúng giá, SL, TP, `magic`, `comment`, loại hạn |
| Hạn (`expiration`) | Server làm tròn **xuống phút**: yêu cầu 13:52:40 → lưu 13:52:00. Đã hết hạn thật, sự kiện `Expired` tới (xem mục 3). Lệnh `"gtc"` còn sống sau 160 s |
| `fill_policy` cho lệnh chờ | Mặc định và `"any"` → **FlashFill**, được nhận. `"fok"` và `"ioc"` → bị từ chối `UNSUPPORTED_FILLING_MODE` (10030) |
| `fill_policy` cho lệnh market | Mặc định → `FillOrKill`, khớp tốt (Market execution) |
| STOP sai phía (BUY STOP dưới giá) | Từ chối `INVALID_PRICE` (10015) |
| Sửa lệnh chờ (giá, SL, TP) | Được; state `Started` → `Placed`; `modify()` trả `None` |
| Huỷ lệnh chờ | Được; `cancel()` trả Order state=Cancelled |
| Market 0,02 lot + SL/TP tuyệt đối | Khớp, vị thế thấy ngay trong `positions()` (trong cùng giây), `magic`/`comment` đúng |
| Sửa SL của vị thế | Được |
| Đóng một phần 0,01 / 0,02 | Được; **ticket vị thế giữ nguyên**; deal đóng mang `comment` ta đặt cho lệnh đóng |
| Đóng hết | Được, nhưng `close()` trả một `Order` rỗng (#0) → không dùng giá trị trả về, dùng sự kiện/lịch sử |
| `magic` | **Giữ trên cả deal vào và deal ra** (kể cả deal do broker tạo khi SL/TP chạm) → lọc theo magic sau restart dùng được |
| Giới hạn tốc độ broker | Sau ~13 yêu cầu trong ~9 s: `TOO_MANY_TRADE_REQUESTS` (10024). Giãn ≥3 s thì không bị |
| Phí | -0,04 USD mỗi 0,01 lot GOLD mỗi chiều (field `commission`, `fee`=0) |

## 3. Chuỗi sự kiện và LÝ DO ĐÓNG (trả lời #10)

**Lý do đóng có, nhưng không phải trường riêng.** Có 3 nguồn, đều đo được:
1. Sự kiện `OnStopLoss` / `OnTakeProfit` trên ticket vị thế (kèm `close_price`, `profit`).
2. `Order.close_comment` ở lịch sử: `'[sl 4180.72]'`, `'[tp 4180.72]'`.
3. `comment` của **deal đóng**: cũng `'[sl 4180.72]'` / `'[tp 4180.72]'` (quy ước chuẩn của MT5). Đóng tay thì là comment ta đặt (`mtapi-t4-cl`) hoặc rỗng.
(Chưa quan sát được `[so …]` stop-out hay lý do "đóng bằng tay trên terminal".)

Thứ tự sự kiện **không cố định** — listener không được phụ thuộc thứ tự:
- Lệnh chờ: `Started, PendingOpen` → (sửa) `PendingModify` → (huỷ) `Cancelling, PendingClose`.
- Hết hạn: `PendingModify` (không đổi gì) rồi `Expired`; lúc này `comment` của lệnh bị **ghi đè** thành `'expired [2026.10.13 13:52]'` (nhận diện lệnh bằng comment sẽ hỏng; `magic` thì còn).
- Market mở: BUY ra `Started, Filled, MarketOpen`; SELL ra `Started, MarketOpen, Filled`.
- SL/TP chạm: `MarketModify` (cập nhật lãi/lỗ), lệnh đóng do broker tạo ra có ticket mới và comment `[sl …]`/`[tp …]` (`Started`, `Filled`), rồi `OnStopLoss` / `OnTakeProfit` trên ticket vị thế gốc.
- SELL bị SL ở 4180,72 nhưng đóng ở 4180,89 → có **trượt giá khi SL** (broker market-execution).

## 4. Bẫy dữ liệu phát hiện

- **`Deal.price` KHÔNG phải giá khớp của deal; giá khớp nằm ở `Deal.open_price`** (đã audit lại lúc 2026-10-13, 9 deal GOLD trên demo hedging; lần ghi đầu viết "đảo tên" là diễn đạt chưa chính xác). Quy luật đo được:
  - deal **vào** (In): `price` = 0,0; `open_price` = giá khớp vào (trùng `Order.open_price`) — 4/4 deal;
  - deal **ra** (Out): `price` = giá mở của VỊ THẾ (không phải giá khớp của deal ra); `open_price` = giá khớp của deal ra — 5/5 deal;
  - nói gọn: `open_price` luôn là giá khớp của chính deal đó; `price` chỉ là giá tham chiếu của vị thế ở deal ra, và bằng 0 ở deal vào. Tên trường gây hiểu lầm vì "open_price" của deal ra là giá đóng.
  - Kiểm chứng số học (độc lập với tên trường): lãi = ±(giá ra − giá vào) × 100 × lot. Giả định "open_price là giá ra" khớp lãi do server tính ở **cả 5/5** deal ra; giả định ngược lại ra đúng số tiền nhưng **trái dấu** ở cả 5.
  - Đối chiếu chéo: `Order.close_price` (lịch sử) khớp `open_price` của deal ra khi đóng một lần (4180,74; 4180,89; 4180,72). Khi đóng từng phần, `Order.close_price` là **trung bình** các lần đóng (4180,43 = (4180,36 + 4180,50)/2) chứ không phải giá lần đóng cuối.
  - **Chưa kiểm:** lý do kỹ thuật (cần tài liệu `wmt5api.xml` trong dashboard hoặc hỏi nhà cung cấp; giả thuyết [suy]: giao thức MT5 có hai trường giá cho deal — giá khớp và giá vị thế — và SDK đặt tên chúng lệch), deal vào do lệnh CHỜ khớp, close-by, tài khoản netting, symbol khác GOLD.
  - **Tác động lên mã OE hiện có:** `metatrader/src/engine/listener.py` dùng `deal.price` cho giá khớp vào (dòng 178–205: slippage, rủi ro thực, `fill_price`) và giá đóng (dòng 232–246). Chuyển sang mtapi mà không đổi thì giá khớp vào = 0 (slippage và rủi ro thực sai hoàn toàn) và giá đóng = giá mở.
- `close_price` đôi khi có nhiễu dấu phẩy động (`4180.429999999999`) → làm tròn theo `digits` trước khi so sánh.
- `Order.state` của vị thế vẫn `Started` trong lịch sử dù đã đóng (đúng như README cảnh báo).
- Sự kiện `Started` có `open=0.0`; chỉ `MarketOpen`/`Filled` mang giá khớp.

## 5. Còn mở

- `gtc=Cancelled` có nghĩa lệnh GTC bị xoá cuối ngày không: cần để lệnh `gtc` có SL/TP qua mốc đổi ngày của server (UTC+3, 00:00) rồi xem (T4c, 1 ngày).
- Đóng bằng tay trên terminal, stop-out, close-by: chưa thử.
- T5: chặn auth host khi đang kết nối / nối lại.
- T6: 4 login, chạy dài; T7: so ký quỹ CFD với terminal (nghi `required_margin` CFD sai ~33 333 lần — file 09 §4).
- Rate limit license (số lượt/phút): chưa đo; chưa làm `RateLimited` có chủ đích.
