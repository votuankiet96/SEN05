"""Thăm dò CỤC BỘ lần 4: dải giá trị magic và kiểu symbol (bắt cả ngoại lệ Python thật, vì magic âm làm lõi ném OverflowError)."""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.environ["MT5ENV"])
import MetaTrader5 as mt5  # noqa: E402

BASE = {
    "action": mt5.TRADE_ACTION_PENDING, "symbol": "EURUSD", "volume": 0.01, "type": mt5.ORDER_TYPE_BUY_STOP,
    "price": 1.2345, "sl": 1.2300, "tp": 1.2400, "type_time": mt5.ORDER_TIME_SPECIFIED,
    "type_filling": mt5.ORDER_FILLING_RETURN, "magic": 123456, "expiration": 1790000000, "comment": "x",
}


def verdict(**over):
    try:
        mt5.order_send(dict(BASE, **over))
    except BaseException as exc:  # noqa: BLE001
        cause = f" <- {type(exc.__cause__).__name__}: {exc.__cause__}" if exc.__cause__ else ""
        return f"EXCEPTION {type(exc).__name__}: {exc}{cause}"
    code, msg = mt5.last_error()
    return "ACCEPTED-by-parser" if code == -10004 else f"REJECTED {msg}"


print("== magic range ==")
for v in (0, -1, 1, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**53, 2**63 - 1, 2**63, 2**64 - 1, 2**64):
    print(f"  magic={v}:", verdict(magic=v))
print("== expiration range (int epoch) ==")
for v in (0, -1, 1790000000, 2**31 - 1, 2**31, 2**32, 2**40):
    print(f"  expiration={v}:", verdict(expiration=v))
print("== position/order/stoplimit/deviation ranges ==")
for key, vals in (("deviation", (0, 10, -1, 2**31, 2**32)), ("position", (0, 1, 2**40, -1)), ("order", (0, 1, 2**40, -1))):
    for v in vals:
        print(f"  {key}={v}:", verdict(**{key: v}))
print("== symbol type/empty ==")
for label, v in (("str", "EURUSD"), ("empty", ""), ("None", None), ("bytes", b"EURUSD"), ("with dot", "US30.cash"), ("with hash", "#US30"), ("unicode", "Âu40")):
    print(f"  symbol={label:8s}:", verdict(symbol=v))
mt5.shutdown()
