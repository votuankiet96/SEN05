"""Thăm dò CỤC BỘ, KHÔNG terminal, KHÔNG mạng, KHÔNG tài khoản: cách lõi MetaTrader5 5.0.6231 phân tích tham số.
Mọi lời gọi đều thất bại trước khi có bất kỳ giao dịch nào (không có terminal để nói chuyện). Mục đích: biết hình thức gọi nào được lõi chấp nhận."""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.environ["MT5ENV"])
import MetaTrader5 as mt5  # noqa: E402

print("module version:", mt5.__version__, "| file:", mt5.__file__)
REQ = {
    "action": mt5.TRADE_ACTION_PENDING, "symbol": "EURUSD", "volume": 0.01, "type": mt5.ORDER_TYPE_BUY_STOP,
    "price": 1.2345, "sl": 1.2300, "tp": 1.2400, "type_time": mt5.ORDER_TIME_GTC,
    "type_filling": mt5.ORDER_FILLING_RETURN, "magic": 123456, "comment": "probe",
}


def attempt(label, fn):
    try:
        result = fn()
        print(f"{label:55s} -> result={result!r} | last_error={mt5.last_error()}")
    except Exception as exc:  # noqa: BLE001
        print(f"{label:55s} -> EXCEPTION {type(exc).__name__}: {exc} | last_error={mt5.last_error()}")


print("last_error at import:", mt5.last_error())
attempt("order_check(dict) positional", lambda: mt5.order_check(REQ))
attempt("order_check(**dict) keywords", lambda: mt5.order_check(**REQ))
attempt("order_check(request=dict)", lambda: mt5.order_check(request=REQ))
attempt("order_send(dict) positional", lambda: mt5.order_send(REQ))
attempt("order_send(**dict) keywords", lambda: mt5.order_send(**REQ))
attempt("order_send(request=dict)", lambda: mt5.order_send(request=REQ))
bad = dict(REQ, magic=2**40)
attempt("order_send(dict) magic=2**40 positional", lambda: mt5.order_send(bad))
attempt("order_send(**dict) magic=2**40", lambda: mt5.order_send(**bad))
bad = dict(REQ, magic=2**32 + 5)
attempt("order_send(dict) magic=2**32+5 positional", lambda: mt5.order_send(bad))
attempt("order_send(**dict) magic=2**32+5", lambda: mt5.order_send(**bad))
bad = dict(REQ, magic=2**31)
attempt("order_send(dict) magic=2**31 positional", lambda: mt5.order_send(bad))
attempt("order_send(**dict) magic=2**31", lambda: mt5.order_send(**bad))
bad = dict(REQ, comment="x" * 40)
attempt("order_send(dict) comment 40 chars positional", lambda: mt5.order_send(bad))
attempt("positions_get(symbol=...) keyword", lambda: mt5.positions_get(symbol="EURUSD"))
attempt("positions_get('EURUSD') positional", lambda: mt5.positions_get("EURUSD"))
attempt("symbol_info('EURUSD') positional", lambda: mt5.symbol_info("EURUSD"))
attempt("order_calc_profit positional 5 args", lambda: mt5.order_calc_profit(mt5.ORDER_TYPE_BUY, "EURUSD", 1.0, 1.1, 1.2))
attempt("terminal_info()", lambda: mt5.terminal_info())
attempt("version()", lambda: mt5.version())
attempt("initialize(timeout=3000) with no terminal installed", lambda: mt5.initialize(timeout=3000))
print("final last_error:", mt5.last_error())
mt5.shutdown()
