"""Thăm dò CỤC BỘ lần 3 (không terminal/mạng/tài khoản): ngưỡng comment (ký tự hay byte), kiểu số cho price/sl/tp/volume/magic."""
import io
import os
import sys
from decimal import Decimal

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.environ["MT5ENV"])
import MetaTrader5 as mt5  # noqa: E402
import numpy as np  # noqa: E402

BASE = {
    "action": mt5.TRADE_ACTION_PENDING, "symbol": "EURUSD", "volume": 0.01, "type": mt5.ORDER_TYPE_BUY_STOP,
    "price": 1.2345, "sl": 1.2300, "tp": 1.2400, "type_time": mt5.ORDER_TIME_SPECIFIED,
    "type_filling": mt5.ORDER_FILLING_RETURN, "magic": 123456, "expiration": 1790000000, "comment": "x",
}


def verdict(**over):
    req = dict(BASE, **over)
    res = mt5.order_send(req)
    code, msg = mt5.last_error()
    return "ACCEPTED-by-parser" if code == -10004 else f"REJECTED {msg}"


print("== ASCII comment length 24..30 ==")
for n in range(24, 31):
    print(f"  len={n}:", verdict(comment="a" * n))
print("== 2-byte chars (é): count vs bytes ==")
for n in (10, 12, 13, 14, 15, 16):
    s = "é" * n
    print(f"  chars={n} utf8_bytes={len(s.encode('utf-8'))}:", verdict(comment=s))
print("== comment with typical OF label forms ==")
for s in ("combo_H1_L2", "combo:H1:L2:20261002T0300", "g20261002T030000:H1:L2", "OF12|US30|H1|L2|0300Z", "a" * 28, "a" * 29):
    print(f"  {s!r} len={len(s)}:", verdict(comment=s))

print("== numeric types for volume ==")
for label, v in (("float 1.0", 1.0), ("int 1", 1), ("np.float64", np.float64(0.01)), ("Decimal", Decimal("0.01")), ("bool True", True), ("np.float32", np.float32(0.01)), ("np.int64", np.int64(1))):
    print(f"  volume={label:12s}:", verdict(volume=v))
print("== numeric types for price/sl/tp ==")
for label, v in (("float", 1.2345), ("int 1", 1), ("np.float64", np.float64(1.2345)), ("Decimal", Decimal("1.2345")), ("0.0 (unset)", 0.0), ("None", None)):
    print(f"  price={label:12s}:", verdict(price=v), "| sl:", verdict(sl=v), "| tp:", verdict(tp=v))
print("== integer types for action/type/magic/deviation ==")
for label, v in (("int", 5), ("np.int64", np.int64(5)), ("float 5.0", 5.0), ("bool", True)):
    print(f"  action={label:10s}:", verdict(action=v), "| type:", verdict(type=v), "| magic:", verdict(magic=v), "| deviation:", verdict(deviation=v))
print("== magic range ==")
for v in (0, -1, 2**31 - 1, 2**31, 2**32 - 1, 2**32, 2**63 - 1, 2**63, 2**64 - 1, 2**64):
    print(f"  magic={v}:", verdict(magic=v))
print("== symbol type/empty ==")
for label, v in (("str", "EURUSD"), ("empty", ""), ("None", None), ("bytes", b"EURUSD"), ("unicode", "US30.cash")):
    print(f"  symbol={label:8s}:", verdict(symbol=v))
mt5.shutdown()
