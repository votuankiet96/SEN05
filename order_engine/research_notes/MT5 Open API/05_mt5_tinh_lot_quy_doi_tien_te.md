# 05 — MT5: tính lot theo % rủi ro và quy đổi tiền tệ

> Ngày nghiên cứu: 2026-10-02. **Chưa code, chưa có số liệu broker thật.** Nhãn: **[DOC]** chính thức (help metatrader5.com bản thô; trang mql5.com chỉ qua tóm tắt công cụ), **[GÓI]**, **[CĐ]** (diễn đàn/blog — kèm URL), **[SUY LUẬN]**, **[CHƯA RÕ]**, **[THIẾT KẾ]**, **[OF]** = đọc từ code OF-cTrader hiện tại (`src/engine/sizing.py`, `src/engine/converter.py`, đọc ngày 2026-10-02).
> Mọi con số trong các ví dụ ở §6 là **số minh hoạ để kiểm công thức, KHÔNG phải đặc tả broker**.

## 1. OF-cTrader đang tính lot thế nào (điểm xuất phát để ánh xạ) — [OF]

1. Khoảng cách SL (theo giá) = `ksl × ATR`; TP = `ktp × ATR` (ATR do OG gửi, đơn vị giá). Với lệnh STOP: `SL = entry − direction × sl_distance`, `TP = entry + direction × tp_distance`, làm tròn theo `digits`.
2. `balance` lấy **mới mỗi lần** từ server (`ProtoOATraderReq`, chia `10^moneyDigits`).
3. Tỷ giá quy đổi: tiền tệ báo giá (quote) của symbol → tiền tệ tài khoản, tính bằng **chuỗi cặp quy đổi** do server cTrader trả về (`ProtoOASymbolsForConversionReq`, lấy 1 lần rồi cache), đọc giá bid sống của từng chặng; nhân/chia theo base/quote của chặng.
4. `pip_value = pip_size × conversion_rate` (giá trị 1 pip cho 1 UNIT, theo tiền tài khoản).
5. `risk_amount = balance × risk% / 100`; `units = risk_amount / (sl_pips × pip_value)`.
6. Đổi sang trường `volume` của cTrader (`units × 100`), **làm tròn xuống** bội của bước tính từ mức tối thiểu; `< min ⇒ không đặt lệnh` (`SIZE_TOO_SMALL`), `> max ⇒ cắt xuống max` (`SIZE_CAPPED`); **không bao giờ nâng lên min**.

Ba điều kiện then chốt cho MT5: (i) MT5 không có `pip_position`/`pipValue`/chuỗi quy đổi; (ii) đơn vị khối lượng là **lot** (float) — không có hệ số ×100; (iii) công thức rủi ro vẫn là `risk_amount ÷ (tổn thất của 1 lot khi giá đi đúng khoảng SL)`. Vì ATR đã ở đơn vị **giá**, MT5 không cần khái niệm pip: dùng thẳng khoảng cách giá.

## 2. Ba cách tính tổn thất khi SL của 1 lot (theo tài khoản) trên MT5

Đặt `D = ksl × ATR` (khoảng cách giá), `entry` là giá vào (với MARKET: ask nếu mua, bid nếu bán).

