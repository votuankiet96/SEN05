import os, sys
sys.path.insert(0, os.environ["MT5ENV"])
import MetaTrader5 as mt5
syms = sorted(n for n in dir(mt5) if n.startswith("SYMBOL_"))
prefixes = {}
for n in syms:
    key = "_".join(n.split("_")[:3])
    prefixes.setdefault(key, []).append(n)
print("total SYMBOL_* constants:", len(syms))
for k, v in prefixes.items():
    print(f"{k}: {len(v)}")
print("has SYMBOL_FILLING_*:", any(n.startswith("SYMBOL_FILLING") for n in syms))
print("has SYMBOL_EXPIRATION_*:", any(n.startswith("SYMBOL_EXPIRATION") for n in syms))
print("has SYMBOL_ORDER_ (non-S):", [n for n in syms if n.startswith("SYMBOL_ORDER_")])
print("other top-level groups:", sorted({n.split('_')[0] for n in dir(mt5) if n.isupper()}))
mt5.shutdown()
