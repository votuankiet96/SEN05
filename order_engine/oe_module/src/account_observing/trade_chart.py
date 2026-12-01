"""
OE Account Snapshot: chart theo dõi kết quả đặt lệnh của OE trên từng tài khoản. Module HIỂN THỊ của DE: chỉ ĐỌC Redis, không ghi, không nghe keyspace, không tự nối (dùng ``redis_connector.make_client``).

Mô tả:
    1. BA NGUỒN, đều chỉ đọc: nến đã đóng của nguồn nến (Core AEN, đúng nguồn các runner của DE đọc), tín hiệu cuối của DE (``L_DE_*``) và SỔ LỆNH do OE ghi (``L_OE_*``; server, db, tiền tố và phiên bản
       ``schema`` khai ở mục ``trade_chart`` của de_config.yaml). Sổ gắn với tín hiệu bằng ``group_id`` = ``clientOrderId`` của DE. Chỉ đọc sổ có ``META.schema`` đúng số đã khai: sổ khác phiên bản bị từ chối
       (HTTP 400) chứ không hiển thị sai.
    2. SỔ OE KHÔNG CÓ giá vào/ra, SL/TP, khối lượng hay hướng lệnh (mỗi chân L1, L2, ... chỉ có status, risk_amount, net_profit, created_at, updated_at, order_id, position_id). Hướng và loại lệnh lấy từ tín
       hiệu DE; giá vào chỉ là ƯỚC LƯỢNG (lệnh STOP: ``stopPrice``; lệnh không có giá: close của nến tín hiệu). Giờ đóng của chân CLOSED lấy từ ``updated_at``; ``net_profit`` của chân đã đóng là lãi/lỗ thật,
       của chân đang mở (FILLED) chưa có.
    3. Việc chart làm: nến + dấu tín hiệu (xám nếu tài khoản không có lệnh cho tín hiệu đó) + dấu mở/đóng chân lệnh; đường lãi/lỗ cộng dồn (chân đã đóng) cả tài khoản và theo từng chiến lược; thống kê theo chiến lược,
       symbol, chân lệnh; bảng lệnh gần nhất; bảng kênh trigger của từng (chiến lược, symbol, khung): số kết nối đang nghe kênh (``PUBSUB NUMSUB``), tín hiệu cuối và tài khoản đang chọn đã có lệnh cho nó chưa.
    4. Chạy: ``./.venv/bin/python -m de.src.vendor.trade_chart`` (host và cổng lấy từ ``trade_chart.serve``). Trang tự chứa (thư viện Lightweight Charts nằm cùng thư mục với file này), không cần internet.

Không biết luật chốt tín hiệu hay chiến lược nào: tên chiến lược, symbol, khung, kênh đều lấy từ config đang chạy trên Redis (``configuration.fetch_plan``).
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
import redis
import yaml
from flask import Flask, Response, jsonify, request

from de.src import configuration
from de.src.data_engine import candle_key, pair_list_key, read_candles
from de.src.redis_connector import make_client
from de.src.util import DEFAULT_PRICE_DECIMALS, channel_name, module_token

SETTINGS_KEY = "trade_chart"
_VENDOR_JS_PATH = Path(__file__).resolve().parent / "lightweight-charts.js"
# Từ vựng của sổ OE (schema ``trade_chart.ledger.schema``): chân đã đóng có lãi/lỗ thật; chân khớp lệnh đang mở thì chưa.
STATUS_CLOSED = "CLOSED"
STATUS_OPEN = "FILLED"
BUY_COLOR = "#22c55e"
SELL_COLOR = "#ef4444"
NEUTRAL_COLOR = "#94a3b8"
WIN_COLOR = "#38bdf8"
LOSS_COLOR = "#f59e0b"
_META_SUFFIX = "_META"
_LEG_STATUS = re.compile(r"^L(\d+)_status$")
_ACRONYMS = frozenset({"ma", "ema", "sma", "macd", "atr", "rsi"})  # chữ viết tắt giữ in hoa khi đổi tên chiến lược khai ở config thành tên hiển thị
_EPOCH = pd.Timestamp("1970-01-01")
_ONE_SECOND = pd.Timedelta(seconds=1)


# -- cấu hình của chart (mục ``trade_chart`` ở de_config.yaml) ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """Mục ``trade_chart`` của de_config.yaml: nơi đọc sổ OE, địa chỉ phục vụ trang và vài tham số xem."""

    ledger_server: str  # tên server khai ở redis.servers
    ledger_db: int
    ledger_prefix: str
    ledger_schema: str  # chỉ đọc sổ có META.schema đúng chuỗi này
    host: str
    port: int
    default_bars: int  # số nến hiển thị mặc định
    max_bars: int  # trần số nến một lần xem (nguồn nến giữ tối đa chừng này)
    refresh_seconds: int  # chu kỳ trang hỏi lại dữ liệu
    plan_refresh_seconds: int  # chu kỳ nạp lại config từ Redis
    table_rows: int  # số lệnh gần nhất trong bảng lệnh


def _section(cfg: Mapping[str, Any], key: str, path: str) -> Mapping[str, Any]:
    value = configuration.require(dict(cfg), key, path)
    if not isinstance(value, Mapping):
        raise TypeError(f"de_config.yaml: '{path}' must be a mapping")
    return value


def _text(cfg: Mapping[str, Any], key: str, path: str) -> str:
    value = str(configuration.require(dict(cfg), key, f"{path}.{key}")).strip()
    if not value:
        raise ValueError(f"de_config.yaml: '{path}.{key}' must not be empty")
    return value


def _integer(cfg: Mapping[str, Any], key: str, path: str, minimum: int) -> int:
    value = configuration.require(dict(cfg), key, f"{path}.{key}")
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"de_config.yaml: '{path}.{key}' must be an integer >= {minimum}")
    return value


def parse_settings(file_config: Mapping[str, Any]) -> Settings:
    """Đọc và kiểm mục ``trade_chart`` của de_config.yaml (đã đọc thành dict). Không có giá trị ngầm: thiếu key thì KeyError nêu đúng đường dẫn, sai kiểu hay vô lý thì ValueError."""
    section = _section(file_config, SETTINGS_KEY, SETTINGS_KEY)
    ledger = _section(section, "ledger", f"{SETTINGS_KEY}.ledger")
    serve = _section(section, "serve", f"{SETTINGS_KEY}.serve")
    view = _section(section, "view", f"{SETTINGS_KEY}.view")
    default_bars = _integer(view, "default_bars", f"{SETTINGS_KEY}.view", 1)
    max_bars = _integer(view, "max_bars", f"{SETTINGS_KEY}.view", 1)
    if default_bars > max_bars:
        raise ValueError(f"de_config.yaml: '{SETTINGS_KEY}.view.default_bars' ({default_bars}) exceeds '{SETTINGS_KEY}.view.max_bars' ({max_bars})")
    return Settings(
        ledger_server=_text(ledger, "server", f"{SETTINGS_KEY}.ledger"),
        ledger_db=_integer(ledger, "db", f"{SETTINGS_KEY}.ledger", 0),
        ledger_prefix=_text(ledger, "key_prefix", f"{SETTINGS_KEY}.ledger"),
        ledger_schema=_text(ledger, "schema", f"{SETTINGS_KEY}.ledger"),
        host=_text(serve, "host", f"{SETTINGS_KEY}.serve"),
        port=_integer(serve, "port", f"{SETTINGS_KEY}.serve", 1),
        default_bars=default_bars,
        max_bars=max_bars,
        refresh_seconds=_integer(view, "refresh_seconds", f"{SETTINGS_KEY}.view", 1),
        plan_refresh_seconds=_integer(view, "plan_refresh_seconds", f"{SETTINGS_KEY}.view", 1),
        table_rows=_integer(view, "table_rows", f"{SETTINGS_KEY}.view", 1),
    )


def load_settings(path: Path = configuration.CONFIG_PATH) -> Settings:
    """``parse_settings`` trên de_config.yaml."""
    with path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise TypeError(f"{path.name} must be a mapping")
    return parse_settings(loaded)


# -- ngữ cảnh: config đang chạy + kết nối ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Context:
    """Config đang dùng (số phiên bản và ``Plan`` đã kiểm), mục ``trade_chart``, địa chỉ Redis cất sổ OE, cách mở kết nối chỉ-đọc tới một db (``connect(endpoint, db)``, có nhớ kết nối) và đồng hồ (giây epoch)."""

    version: int
    plan: configuration.Plan
    settings: Settings
    ledger_endpoint: dict[str, Any]
    connect: Callable[[dict[str, Any], int], redis.Redis]
    clock: Callable[[], float]


class Provider:
    """Giữ ``Context`` hiện hành và nạp lại config từ Redis tối đa mỗi ``plan_refresh_seconds`` giây. Nạp lỗi mà đã có config cũ thì giữ bản cũ; chưa có bản nào thì để lỗi nổi lên cho route trả 503."""

    def __init__(
        self,
        local: dict[str, Any],
        settings: Settings,
        *,
        loader: Callable[[], tuple[int, configuration.Plan]] | None = None,
        connect: Callable[[dict[str, Any], int], redis.Redis] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
    ) -> None:
        servers = local["servers"]
        if settings.ledger_server not in servers:
            raise ValueError(f"de_config.yaml: '{SETTINGS_KEY}.ledger.server' names server '{settings.ledger_server}', which is not declared in redis.servers (declared: {', '.join(map(str, servers))})")
        block = servers[settings.ledger_server]
        self._settings = settings
        self._ledger_endpoint = {"host": str(block["host"]), "port": int(block["port"]), "password": str(block["password"] or "")}
        self._loader = loader or (lambda: configuration.fetch_plan(local))
        self._connect = connect or self._cached_connect
        self._monotonic = monotonic
        self._clock = clock
        self._clients: dict[tuple[Any, ...], redis.Redis] = {}
        self._context: Context | None = None
        self._loaded_at = 0.0

    def _cached_connect(self, endpoint: dict[str, Any], db: int) -> redis.Redis:
        timeouts = self._context.plan.timeouts if self._context is not None else {}
        key = (endpoint["host"], endpoint["port"], db)
        if key not in self._clients:
            self._clients[key] = make_client(host=endpoint["host"], port=endpoint["port"], password=endpoint["password"], db=db, **timeouts)
        return self._clients[key]

    def get(self) -> Context:
        if self._context is None or self._monotonic() - self._loaded_at >= self._settings.plan_refresh_seconds:
            try:
                version, plan = self._loader()
            except (redis.RedisError, RuntimeError, ValueError, KeyError, TypeError):
                if self._context is None:
                    raise
            else:
                self._context = Context(version, plan, self._settings, self._ledger_endpoint, self._connect, self._clock)
            self._loaded_at = self._monotonic()
        assert self._context is not None
        return self._context


def _ledger(ctx: Context) -> redis.Redis:
    return ctx.connect(ctx.ledger_endpoint, ctx.settings.ledger_db)


def _output(ctx: Context) -> redis.Redis:
    return ctx.connect(ctx.plan.output, ctx.plan.output["db"])


def _source_of(plan: configuration.Plan, symbol: str) -> configuration.Source:
    """Nguồn nến nuôi ``symbol`` (mỗi symbol chỉ thuộc một nguồn)."""
    for source in plan.sources.values():
        if symbol in source.symbols:
            return source
    raise ValueError(f"symbol '{symbol}' is fed by no candle source")


# -- đọc giá trị ------------------------------------------------------------------------------------------------------------------------------------


def _number(value: Any) -> float | None:
    """Số thực hữu hạn từ chuỗi Redis; rỗng hoặc không đọc được thì None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _unix(value: Any) -> int | None:
    """Giây epoch UTC của một chuỗi giờ (ISO có hoặc không có múi giờ, hoặc ``YYYY-MM-DD HH:MM:SS`` là UTC); rỗng hoặc sai thì None."""
    if value in (None, ""):
        return None
    try:
        moment = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(moment):
        return None
    moment = moment.tz_localize("UTC") if moment.tzinfo is None else moment.tz_convert("UTC")
    return int(moment.timestamp())