**Cách A — hỏi chính terminal/server: `order_calc_profit` (ưu tiên).**
- Chữ ký (gói Python): `order_calc_profit(action, symbol, volume, price_open, price_close)` — **chỉ nhận tham số theo vị trí** (đo: dạng có tên ném `TypeError`) [GÓI]. *Return profit in the account currency for a specified trading operation*; `action` chỉ là `ORDER_TYPE_BUY` hoặc `ORDER_TYPE_SELL` [DOC qua tóm tắt tìm kiếm của trang <https://www.mql5.com/en/docs/python_metatrader5/mt5ordercalcprofit_py>]. Hàm *"allows estimating a trading operation result on the current account and in the current trading environment"* — tức kết quả phụ thuộc điều kiện thị trường hiện tại (tỷ giá quy đổi hiện thời), không phải hằng số.
- Tổn thất 1 lot khi chạm SL: mua → `order_calc_profit(BUY, sym, 1.0, entry, entry − D)` (âm); bán → `order_calc_profit(SELL, sym, 1.0, entry, entry + D)` (âm). `loss_per_lot = −kết_quả`.
- Ưu: terminal tự xử lý loại symbol (Forex/CFD/chỉ số/futures) và quy đổi sang tiền tài khoản; không cần OF dựng chuỗi cặp. Nhược: phụ thuộc terminal đang có giá của cặp quy đổi (§4); cộng đồng có nhiều thread báo kết quả "lạ" (ví dụ <https://www.mql5.com/en/forum/439319>, <https://www.mql5.com/en/forum/487298>, <https://www.mql5.com/en/forum/474348>) nên **luôn đối chiếu với Cách B** [CĐ].

**Cách B — dùng tick value của symbol (đối chiếu/phương án dự phòng).**
- `loss_per_lot = (D / trade_tick_size) × tick_value` với `tick_value` là giá trị tiền (theo **tiền tài khoản**) của một tick cho 1 lot [CĐ: <https://www.mql5.com/en/blogs/post/774187>, <https://www.mql5.com/en/blogs/post/772571>]. Trường: `trade_tick_size`, `trade_tick_value`, `trade_tick_value_profit`, `trade_tick_value_loss` [GÓI].
- **Chọn `tick_value` nào**: cộng đồng nêu `SYMBOL_TRADE_TICK_VALUE` thường là phía *lãi* (= `..._PROFIT`), và *"`SYMBOL_TRADE_TICK_VALUE_LOSS` … should be used instead of the plain SYMBOL_TRADE_TICK_VALUE… LOSS and PROFIT can differ, and using LOSS yields a conservative risk estimate and smaller lots"* [CĐ tổng hợp từ tìm kiếm; thread <https://mql5.com/en/forum/439319/45109291>]. Giá trị lãi/lỗ khác nhau vì phép quy đổi lãi/lỗ từ tiền lợi nhuận sang tiền tài khoản dùng **phía giá khác nhau** của cặp quy đổi.
- Lưu ý quan trọng về **quy ước của `order_calc_profit`** (Cách A): *"All buy orders use SYMBOL_TRADE_TICK_VALUE_LOSS, while all sell orders use SYMBOL_TRADE_TICK_VALUE_PROFIT … there is no correlation between the tick value names (TV_PROFIT/LOSS) and the price type (BID/ASK) of profit/account currency conversion rate"* [CĐ thread 439319 — tóm tắt tìm kiếm, **chưa đọc được nguyên văn** vì mql5.com chặn]. Hệ quả: với lệnh **bán**, `order_calc_profit` dùng tick value "PROFIT" kể cả khi đang tính *lỗ* — nên với SELL có thể khác `loss_per_lot` tính bằng `tick_value_loss`. **[THIẾT KẾ] Để thận trọng: lấy `loss_per_lot = max(A, B_loss, B_profit)` (lot nhỏ nhất)** và ghi log mức chênh để biết khi nào chúng lệch.

**Cách C — công thức thủ công theo `trade_calc_mode` (chỉ để kiểm toán, không dùng chính).**
Công thức lợi nhuận theo kiểu tính (tiền tệ *lợi nhuận* của symbol) — [DOC, trang <https://www.mql5.com/en/docs/constants/environment_state/marketinfoconstants>, lấy qua WebFetch trong phiên này]:
| `trade_calc_mode` | Lợi nhuận (theo `currency_profit`) |
|---|---|
| FOREX (0), CFD (2), CFDINDEX (3), Exchange Stocks (32) | `(close − open) × Contract_Size × Lots` |
| FUTURES (1) | `(close − open) × TickPrice / TickSize × Lots` |
Sau đó **đổi từ `currency_profit` sang tiền tài khoản bằng tỷ giá hiện hành** (cặp quy đổi, hướng nhân/chia theo base/quote — đúng như OF-cTrader làm với chuỗi chặng). OF-MT5 phải tự xác định cặp quy đổi từ `symbols_get()` (không có API "chuỗi quy đổi" như cTrader) và phải đảm bảo cặp đó đang có giá — chính vì khó và dễ sai nên **Cách C chỉ là kiểm toán** (đối chiếu A và B, đặc biệt trong tuần đầu thử nghiệm).

**Kết luận thiết kế [THIẾT KẾ]:** dùng A làm giá trị chính, tính B song song; nếu `|A − B| / A` vượt ngưỡng (ví dụ 2%) hoặc A là `None` ⇒ **bỏ qua tín hiệu + báo** (không đoán). Ngưỡng và chính sách chốt sau khi có số liệu demo (file 10).

## 3. Công thức lot đề xuất (tóm tắt, chưa phải code)

```
D            = ksl × ATR                           # khoảng cách giá (ATR từ OG)
risk_amount  = balance × risk% / 100               # balance = account_info().balance, đọc mới mỗi lần
loss_per_lot = max(A, B_loss, B_profit) (> 0)      # theo tiền tài khoản, cho 1 lot, khi giá đi đúng D
lots_raw     = risk_amount / loss_per_lot
lots         = floor_to_step(lots_raw)             # xuống bội volume_step tính từ volume_min (số học thập phân)
lots < volume_min  → KHÔNG đặt lệnh (SIZE_TOO_SMALL)       # như OF-cTrader, không nâng lên min
lots > volume_max  → cắt xuống volume_max (SIZE_CAPPED)
+ kiểm volume_limit (vị thế + lệnh chờ cùng chiều, cùng symbol)
+ kiểm margin: order_check (margin, margin_free sau lệnh) → 10019 NO_MONEY thì bỏ qua + báo
```
- `balance`: `account_info().balance` — tương đương `trader.balance` của cTrader (không gồm credit/bonus); đọc mới mỗi lần (đổi liên tục theo lệnh đóng).
- **Không tính** hoa hồng, spread, trượt giá vào `loss_per_lot` — giống OF-cTrader. Vì MT5 có `commission` ở deal, nên kết quả lỗ thực tế khi chạm SL = `profit + commission + swap + fee` của các deal; nên **đo sai lệch giữa rủi ro dự định và tổn thất thực** sau mỗi lệnh đóng SL (chỉ số hiệu chỉnh, ghi log/Discord) — chưa có trong OF-cTrader.

## 4. Những chỗ quy đổi có thể sai (và bằng chứng)

1. **Cặp quy đổi chưa có giá**: *"Some symbols (mostly, these are cross rates required for calculation of margin requirements or profits in deposit currency) are selected automatically, but generally are not visible in Market Watch"* [DOC MQL4 `SYMBOL_VISIBLE`, <https://docs.mql4.com/constants/environment_state/marketinfoconstants>] — terminal tự lo, nhưng khi thị trường đóng/không có tick gần đây thì giá dùng để quy đổi có thể cũ [SUY LUẬN; thread cộng đồng về "tick value approximation" <https://www.mql5.com/en/forum/441959/page7>]. **[THIẾT KẾ]** kiểm tuổi tick của symbol và của cặp quy đổi; quá cũ ⇒ bỏ qua tín hiệu.
2. **`tick_value` bằng 0 hoặc lạ** ở một số instrument/lúc đóng cửa [CĐ] → B vô nghĩa; A phải là chính. Nếu cả A và B không dùng được ⇒ bỏ qua + báo.
3. **Quy ước mua/bán của `order_calc_profit`** (§2): kết quả bán không phải "tổn thất theo tick_value_loss". → lấy `max`.
4. **Ký quỹ quy đổi**: [DOC] <https://www.metatrader5.com/en/terminal/help/trading_advanced/margin_forex> — *"The current exchange rate of a margin currency to a deposit one is used for conversion. The Ask price is used for buy deals, and the Bid price is used for sell deals."* — chỉ liên quan khi kiểm margin (`order_calc_margin`/`order_check`), không liên quan công thức rủi ro.
5. **Hợp đồng khác nhau giữa broker** (cùng tên chỉ số nhưng `trade_contract_size`, `trade_tick_size`, `trade_tick_value` khác nhau) → không bao giờ dùng hằng số cứng; luôn đọc từ `symbol_info()` đúng broker, ghi vào log mỗi lần khởi động (§9 file 04).
6. **Tài khoản không phải USD**: mọi quy đổi đều sang tiền tài khoản (`account_info().currency`); phải thử với đúng tài khoản sẽ dùng.
7. **Phí/hoa hồng** không nằm trong `order_calc_profit` [SUY LUẬN từ định nghĩa "profit"] — xác nhận trên demo bằng so sánh với deal thực.

## 5. Những điều khác biệt so với cTrader cần nhớ khi ánh xạ

| Việc | OF-cTrader | OF-MT5 |
|---|---|---|
| Đơn vị khối lượng | `volume` nguyên = unit×100; `lotSize` không dùng | `volume` = **lot** (float), `contract_size` quyết định giá trị |
| Quy đổi sang tiền tài khoản | tự dựng từ chuỗi cặp (`SymbolsForConversion`) + giá sống (spot subscription) | **Cách A** do terminal làm; không cần subscription riêng (terminal tự có giá) |
| Pip | `pip_position`, `pip_value` | không cần (ATR là giá); chỉ cần `trade_tick_size` |
| Lấy balance | `ProtoOATraderReq` | `account_info().balance` |
| Làm tròn giá | `round(price, digits)` | tick size trước, `digits` sau (file 04 §2) |
| Lịch/holiday | `ProtoOASymbol.schedule/holiday` | không có trong Python (file 04 §8) |

## 6. Ví dụ minh hoạ công thức (số GIẢ ĐỊNH — để kiểm cách tính, không phải dữ liệu broker)

Giả định chung: tài khoản USD, `balance = 100 000`, `risk% = 0.05` ⇒ `risk_amount = 50 USD`.
1. **EURUSD** (Forex, `currency_profit = USD`): `ATR = 0.0020`, `ksl = 1.618` ⇒ `D = 0.003236`; `contract_size = 100 000` ⇒ tổn thất 1 lot = `0.003236 × 100 000 = 323.6 USD` (không cần quy đổi) ⇒ `lots_raw = 50 / 323.6 = 0.1545` ⇒ sàn bước 0.01 ⇒ **0.15 lot**, rủi ro thực = `0.15 × 323.6 = 48.54 USD`.
2. **USDJPY** (Forex, `currency_profit = JPY`): `D = 0.45` (JPY) ⇒ tổn thất 1 lot = `0.45 × 100 000 = 45 000 JPY`; quy đổi JPY→USD chia cho `USDJPY` (giả sử 150) ⇒ `300 USD/lot` ⇒ `lots_raw = 50/300 = 0.1667` ⇒ **0.16 lot**.
3. **Chỉ số CFD** (ví dụ `contract_size = 1`, `trade_tick_size = 1.0`, tick value = 1 USD/lot/tick): `D = 250` điểm ⇒ tổn thất 1 lot = `(250/1.0) × 1 = 250 USD` ⇒ `lots_raw = 0.20` ⇒ **0.20 lot**. (Với `contract_size = 10` thì tick value = 10 USD ⇒ 2500 USD/lot ⇒ 0.02 lot — cho thấy vì sao không được hard-code.)
Ba ví dụ chỉ để minh hoạ: giá trị thật phải đọc từ broker và đối chiếu A/B/C (kế hoạch ở file 10).

## 7. Điều cần kiểm chứng trên demo (đưa vào file 10)

1. Với 11 symbol OG × tài khoản được chọn: bảng `trade_tick_size`, `trade_tick_value`, `_profit`, `_loss`, `trade_contract_size`, `volume_min/step/max`, `trade_calc_mode`, `currency_profit`; tính A, B_loss, B_profit, C và xem độ lệch.
2. `order_calc_profit` trả gì khi thị trường đóng cửa (cuối tuần): `None` hay số dựa trên giá cũ.
3. Đặt lệnh nhỏ thật trên demo, để chạm SL, so **tổn thất thực** (deal) với `risk_amount` dự định — kiểm hoa hồng/spread/trượt giá.
4. Xác nhận quy ước mua/bán của `order_calc_profit` (§2) bằng cách so với B trên một cặp chéo (ví dụ EURGBP trên tài khoản USD).
5. `order_check` cho khối lượng lớn hơn tiền có: xem `retcode`, `margin`, `margin_free` (kiểm `10019`).
