# 15 — Phân tích nhánh "lỗi SDK": cái nào là lỗi thật, cái nào không (2026-10-14)

> **ĐÍNH CHÍNH 2026-10-15 — đọc `16_THAY_LOP_NOI_BANG_GATEWAY_MTAPI_2026_10_15.md` mục 2.** Các số đo về `Deal.price`/`Deal.open_price` ở file này đúng với lõi ≤ 3.1.0, nhưng nhà cung cấp xác nhận đó là **lỗi đảo hai trường** (đã sửa ở lõi 3.1.1, 2026-10-13); trên lõi 3.1.2 `Deal.price` là giá khớp của chính deal và `Deal.open_price` là giá mở của vị thế. Chỗ nào ở dưới viết "không đảo"/"đã audit lại, không nhầm" là diễn giải quá tay. Lịch sử bên dưới giữ nguyên.

Viết cho: người cần hiểu chính xác các điểm bất thường đã thấy ở SDK mtapi, và mức độ nghiêm trọng thật của từng điểm.
Nguyên tắc như file 14: chỉ ghi điều có bằng chứng. **[N]** = nhà cung cấp nói (tài liệu/mã gói); **[Đ]** = tôi đo (log trong `evidence/`); **[M]** = đọc từ mã Python của gói hoặc mã OE trong repo.

## 0. Kết luận trước

Bản tổng hợp trước (file 14, mục 6.1) gộp 13 điểm dưới tiêu đề "Ở phía mtapi/SDK" và bị hiểu là 13 "lỗi". **Không đúng.** Sau khi đối chiếu từng điểm với tài liệu và mã của chính nhà cung cấp:

| Nhóm | Số điểm | Nghĩa |
|---|---|---|
| **A. Lỗi thật** — giá trị SDK trả mâu thuẫn với lời nhà cung cấp tự viết và với số đo từ server | **1 (ký quỹ)** + 1 lỗi đóng gói nhỏ (LICENSE.txt của MT4) | cần tránh dùng |
| **B. Hành vi không có tài liệu / tên trường dễ gây hiểu lầm** — không mâu thuẫn với tài liệu nhưng khác thông lệ hoặc khó đoán | 3 | cần biết trước khi viết code |
| **C. Đã ghi trong tài liệu hoặc là giá trị mặc định** — không phải lỗi | 6 | chỉ cần đọc tài liệu |
| **D. Không phải SDK** — do server/broker | 2 | — |
| **E. Chưa giải thích được** | 2 | ghi nhận |

Tức là chỉ **một** điểm (ký quỹ) là lỗi thật có ảnh hưởng; phần còn lại tôi đã gọi là "lỗi" quá tay.

## 1. Bảng phân loại