def _glob_escape(text: str) -> str:
    """Thoát ký tự glob của Redis để một tên lạ không biến thành mẫu."""
    return "".join(f"\\{ch}" if ch in "*?[]\\" else ch for ch in text)


def display_name(name: str) -> str:
    """Tên hiển thị của một chiến lược khai ở config: bỏ gạch dưới, viết hoa chữ đầu mỗi từ, giữ chữ viết tắt in hoa (``ma_cross`` thành ``MA Cross``, ``combo`` thành ``Combo``)."""
    return " ".join(part.upper() if part.lower() in _ACRONYMS else part.capitalize() for part in name.split("_"))


def strategy_label(plan: configuration.Plan, token: str, timeframe: str) -> str:
    """Nhãn một (chiến lược, khung) trong sổ: tên hiển thị của chiến lược kèm khung (``MA Cross M10``, ``Combo M30``). Chiến lược đã bỏ khỏi config thì chỉ còn token của key, viết hoa chữ đầu (``Oldone M5``)."""
    for name in plan.strategies:
        if module_token(name) == token:
            return f"{display_name(name)} {timeframe}"
    return f"{token.capitalize()} {timeframe}"


# -- sổ lệnh OE -------------------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Account:
    """Một tài khoản trong sổ OE (key ``{tiền tố}_{tên}_META``). ``ok`` = ``META.schema`` đúng phiên bản chart đọc được."""

    name: str
    account_id: str
    created_at: str
    schema: str
    ok: bool


@dataclass(frozen=True)
class LedgerList:
    """LIST các mốc của một (tài khoản, chiến lược, symbol, khung): ``{tiền tố}_{tài khoản}_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}``."""

    key: str
    strategy: str  # token của chiến lược (``MACROSS``)
    symbol: str
    timeframe: str


@dataclass(frozen=True)
class Group:
    """Một tín hiệu mà OE đã xử lý cho một tài khoản (HASH ``<LIST>:{mốc}``): ``group_id`` = ``clientOrderId`` của DE, ``legs`` là các chân lệnh (L1, L2, ...) theo thứ tự số."""

    account: str
    strategy: str
    symbol: str
    timeframe: str
    stamp: str  # giờ MỞ nến tín hiệu, UTC
    group_id: str
    broker_symbol: str
    legs: tuple[dict[str, Any], ...]


