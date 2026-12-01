"""Thay thế TỐI THIỂU cho `de/src/configuration.py` (DE, 1.160 dòng): chỉ phần `trade_chart.py` cần.

DE dựng "plan" bằng `parse_plan`, hàm này nạp cả code chiến lược/chỉ báo của DE nên không chép được. Ở đây `fetch_plan` đọc CÙNG văn bản config JSON mà DE cất trên Redis (LIST `L_CONFIG` + HASH `L_CONFIG:<n>`, field `config`)
và chỉ lấy các trường trade_chart dùng: nguồn nến, Redis đầu ra, các profile (tên, khung trigger, symbol, loại lệnh), số lẻ giá, timeout. KHÔNG kiểm tham số chiến lược/chỉ báo như `parse_plan`: bản này chỉ để HIỂN THỊ.

Địa chỉ Redis không nằm trên Redis (DE giữ ở de_config.yaml, có mật khẩu): ở OE chúng nằm ở `trade_chart.yaml` cạnh thư mục `de/`; mật khẩu lấy từ biến môi trường (`${TÊN}` trong yaml), không bao giờ ghi ra file.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import redis
import yaml

from de.src.redis_connector import make_client, read_config

CONFIG_PATH = Path(__file__).resolve().parents[2] / "trade_chart.yaml"  # account_observing/trade_chart.yaml
_ENV_PATTERN = re.compile(r"^\$\{([A-Za-z0-9_]+)\}$")
_REDIS_DEFAULTS: dict[str, Any] = {  # cùng mặc định của DE; khai thêm ở `redis:` của config trên Redis thì đè lên
    "socket_timeout_seconds": 5,
    "socket_connect_timeout_seconds": 5,
    "healthcheck_interval_seconds": 30,
}
_STRATEGY_ONLY_KEYS = ("file", "params", "profiles")  # khoá chỉ ở mức chiến lược; mọi khoá khác là phần chung mà profile kế thừa
DEFAULT_PROFILE = "default"


def require(cfg: dict[str, Any], key: str, path: str) -> Any:
    """Đọc bắt buộc 1 key: không có giá trị mặc định nào trong code. Thiếu key thì raise ngay, chỉ rõ đường dẫn cần điền."""
    if key not in cfg:
        raise KeyError(f"trade_chart.yaml / config DE thiếu '{path}'")
    return cfg[key]


def timeframe_duration(timeframe: object) -> pd.Timedelta:
    """Đổi mã khung (M10, M45, H3, D1, W...) thành độ dài chính xác. Mã sai thì ValueError. Chép nguyên từ DE."""
    code = str(timeframe or "").strip().upper()
    units = {"M": "minutes", "H": "hours", "D": "days", "W": "weeks"}
    unit = units.get(code[:1])
    amount_text = code[1:] or "1"
    if unit is None or not amount_text.isdigit() or int(amount_text) <= 0:
        raise ValueError(f"Unsupported timeframe '{timeframe}'")
    return pd.Timedelta(**{unit: int(amount_text)})


# -- plan (chỉ các trường trade_chart đọc) ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """Một nguồn nến: Redis nguồn (``endpoint``), db, tiền tố key và các symbol nó nuôi."""

    endpoint: dict[str, Any]
    db: int
    key_prefix: str
    symbols: tuple[str, ...]


@dataclass(frozen=True)
class Profile:
    """Một profile của chiến lược: tên, khung trigger, symbol và loại lệnh (các trường khác của DE không cần để hiển thị)."""

    name: str
    trigger: str
    symbols: tuple[str, ...]
    order_type: str


@dataclass(frozen=True)
class Strategy:
    profiles: tuple[Profile, ...]


@dataclass(frozen=True)
class Plan:
    """Phần config DE mà trade_chart cần: ``timeouts`` (cho make_client), ``sources`` (nguồn nến), ``output`` (Redis đầu ra: host/port/password/db + các tiền tố), ``strategies``, ``price_decimals``."""

    timeouts: dict[str, Any]
    sources: dict[str, Source]
    output: dict[str, Any]
    strategies: dict[str, Strategy]
    price_decimals: dict[str, int]


# -- bootstrap: địa chỉ Redis (trade_chart.yaml) ---------------------------------------------------------------------------------------------------------


def _expand_env(value: Any, path: str) -> Any:
    """``${TÊN}`` (cả chuỗi) thành giá trị biến môi trường TÊN; chưa đặt thì RuntimeError (không rơi về chuỗi rỗng để khỏi nối nhầm không mật khẩu). Giá trị khác giữ nguyên."""
    if isinstance(value, str):
        match = _ENV_PATTERN.match(value)
        if match:
            name = match.group(1)
            if name not in os.environ:
                raise RuntimeError(f"trade_chart.yaml: '{path}' cần biến môi trường {name} (chưa đặt)")
            return os.environ[name]
    return value


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise TypeError(f"{path.name} must be a mapping")
    return loaded


def load_bootstrap(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Phần nối Redis của trade_chart.yaml: ``servers`` (tên -> host/port/password) và ``store`` (nơi DE cất config: host/port/password/db/key_prefix)."""
    redis_cfg = require(_load_yaml(path), "redis", "redis")
    raw_servers = require(redis_cfg, "servers", "redis.servers")
    servers: dict[str, dict[str, Any]] = {}
    for name, block in raw_servers.items():
        where = f"redis.servers.{name}"
        servers[str(name)] = {
            "host": str(require(block, "host", f"{where}.host")),
            "port": int(require(block, "port", f"{where}.port")),
            "password": str(_expand_env(block.get("password", ""), f"{where}.password") or ""),
        }
    store = require(redis_cfg, "store", "redis.store")
    return {
        "servers": servers,
        "store": {**_endpoint(servers, require(store, "server", "redis.store.server"), "redis.store.server"), "db": int(require(store, "db", "redis.store.db")), "key_prefix": str(require(store, "key_prefix", "redis.store.key_prefix"))},
    }