| # | Hiện tượng | Nhóm | Căn cứ phân loại | Bằng chứng |
|---|---|---|---|---|
| 1 | Ký quỹ CFD (`required_margin`, `account().margin / free_margin / margin_level`) thấp hơn server hàng chục nghìn lần (GOLD, BITCOIN, #US30, #USNDAQ100) hoặc 5–15 lần trở lên (6 chỉ số còn lại, chặn dưới); Forex đúng | **A** | Tài liệu [N] viết `required_margin` "computed as the terminal does" và `AccountMarginLevel` "the ratio the terminal shows"; số đo [Đ] mâu thuẫn | mục 2 |
| 2 | `LICENSE.txt` trong gói MT4 giống hệt từng byte bản MT5 (tiêu đề "wmt5api — Commercial SDK License") | **A** (nhỏ) | Gói MT4 mang giấy phép của sản phẩm khác; không ảnh hưởng chức năng | `cmp` 2026-10-12 |
| 3 | `Deal.price` = 0,0 ở deal vào, = giá mở của vị thế ở deal ra; giá khớp thật của deal nằm ở `Deal.open_price` | **B** | Tài liệu [N]/mã [M] **không mô tả** hai trường này (chỉ có tên và kiểu); tên trái với thông lệ MetaTrader chuẩn (`DEAL_PRICE` là giá khớp) | `rerun_…adhoc_deal_audit.log` |
| 4 | `close()` trả `Order` khác nhau: đóng một phần → lệnh có ticket của vị thế, `lots` = phần đã đóng; đóng hết → `Order` rỗng (ticket 0, lots 0, magic 0, chỉ có `close_comment`) | **B** | Docstring [M] chỉ ghi `-> Order`, không nói `Order` đó là gì; hai trường hợp cho hai dạng giá trị | `rerun_…adhoc_sdk_behaviour.log` (P3) |
| 5 | `Order.close_price` của vị thế đóng làm hai lần = trung bình hai lần đóng (4 180,43 = (4 180,36 + 4 180,50)/2); có nhiễu dấu phẩy động `4180.429999999999` | **B** | Không có tài liệu về ý nghĩa; nhiễu dấu phẩy động là bình thường với số thực | `rerun_…adhoc_deal_audit.log` |
| 6 | `closed_orders()` sau 70 s offline chỉ có 1 trong 2 lệnh vừa đóng | **C** | Tài liệu [N]: "The orders this session has seen close (a rolling cache of about ten). For anything older use `history`." Đo thêm [Đ]: sau 12 chu kỳ mở/đóng trong cùng phiên, `closed_orders()` giữ đúng **10** lệnh, mất 2 lệnh cũ nhất → đúng như tài liệu | `rerun_…adhoc_sdk_behaviour.log` (P4) |
| 7 | Không có sự kiện phát bù sau khi nối lại | **C** | Tài liệu [N] (README "Staying connected"): "After a reconnect, re-query `account()` and `orders()`; subscriptions are restored, cached snapshots are not." | `orig_…t5b_run.log` |
| 8 | Sự kiện nhiều và thứ tự thay đổi (BUY: `Started, Filled, MarketOpen`; SELL: `Started, MarketOpen, Filled`; `Started` có `open=0.0`) | **C** | Chỉ xảy ra khi bật `all_order_updates=True`; tài liệu [N]: cờ này "also receive the intermediate Started / Filled / Cancelling states". Với **cấu hình mặc định** [Đ]: lệnh chờ ra đúng `PendingOpen → PendingModify → PendingClose`; market ra đúng `MarketOpen → MarketClose`, 3/3 chu kỳ giống hệt nhau | `rerun_…adhoc_sdk_behaviour.log` (P2) vs `orig_…t4b_run.log` |
| 9 | `Order.state` của vị thế đã đóng vẫn là `Started` trong lịch sử | **C** | README [N]: "The `state` of an order is the core's value and is not a reliable way to tell a position from a pending order (a freshly opened position can stay `Started`)" | README dòng 286 |
| 10 | Nến D1 200 cây quá thời gian chờ | **C** | Giá trị mặc định đo từ lõi [Đ]: `DownloadQuoteHistoryTimeout` = **10 000 ms**; 100 nến D1 mất 9–11 s nên 200 nến vượt; README [N]: nến khung lớn dựng từ nến M1 | `rerun_…sdk_behaviour.log` (P1), `rerun_…order_profit_check.log` |
| 11 | Watchdog vẫn thử lại sau 403 trống | **C** | Changelog 3.0.0 [N]: watchdog dừng khi license từ chối vì Expired/Revoked/LoginNotAllowed/AccountLimit; ở đây phản hồi là `Unknown` (không thuộc danh sách) — chưa có bằng chứng ngược với lời họ; các lý do kia chưa giả lập được | `orig_…t5_run.log` (PF) |
| 12 | `calibrate_money_scale()` thất bại, `lots_for_risk()` từ chối | **C** | SDK tự ghi nguyên nhân [Đ]: "needs 5" deal hợp lệ mỗi symbol, mỗi symbol ở đây chỉ có 1 | `rerun_…adhoc_calibrate.log` |
| 13 | Comment của lệnh hết hạn bị ghi đè `expired [2026.10.13 13:52]` | **D** | Mã [M] `Order._from_core` chép `o.Comment` nguyên văn, lớp Python không đổi comment; giá trị đến từ bản ghi lệnh mà lõi nhận được | `orig_…t4b_run.log` |
| 14 | `TOO_MANY_TRADE_REQUESTS`, `INVALID_PRICE`, `UNSUPPORTED_FILLING_MODE`, trượt giá khi SL | **D** | Mã từ chối do broker trả về, SDK chuyển thành `ServerError` | T4 logs |
| 15 | `calibrate_money_scale()`: T7 hôm 10-13 ghi "1 deal(s)", mọi lần chạy hôm 10-14 ghi 48 | **E** | Đã thử lại: không phụ thuộc `summary`, `equity_history`, `deal_history`, cấu hình `auto_reconnect/all_order_updates`, đăng ký 12 symbol | `rerun_…adhoc_calibrate.log` |
| 16 | `Account.Blocked` = −7 140,26, không đổi trước/sau khi mở vị thế | **E** | Không rõ ý nghĩa | note 12, script `adhoc_raw_account_margin.py` |

## 2. Điểm A1 — ký quỹ (lỗi thật duy nhất có ảnh hưởng), giải thích từng bước

### 2.1 Ký quỹ là gì (để hiểu con số)
Khi mở lệnh, broker giữ lại một khoản tiền cọc (ký quỹ). Ví dụ vàng: 1 lot vàng trị giá khoảng 413 883 USD (giá 4 138,83 × 100). Với đòn bẩy 30, tiền cọc khoảng 413 883 / 30 ≈ **13 796 USD**. Số này quyết định có mở thêm lệnh được không (nếu cọc cần > tiền còn lại thì broker từ chối `NO_MONEY`).

### 2.2 SDK báo bao nhiêu [Đ] — `rerun_2026-10-14_adhoc_margin_table.log` (chỉ đọc, 12 symbol)
Ký quỹ SDK báo cho 1 lot, chia cho giá trị vị thế (`ask × tick_value`):
| Symbol | Loại (`calc_mode`) | SDK báo / giá trị vị thế | Tương đương đòn bẩy |
|---|---|---|---|
| EURUSD | Forex | 0,0333… = **1/30** | 30 |
| GOLD, BITCOIN, #US30, #USNDAQ100 | CFD | **0,000001** | 1 000 000 |
| #USSPX500, #Germany40, #UK100, #Japan225, #France40, #HongKong50 | CFD | **0,002** | 500 |
| #Spain35 | CFD | **0,005** | 200 |

Mỗi symbol có **một tỉ lệ cố định** (đã đo trên giá thay đổi); các trường `initial_margin`/`maintenance_margin` mà lớp Python đọc từ bản ghi nhóm symbol của broker [M] (`group.InitialMargin`, `group.MaintenanceMargin`) đều bằng 0,0 ở cả 12 symbol.

### 2.3 Server đòi bao nhiêu [Đ]
Cách đo: khi không có vị thế, broker từ chối lệnh `NO_MONEY` khi ký quỹ cần > vốn còn lại; tìm khối lượng lớn nhất được nhận rồi suy ra ký quỹ mỗi lot ≈ vốn / khối lượng đó.
- **Đo chính xác** (nhận/từ chối sát nhau, `orig_…t7m*_run.log`): EURUSD đòn bẩy hiệu dụng 29,2–30,3; GOLD 29,3–30,4; #US30 29,4–30,6; BITCOIN 29,5–30,4. Tức server dùng **≈ 1/30 cho cả 4 symbol**, kể cả CFD.
- **Chặn dưới** (một lệnh lớn cho mỗi symbol, `rerun_…adhoc_margin_oneshot.log`): chọn khối lượng mà nếu server dùng đúng tỉ lệ của SDK thì vốn thừa đủ, nhưng nếu dùng 1/30 thì không đủ. **Cả 7 lệnh đều bị từ chối `NO_MONEY`**:
| Symbol | Khối lượng thử | SDK bảo cần | 1/30 cần | Kết quả | Server đòi ≥ (mỗi lot) so với SDK |
|---|---|---|---|---|---|
| #Japan225 | 48 | 6 528 | 108 798 | NO_MONEY | ≥ 13,9× |
| #Spain35 | 160 | 17 268 | 115 117 | NO_MONEY | ≥ 5,3× |
| #USSPX500 | 400 | 6 260 | 104 334 | NO_MONEY | ≥ 14,5× |
| #Germany40 | 120 | 6 827 | 113 786 | NO_MONEY | ≥ 13,3× |
| #UK100 | 250 | 7 088 | 118 120 | NO_MONEY | ≥ 12,8× |
| #France40 | 350 | 6 175 | 102 917 | NO_MONEY | ≥ 14,7× |
| #USNDAQ100 | 110 | 3 | 111 996 | NO_MONEY | ≥ 27 000× |
(vốn lúc thử 90 669; "≥" vì chỉ biết server đòi nhiều hơn vốn/khối lượng; không biết chính xác.) #HongKong50 không thử được (giới hạn 500 lot vẫn không vượt vốn nếu 1/30).
- **Kết luận đo được:** ở **11 symbol CFD đã thử**, số ký quỹ của SDK **thấp hơn** số server đòi; ở 4 symbol đo chính xác chênh khoảng 33 000 lần (GOLD, BITCOIN, #US30) hoặc xấp xỉ 15–30 000 lần. Forex (EURUSD) thì SDK đúng. #HongKong50 chưa kiểm.

### 2.4 Mâu thuẫn với lời nhà cung cấp [N]
- `required_margin()` — API.md: "The margin needed to open `lots` of `symbol`, computed as the terminal does".
- `AccountMarginLevel` — changelog 2.2.4: "equity / margin × 100, the ratio the terminal shows".
- Đối chiếu [Đ]: sau khi mở 0,10 lot vàng, SDK báo `AccountMarginLevel` = 219 453 223 (%), trong khi ký quỹ thật ≈ 1 395 cho 0,10 lot nên mức ký quỹ thật ≈ 6 550%.
- Điều **không** mâu thuẫn: changelog [N] ghi rõ equity/profit/free margin/margin level "are computed from cached quotes" — tức SDK tự tính ở phía client là đúng như họ nói; bản ghi tài khoản thô từ server [Đ] chỉ có `Balance`, `Credit`, `Leverage`, `Blocked`, không có trường ký quỹ hay equity. Cái sai là **giá trị**, không phải việc SDK tự tính.

### 2.5 Lỗi nằm ở đâu
Lớp Python **không tự tính** gì [M]: `required_margin()` gọi thẳng `self._api.RequiredMargin(...)`; `account()` đọc `api.AccountMargin`, `api.AccountFreeMargin`, `api.AccountMarginLevel`. Vậy giá trị sai đến từ lõi DLL (đóng). Tôi không đọc bên trong DLL nên **không biết vì sao** nó dùng các tỉ lệ 1e-6 / 0,002 / 0,005 (xem "chưa biết").

### 2.6 Ảnh hưởng với OE (đọc mã [M])
- Tìm `margin` trong `metatrader/src` và `ctrader/src`: **không có chỗ nào đọc ký quỹ hay free margin của tài khoản để ra quyết định** (`ctrader/src/engine/record/journal.py` có cột `used_margin`, `margin_rate` ghi lại từ dữ liệu cTrader).
- Lãi/lỗ **không bị ảnh hưởng**: `order_profit()` khớp lãi/lỗ server tính đến từng xu ở 14/14 deal (xem file 12) và việc khớp lệnh do broker quyết định đúng (lệnh bị từ chối đúng lúc thiếu vốn).
- Cách tránh nếu cần biết "đủ tiền không": gửi lệnh và bắt `NO_MONEY` từ broker, thay vì tin số của SDK.

### 2.7 Ảnh hưởng lên vòng đời lệnh — đo ngày 2026-10-14 (`evidence/rerun_2026-10-14_adhoc_margin_lifecycle.log`, script `adhoc_margin_lifecycle.py`)
- **Lệnh market** thiếu ký quỹ: broker từ chối ngay, SDK báo `ServerError code=NO_MONEY` (số của SDK cho là đủ vẫn được gửi đi).
- **Lệnh chờ STOP — luồng chính của OE: broker KHÔNG kiểm ký quỹ lúc đặt.** BUY STOP 20 lot vàng (cần ≈276 000 theo 1/30, vốn ≈90 700) được nhận.
- **Broker kiểm lúc giá chạm.** Khi ask vượt giá kích hoạt (4 141,58), lệnh bị **xoá**: sự kiện `PendingModify` rồi `PendingClose`, `state=Cancelled`, `comment='deleted [no money]'`, không có vị thế.
- **Lệnh chờ không thành vị thế không có trong `history()`**: lịch sử 3 ngày có 67 lệnh, toàn `Buy`/`Sell` (state `Started`), đúng bằng số deal "vào" (67); không có lệnh chờ nào dù đã đặt rồi huỷ/hết hạn/xoá cả chục lệnh chờ. Dấu vết duy nhất của lệnh chờ bị xoá là **sự kiện trực tiếp**; sự kiện không phát bù khi offline.
- So với mã OE hiện có [M]: `metatrader/src/engine/listener.py` (`_handle_dropped`, L288–) tra trạng thái lệnh trong lịch sử để phân biệt `CANCELED`/`EXPIRED`/`REJECTED` ("rejected_at_activation"); với mtapi lệnh bị xoá do thiếu tiền báo là `Cancelled` kèm comment, và không tra được từ lịch sử.


## 3. Nhóm B — hành vi khó hiểu (ví dụ cụ thể)

### B3. `Deal.price` / `Deal.open_price` [Đ] `rerun_2026-10-14_adhoc_deal_audit.log`
Ví dụ: mở BUY 0,01 lot vàng ở **4 180,34**, chạm TP và đóng ở **4 180,74**, lãi 0,40.
- Deal vào: `price` = 0,0; `open_price` = 4 180,34.
- Deal ra: `price` = 4 180,34 (giá mở của vị thế); `open_price` = 4 180,74 (giá đóng thật).
Kiểm bằng số học độc lập tên trường: lãi = (giá ra − giá vào) × 100 × 0,01 = 0,40 khớp với `open_price` làm giá ra ở **5/5** deal ra; giả định ngược lại cho đúng số tiền nhưng **trái dấu** ở cả 5.
Hậu quả khi dùng sai: dùng `deal.price` làm giá khớp vào cho giá trị 0 (trượt giá và rủi ro thực sai), và làm giá đóng cho giá mở. Mã `metatrader/src/engine/listener.py` dùng `deal.price` ở dòng 178–205 và 232–246 [M] — viết cho gói MetaTrader5 chính thức nơi `price` là giá khớp.

### B4. `close()` trả về [Đ] P3
- Đóng một phần: `#359478632 Buy lots=0.01 comment='chk-pc' close_comment='chk-pc' magic=424252` (ticket vị thế, lots = phần đã đóng).
- Đóng hết: `#0 Buy lots=0.0 comment='' close_comment='chk-full' magic=0` (rỗng, chỉ có `close_comment`).
Hậu quả: không nên dùng giá trị trả về của `close()` để biết lệnh đóng đã thành gì; dùng sự kiện hoặc `history()`.

## 4. Nhóm C — những điều tài liệu đã ghi hoặc là mặc định

### C8. Sự kiện [Đ] `rerun_…adhoc_sdk_behaviour.log` (P2)
Cấu hình mặc định (`all_order_updates=False`):
- Lệnh chờ: `PendingOpen` → `PendingModify` → `PendingClose` (3 sự kiện).
- Market: `MarketOpen` → `MarketClose` (2 sự kiện), ba chu kỳ giống hệt nhau.
Bật `all_order_updates=True` (như tôi dùng ở T4b/T5b/T7): thêm `Started`, `Filled`, `Cancelling`..., và thứ tự giữa `Filled`/`MarketOpen` đổi giữa BUY và SELL. Điều tôi viết trước đó ("thứ tự sự kiện không cố định") chỉ đúng với cờ này.

### C10. Các giá trị mặc định thật của lõi [Đ] P1
`ConnectTimeout` 30 000 ms; `ClusterMemberConnectTimeout` 10 000; `TokenServiceTimeout` 10 000; `ExecutionTimeout` 30 000; `GetQuoteTimeoutMs` 10 000; `DownloadOrderHistoryTimeoutMs` 30 000; **`DownloadQuoteHistoryTimeout` 10 000**; `NoServerMessagesTimeout` 30 000; `PingTime` 20 000; `ReconnectBackoffMs` 3 000; `ReconnectMaxBackoffMs` 60 000; `ReconnectMaxAttempts` 0 (không giới hạn); `AutoReconnect` **False**; `EnableAllOrderUpdates` False; `TokenServiceUrl` `https://auth5.mtapi.one`. (T5 dùng các giá trị rút ngắn nên thời gian tuyệt đối khác mặc định.)

### C6. `closed_orders()` [Đ] P4
Trong một phiên: 5 lệnh đã đóng trước các chu kỳ, thêm 12 chu kỳ mở/đóng → `closed_orders()` có **đúng 10**; 2 chu kỳ đầu mất, 10 chu kỳ sau còn. Khớp "rolling cache of about ten".

## 5. Những điều đã sửa so với bản trước
1. "13 lỗi SDK" → thực ra 1 lỗi thật (ký quỹ) + 1 lỗi đóng gói nhỏ; còn lại là hành vi chưa có tài liệu (3), đã ghi/mặc định (6), phía server (2), chưa giải thích (2).
2. "Thứ tự sự kiện không cố định" → chỉ khi bật `all_order_updates`; mặc định thì cố định.
3. "`closed_orders()` thiếu một lệnh" → đúng như tài liệu ghi ("this session has seen close").
4. "Nến D1 quá thời gian là lỗi" → giá trị mặc định 10 s; 100 nến D1 cần 9–11 s.
5. "Comment hết hạn bị ghi đè" → dữ liệu từ bản ghi lệnh, không phải lớp Python sửa.
6. Ký quỹ "CFD sai 33 000 lần" → chính xác hơn: 4 CFD tỉ lệ 1e-6 (≈33 000×) và 6 chỉ số 0,2% / 0,5% (≥ 5–15×, chặn dưới); EURUSD đúng; #HongKong50 chưa kiểm.

## 6. Chưa biết
- Vì sao lõi dùng các tỉ lệ 1e-6 / 0,2% / 0,5%; cần `wmt5api.xml` hoặc hỏi nhà cung cấp (tôi không dịch ngược).
- Giá trị ký quỹ thật chính xác của 7 symbol chỉ có chặn dưới (và #HongKong50).
- Lý do của mục E15 và E16.
- Ý nghĩa tên `Deal.price`/`Deal.open_price` theo thiết kế của họ.

## 7. Chỉ mục bằng chứng và mã
Log: `evidence/rerun_2026-10-14_adhoc_margin_table.log`, `…_adhoc_margin_oneshot.log`, `…_adhoc_sdk_behaviour.log`, `…_adhoc_deal_audit.log`, `…_adhoc_calibrate.log`; `evidence/orig_2026-10-13_t7m_run.log`, `…t7m2_run.log`, `…t4b_run.log`, `…t5b_run.log`.
Mã: `metatrader/tools/adhoc/adhoc_margin_table.py`, `adhoc_margin_oneshot.py`, `adhoc_sdk_behaviour_check.py`, `adhoc_deal_audit.py`, `adhoc_calibrate.py`, `adhoc_raw_account_margin.py`; `metatrader/tools/mtapi_t7_margin_truth.py`.
Tài liệu nhà cung cấp: `nguon/pmt5api/README.md`, `docs/API.md`, `core_docs/CHANGELOG_wmt5api.md`.