def read_accounts(ledger: redis.Redis, settings: Settings) -> list[Account]:
    """Mọi tài khoản trong sổ (một key META mỗi tài khoản), sắp theo tên."""
    prefix = settings.ledger_prefix
    keys = sorted(key for key in ledger.scan_iter(match=f"{_glob_escape(prefix)}_*{_META_SUFFIX}", count=1000) if ":" not in key)
    if not keys:
        return []
    pipe = ledger.pipeline(transaction=False)
    for key in keys:
        pipe.hgetall(key)
    accounts = []
    for key, meta in zip(keys, pipe.execute(), strict=True):
        meta = meta or {}
        schema = str(meta.get("schema", ""))
        accounts.append(Account(key[len(prefix) + 1 : -len(_META_SUFFIX)], str(meta.get("account_id", "")), str(meta.get("created_at", "")), schema, schema == settings.ledger_schema))
    return accounts


def require_account(ctx: Context, name: str) -> Account:
    """Tài khoản ``name`` trong sổ, đọc được (schema đúng). Không có hoặc schema khác thì ValueError (HTTP 400) nêu lý do."""
    accounts = read_accounts(_ledger(ctx), ctx.settings)
    for account in accounts:
        if account.name == name:
            if not account.ok:
                raise ValueError(f"the ledger of '{name}' has schema '{account.schema}', this chart reads schema '{ctx.settings.ledger_schema}'")
            return account
    raise ValueError(f"account '{name}' is not one of {[account.name for account in accounts]}")


def ledger_lists(ledger: redis.Redis, settings: Settings, account: str) -> list[LedgerList]:
    """Các LIST của một tài khoản (bỏ HASH từng mốc và META), sắp theo key."""
    head = f"{settings.ledger_prefix}_{account}_"
    found = []
    for key in ledger.scan_iter(match=f"{_glob_escape(head)}*", count=1000):
        if ":" in key or key.endswith(_META_SUFFIX):
            continue
        parts = key[len(head) :].split("_")
        if len(parts) == 3 and all(parts):
            found.append(LedgerList(key, parts[0], parts[1], parts[2]))
    return sorted(found, key=lambda item: item.key)


def parse_legs(fields: Mapping[str, str]) -> tuple[dict[str, Any], ...]:
    """Các chân lệnh của một HASH sổ: mỗi field ``L<n>_status`` mở một chân. Số chân do sổ quyết định, không viết cứng."""
    numbers = sorted({int(match.group(1)) for name in fields if (match := _LEG_STATUS.match(name))})
    legs = []
    for number in numbers:
        head = f"L{number}_"
        legs.append(
            {
                "leg": f"L{number}",
                "status": str(fields.get(head + "status", "")),
                "label": str(fields.get(head + "label", "")),
                "risk": _number(fields.get(head + "risk_amount")),
                "netProfit": _number(fields.get(head + "net_profit")),
                "createdAt": _unix(fields.get(head + "created_at")),
                "updatedAt": _unix(fields.get(head + "updated_at")),
                "orderId": str(fields.get(head + "order_id", "")),
                "positionId": str(fields.get(head + "position_id", "")),
            }
        )
    return tuple(legs)


def read_groups(ledger: redis.Redis, settings: Settings, account: str, *, symbol: str | None = None, timeframe: str | None = None) -> list[Group]:
    """Mọi tín hiệu OE đã xử lý của ``account`` (lọc theo symbol/khung nếu có), tăng dần theo giờ nến tín hiệu. Hai lượt pipeline bất kể bao nhiêu LIST."""
    wanted = [item for item in ledger_lists(ledger, settings, account) if (symbol is None or item.symbol == symbol) and (timeframe is None or item.timeframe == timeframe)]
    if not wanted:
        return []
    pipe = ledger.pipeline(transaction=False)
    for item in wanted:
        pipe.lrange(item.key, 0, -1)
    order = [(item, stamp) for item, stamps in zip(wanted, pipe.execute(), strict=True) for stamp in stamps]
    if not order:
        return []
    pipe = ledger.pipeline(transaction=False)
    for item, stamp in order:
        pipe.hgetall(candle_key(item.key, stamp))
    groups = [
        Group(account, item.strategy, item.symbol, item.timeframe, str(stamp), str(fields.get("group_id", "")), str(fields.get("symbol", "")), parse_legs(fields))
        for (item, stamp), fields in zip(order, pipe.execute(), strict=True)
        if fields
    ]
    return sorted(groups, key=lambda group: (group.stamp, group.strategy))


# -- tín hiệu DE và nến -----------------------------------------------------------------------------------------------------------------------------


def signal_json(stamp: str, fields: Mapping[str, str]) -> dict[str, Any]:
    """Một tín hiệu cuối của DE (HASH ``L_DE_*``) dạng gọn cho trang."""
    expires = _number(fields.get("expirationTimestamp"))
    return {
        "stamp": stamp,
        "barTime": _unix(stamp),
        "side": str(fields.get("tradeSide", "")),
        "orderType": str(fields.get("orderType", "")),
        "stopPrice": _number(fields.get("stopPrice")),
        "atr": _number(fields.get("atr")),
        "strategy": str(fields.get("strategy", "")),
        "clientOrderId": str(fields.get("clientOrderId", "")),
        "validFrom": _unix(fields.get("valid_from")),
        "expires": int(expires) if expires is not None else None,
        "comment": str(fields.get("comment", "")),
    }


def strategies_at(plan: configuration.Plan, symbol: str, timeframe: str) -> list[str]:
    """Tên các chiến lược chạy (symbol, khung trigger) này. Mỗi chiến lược có key tín hiệu cuối riêng ``L_DE_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}``, nên nhiều chiến lược chạy chung một cặp được."""
    return [name for name, strategy in plan.strategies.items() if any(profile.trigger == timeframe and symbol in profile.symbols for profile in strategy.profiles)]


def read_signals(ctx: Context, symbol: str, timeframe: str) -> list[dict[str, Any]]:
    """Tín hiệu cuối DE còn lưu cho (symbol, khung trigger) của MỌI chiến lược đang chạy cặp đó, tăng dần theo mốc. HASH đã hết hạn thì bỏ."""
    client = _output(ctx)
    keys = [pair_list_key(ctx.plan.output["signal_prefix"], symbol, timeframe, module_token(name)) for name in strategies_at(ctx.plan, symbol, timeframe)]
    if not keys:
        return []
    pipe = client.pipeline(transaction=False)
    for key in keys:
        pipe.lrange(key, 0, -1)
    order = [(key, stamp) for key, stamps in zip(keys, pipe.execute(), strict=True) for stamp in stamps]
    if not order:
        return []
    pipe = client.pipeline(transaction=False)
    for key, stamp in order:
        pipe.hgetall(candle_key(key, stamp))
    signals = [signal_json(str(stamp), fields) for (_, stamp), fields in zip(order, pipe.execute(), strict=True) if fields]
    return sorted(signals, key=lambda signal: (signal["barTime"] or 0, signal["strategy"]))


