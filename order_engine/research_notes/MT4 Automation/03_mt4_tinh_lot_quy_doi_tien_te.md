# 03 — MT4: tính lot theo % rủi ro và quy đổi tiền tệ

> Ngày nghiên cứu: 2026-10-02. **Chưa code, chưa có số liệu broker.** Nhãn như file `00`. [OF] = đọc từ code OF-cTrader hiện tại (`src/engine/sizing.py`, `src/engine/converter.py`).

## 1. Công cụ MQL4 có và không có (bằng chứng chính thức)

- **Không có `OrderCalcProfit` / `OrderCalcMargin` / `OrderCheck`** trong MQL4: danh sách *Trade Functions* chính thức chỉ có `OrderClose, OrderCloseBy, OrderClosePrice, OrderCloseTime, OrderComment, OrderCommission, OrderDelete, OrderExpiration, OrderLots, OrderMagicNumber, OrderModify, OrderOpenPrice, OrderOpenTime, OrderPrint, OrderProfit, OrderSelect, OrderSend, OrdersHistoryTotal, OrderStopLoss, OrdersTotal, OrderSwap, OrderSymbol, OrderTakeProfit, OrderTicket, OrderType` [DOC <https://docs.mql4.com/trading/ordersend> — thanh điều hướng]. (Đây là điểm khác biệt lớn so với MT5, nơi `order_calc_profit`/`order_check` cho phép "hỏi chính server".)
- **Có**: `MarketInfo(symbol, MODE_*)` [DOC <https://docs.mql4.com/constants/environment_state/marketinfoconstants>]:
  | Hằng | Mô tả chính thức |
  |---|---|
  | `MODE_POINT`, `MODE_DIGITS` | điểm giá; số chữ số thập phân |
  | `MODE_TICKSIZE` | *"Tick size in points"* (mô tả của MetaQuotes; cộng đồng thường coi là đơn vị giá — **[CHƯA RÕ]** đo trên broker) |
  | `MODE_TICKVALUE` | *"Tick value in the deposit currency"* |
  | `MODE_LOTSIZE` | *"Lot size in the base currency"* (kích thước hợp đồng) |
  | `MODE_MINLOT`, `MODE_LOTSTEP`, `MODE_MAXLOT` | lot tối thiểu/bước/tối đa |
  | `MODE_STOPLEVEL`, `MODE_FREEZELEVEL` | mức dừng/đóng băng (điểm) |
  | `MODE_PROFITCALCMODE` | 0 Forex; 1 CFD; 2 Futures |
  | `MODE_MARGINCALCMODE` | 0 Forex; 1 CFD; 2 Futures; 3 CFD cho chỉ số |
  | `MODE_MARGININIT`, `MODE_MARGINMAINTENANCE`, `MODE_MARGINHEDGED`, `MODE_MARGINREQUIRED` | ký quỹ ban đầu/duy trì/hedged/cần cho 1 lot mua |
  | `MODE_TRADEALLOWED` | symbol cho phép giao dịch |
- `SymbolInfoString(…, SYMBOL_CURRENCY_BASE | SYMBOL_CURRENCY_PROFIT | SYMBOL_CURRENCY_MARGIN)` có trong MQL4 [DOC cùng trang]; `SYMBOL_TRADE_TICK_VALUE` chỉ là bản "profit"; **`SYMBOL_TRADE_TICK_VALUE_PROFIT`/`_LOSS` ghi "Not supported" trong MQL4** → chỉ có **một** giá trị tick (không có giá trị phía lỗ riêng như MT5) [DOC cùng trang].
- Tài khoản: `AccountBalance, AccountEquity, AccountFreeMargin, AccountCurrency, AccountLeverage, AccountStopoutLevel`, và **`AccountFreeMarginCheck(symbol, cmd, volume)`** — *"free margin that remains after the specified position has been opened at the current price"* [DOC <https://docs.mql4.com/account>] — công cụ duy nhất để kiểm đủ ký quỹ trước khi gửi (có thể trả giá trị âm).

## 2. Công thức lot [THIẾT KẾ] (cùng khung với OF-cTrader, file 05 của MT5)

```
D            = ksl × ATR                        # khoảng cách giá (ATR từ OG, đơn vị giá — không cần pip)
risk_amount  = balance × risk% / 100            # balance = AccountBalance(), đọc mới mỗi lần
loss_per_lot = (D / MODE_TICKSIZE) × MODE_TICKVALUE          # theo tiền tài khoản, cho 1 lot
lots_raw     = risk_amount / loss_per_lot
lots         = floor_to_step(lots_raw)          # xuống bội MODE_LOTSTEP tính từ MODE_MINLOT
lots < MODE_MINLOT → KHÔNG đặt lệnh (SIZE_TOO_SMALL); lots > MODE_MAXLOT → cắt xuống (SIZE_CAPPED)
+ kiểm AccountFreeMarginCheck(...) ≥ 0, nếu không bỏ qua + báo
```
Đây đúng là cách cộng đồng nêu: *"a correct method uses: lossPerLot = (slDist / tickSize) × tickValue, which works on FX, metals, indices and crypto"* [CĐ qua tóm tắt tìm kiếm của <https://www.mql5.com/en/blogs/post/772571>]. Quy tắc sàn/bỏ-qua/cắt giữ **y hệt** OF-cTrader (`units_to_volume`: dưới min → không đặt, không nâng lên min) để hai bản nhất quán.

## 3. Bẫy của `MODE_TICKVALUE` và quy đổi tiền tệ (bằng chứng cộng đồng)

- *"MODE_TICKVALUE is not reliable on non-FX instruments with many brokers, and you should verify that it's returning a value in your deposit currency as promised by the documentation, or whether it's returning a value in the instrument's base currency."* [CĐ — tóm tắt tìm kiếm các thread: <https://forum.mql4.com/64360/page2>, <https://forum.mql4.com/13704/page3>, <https://forum.mql4.com/59734>, <https://www.mql5.com/en/forum/242198/7311558>].
- Khi `MODE_TICKSIZE` khác điểm giá mong đợi, một số lập trình viên thay `TICKVALUE` bằng `(MODE_TICKVALUE × Point) / MODE_TICKSIZE` — chính tài liệu nói `MODE_TICKSIZE` "in points" nên có sự lẫn lộn giữa tick size và point (<https://www.mql5.com/en/forum/113276/3096914>) [CĐ]. **→ [THIẾT KẾ] không tin một công thức: tính song song hai cách và cảnh báo khi lệch.**
- **Quy đổi thủ công (kiểm toán)**: lợi nhuận theo tiền *profit currency* = `Δgiá × MODE_LOTSIZE` (Forex/CFD) rồi đổi sang tiền tài khoản bằng tỷ giá hiện hành của cặp quy đổi (bid/ask theo hướng lệnh); MQL4 có `SYMBOL_CURRENCY_PROFIT` và `AccountCurrency()` để xác định cặp cần dùng, nhưng **không có API cho chuỗi quy đổi** — OF phải tự chọn cặp (khó hơn cTrader, nơi server trả chuỗi quy đổi). Chi tiết công thức theo kiểu tính (Forex/CFD/Futures/CFD index) giống MT5 (file 05 của MT5, §2 Cách C) vì cùng họ nền tảng; riêng MT4 chỉ có 3 mã `MODE_PROFITCALCMODE` (Forex/CFD/Futures) và 4 mã `MODE_MARGINCALCMODE` [DOC].
- **Không có phía lỗ riêng**: vì MT4 chỉ có một tick value, không thể lấy `max(lỗ, lãi)` như đề xuất ở MT5. **[THIẾT KẾ]** nếu muốn thận trọng, nhân thêm một hệ số an toàn nhỏ (ví dụ giảm lot 2–5%) và đo sai lệch rủi ro thực tế sau khi chạm SL (chỉ số hiệu chỉnh).
- **Cặp quy đổi chưa có giá / thị trường đóng**: cặp quy đổi phải nằm trong Market Watch và có tick; cộng đồng báo tick value có thể sai/0 khi không có giá [CĐ] — **[CHƯA RÕ] hành vi cuối tuần trên MT4**, cần đo.
- Điều khác với cTrader: không có pip, không có `pipValue`; đơn vị khối lượng **lot** (float) — không có hệ số ×100 (file 05 của MT5, §5).

## 4. Việc phải đo trên demo MT4

1. Với 11 symbol OG: `MODE_TICKSIZE`, `MODE_TICKVALUE`, `MODE_LOTSIZE`, `MODE_MINLOT/LOTSTEP/MAXLOT`, `MODE_PROFITCALCMODE`, `MODE_MARGINCALCMODE`, `SYMBOL_CURRENCY_PROFIT`; so `loss_per_lot` theo hai cách và theo tính tay.
2. `MODE_TICKVALUE` khi thị trường đóng; khi cặp quy đổi chưa có giá.
3. Chạm SL thật trên demo (lot nhỏ) → so tổn thất thực (`OrderProfit + OrderSwap + OrderCommission`) với `risk_amount`.
4. `AccountFreeMarginCheck` với khối lượng vượt ký quỹ: giá trị trả về và `GetLastError()`.