def _endpoint(servers: dict[str, dict[str, Any]], name: object, path: str) -> dict[str, Any]:
    if name not in servers:
        raise KeyError(f"'{path}' names server '{name}', which is not declared in trade_chart.yaml redis.servers (declared: {', '.join(map(str, servers))})")
    block = servers[str(name)]
    return {"host": block["host"], "port": block["port"], "password": block["password"]}


# -- đọc config DE trên Redis -----------------------------------------------------------------------------------------------------------------------------


def _names(raw: Any, path: str) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise TypeError(f"config DE: '{path}' must be a non-empty list")
    return tuple(str(item).strip().upper() for item in raw)


def _symbols(block: dict[str, Any], path: str, operating: tuple[str, ...]) -> tuple[str, ...]:
    """``symbols`` của profile: ``all`` = mọi symbol của các nguồn nến, hoặc danh sách."""
    raw = require(block, "symbols", f"{path}.symbols")
    if isinstance(raw, str) and raw.strip().lower() == "all":
        return operating
    return _names(raw, f"{path}.symbols")


def _profiles(block: dict[str, Any], path: str, operating: tuple[str, ...]) -> tuple[Profile, ...]:
    """Mỗi profile = phần chung ở mức chiến lược + khoá riêng của profile. Chiến lược không khai ``profiles`` thì chính khối của nó là profile ``default``."""
    shared = {key: value for key, value in block.items() if key not in _STRATEGY_ONLY_KEYS}
    declared = block.get("profiles")
    items = list(declared.items()) if isinstance(declared, dict) and declared else [(DEFAULT_PROFILE, {})]
    profiles = []
    for name, own in items:
        merged = {**shared, **(own or {})}
        where = f"{path}.profiles.{name}"
        profiles.append(
            Profile(
                name=str(name),
                trigger=str(require(merged, "trigger", f"{where}.trigger")).strip().upper(),
                symbols=_symbols(merged, where, operating),
                order_type=str(require(merged, "order_type", f"{where}.order_type")).strip().upper(),
            )
        )
    return tuple(profiles)


def parse_plan_for_display(config: dict[str, Any], servers: dict[str, dict[str, Any]]) -> Plan:
    """Từ văn bản config DE (đã ``json.loads``) và địa chỉ Redis (``servers``) lấy đúng các trường trade_chart cần."""
    redis_cfg = require(config, "redis", "redis")
    top = {**_REDIS_DEFAULTS, **redis_cfg}
    candles = require(redis_cfg, "candles", "redis.candles")
    source = Source(  # config DE từ v22: nguồn nến khai thẳng trong redis.candles (v21 trở về trước: redis.candles.sources.<tên>)
        _endpoint(servers, require(candles, "server", "redis.candles.server"), "redis.candles.server"),
        int(require(candles, "db", "redis.candles.db")),
        str(require(candles, "key_prefix", "redis.candles.key_prefix")),
        _names(require(candles, "symbols", "redis.candles.symbols"), "redis.candles.symbols"),
    )
    sources = {"default": source}  # trade_chart.py vẫn duyệt `plan.sources`: một nguồn duy nhất, tên "default" như ở v21
    operating = source.symbols
    out = require(redis_cfg, "output", "redis.output")
    output = {
        **_endpoint(servers, require(out, "server", "redis.output.server"), "redis.output.server"),
        "db": int(require(out, "db", "redis.output.db")),
        **{key: str(require(out, key, f"redis.output.{key}")).strip() for key in ("strategy_prefix", "trend_prefix", "signal_prefix", "channel_prefix")},
    }
    strategies = {
        str(name): Strategy(_profiles(block, f"strategies.{name}", operating))
        for name, block in require(config, "strategies", "strategies").items()
    }
    live = config.get("live") or {}
    price_decimals = {str(symbol).strip().upper(): int(digits) for symbol, digits in (live.get("price_decimals") or {}).items()}
    timeouts = {
        "socket_timeout": float(top["socket_timeout_seconds"]),
        "connect_timeout": float(top["socket_connect_timeout_seconds"]),
        "healthcheck_interval": int(top["healthcheck_interval_seconds"]),
    }
    return Plan(timeouts=timeouts, sources=sources, output=output, strategies=strategies, price_decimals=price_decimals)


def fetch_plan(local: dict[str, Any], *, client: redis.Redis | None = None) -> tuple[int, Plan]:
    """Đọc phiên bản config MỚI NHẤT của DE trên Redis. Chưa có phiên bản nào thì RuntimeError. Trả về ``(số phiên bản, Plan)``."""
    store = local["store"]
    connection = client if client is not None else make_client(host=store["host"], port=store["port"], password=store["password"], db=store["db"])
    try:
        latest = read_config(connection, key_prefix=store["key_prefix"])
    finally:
        if client is None:
            connection.close()
    if latest is None:
        raise RuntimeError(f"Redis chưa có config DE nào ở '{store['key_prefix']}' (db {store['db']})")
    return latest[0], parse_plan_for_display(json.loads(latest[1]), local["servers"])