def read_group_signals(ctx: Context, groups: Sequence[Group]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Tín hiệu DE tương ứng từng nhóm lệnh (key ``L_DE_{CHIẾN LƯỢC}_{SYMBOL}_{KHUNG}`` của chính chiến lược trong sổ, cùng mốc và ``clientOrderId`` = ``group_id``); không còn trong Redis hoặc không khớp thì vắng mặt trong kết quả."""
    if not groups:
        return {}
    client = _output(ctx)
    prefix = ctx.plan.output["signal_prefix"]
    pipe = client.pipeline(transaction=False)
    for group in groups:
        pipe.hgetall(candle_key(pair_list_key(prefix, group.symbol, group.timeframe, group.strategy), group.stamp))
    found = {}
    for group, fields in zip(groups, pipe.execute(), strict=True):
        if fields and str(fields.get("clientOrderId", "")) == group.group_id:
            found[(group.symbol, group.timeframe, group.stamp)] = signal_json(group.stamp, fields)
    return found


def read_bar_closes(ctx: Context, wanted: Iterable[tuple[str, str, str]]) -> dict[tuple[str, str, str], float | None]:
    """Giá close của các nến (symbol, khung, giờ mở) từ nguồn nến (một lệnh HGET mỗi nến, gộp pipeline theo từng Redis nguồn). Nến đã quá tuổi giữ của nguồn thì None."""
    wanted = list(dict.fromkeys(wanted))
    by_client: dict[int, tuple[redis.Redis, list[tuple[str, str, str]], list[str]]] = {}
    closes: dict[tuple[str, str, str], float | None] = {}
    for symbol, timeframe, stamp in wanted:
        try:
            source = _source_of(ctx.plan, symbol)
        except ValueError:  # symbol đã bỏ khỏi config: sổ vẫn còn lệnh cũ của nó, chỉ không có giá
            closes[(symbol, timeframe, stamp)] = None
            continue
        client = ctx.connect(source.endpoint, source.db)
        entry = by_client.setdefault(id(client), (client, [], []))
        entry[1].append((symbol, timeframe, stamp))
        entry[2].append(candle_key(pair_list_key(source.key_prefix, symbol, timeframe), stamp))
    for client, pairs, keys in by_client.values():
        pipe = client.pipeline(transaction=False)
        for key in keys:
            pipe.hget(key, "close")
        for pair, value in zip(pairs, pipe.execute(), strict=True):
            closes[pair] = _number(value)
    return closes


def entry_estimate(signal: Mapping[str, Any] | None, close: float | None) -> dict[str, Any] | None:
    """Giá vào ƯỚC LƯỢNG (sổ OE không ghi giá vào): lệnh có ``stopPrice`` thì lấy nó; không có thì close của nến tín hiệu; không biết tín hiệu thì không ước lượng."""
    if signal is None:
        return None
    if signal["stopPrice"] is not None:
        return {"price": signal["stopPrice"], "basis": "stop price"}
    if close is not None:
        return {"price": close, "basis": "signal bar close"}
    return None


# -- tổng hợp ---------------------------------------------------------------------------------------------------------------------------------------


def leg_stats(legs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Thống kê một tập chân lệnh: số chân theo trạng thái, số chân đã đóng, thắng/thua, tổng lãi/lỗ của chân đã đóng và tổng rủi ro."""
    closed = [leg for leg in legs if leg["status"] == STATUS_CLOSED]
    profits = [leg["netProfit"] or 0.0 for leg in closed]
    return {
        "legs": len(legs),
        "status": dict(Counter(leg["status"] for leg in legs)),
        "closed": len(closed),
        "wins": sum(1 for profit in profits if profit > 0),
        "losses": sum(1 for profit in profits if profit < 0),
        "net": round(sum(profits), 2),
        "risk": round(sum(leg["risk"] or 0.0 for leg in legs), 2),
    }


def stats_by(groups: Sequence[Group], key_of: Callable[[Group, Mapping[str, Any]], str]) -> list[dict[str, Any]]:
    """Thống kê theo một khoá (nhãn chiến lược, symbol hay tên chân), sắp theo khoá."""
    buckets: dict[str, list[Mapping[str, Any]]] = {}
    for group in groups:
        for leg in group.legs:
            buckets.setdefault(key_of(group, leg), []).append(leg)
    return [{"key": key, **leg_stats(legs)} for key, legs in sorted(buckets.items())]


def _cumulative(events: Iterable[tuple[int, float]]) -> list[dict[str, Any]]:
    """Lãi/lỗ cộng dồn từ các (giờ, lãi/lỗ) đã sắp tăng dần; cùng một giây gộp thành một điểm (đường chart cần giờ tăng ngặt)."""
    points: list[dict[str, Any]] = []
    running = 0.0
    for moment, profit in events:
        running += profit
        if points and points[-1]["time"] == moment:
            points[-1]["value"] = round(running, 2)
        else:
            points.append({"time": moment, "value": round(running, 2)})
    return points


def equity_curves(groups: Sequence[Group], label_of: Callable[[Group], str]) -> dict[str, Any]:
    """Đường lãi/lỗ cộng dồn theo giờ đóng (``updated_at`` của chân CLOSED): ``total`` cả tài khoản, ``series`` từng nhãn chiến lược. Chân đang mở chưa có lãi/lỗ nên không tính."""
    events = sorted(
        (leg["updatedAt"], label_of(group), leg["netProfit"])
        for group in groups
        for leg in group.legs
        if leg["status"] == STATUS_CLOSED and leg["updatedAt"] is not None and leg["netProfit"] is not None
    )
    series = {label: _cumulative((moment, profit) for moment, name, profit in events if name == label) for label in sorted({name for _, name, _ in events})}
    return {"total": _cumulative((moment, profit) for moment, _, profit in events), "series": series}


def group_rows(ctx: Context, groups: Sequence[Group]) -> list[dict[str, Any]]:
    """Các nhóm lệnh GẦN NHẤT (tối đa ``table_rows``, mới nhất trước) kèm hướng/loại lệnh từ tín hiệu DE và giá vào ước lượng. Nhóm không còn tín hiệu DE tương ứng thì để trống các cột đó."""
    recent = sorted(groups, key=lambda group: (group.stamp, group.strategy), reverse=True)[: ctx.settings.table_rows]
    signals = read_group_signals(ctx, recent)
    closes = read_bar_closes(ctx, [(group.symbol, group.timeframe, group.stamp) for group in recent if (group.symbol, group.timeframe, group.stamp) in signals])
    rows = []
    for group in recent:
        ref = (group.symbol, group.timeframe, group.stamp)
        signal = signals.get(ref)
        rows.append(
            {
                "account": group.account,
                "label": strategy_label(ctx.plan, group.strategy, group.timeframe),
                "symbol": group.symbol,
                "timeframe": group.timeframe,
                "stamp": group.stamp,
                "barTime": _unix(group.stamp),
                "groupId": group.group_id,
                "brokerSymbol": group.broker_symbol,
                "side": signal["side"] if signal else None,
                "orderType": signal["orderType"] if signal else None,
                "entry": entry_estimate(signal, closes.get(ref)),
                "legs": list(group.legs),
                "net": leg_stats(group.legs)["net"],
            }
        )
    return rows


def build_account(ctx: Context, account: str) -> dict[str, Any]:
    """Tổng quan một tài khoản: tổng, đường lãi/lỗ cộng dồn, thống kê theo chiến lược/symbol/chân lệnh và bảng lệnh gần nhất."""
    found = require_account(ctx, account)
    groups = read_groups(_ledger(ctx), ctx.settings, found.name)
    legs = [leg for group in groups for leg in group.legs]

    def label_of(group: Group) -> str:
        return strategy_label(ctx.plan, group.strategy, group.timeframe)

    return {
        "configVersion": ctx.version,
        "now": int(ctx.clock()),
        "account": {"name": found.name, "accountId": found.account_id, "createdAt": found.created_at},
        "totals": {**leg_stats(legs), "groups": len(groups)},
        "equity": equity_curves(groups, label_of),
        "byStrategy": stats_by(groups, lambda group, _leg: label_of(group)),
        "bySymbol": stats_by(groups, lambda group, _leg: group.symbol),
        "byLeg": stats_by(groups, lambda _group, leg: str(leg["leg"])),
        "trades": group_rows(ctx, groups),
    }


# -- khung nhìn nến ---------------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ViewRequest:
    """Một yêu cầu xem: tài khoản × symbol × khung trigger × số nến."""

    account: str
    symbol: str
    timeframe: str
    bars: int


def registered_pairs(plan: configuration.Plan) -> dict[str, list[str]]:
    """Các (symbol, khung trigger) đang đăng ký ở config: symbol -> các khung, sắp theo độ dài khung."""
    pairs: dict[str, set[str]] = {}
    for strategy in plan.strategies.values():
        for profile in strategy.profiles:
            for symbol in profile.symbols:
                pairs.setdefault(symbol, set()).add(profile.trigger)
    return {symbol: sorted(frames, key=configuration.timeframe_duration) for symbol, frames in sorted(pairs.items())}


def parse_view(args: Mapping[str, str], ctx: Context) -> ViewRequest:
    """Kiểm symbol và khung nằm trong config, đưa số nến về [1, max_bars]; sai thì ValueError nêu lựa chọn hợp lệ. Tài khoản kiểm ở ``build_view``."""
    pairs = registered_pairs(ctx.plan)
    symbol = str(args.get("symbol", "")).strip().upper()
    if symbol not in pairs:
        raise ValueError(f"symbol '{symbol}' is not one of {list(pairs)}")
    timeframe = str(args.get("timeframe", "")).strip().upper()
    if timeframe not in pairs[symbol]:
        raise ValueError(f"timeframe '{timeframe}' is not one of {pairs[symbol]} for {symbol}")
    raw = args.get("bars")
    try:
        bars = ctx.settings.default_bars if raw in (None, "") else int(str(raw))
    except ValueError as exc:
        raise ValueError(f"bars must be an integer, got '{raw}'") from exc
    return ViewRequest(str(args.get("account", "")).strip(), symbol, timeframe, min(ctx.settings.max_bars, max(1, bars)))


def bar_bucket(times: Sequence[int], length: int, moment: int | None) -> int | None:
    """Giờ mở của nến hiển thị chứa ``moment`` (``times`` tăng dần, ``length`` là độ dài nến, giây). Rơi vào khoảng trống giữa hai nến (nghỉ phiên) thì lấy nến kế; trước nến đầu hoặc sau nến cuối thì None."""
    if moment is None or not times:
        return None
    index = bisect.bisect_right(times, moment) - 1
    if index < 0:
        return None
    if moment < times[index] + length:
        return times[index]
    return times[index + 1] if index + 1 < len(times) else None


def build_markers(times: Sequence[int], length: int, signals: Sequence[Mapping[str, Any]], groups: Sequence[Group]) -> list[dict[str, Any]]:
    """Dấu trên nến: mũi tên tín hiệu DE (xám nếu tài khoản không có lệnh cho tín hiệu đó), ô vuông tổng lãi/lỗ các chân đóng trong nến, chấm các chân đang mở. Sắp tăng dần theo giờ nến."""
    placed = {group.group_id for group in groups}
    several = len({signal["strategy"] for signal in signals}) > 1  # nhiều chiến lược chạy chung cặp này: dấu phải ghi rõ của chiến lược nào
    markers: list[dict[str, Any]] = []
    for signal in signals:
        at = bar_bucket(times, length, signal["barTime"])
        if at is None:
            continue
        buy = signal["side"].upper() == "BUY"
        got = signal["clientOrderId"] in placed
        markers.append(
            {
                "time": at,
                "position": "belowBar" if buy else "aboveBar",
                "shape": "arrowUp" if buy else "arrowDown",
                "color": (BUY_COLOR if buy else SELL_COLOR) if got else NEUTRAL_COLOR,
                "text": (f"{display_name(signal['strategy'])} " if several else "") + f"{signal['side']} {signal['orderType']}" + ("" if got else " (no order)"),
            }
        )
    closed: dict[int, float] = {}
    opened: dict[int, int] = {}
    for group in groups:
        for leg in group.legs:
            at = bar_bucket(times, length, leg["updatedAt"])
            if at is None:
                continue
            if leg["status"] == STATUS_CLOSED and leg["netProfit"] is not None:
                closed[at] = closed.get(at, 0.0) + leg["netProfit"]
            elif leg["status"] == STATUS_OPEN:
                opened[at] = opened.get(at, 0) + 1
    markers += [{"time": at, "position": "inBar", "shape": "square", "color": WIN_COLOR if total >= 0 else LOSS_COLOR, "text": f"{total:+.0f}"} for at, total in closed.items()]
    markers += [{"time": at, "position": "inBar", "shape": "circle", "color": NEUTRAL_COLOR, "text": f"open x{count}"} for at, count in opened.items()]
    return sorted(markers, key=lambda marker: marker["time"])


def build_view(ctx: Context, req: ViewRequest) -> dict[str, Any]:
    """Khung nhìn một (symbol, khung): nến, tín hiệu DE còn lưu và dấu trên nến (tín hiệu, chân lệnh mở/đóng) của tài khoản."""
    found = require_account(ctx, req.account)
    source = _source_of(ctx.plan, req.symbol)
    frame = read_candles(ctx.connect(source.endpoint, source.db), symbol=req.symbol, timeframe=req.timeframe, key_prefix=source.key_prefix, snapshot_bars=req.bars)
    times = [] if frame.empty else [int(value) for value in ((frame["bartime"] - _EPOCH) // _ONE_SECOND).tolist()]
    length = int(configuration.timeframe_duration(req.timeframe).total_seconds())
    candles = [
        {"time": moment, "open": opened, "high": high, "low": low, "close": close}
        for moment, opened, high, low, close in zip(times, frame["open"].tolist(), frame["high"].tolist(), frame["low"].tolist(), frame["close"].tolist(), strict=True)
    ]
    first = times[0] if times else None
    signals = [signal for signal in read_signals(ctx, req.symbol, req.timeframe) if first is not None and (signal["barTime"] or 0) >= first]
    groups = [group for group in read_groups(_ledger(ctx), ctx.settings, found.name, symbol=req.symbol, timeframe=req.timeframe) if first is not None and (_unix(group.stamp) or 0) >= first]
    return {
        "configVersion": ctx.version,
        "now": int(ctx.clock()),
        "symbol": req.symbol,
        "timeframe": req.timeframe,
        "barSeconds": length,
        "precision": ctx.plan.price_decimals.get(req.symbol, DEFAULT_PRICE_DECIMALS),
        "candles": candles,
        "markers": build_markers(times, length, signals, groups),
        "signals": signals,
    }


# -- kênh trigger ------------------------------------------------------------------------------------------------------------------------------------


def build_channels(ctx: Context, account: str) -> dict[str, Any]:
    """Mỗi (chiến lược, profile, symbol) một dòng: tên kênh, số kết nối đang nghe (``PUBSUB NUMSUB``), tín hiệu cuối của (symbol, khung) và, nếu có ``account``, lệnh của tài khoản đó cho tín hiệu cuối:
    ``received`` (sổ có nhóm lệnh cùng ``clientOrderId``), ``pending`` (chưa có nhưng tín hiệu còn hiệu lực) hay ``absent`` (chưa có và đã hết hiệu lực)."""
    found = require_account(ctx, account) if account else None
    plan, output = ctx.plan, _output(ctx)
    entries = sorted(
        ((name, profile, symbol) for name, strategy in plan.strategies.items() for profile in strategy.profiles for symbol in profile.symbols),
        key=lambda item: (item[2], configuration.timeframe_duration(item[1].trigger), item[0]),
    )
    channels = [channel_name(plan.output["channel_prefix"], name, symbol, profile.trigger) for name, profile, symbol in entries]
    listeners = dict(output.pubsub_numsub(*channels)) if channels else {}
    list_keys = [pair_list_key(plan.output["signal_prefix"], symbol, profile.trigger, module_token(name)) for name, profile, symbol in entries]
    pipe = output.pipeline(transaction=False)
    for key in list_keys:
        pipe.lindex(key, -1)
    stamps = pipe.execute()
    with_stamp = [index for index, stamp in enumerate(stamps) if stamp]  # LIST chưa có tín hiệu thì không có HASH nào để đọc
    pipe = output.pipeline(transaction=False)
    for index in with_stamp:
        pipe.hgetall(candle_key(list_keys[index], stamps[index]))
    last: list[dict[str, Any] | None] = [None] * len(entries)
    for index, fields in zip(with_stamp, pipe.execute(), strict=True):
        if fields:
            last[index] = signal_json(str(stamps[index]), fields)
    ledger_status: list[str | None] = [None] * len(entries)
    if found is not None:
        wanted = [index for index, signal in enumerate(last) if signal is not None]
        pipe = _ledger(ctx).pipeline(transaction=False)
        for index in wanted:
            name, profile, symbol = entries[index]
            signal = last[index]
            assert signal is not None
            pipe.hget(candle_key(f"{ctx.settings.ledger_prefix}_{found.name}_{module_token(name)}_{symbol}_{profile.trigger}", signal["stamp"]), "group_id")
        now = ctx.clock()
        for index, group_id in zip(wanted, pipe.execute(), strict=True):
            signal = last[index]
            assert signal is not None
            ledger_status[index] = "received" if group_id and group_id == signal["clientOrderId"] else ("pending" if signal["expires"] is None or now < signal["expires"] else "absent")
    rows = [
        {
            "channel": channel,
            "label": strategy_label(plan, module_token(name), profile.trigger),
            "strategy": name,
            "profile": profile.name,
            "symbol": symbol,
            "timeframe": profile.trigger,
            "orderType": profile.order_type,
            "listeners": int(listeners.get(channel, 0)),
            "last": signal,
            "ledger": status,
        }
        for channel, (name, profile, symbol), signal, status in zip(channels, entries, last, ledger_status, strict=True)
    ]
    return {"configVersion": ctx.version, "now": int(ctx.clock()), "account": found.name if found else None, "channels": rows}


# -- danh mục ---------------------------------------------------------------------------------------------------------------------------------------


def build_catalog(ctx: Context) -> dict[str, Any]:
    """Những gì người xem được chọn: tài khoản trong sổ (kèm cờ schema), (symbol, khung) đã đăng ký và các mặc định của trang."""
    accounts = read_accounts(_ledger(ctx), ctx.settings)
    return {
        "configVersion": ctx.version,
        "expectedSchema": ctx.settings.ledger_schema,
        "accounts": [{"name": a.name, "accountId": a.account_id, "createdAt": a.created_at, "schema": a.schema, "ok": a.ok} for a in accounts],
        "symbols": registered_pairs(ctx.plan),
        "defaults": {"bars": ctx.settings.default_bars, "maxBars": ctx.settings.max_bars, "refreshSeconds": ctx.settings.refresh_seconds},
    }


# -- trang ------------------------------------------------------------------------------------------------------------------------------------------

_TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>OE Account Snapshot</title>
<style>
:root{--bg:#0b1220;--panel:#111a2e;--line:#1f2b46;--text:#e2e8f0;--mute:#8aa0c0;--buy:#22c55e;--sell:#ef4444;--win:#38bdf8;--loss:#f59e0b;--warn:#fbbf24;color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:13px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;flex-wrap:wrap;gap:12px 18px;align-items:center;padding:10px 16px;border-bottom:1px solid var(--line);background:var(--panel);position:sticky;top:0;z-index:5}
h1{font-size:15px;margin:0 8px 0 0}h2{font-size:13px;margin:0 0 8px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.04em}
label{display:flex;gap:6px;align-items:center;color:var(--mute)}
select,input{background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:4px 8px;font:inherit}input{width:76px}
#status{margin-left:auto;color:var(--mute);font-size:12px}
#banner{margin:12px 16px 0;padding:8px 12px;border:1px solid var(--warn);border-radius:8px;color:var(--warn)}
main{padding:12px 16px 40px;display:grid;gap:12px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:8px 12px}.card b{display:block;font-size:19px;margin-top:2px}.card span{color:var(--mute);font-size:11px;text-transform:uppercase;letter-spacing:.04em}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;min-width:0}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:12px}.three{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
@media(max-width:1000px){.two{grid-template-columns:minmax(0,1fr)}}
.chart{width:100%;height:240px}.chart.tall{height:440px}
.scroll{overflow-x:auto;max-height:420px;overflow-y:auto}
table{border-collapse:collapse;width:100%;white-space:nowrap}th,td{padding:4px 8px;border-bottom:1px solid var(--line);text-align:left}th{color:var(--mute);font-weight:600;position:sticky;top:0;background:var(--panel)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.pos{color:var(--win)}.neg{color:var(--loss)}.buy{color:var(--buy)}.sell{color:var(--sell)}.mute{color:var(--mute)}.warn{color:var(--warn)}
tr.click{cursor:pointer}tr.click:hover{background:#17233f}
.chip{display:inline-block;border:1px solid var(--line);border-radius:5px;padding:0 5px;margin-right:3px;font-size:11px}
.legend{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:6px;font-size:11px;color:var(--mute)}.legend i{display:inline-block;width:10px;height:3px;margin-right:4px;vertical-align:middle}
.note{margin:8px 0 0;color:var(--mute);font-size:11px}
</style></head><body>
<header>
<h1>OE Account Snapshot</h1>
<label>Account <select id="account"></select></label>
<label>Symbol <select id="symbol"></select></label>
<label>Frame <select id="frame"></select></label>
<label>Bars <input id="bars" type="number" min="1"></label>
<span id="status">loading...</span>
</header>
<div id="banner" hidden></div>
<main>
<section class="cards" id="cards"></section>
<section class="panel"><h2 id="candleTitle">Candles</h2><div id="candles" class="chart tall"></div>
<p class="note">Times are UTC. Arrows: DE signals (grey = this account has no order for it). Squares: net profit of legs closed in that bar. Dots: legs still open. The ledger has no entry/exit price, SL/TP or volume: entry in the table is an ESTIMATE (stop price, or close of the signal bar).</p></section>
<section class="two">
<div class="panel"><h2>Cumulative net profit (closed legs)</h2><div id="equity" class="chart"></div><div id="legend" class="legend"></div></div>
<div class="panel"><h2>Trigger channels</h2><div class="scroll"><table id="channels"></table></div><p class="note">Listeners = connections subscribed to the channel (PUBSUB NUMSUB). Order = what the selected account's ledger holds for the channel's last signal.</p></div>
</section>
<section class="three">
<div class="panel"><h2>By strategy</h2><div class="scroll"><table id="byStrategy"></table></div></div>
<div class="panel"><h2>By symbol</h2><div class="scroll"><table id="bySymbol"></table></div></div>
<div class="panel"><h2>By leg</h2><div class="scroll"><table id="byLeg"></table></div></div>
</section>
<section class="panel"><h2>Latest orders (click a row to open it on the chart)</h2><div class="scroll"><table id="trades"></table></div></section>
</main>
<script>__VENDOR_JS__</script>
<script>
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtTime = t => t == null ? '-' : new Date(t * 1000).toISOString().slice(0, 16).replace('T', ' ');
const fmtNum = (x, d = 2) => x == null ? '-' : Number(x).toLocaleString('en-US', {minimumFractionDigits: d, maximumFractionDigits: d});
const signed = x => x == null ? '-' : (x > 0 ? '+' : '') + fmtNum(x);
const cls = x => x > 0 ? 'pos' : x < 0 ? 'neg' : 'mute';
const PALETTE = ['#38bdf8', '#f59e0b', '#a855f7', '#22c55e', '#ef4444', '#eab308', '#14b8a6', '#f472b6'];
let catalog = null, busy = false, again = false, fit = true, focus = null;
const state = {account: '', symbol: '', frame: ''};

async function api(path, params) {
  const res = await fetch(path + '?' + new URLSearchParams(params), {cache: 'no-store'});
  const body = await res.json();
  if (!res.ok) throw new Error(body.error || res.status);
  return body;
}
const chartOptions = {autoSize: true, layout: {background: {color: '#111a2e'}, textColor: '#cbd5e1'}, grid: {vertLines: {color: '#1f2b46'}, horzLines: {color: '#1f2b46'}}, rightPriceScale: {borderColor: '#1f2b46'}, timeScale: {borderColor: '#1f2b46', timeVisible: true, secondsVisible: false}, crosshair: {mode: 0}};
const candleChart = LightweightCharts.createChart($('candles'), chartOptions);
const candleSeries = candleChart.addCandlestickSeries({upColor: '#22c55e', downColor: '#ef4444', borderVisible: false, wickUpColor: '#22c55e', wickDownColor: '#ef4444'});
const equityChart = LightweightCharts.createChart($('equity'), chartOptions);
const totalLine = equityChart.addLineSeries({color: '#e2e8f0', lineWidth: 2, priceFormat: {type: 'price', precision: 2, minMove: 0.01}});
const lines = {};

function fillSelect(select, values, wanted) {
  select.innerHTML = values.map(v => `<option value="${esc(v.value ?? v)}">${esc(v.label ?? v)}</option>`).join('');
  const keep = values.some(v => (v.value ?? v) === wanted);
  select.value = keep ? wanted : (values.length ? (values[0].value ?? values[0]) : '');
}
function fillFrames() {
  fillSelect($('frame'), catalog.symbols[state.symbol] || [], state.frame);
  state.frame = $('frame').value;
}
function table(el, head, rows) {
  el.innerHTML = '<thead><tr>' + head.map(h => `<th class="${h[1] || ''}">${esc(h[0])}</th>`).join('') + '</tr></thead><tbody>' + rows.join('') + '</tbody>';
}
function renderCards(data, channels) {
  const t = data.totals, s = t.status || {};
  const listening = channels.filter(c => c.listeners > 0).length;
  const cards = [
    ['Net profit (closed)', `<b class="${cls(t.net)}">${signed(t.net)}</b>`],
    ['Orders (signals)', `<b>${t.groups}</b>`],
    ['Closed legs', `<b>${t.closed}</b>`],
    ['Win rate', `<b>${t.closed ? Math.round(100 * t.wins / t.closed) + '%' : '-'}</b>`],
    ['Open legs', `<b>${s.FILLED || 0}</b>`],
    ['Expired legs', `<b>${s.EXPIRED || 0}</b>`],
    ['Rejected legs', `<b class="${s.REJECTED ? 'neg' : ''}">${s.REJECTED || 0}</b>`],
    ['Channels heard', `<b class="${listening < channels.length ? 'warn' : ''}">${listening}/${channels.length}</b>`],
  ];
  $('cards').innerHTML = cards.map(c => `<div class="card"><span>${c[0]}</span>${c[1]}</div>`).join('');
}
function renderEquity(equity) {
  totalLine.setData(equity.total);
  const labels = Object.keys(equity.series);
  for (const label of Object.keys(lines)) if (!labels.includes(label)) { equityChart.removeSeries(lines[label]); delete lines[label]; }
  labels.forEach((label, i) => {
    if (!lines[label]) lines[label] = equityChart.addLineSeries({color: PALETTE[i % PALETTE.length], lineWidth: 1, priceFormat: {type: 'price', precision: 2, minMove: 0.01}});
    lines[label].setData(equity.series[label]);
  });
  $('legend').innerHTML = '<span><i style="background:#e2e8f0"></i>Total</span>' + labels.map((l, i) => `<span><i style="background:${PALETTE[i % PALETTE.length]}"></i>${esc(l)}</span>`).join('');
  if (fit) equityChart.timeScale().fitContent();
}
function renderStats(id, rows) {
  table($(id), [['', ''], ['Legs', 'n'], ['Closed', 'n'], ['Win', 'n'], ['Net', 'n']],
    rows.map(r => `<tr><td>${esc(r.key)}</td><td class="n">${r.legs}</td><td class="n">${r.closed}</td><td class="n">${r.closed ? Math.round(100 * r.wins / r.closed) + '%' : '-'}</td><td class="n ${cls(r.net)}">${signed(r.net)}</td></tr>`));
}
function legChips(legs) {
  return legs.map(l => `<span class="chip ${l.status === 'CLOSED' ? cls(l.netProfit) : 'mute'}" title="${esc(l.label)}">${esc(l.leg)} ${esc(l.status)}${l.status === 'CLOSED' ? ' ' + signed(l.netProfit) : ''}</span>`).join('');
}
function renderTrades(rows) {
  table($('trades'), [['Bar (UTC)', ''], ['Strategy', ''], ['Symbol', ''], ['Side', ''], ['Type', ''], ['Entry ~', 'n'], ['Legs', ''], ['Net', 'n']],
    rows.map((r, i) => `<tr class="click" data-i="${i}"><td>${fmtTime(r.barTime)}</td><td>${esc(r.label)}</td><td>${esc(r.symbol)}</td><td class="${r.side === 'BUY' ? 'buy' : 'sell'}">${esc(r.side || '-')}</td><td>${esc(r.orderType || '-')}</td><td class="n" title="${esc(r.entry ? r.entry.basis : '')}">${r.entry ? fmtNum(r.entry.price, 5).replace(/0+$/, '').replace(/\.$/, '') : '-'}</td><td>${legChips(r.legs)}</td><td class="n ${cls(r.net)}">${signed(r.net)}</td></tr>`));
  $('trades').querySelectorAll('tr.click').forEach(tr => tr.onclick = () => openTrade(rows[+tr.dataset.i]));
}
function renderChannels(rows) {
  table($('channels'), [['Symbol', ''], ['Strategy', ''], ['Type', ''], ['Listeners', 'n'], ['Last signal (bar, UTC)', ''], ['Order', '']],
    rows.map((r, i) => {
      const l = r.last;
      const sig = l ? `<span class="${l.side === 'BUY' ? 'buy' : 'sell'}">${esc(l.side)}</span> ${fmtTime(l.barTime)}` : '<span class="mute">none</span>';
      const order = r.ledger === 'received' ? '<span class="pos">received</span>' : r.ledger === 'pending' ? '<span class="warn">pending</span>' : r.ledger === 'absent' ? '<span class="neg">absent</span>' : '<span class="mute">-</span>';
      return `<tr class="click" data-i="${i}" title="${esc(r.channel)}"><td>${esc(r.symbol)}</td><td>${esc(r.label)}</td><td>${esc(r.orderType)}</td><td class="n ${r.listeners ? '' : 'neg'}">${r.listeners}</td><td>${sig}</td><td>${order}</td></tr>`;
    }));
  $('channels').querySelectorAll('tr.click').forEach(tr => tr.onclick = () => select(rows[+tr.dataset.i].symbol, rows[+tr.dataset.i].timeframe));
}
function renderCandles(view) {
  $('candleTitle').textContent = `${view.symbol} ${view.timeframe} - ${state.account}`;
  candleSeries.applyOptions({priceFormat: {type: 'price', precision: view.precision, minMove: 1 / Math.pow(10, view.precision)}});
  candleSeries.setData(view.candles);
  candleSeries.setMarkers(view.markers);
  if (focus != null) {
    const w = view.barSeconds * 50;
    candleChart.timeScale().setVisibleRange({from: focus - w, to: focus + w});
    focus = null; fit = false;
  } else if (fit && view.candles.length) {
    candleChart.timeScale().setVisibleLogicalRange({from: Math.max(0, view.candles.length - 120), to: view.candles.length + 3});
  }
}
function select(symbol, frame) {
  state.symbol = symbol; $('symbol').value = symbol; fillFrames();
  if ((catalog.symbols[symbol] || []).includes(frame)) { state.frame = frame; $('frame').value = frame; }
  fit = true; refresh();
}
function openTrade(row) { focus = row.barTime; select(row.symbol, row.timeframe); }

async function refresh() {
  if (!state.account) return;
  if (busy) { again = true; return; }  // đang tải: tải lại ngay khi xong để lựa chọn mới không bị bỏ
  busy = true;
  try {
    const bars = $('bars').value || catalog.defaults.bars;
    const [acc, view, ch] = await Promise.all([
      api('/api/account', {account: state.account}),
      api('/api/view', {account: state.account, symbol: state.symbol, timeframe: state.frame, bars}),
      api('/api/channels', {account: state.account}),
    ]);
    renderCards(acc, ch.channels); renderEquity(acc.equity);
    renderStats('byStrategy', acc.byStrategy); renderStats('bySymbol', acc.bySymbol); renderStats('byLeg', acc.byLeg);
    renderChannels(ch.channels); renderCandles(view);
    renderTrades(acc.trades);
    fit = false;
    $('status').textContent = `config v${acc.configVersion} | ${new Date().toISOString().slice(11, 19)} UTC | auto-refresh ${catalog.defaults.refreshSeconds}s`;
  } catch (e) {
    $('status').textContent = 'error: ' + e.message;
  } finally { busy = false; if (again) { again = false; refresh(); } }
}
async function start() {
  try {
    catalog = await api('/api/catalog', {});
    const bad = catalog.accounts.filter(a => !a.ok);
    if (bad.length) { $('banner').hidden = false; $('banner').textContent = 'Ledger schema mismatch (chart reads schema ' + catalog.expectedSchema + '): ' + bad.map(a => a.name + ' has ' + (a.schema || 'none')).join(', ') + '. Those accounts are not shown.'; }
    const good = catalog.accounts.filter(a => a.ok);
    if (!good.length) { $('status').textContent = 'no readable account in the ledger'; return; }
    fillSelect($('account'), good.map(a => ({value: a.name, label: `${a.name} (${a.accountId})`})), '');
    state.account = $('account').value;
    const symbols = Object.keys(catalog.symbols);
    fillSelect($('symbol'), symbols, ''); state.symbol = $('symbol').value; fillFrames();
    $('bars').value = catalog.defaults.bars;
    $('account').onchange = () => { state.account = $('account').value; fit = true; refresh(); };
    $('symbol').onchange = () => { state.symbol = $('symbol').value; fillFrames(); fit = true; refresh(); };
    $('frame').onchange = () => { state.frame = $('frame').value; fit = true; refresh(); };
    $('bars').onchange = () => { fit = true; refresh(); };
    await refresh();
    setInterval(refresh, catalog.defaults.refreshSeconds * 1000);
  } catch (e) { $('status').textContent = 'error: ' + e.message; }
}
start();
</script></body></html>
"""


@lru_cache(maxsize=1)
def _read_vendor_js() -> str:
    """Thư viện Lightweight Charts đã vendor sẵn (nhúng vào trang, không cần internet)."""
    return _VENDOR_JS_PATH.read_text(encoding="utf-8")


def render_page() -> str:
    """Trang chart: HTML tự chứa; bộ chọn và mọi dữ liệu do JS lấy từ /api/*."""
    return _TEMPLATE.replace("__VENDOR_JS__", _read_vendor_js())


# -- server -----------------------------------------------------------------------------------------------------------------------------------------


def _json(payload: dict[str, Any], status: int = 200) -> Response:
    """JSON gọn, không cache (trang hỏi lại liên tục)."""
    response = Response(json.dumps(payload, separators=(",", ":")), status=status, mimetype="application/json")
    response.headers["Cache-Control"] = "no-store"
    return response


def create_app(provider: Provider) -> Flask:
    """Dựng app Flask quanh một ``Provider`` (test truyền bản có Redis giả)."""
    app = Flask(__name__)

    def respond(build: Callable[[Context], dict[str, Any]]) -> Response:
        """Biên HTTP chung: tham số sai hoặc sổ sai phiên bản -> 400, Redis lỗi hoặc chưa có config -> 503, lỗi khác -> 500, đều JSON gọn."""
        try:
            return _json(build(provider.get()))
        except (KeyError, ValueError) as exc:
            return _json({"error": str(exc).strip('"')}, 400)
        except redis.RedisError as exc:
            return _json({"error": f"Redis is not responding: {exc}"}, 503)
        except RuntimeError as exc:
            return _json({"error": str(exc)}, 503)
        except Exception as exc:  # noqa: BLE001 -- Biên HTTP: trả lỗi JSON gọn cho trang.
            return _json({"error": str(exc)}, 500)

    @app.get("/")
    def index() -> Response:
        return Response(render_page(), mimetype="text/html")

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status=204)

    @app.get("/api/catalog")
    def api_catalog() -> Response:
        return respond(build_catalog)

    @app.get("/api/account")
    def api_account() -> Response:
        return respond(lambda ctx: build_account(ctx, str(request.args.get("account", "")).strip()))

    @app.get("/api/view")
    def api_view() -> Response:
        return respond(lambda ctx: build_view(ctx, parse_view(request.args, ctx)))

    @app.get("/api/channels")
    def api_channels() -> Response:
        return respond(lambda ctx: build_channels(ctx, str(request.args.get("account", "")).strip()))

    @app.get("/health")
    def health() -> Response:
        return jsonify({"status": "ok"})

    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OE Account Snapshot (read-only viewer of OE order results, DE signals and Core candles).")
    parser.add_argument("--host", help="override trade_chart.serve.host")
    parser.add_argument("--port", type=int, help="override trade_chart.serve.port")
    args = parser.parse_args(argv)
    settings = load_settings()
    host, port = args.host or settings.host, args.port or settings.port
    print(f"OE Account Snapshot: http://{host}:{port}")
    create_app(Provider(configuration.load_bootstrap(), settings)).run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
