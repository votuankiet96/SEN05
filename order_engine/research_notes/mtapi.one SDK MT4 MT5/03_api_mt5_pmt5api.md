# 03 — Bản đồ API MT5 (`pmt5api` ⇄ `wmt5api.MT5API`)

Tài liệu đầy đủ: `nguon/pmt5api/docs/API.md` (tham chiếu sinh tự động), `nguon/pmt5api/docs/FROM-CSHARP.md` (123 thành viên C# → Python), `nguon/pmt5api/core_docs/ERRORS.md`. File này chỉ tóm phần quan trọng cho một bot giao dịch.

## 1. Khởi tạo

```python
Client(login, password, host, port=443, *, api_key=None, token_url=None, dll_path=None,
       connect_timeout, cluster_member_timeout, token_timeout, execution_timeout, quote_timeout,
       history_timeout, bars_timeout, ping_interval, no_message_timeout,
       auto_reconnect=False, reconnect_backoff, reconnect_max_backoff, reconnect_max_attempts,
       proxy=None, certificate=None, certificate_password=None, common_key=None,
       placed_type=None, all_order_updates=False)
```
Timeout tính bằng **giây** ở Python (lõi C# dùng ms). Mặc định đã biết từ tài liệu lõi: `ExecutionTimeout` 30 000 ms, `DownloadOrderHistoryTimeoutMs` 30 000 ms, `TokenServiceTimeout` 10 000 ms, mất kết nối "im lặng" ~30 s [nêu]. `host:port` hiểu cả IPv6.

## 2. Nhóm chức năng

| Nhóm | Python | C# gốc |
|---|---|---|
| Phiên | `connect/disconnect` (+`aconnect`), `connected` (sống thật, tắt khi socket chết hoặc im lặng quá hạn), `server_time`, `server_utc_offset`, `account_method` (Hedging/Netting), `can_trade`, `is_investor`, `is_confirmed`, `trading_disabled_by_server`, `core_version`, `raw` | `Connect`, `Connected`, `ServerTime`, `ServerTimeZoneInMinutes`, `AccountMethod`, `IsTradeAllowed`… |
| Symbol | `symbols()`, `symbol(name)`, `find_symbol(prefix)` (xử lý hậu tố `EURUSDm`, `.s`), `has_symbol`, `sessions`, `is_trade_session`, `is_quote_session`, `commission`, `contract_size`, `symbol_groups` | `Symbols.GetInfo`, `IsTradeSession`… |
| Giá | `quote(symbol, timeout)`, `subscribe/unsubscribe`, `quotes()` iterator, `on_quote` | `GetQuote`, `Subscribe`, `OnQuote` |
| Nến | `bars(symbol, "H1", count=|start=,end=)` (M1…MN1), `request_bars` + `on_quote_history`, `aggregate`, `to_frame` | `DownloadQuoteHistoryToday/Month`, `ConvertToTimeframe` |
| Tài khoản | `account(refresh=True)` (balance, equity, floating, swap, commission, fee, margin, free margin, margin level, leverage…), `update_profits()` | `Account`, `AccountEquity`… |
| Lệnh đang chạy | `orders()` (vị thế + lệnh chờ), `positions()` (chỉ Buy/Sell), `closed_orders()` (cache ~10 lệnh vừa đóng trong phiên) | `GetOpenedOrders`, `ClosedOrders` |
| Lịch sử | `history(start, end)` → `.orders` + `.deals` (cả nạp/rút), `deal_history(year, month)`, `request_history` + `on_history` (theo trang, không cắt theo khoảng), `summary()`, `equity_history()` | `DownloadOrderHistory`, `RequestOrderHistory`, `GetAccountSummary`, `CalculateEquityHistory` |
| Rủi ro | `calibrate_money_scale(start)`, `lots_for_risk(symbol, entry, stop, risk_amount)` → `LotSizing{ok, lots, expected_loss_at_stop, minimum_trade_cost, reason, warnings}`, `tick_value`, `required_margin`, `order_profit`, `money_scale_from_deal`, `ledger_value_per_lot` | `CalibrateMoneyScale`, `CalculateLots`, `GetTickValue`, `RequiredMargin`, `CalculateOrderProfit` |
| Đặt lệnh | `buy/sell(symbol, lots, sl, tp, deviation, comment, magic, fill_policy)`, `place_order(symbol, kind, lots, price, sl, tp, stop_limit, expiration)`, `modify(ticket, sl, tp, price, stop_limit, expiration)`, `close(ticket, lots=None, close_by=None)`, `cancel(ticket)` | `OrderSend`, `OrderModify`, `OrderClose`, `OrderCancel` |
| Đặt lệnh không chờ | `buy_async`… trả `request_id`, kết quả qua `on_order_progress` | `OrderSendAsync` + `OnOrderProgress` |
| Đặt lệnh asyncio | `abuy`, `asell`, `aplace_order`, `amodify`, `aclose`, `acancel` | `…AsyncTask` |
| Sự kiện | `on_order_update`, `on_order_progress`, `on_connect_progress`, `on_history`, `on_quote_history`, `on_symbols_update`, `on_symbol_update`; iterator `order_updates()` | `OnOrderUpdate`… |
| Tiện ích | `load_servers_dat/save_servers_dat`, `request_demo_account` (**tạo tài khoản thật ở broker**), `change_password`, `enable_core_logging` | |

Loại lệnh chờ: `buy_limit sell_limit buy_stop sell_stop buy_stop_limit sell_stop_limit`. Expiration: `None` (mặc định broker), `"gtc"`, `"today"`, `datetime`, `date`. Fill policy: `fok`, `ioc`, `flash`, `any` (trước lõi 3.1.0, mọi giá trị khác `Any` bị gửi thành FOK — wrapper chặn nếu lõi cũ).

`OrderUpdate.type`: Started, Filled, PendingOpen, PendingModify, PendingClose, MarketOpen, MarketModify, MarketClose, PartialClose, MarketCloseBy, OnStopLoss, OnTakeProfit, OnStopOut, Balance, Expired, Rejected, Cancelling, Unknown. (`all_order_updates=True` để nhận cả trạng thái trung gian.)

`Order` có: ticket, symbol, order_type, deal_type, state, lots, open/close price+time, SL, TP, profit, swap, commission, fee, comment, **magic**, close_lots, request_id, stop_limit_price, expiration, fill_policy… `Deal` có: ticket, order_ticket, **position_ticket**, type, direction, time, price, lots, profit, commission, swap, comment, magic.

## 3. Ngữ nghĩa quan trọng cho bot [nêu]

1. **Không bao giờ tự gửi lại.** `RequestTimeout` khi đặt lệnh = request **đã gửi**, chưa được xác nhận trong `execution_timeout` → lệnh **có thể đã khớp** → phải xem `orders()` trước khi gửi lại. `NoQuoteError` = chưa có giá, **chưa gửi gì**.
2. **Nhận diện lệnh sau khởi động lại**: `magic` (số của ta) đi theo `Order.magic` và `Deal.magic` (kể cả deal đóng vị thế). Tài liệu không có trường kiểu `clientOrderId` của cTrader; `comment` cũng có.
3. **Phân biệt vị thế/lệnh chờ bằng `order_type`**, không bằng `state` (vị thế mới mở có thể kẹt ở `Started` lâu).
4. `orders()` có thể **trễ một nhịp** sau khi lệnh vừa trả về; `close()`/`modify()` đọc volume/stops từ `orders()` → đợi đóng một phần hiện ra rồi mới thao tác tiếp trên cùng vị thế.
5. Lệnh market cần giá → kể cả `*_async` cũng chờ quote đầu tiên (tối đa `quote_timeout`).
6. Equity/profit/margin tính từ quote cache → phải subscribe symbol của vị thế hoặc dùng `account(refresh=True)`.
7. `lots_for_risk` **từ chối** nếu chưa `calibrate_money_scale` thành công (cần đủ deal đã đóng không swap/commission); làm tròn **xuống**; `ok=True` vẫn có thể kèm `warnings` (lot tối thiểu rủi ro hơn yêu cầu tới `max_ratio` 2×). Tài khoản mới chưa có deal → không calibrate được → [suy] ta vẫn có thể tự tính bằng `tick_value` như hiện nay.
8. Sau khi tự nối lại: subscriptions được khôi phục, **snapshot cache thì không** → đọc lại `account()` và `orders()`.
9. Không gọi `connect()` trong vòng lặp khi `connected` false — broker có thể cấm login; mỗi lần còn tốn lượt license.

## 4. Lỗi (Python) [nêu]

`WmtError` ← `LicenseError(.reason)`, `TokenServiceError`, `ConnectError`, `ConnectionLostError`, `ServerError(.code tên, .code_value số)` ← `InvestorModeError`, `InvalidRequestError` (cũng là `ValueError`), `BusyError`, `ProxyError`, `RequestTimeout` (cũng là `TimeoutError`), `NoQuoteError`, `NotConnectedError`, `CoreNotFoundError`, `RuntimeNotFoundError`. Ngoại lệ gốc .NET giữ ở `__cause__`; gọi qua `client.raw` thì nhận ngoại lệ .NET thô.

Mã `ServerError.code` hay gặp khi đặt lệnh: `DONE`/`REQUEST_EXECUTED`, `REQUOTE`/`PRICE_CHANGED`, `NO_MONEY`, `MARKET_CLOSED`, `INVALID_VOLUME`/`INVALID_PRICE`/`INVALID_STOPS`, `TRADE_DISABLED`/`AUTOTRADE_DISABLE_SERVER`, `TOO_MANY_TRADE_REQUESTS`/`TOO_FREQUENT_REQUEST`. Khi đăng nhập: `INVALID_ACCOUNT`, `ACCOUNT_DISABLED`, `UNALLOWED_IP_ADDRESS`, `OLD_VERSION`.

Lỗi trạng thái "trơn" của lõi C# (chỉ khớp được bằng message): `Not connected`, `Download Order History Running`, `Request Lots = 0`, `Previous request still running`, `Cannot DownloadQuoteHistory in N ms`, `If timeframe > 60 it should be in whole hours`.

## 5. Ví dụ kèm gói (`nguon/pmt5api/examples/`)

`connect.py` (đọc tài khoản), `stream_quotes.py`, `stream_async.py`, `bars.py`, `pnl.py`, `sizing.py`, `servers.py`, `trade_demo.py` (mở 0.01 lot → sửa SL → đóng; bắt buộc `PMT5_ALLOW_TRADE=1`, chỉ demo). Biến môi trường mẫu: `PMT5_LOGIN`, `PMT5_PASSWORD`, `PMT5_HOST`, `PMT5_PORT`.
