"""Thăm dò CỤC BỘ lần 2 (không terminal/mạng/tài khoản): ngưỡng độ dài comment, kiểu tham số thời gian, dạng gọi hàm lịch sử."""
import io
import os
import sys
from datetime import datetime, timedelta, timezone

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.environ["MT5ENV"])
import MetaTrader5 as mt5  # noqa: E402

BASE = {
    "action": mt5.TRADE_ACTION_PENDING, "symbol": "EURUSD", "volume": 0.01, "type": mt5.ORDER_TYPE_BUY_STOP,
    "price": 1.2345, "sl": 1.2300, "tp": 1.2400, "type_time": mt5.ORDER_TIME_SPECIFIED,
    "type_filling": mt5.ORDER_FILLING_RETURN, "magic": 123456,
}


def err_after(fn):
    try:
        res = fn()
    except Exception as exc:  # noqa: BLE001
        return f"EXC {type(exc).__name__}: {exc}"
    return f"result={res!r} last_error={mt5.last_error()}"


print("== comment length threshold (ASCII) ==")
for n in (20, 25, 30, 31, 32, 33, 35, 40):
    print(f"  len={n:2d}:", err_after(lambda n=n: mt5.order_send(dict(BASE, comment="c" * n, expiration=1790000000))))
print("== comment with non-ASCII (Vietnamese) ==")
for text in ("ví dụ", "ví dụ " * 5, "é" * 31, "é" * 32):
    print(f"  {text!r} (len={len(text)}, utf8 bytes={len(text.encode())}):", err_after(lambda t=text: mt5.order_send(dict(BASE, comment=t, expiration=1790000000))))
print("== comment type ==")
print("  comment=None:", err_after(lambda: mt5.order_send(dict(BASE, comment=None, expiration=1790000000))))
print("  comment=123:", err_after(lambda: mt5.order_send(dict(BASE, comment=123, expiration=1790000000))))

print("== expiration argument types (parser acceptance only) ==")
naive = datetime(2026, 10, 3, 12, 0, 0)
aware = datetime(2026, 10, 3, 12, 0, 0, tzinfo=timezone.utc)
for label, value in (("int epoch", 1790000000), ("float epoch", 1790000000.5), ("naive datetime", naive), ("aware UTC datetime", aware), ("str", "2026-10-03"), ("None", None)):
    print(f"  expiration={label:20s}:", err_after(lambda v=value: mt5.order_send(dict(BASE, comment="x", expiration=v))))

print("== other argument checks ==")
print("  volume as int 1:", err_after(lambda: mt5.order_send(dict(BASE, comment="x", expiration=1790000000, volume=1))))
print("  volume as str:", err_after(lambda: mt5.order_send(dict(BASE, comment="x", expiration=1790000000, volume="0.01"))))
print("  price as str:", err_after(lambda: mt5.order_send(dict(BASE, comment="x", expiration=1790000000, price="1.2"))))
print("  unknown key 'foo':", err_after(lambda: mt5.order_send(dict(BASE, comment="x", expiration=1790000000, foo=1))))
print("  missing action:", err_after(lambda: mt5.order_send({k: v for k, v in BASE.items() if k != "action"})))
print("  empty dict:", err_after(lambda: mt5.order_send({})))

print("== history/filters call forms ==")
now = datetime.now(timezone.utc)
print("  history_deals_get(from, to) positional:", err_after(lambda: mt5.history_deals_get(now - timedelta(days=1), now)))
print("  history_deals_get(date_from=, date_to=):", err_after(lambda: mt5.history_deals_get(date_from=now - timedelta(days=1), date_to=now)))
print("  history_deals_get(position=123):", err_after(lambda: mt5.history_deals_get(position=123)))
print("  history_deals_get(ticket=123):", err_after(lambda: mt5.history_deals_get(ticket=123)))
print("  history_deals_get(naive from/to):", err_after(lambda: mt5.history_deals_get(datetime.now() - timedelta(days=1), datetime.now())))
print("  history_deals_get(int epoch from/to):", err_after(lambda: mt5.history_deals_get(int(now.timestamp()) - 86400, int(now.timestamp()))))
print("  history_orders_get(position=123):", err_after(lambda: mt5.history_orders_get(position=123)))
print("  orders_get(symbol=):", err_after(lambda: mt5.orders_get(symbol="EURUSD")))
print("  orders_get(ticket=):", err_after(lambda: mt5.orders_get(ticket=1)))
print("  positions_get(group='*USD*'):", err_after(lambda: mt5.positions_get(group="*USD*")))
print("  symbol_select positional:", err_after(lambda: mt5.symbol_select("EURUSD", True)))
print("  symbol_info_tick positional:", err_after(lambda: mt5.symbol_info_tick("EURUSD")))
print("  copy_rates_from_pos positional:", err_after(lambda: mt5.copy_rates_from_pos("EURUSD", mt5.TIMEFRAME_H1, 0, 5)))
print("  order_calc_profit kw:", err_after(lambda: mt5.order_calc_profit(action=mt5.ORDER_TYPE_BUY, symbol="EURUSD", volume=1.0, price_open=1.1, price_close=1.2)))
print("  order_calc_margin positional:", err_after(lambda: mt5.order_calc_margin(mt5.ORDER_TYPE_BUY, "EURUSD", 1.0, 1.1)))
print("  login positional:", err_after(lambda: mt5.login(123456, "pw", "Srv")))
print("  login kw:", err_after(lambda: mt5.login(login=123456, password="pw", server="Srv")))
mt5.shutdown()
