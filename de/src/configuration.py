"""
Đọc config, đăng ký module và điều phối tiến trình cho DE.

Mô tả:
    1. CONFIG CÓ PHIÊN BẢN TRÊN REDIS. de_config.yaml là NGUỒN; mỗi tiến trình khi khởi động nạp nó lên Redis (``upload_config``: chỉ tạo phiên bản mới khi nội dung khác phiên bản mới nhất) rồi đọc config từ Redis
       (``fetch_plan``), nên đổi config rồi chạy lại ``main --load-config`` là mọi tiến trình đang chạy dùng ngay (``_Reload``), không cần restart. Hai mục CHỈ ở file yaml, không nạp lên Redis: ``redis.servers``
       (địa chỉ và MẬT KHẨU mọi Redis) và ``redis.store`` (nơi cất config trên Redis: phải biết trước khi đọc được config). Thiếu khoá nào thì ``parse_plan`` raise KeyError nêu đúng đường dẫn; không có giá trị ngầm
       (trừ vài tinh chỉnh kỹ thuật thuần của Redis ở ``_REDIS_DEFAULTS``). Config sai thì không được nạp lên Redis.
    2. ĐĂNG KÝ chỉ bằng config, không viết cứng tên nào trong mã. ``trends:`` khai các yếu tố trend (tên -> ``type`` là hàm ``bias_<type>`` trong de_module/trend.py cùng tham số); ``strategies:`` khai các chiến lược
       (tên -> ``file`` là file trong de_module/ có hàm ``detect`` cùng tham số của ``detect`` dùng chung, rồi một hay nhiều PROFILE ``profiles:``: mỗi profile là một cách chạy chiến lược với khung trigger, symbol, atr/dời/hiệu lực, loại lệnh và các yếu tố trend tham chiếu kèm khung của từng yếu tố; chiến lược không khai ``profiles:`` có đúng một profile là chính khối của nó). Tham số được kiểm
       theo chữ ký hàm và bằng một lần chạy thử trên nến giả; tên thừa, thiếu hay vô lý thì config bị từ chối. Mỗi (chiến lược, symbol, khung trigger) chỉ có một profile. Sổ đăng ký các ô quyết định là của decision_engine.register.
    2b. WARM-UP: cụm ``warmup`` khai HẰNG SỐ số nến warm-up của TỪNG chỉ báo (``factor`` x chu kỳ + ``extra``); công thức của từng chỉ báo nằm ở indicator.py (``@warmup``), module không khai gì: ``parse_plan``
       chạy thử mỗi module trong ``measure_warmup`` và mọi chỉ báo nó gọi tự ghi lại mức cần (mức của module = chỉ báo cửa sổ lớn nhất cộng bộ nhớ của khối trạng thái), kiểm vừa số nến nguồn giữ, rồi mỗi runner đọc đúng cửa sổ ghi
       cộng warm-up của CHÍNH module đó (``ModuleJob.warmup_bars``), publisher đọc nến khung trigger cộng warm-up của ATR.
    3. ĐIỀU PHỐI HAI loại tiến trình, dựng việc từ config trước khi chạm Redis (``build_module_job`` / ``build_decision_job``), vòng lặp sự kiện, ``run_runner`` / ``run_publisher``:
         * runner, mỗi tên chiến lược hoặc yếu tố một tiến trình: nến của nguồn -> chạy hàm đã đăng ký (``detect`` của file chiến lược, hoặc hàm ``bias_<type>``) -> kết quả vào db0 (``process_module``);
         * publisher, MỘT tiến trình: kết quả chiến lược và các yếu tố ở db0 + nến khung trigger -> luật epoch, dời, hủy, hạn chờ nến trend (decision_engine.TrendWaits) -> tín hiệu cuối vào db0 và báo kênh (``process_decision``).
       Các tiến trình chỉ trao đổi qua Redis; chết hay restart tiến trình này không kéo theo tiến trình kia.
    4. QUY CHUẨN GIỜ GIAO DỊCH (``trading_hours``, 2026-12-03): trước khi ghi một tín hiệu cuối, publisher hỏi lịch OE ghi cho symbol (trading_hour.py) và áp biên mở/đóng cửa (``HourGate``): ``enforce`` bật thì bỏ tín hiệu ngoài cửa
       sổ, tắt thì chỉ ghi log. Không có lịch thì tín hiệu vẫn ra như thường.

Không giữ logic tín hiệu hay quyết định nào: chỉ diễn giải config, nối các file lại với nhau và chạy vòng lặp.
"""

from __future__ import annotations

import importlib
import inspect
import json
import logging
import math
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import redis
import yaml

from de.src.data_engine import (
    STAMP_FORMAT,
    CandleClose,
    DataEngine,
    Pair,
    ScheduleReader,
)
from de.src.de_module import trend as trend_module
from de.src.decision_engine import (
    MISMATCH,
    OK,
    TIME_DIFFERS,
    UNKNOWN,
    Claim,
    Registration,
    TrendRef,
    TrendWaits,
    confirm_epoch,
    confirmation_result,
    register,
)
from de.src.indicator import WARMUP_NAMES, atr, measure_warmup
from de.src.redis_connector import (
    KeyspaceListener,
    keep_connected,
    make_client,
    read_config,
    write_config,
)
from de.src.trading_hour import OUTSIDE, Rule, read_calendars
from de.src.trading_hour import UNKNOWN as HOURS_UNKNOWN
from de.src.util import (
    SIDES,
    SUPPORTED_ORDER_TYPES,
    ModuleWriter,
    SignalWriter,
    as_utc,
    bias_rows,
    module_token,
    signal_rows,
    signal_window,
)

LOGGER = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parent / "de_config.yaml"
STRATEGY_PACKAGE = "de.src.de_module"  # nơi chứa các file chiến lược (có hàm detect) và trend.py (các hàm bias_<tên>)
BIAS_PREFIX = "bias_"
_STRATEGY_KEYS = ("file", "params")  # chỉ khai ở mức chiến lược: runner chạy MỘT hàm với MỘT bộ tham số cho mọi profile của nó
_VALIDITY_KEYS = ("validity_seconds", "validity_bars")  # hai cách khai hiệu lực, khai đúng một
_PROFILE_KEYS = ("trigger", "symbols", "atr_period", "max_shift_bars", *_VALIDITY_KEYS, "trend_wait_seconds", "order_type", "trend")  # các trường một profile khai (hoặc kế thừa từ phần chung ở mức chiến lược)
# Tinh chỉnh kỹ thuật thuần của Redis (chưa từng cần operator đổi); khai thêm ở ``redis:`` của de_config.yaml thì đè lên.
_REDIS_DEFAULTS: dict[str, Any] = {
    "socket_timeout_seconds": 5,
    "socket_connect_timeout_seconds": 5,
    "healthcheck_interval_seconds": 30,
    "reconnect_delay_seconds": 3,
}
_SOURCE_MAX_BARS = 1200  # số nến nguồn (Core/AEN) giữ mỗi cặp; ``redis.candles.source_max_bars`` đè lên
_RESULT_TTL_GAP_SECONDS = 3 * 86400  # cộng vào hạn lưu kết quả module: cửa sổ snapshot_bars nến qua cuối tuần/nghỉ lễ dài hơn snapshot_bars x độ dài khung (M5: ~90 h so với 83,3 h)
_MAX_SIGNAL_TTL_SECONDS = 604800  # 7 ngày: hạn lưu TỐI ĐA của một tín hiệu cuối (chủ hệ chốt 09/11/2026); khai quá thì từ chối lúc nạp config
_IDLE_WAIT_SECONDS = 1.0  # runner chờ event tối đa chừng này mỗi vòng (cũng là độ trễ phát hiện config mới)
_DECISION_WAIT_SECONDS = 0.1  # publisher nghe hai Redis nên chia nhỏ thời gian chờ cho từng bên


def require(cfg: dict[str, Any], key: str, path: str) -> Any:
    """Đọc bắt buộc 1 key: không có giá trị mặc định nào trong code. Thiếu key sẽ raise ngay, chỉ rõ đúng đường dẫn cần điền."""
    if key not in cfg:
        raise KeyError(f"de_config.yaml thiếu '{path}'")
    return cfg[key]


def _int(cfg: dict[str, Any], key: str, path: str, minimum: int) -> int:
    """Đọc bắt buộc một số nguyên (không phải bool) không nhỏ hơn ``minimum``."""
    value = require(cfg, key, f"{path}.{key}")
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"de_config.yaml: '{path}.{key}' must be an integer >= {minimum}")
    return value


def timeframe_duration(timeframe: object) -> pd.Timedelta:
    """Đổi mã khung (M10, M45, H3, D1, W...) thành độ dài chính xác. Mã sai thì ValueError. Nơi DUY NHẤT trong DE đọc mã khung: các file khác nhận độ dài (Timedelta) từ đây."""
    code = str(timeframe).strip().upper()
    units = {"M": "minutes", "H": "hours", "D": "days", "W": "weeks"}
    unit = units.get(code[:1])
    amount_text = code[1:]
    if unit is None or not amount_text.isdigit() or int(amount_text) <= 0:
        raise ValueError(f"Unsupported timeframe '{timeframe}'")
    return pd.Timedelta(**{unit: int(amount_text)})


def _names(raw: Any, path: str) -> tuple[str, ...]:
    """Đọc một danh sách tên (symbol hoặc mã khung): không rỗng, không có tên rỗng, không trùng; chuẩn hoá chữ hoa."""
    if not isinstance(raw, (list, tuple)) or not raw:
        raise TypeError(f"de_config.yaml: '{path}' must be a non-empty list.")
    names = tuple(str(item).strip().upper() for item in raw)
    if any(not name for name in names):
        raise ValueError(f"de_config.yaml: '{path}' contains an empty name.")
    duplicated = sorted({name for name in names if names.count(name) > 1})
    if duplicated:
        raise ValueError(f"de_config.yaml: '{path}' lists a name twice: {', '.join(duplicated)}.")
    return names


# -- bootstrap: phần CHỈ có ở de_config.yaml -----------------------------------------------------------------------------------------------------------


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise TypeError(f"{path.name} must be a mapping")
    return loaded


def _servers(redis_cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Đọc ``redis.servers``: mọi Redis mà DE nói chuyện tới (nguồn nến và Redis đầu ra), mỗi cái khai MỘT lần với đủ host, port, password (password "" = không AUTH)."""
    raw = require(redis_cfg, "servers", "redis.servers")
    if not isinstance(raw, dict) or not raw:
        raise TypeError("de_config.yaml: 'redis.servers' must map server name -> {host, port, password}")
    for name, block in raw.items():
        if not isinstance(block, dict):
            raise TypeError(f"de_config.yaml: 'redis.servers.{name}' must be a mapping of host, port, password")
        for key in ("host", "port", "password"):
            require(block, key, f"redis.servers.{name}.{key}")
    return raw


def _endpoint(servers: dict[str, dict[str, Any]], name: object, path: str) -> dict[str, Any]:
    """Địa chỉ (host, port, password) của server ``name`` khai ở ``redis.servers``; ``path`` là khoá đang trỏ tới nó (để báo lỗi đúng chỗ)."""
    if name not in servers:
        raise ValueError(f"de_config.yaml: '{path}' names server '{name}', which is not declared in redis.servers (declared: {', '.join(map(str, servers))})")
    block = servers[name]
    return {"host": str(block["host"]), "port": int(block["port"]), "password": str(block["password"] or "")}


def _bootstrap(file_config: dict[str, Any]) -> dict[str, Any]:
    """``{"servers": ..., "store": ...}``: ``redis.servers`` và ``redis.store`` (server, db, key_prefix, keep_versions của nơi cất config trên Redis)."""
    redis_cfg = require(file_config, "redis", "redis")
    servers = _servers(redis_cfg)
    store_cfg = require(redis_cfg, "store", "redis.store")
    for key in ("server", "db", "key_prefix", "keep_versions"):
        require(store_cfg, key, f"redis.store.{key}")
    prefix = str(store_cfg["key_prefix"]).strip()
    if not prefix:
        raise ValueError("de_config.yaml: 'redis.store.key_prefix' must be configured")
    store = {
        **_endpoint(servers, store_cfg["server"], "redis.store.server"),
        "db": _int(store_cfg, "db", "redis.store", 0),
        "key_prefix": prefix,
        "keep_versions": _int(store_cfg, "keep_versions", "redis.store", 1),
    }
    return {"servers": servers, "store": store}


def load_bootstrap(path: Path = CONFIG_PATH) -> dict[str, Any]:
    """Phần bootstrap của de_config.yaml (xem ``_bootstrap``): đủ để nối tới Redis và đọc config từ đó."""
    return _bootstrap(_load_yaml(path))


def shared_config(file_config: dict[str, Any]) -> dict[str, Any]:
    """Phần của de_config.yaml được nạp lên Redis: mọi thứ trừ ``redis.servers`` (mật khẩu) và ``redis.store`` (chỗ cất config)."""
    redis_cfg = {key: value for key, value in require(file_config, "redis", "redis").items() if key not in ("servers", "store")}
    return {**{key: value for key, value in file_config.items() if key != "redis"}, "redis": redis_cfg}


def _store_client(store: dict[str, Any]) -> redis.Redis:
    return make_client(host=store["host"], port=store["port"], password=store["password"], db=store["db"])


def upload_config(path: Path = CONFIG_PATH, *, client: redis.Redis | None = None) -> tuple[int, bool]:
    """Nạp config trong de_config.yaml lên Redis. Config được kiểm đầy đủ (``parse_plan``) TRƯỚC khi nạp: config sai thì raise và không có gì lên Redis. Trả về ``(số phiên bản đang có hiệu lực,
    đã tạo phiên bản mới?)``: nội dung không đổi so với phiên bản mới nhất thì không tạo phiên bản."""
    file_config = _load_yaml(path)
    local = _bootstrap(file_config)
    shared = shared_config(file_config)
    parse_plan(shared, local["servers"])
    text = json.dumps(shared, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    store = local["store"]
    connection = client if client is not None else _store_client(store)
    try:
        return write_config(connection, key_prefix=store["key_prefix"], text=text, keep_versions=store["keep_versions"])
    finally:
        if client is None:
            connection.close()


def fetch_plan(local: dict[str, Any], *, client: redis.Redis | None = None) -> tuple[int, Plan]:
    """Đọc phiên bản config MỚI NHẤT trên Redis và kiểm nó. Chưa có phiên bản nào thì RuntimeError. Trả về ``(số phiên bản, Plan)``."""
    store = local["store"]
    connection = client if client is not None else _store_client(store)
    try:
        latest = read_config(connection, key_prefix=store["key_prefix"])
    finally:
        if client is None:
            connection.close()
    if latest is None:
        raise RuntimeError("Redis chưa có config nào: chạy `python -m de.src.main --load-config` để nạp de_config.yaml")
    return latest[0], parse_plan(json.loads(latest[1]), local["servers"])


# -- Plan: config đã kiểm -------------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """Một nguồn nến: Redis nguồn (``endpoint``), db, tiền tố key và các symbol nó nuôi."""

    endpoint: dict[str, Any]
    db: int
    key_prefix: str
    symbols: tuple[str, ...]


@dataclass(frozen=True)
class Warmup:
    """Cụm ``warmup``: số nến warm-up của TỪNG chỉ báo. Mỗi chỉ báo khai ``factor`` và ``extra`` (số nến cần = ``factor`` x chu kỳ + ``extra``). ``need`` là hàm các công thức ``@warmup`` của indicator.py gọi; ``check`` từ chối module cần nhiều nến hơn nguồn có."""

    rules: dict[str, dict[str, int]]
    snapshot_bars: int
    source_max_bars: int

    def need(self, name: str, base: int = 0) -> int:
        """Số nến warm-up chỉ báo ``name`` cần với chu kỳ ``base``. Tên không có trong cụm ``warmup`` là lỗi lập trình của module (``ValueError``)."""
        if name not in self.rules:
            raise ValueError(f"a module asks the warm-up of '{name}', which is not an indicator of the warmup cluster ({', '.join(self.rules)})")
        rule = self.rules[name]
        return rule["factor"] * int(base) + rule["extra"]

    def check(self, path: str, bars: int) -> int:
        """Mức warm-up ``bars`` của module ``path`` phải vừa số nến nguồn giữ cùng với cửa sổ ghi ``snapshot_bars``; không thì ValueError nêu số cần và số nguồn có."""
        if self.snapshot_bars + bars > self.source_max_bars:
            raise ValueError(
                f"de_config.yaml: '{path}' needs {bars} warm-up candles, so {self.snapshot_bars + bars} candles with redis.candles.snapshot_bars ({self.snapshot_bars}), "
                f"but a candle source keeps only {self.source_max_bars}: lower a warmup factor, a parameter period or snapshot_bars"
            )
        return bars


@dataclass(frozen=True)
class TrendFactor:
    """Một yếu tố trend đã đăng ký (``trends.<tên>``): hàm ``bias_<type>`` của de_module/trend.py, tham số của nó (khoá viết thường) và số nến warm-up nó cần (đo bằng ``measure_warmup``, hằng số ở cụm ``warmup``)."""

    function: Callable[..., Any]
    params: dict[str, Any]
    warmup_bars: int


@dataclass(frozen=True)
class Profile:
    """Một profile của chiến lược (``strategies.<tên>.profiles.<profile>``) = MỘT cách chạy chiến lược: khung trigger, symbol, tham số quyết định (atr, số nến dời, hiệu lực, hạn chờ nến trend), loại lệnh và các yếu tố trend tham chiếu:
    ``trends`` là các cặp (tên yếu tố, khung của yếu tố). Chiến lược không khai ``profiles:`` có đúng một profile tên ``default``."""

    name: str
    trigger: str
    symbols: tuple[str, ...]
    atr_period: int
    max_shift_bars: int
    validity_seconds: int  # hiệu lực tính bằng GIÂY; config khai ``validity_seconds`` hoặc ``validity_bars`` (số nến của khung trigger, đổi ra giây ở ``_validity_seconds``)
    trend_wait_seconds: int  # cửa sổ chờ TỐI ĐA (timeout) sau mỗi tín hiệu thô, GIÂY: nến mà mọi yếu tố đã có nến đóng đúng giờ (PRESENT) quyết ngay, nến còn lại chờ tối đa cửa sổ rồi mới quyết; điểm epoch mà nến trend chưa về khi hết cửa sổ thì bỏ hẳn tín hiệu thô (decision_engine.TrendWaits); luôn ngắn hơn ``validity_seconds``
    order_type: str
    trends: tuple[tuple[str, str], ...]
    atr_warmup_bars: int  # số nến warm-up của ATR gắn vào tín hiệu cuối (publisher đọc nến khung trigger với chừng này nến thêm); ATR được làm tròn và dùng tính volume nên cần chính xác tới số lẻ cuối


@dataclass(frozen=True)
class Strategy:
    """Một chiến lược đã đăng ký (``strategies.<tên>``): hàm ``detect`` của file chiến lược, tham số của nó và số nến warm-up chạy ``detect`` (đo bằng ``measure_warmup``, hằng số ở cụm ``warmup``), DÙNG CHUNG cho mọi
    profile vì runner chạy một hàm với một bộ tham số; cùng các profile của nó."""

    detect: Callable[..., pd.DataFrame]
    params: dict[str, Any]
    warmup_bars: int
    profiles: tuple[Profile, ...]

    def profile_for(self, symbol: str, trigger: str) -> Profile:
        """Profile chạy (symbol, khung trigger) này. Mỗi (symbol, khung trigger) có đúng một profile trong MỘT chiến lược (config kiểm lúc nạp); không có thì KeyError."""
        for profile in self.profiles:
            if profile.trigger == trigger and symbol in profile.symbols:
                return profile
        raise KeyError(f"no profile runs {symbol} on {trigger}")


@dataclass(frozen=True)
class Plan:
    """Toàn bộ config đã kiểm của một phiên bản."""

    log_level: str
    reconnect_delay: float
    timeouts: dict[str, Any]
    snapshot_bars: int
    warmup: Warmup
    process_on_startup: bool
    source: Source
    output: dict[str, Any]
    strategies: dict[str, Strategy]
    trends: dict[str, TrendFactor]
    price_decimals: dict[str, int]
    trading_hours: TradingHours


@dataclass(frozen=True)
class TradingHours:
    """``trading_hours`` đã kiểm: ``source`` là nơi OE ghi lịch giao dịch (host, port, password, db, key_prefix) và ``rule`` là quy chuẩn áp (trading_hour.Rule)."""

    source: dict[str, Any]
    rule: Rule


def _trading_hours(config: dict[str, Any], servers: dict[str, dict[str, Any]]) -> TradingHours:
    """Đọc ``trading_hours`` (bắt buộc, đủ bảy khoá): ``server``, ``db``, ``key_prefix`` của nơi OE ghi lịch; ``open_margin_seconds``, ``close_margin_seconds`` (>= 0), ``max_age_seconds`` (>= 1) và ``enforce`` (true/false)."""
    cfg = require(config, "trading_hours", "trading_hours")
    if not isinstance(cfg, dict):
        raise TypeError("de_config.yaml: 'trading_hours' must be a mapping")
    for key in ("server", "db", "key_prefix", "open_margin_seconds", "close_margin_seconds", "max_age_seconds", "enforce"):
        require(cfg, key, f"trading_hours.{key}")
    prefix = str(cfg["key_prefix"]).strip()
    if not prefix:
        raise ValueError("de_config.yaml: 'trading_hours.key_prefix' must be configured")
    if not isinstance(cfg["enforce"], bool):
        raise TypeError("de_config.yaml: 'trading_hours.enforce' must be true or false")
    rule = Rule(
        open_margin=timedelta(seconds=_int(cfg, "open_margin_seconds", "trading_hours", 0)), close_margin=timedelta(seconds=_int(cfg, "close_margin_seconds", "trading_hours", 0)),
        max_age=timedelta(seconds=_int(cfg, "max_age_seconds", "trading_hours", 1)), enforce=cfg["enforce"],
    )
    return TradingHours({**_endpoint(servers, cfg["server"], "trading_hours.server"), "db": _int(cfg, "db", "trading_hours", 0), "key_prefix": prefix}, rule)


def _source(candles_cfg: dict[str, Any], servers: dict[str, dict[str, Any]]) -> Source:
    """Đọc nguồn nến DUY NHẤT khai thẳng ở ``redis.candles``: ``server`` (tên ở ``redis.servers``), ``db``, ``key_prefix`` và ``symbols`` (danh sách symbol nguồn nuôi)."""
    for key in ("server", "db", "key_prefix", "symbols"):
        require(candles_cfg, key, f"redis.candles.{key}")
    return Source(
        _endpoint(servers, candles_cfg["server"], "redis.candles.server"), _int(candles_cfg, "db", "redis.candles", 0), str(candles_cfg["key_prefix"]),
        _names(candles_cfg["symbols"], "redis.candles.symbols"),
    )


_OUTPUT_KEY_ROLES = ("trend_result", "strategy_signal", "final_signal")  # ba loại key đầu ra: yếu tố trend, tín hiệu thô của chiến lược, tín hiệu cuối cho OE
_RETIRED_OUTPUT_KEYS = {  # khoá cũ của redis.output -> chỗ thay thế (bị TỪ CHỐI, không ánh xạ ngầm)
    "strategy_prefix": "redis.output.keys.strategy_signal",
    "trend_prefix": "redis.output.keys.trend_result",
    "signal_prefix": "redis.output.keys.final_signal",
    "channel_prefix": "nothing: there is no Pub/Sub channel and no ledger any more (the final signal is read by keyspace event); delete it",
}


def _output(redis_cfg: dict[str, Any], servers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Đọc ``redis.output``: Redis đầu ra của DE và MỘT db duy nhất cho mọi đầu ra.
    ``keys``: tên (tiền tố) ba loại key (``trend_result`` yếu tố trend, ``strategy_signal`` tín hiệu thô của chiến lược, ``final_signal`` tín hiệu cuối cho OE). ``side_codes``: BUY và SELL -> số nguyên dương khác nhau
    (``tradeSide`` của tín hiệu cuối). ``order_types``: các loại lệnh được dùng, chọn trong ``util.SUPPORTED_ORDER_TYPES``. ``default_price_decimals``: số lẻ của symbol không khai ở ``live.price_decimals``.
    Khoá cũ (``strategy_prefix``, ``trend_prefix``, ``signal_prefix``, ``channel_prefix``) bị từ chối, kèm chỗ thay thế."""
    cfg = require(redis_cfg, "output", "redis.output")
    for old, replacement in _RETIRED_OUTPUT_KEYS.items():
        if old in cfg:
            raise ValueError(f"de_config.yaml: 'redis.output.{old}' is no longer accepted; use {replacement}")
    for key in ("server", "db", "keys", "side_codes", "order_types", "default_price_decimals", "retention_seconds", "retention_max_entries"):
        require(cfg, key, f"redis.output.{key}")
    keys_cfg = cfg["keys"]
    if not isinstance(keys_cfg, dict) or set(keys_cfg) != set(_OUTPUT_KEY_ROLES):
        raise ValueError(f"de_config.yaml: 'redis.output.keys' must map exactly {', '.join(_OUTPUT_KEY_ROLES)} to a key name")
    names = {role: str(keys_cfg[role]).strip() for role in _OUTPUT_KEY_ROLES}
    for role, name in names.items():
        if not name or not re.fullmatch(r"[A-Za-z0-9]+(_[A-Za-z0-9]+)*", name):
            raise ValueError(f"de_config.yaml: 'redis.output.keys.{role}' must be letters, digits and single underscores (e.g. SIGNAL_NAME), got '{keys_cfg[role]}'")
    for first, second in ((a, b) for a in _OUTPUT_KEY_ROLES for b in _OUTPUT_KEY_ROLES if a != b):
        if names[first] == names[second] or names[second].startswith(f"{names[first]}_"):
            raise ValueError(
                f"de_config.yaml: 'redis.output.keys.{first}' ({names[first]}) and 'keys.{second}' ({names[second]}) must differ and neither may be the other followed by '_...' "
                "(they name different keys in the same db and a pattern for one would match the other)"
            )
    codes_cfg = cfg["side_codes"]
    if not isinstance(codes_cfg, dict) or set(codes_cfg) != set(SIDES):
        raise ValueError(f"de_config.yaml: 'redis.output.side_codes' must map exactly {' and '.join(SIDES)} to a number")
    side_codes: dict[str, int] = {}
    for side in SIDES:
        code = codes_cfg[side]
        if isinstance(code, bool) or not isinstance(code, int) or code <= 0:
            raise ValueError(f"de_config.yaml: 'redis.output.side_codes.{side}' must be a positive integer, got {code!r}")
        side_codes[side] = code
    if len(set(side_codes.values())) != len(side_codes):
        raise ValueError("de_config.yaml: 'redis.output.side_codes' must give BUY and SELL different numbers")
    types_cfg = cfg["order_types"]
    if not isinstance(types_cfg, list) or not types_cfg or not all(isinstance(item, str) for item in types_cfg):
        raise TypeError("de_config.yaml: 'redis.output.order_types' must be a list of order types (at least one)")
    order_types = tuple(item.strip().upper() for item in types_cfg)
    unsupported = [item for item in order_types if item not in SUPPORTED_ORDER_TYPES]
    if unsupported or len(set(order_types)) != len(order_types):
        raise ValueError(f"de_config.yaml: 'redis.output.order_types' may list each of {', '.join(SUPPORTED_ORDER_TYPES)} once; got {', '.join(order_types)}")
    default_decimals = cfg["default_price_decimals"]
    if isinstance(default_decimals, bool) or not isinstance(default_decimals, int) or not 0 <= default_decimals <= 8:
        raise ValueError(f"de_config.yaml: 'redis.output.default_price_decimals' must be an integer between 0 and 8, got {default_decimals!r}")
    retention = _int(cfg, "retention_seconds", "redis.output", 1)
    if retention > _MAX_SIGNAL_TTL_SECONDS:
        raise ValueError(f"redis.output.retention_seconds ({retention}) exceeds the 7-day maximum a signal may live ({_MAX_SIGNAL_TTL_SECONDS} seconds)")
    return {
        **_endpoint(servers, cfg["server"], "redis.output.server"),
        "db": _int(cfg, "db", "redis.output", 0),
        "strategy_prefix": names["strategy_signal"],
        "trend_prefix": names["trend_result"],
        "signal_prefix": names["final_signal"],
        "side_codes": side_codes,
        "order_types": order_types,
        "default_price_decimals": default_decimals,
        "retention_seconds": retention,
        "retention_max_entries": _int(cfg, "retention_max_entries", "redis.output", 1),
    }


def _name(raw: object, path: str) -> str:
    """Tên một chiến lược hoặc yếu tố trend (khoá config): chữ thường, số và gạch dưới, vì nó là một phần tên tiến trình runner (``de-runner@<tên>``) và (bỏ gạch dưới, viết hoa) là tên trong key kết quả."""
    name = str(raw).strip()
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError(f"de_config.yaml: '{path}.{raw}': a name uses lowercase letters, digits and underscores only")
    return name


def _symbols(cfg: dict[str, Any], path: str, operating: tuple[str, ...]) -> tuple[str, ...]:
    """Symbol một chiến lược chạy: danh sách symbol hoặc ``all`` (mọi symbol của các nguồn nến)."""
    raw = require(cfg, "symbols", f"{path}.symbols")
    if isinstance(raw, str):
        if raw.strip().lower() != "all":
            raise ValueError(f"de_config.yaml: '{path}.symbols' must be a list of symbols or the word 'all'")
        return operating
    symbols = _names(raw, f"{path}.symbols")
    unknown = [symbol for symbol in symbols if symbol not in operating]
    if unknown:
        raise ValueError(f"de_config.yaml: '{path}.symbols' lists symbols no candle source feeds: {', '.join(unknown)}")
    return symbols


def _sample_candles(count: int = 120) -> pd.DataFrame:
    """Bộ nến giả xác định (dao động quanh một mức) để chạy thử hàm của chiến lược hoặc yếu tố lúc kiểm config: tham số vô lý (chu kỳ nhanh >= chậm...) làm hàm raise ValueError ngay lúc nạp config."""
    index = np.arange(count, dtype=float)
    close = 100.0 + 5.0 * np.sin(index / 7.0) + np.sin(index / 2.3)
    return pd.DataFrame(
        {"bartime": pd.date_range("2026-01-01", periods=count, freq="h"), "open": close - 0.2, "high": close + 1.0, "low": close - 1.0, "close": close, "volume": np.nan}
    )


def _bind_params(function: Callable[..., Any], raw: Any, path: str) -> dict[str, Any]:
    """Tham số của một hàm đã đăng ký: ánh xạ tên -> số nguyên >= 1, khớp chữ ký hàm (thiếu hoặc thừa là lỗi) và hàm chạy được trên nến giả. Trả về bản chuẩn hoá (khoá viết thường)."""
    if not isinstance(raw, dict):
        raise TypeError(f"de_config.yaml: '{path}' must be a mapping of parameters")
    params = {str(key).strip().lower(): value for key, value in raw.items()}
    for key, value in params.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"de_config.yaml: '{path}.{key}' must be an integer >= 1")
    try:
        inspect.signature(function).bind(None, **params)
    except TypeError as exc:
        raise ValueError(f"de_config.yaml: '{path}' does not match {function.__name__}(): {exc}") from exc
    try:
        function(_sample_candles(), **params)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"de_config.yaml: '{path}': {exc}") from exc
    return params


def _warmup(config: dict[str, Any], snapshot_bars: int, source_max_bars: int) -> Warmup:
    """Đọc cụm ``warmup``: ĐÚNG các chỉ báo ở ``indicator.WARMUP_NAMES`` (thiếu là KeyError, thừa là ValueError để gõ sai tên không âm thầm bị bỏ qua), mỗi chỉ báo khai ``factor`` + ``extra`` (số nguyên >= 0)."""
    raw = require(config, "warmup", "warmup")
    if not isinstance(raw, dict):
        raise TypeError("de_config.yaml: 'warmup' must map indicator name -> {factor, extra}")
    rules: dict[str, dict[str, int]] = {}
    for name in WARMUP_NAMES:
        block = require(raw, name, f"warmup.{name}")
        path = f"warmup.{name}"
        if not isinstance(block, dict):
            raise TypeError(f"de_config.yaml: '{path}' must be a mapping: {{factor, extra}}")
        if set(block) != {"factor", "extra"}:
            raise ValueError(f"de_config.yaml: '{path}' must have exactly the keys factor and extra")
        rules[name] = {"factor": _int(block, "factor", path, 0), "extra": _int(block, "extra", path, 0)}
    unknown = sorted(str(name) for name in raw if name not in WARMUP_NAMES)
    if unknown:
        raise ValueError(f"de_config.yaml: 'warmup' has unknown indicators: {', '.join(unknown)} (known: {', '.join(WARMUP_NAMES)})")
    return Warmup(rules, snapshot_bars, source_max_bars)


def _module_warmup(function: Callable[..., Any], path: str, warmup: Warmup, params: dict[str, Any]) -> int:
    """Số nến warm-up của một module (``detect`` của chiến lược hoặc ``bias_<type>`` của yếu tố trend): chạy thử nó trên nến giả trong ``measure_warmup``, mọi chỉ báo nó gọi tự ghi lại mức cần của lời gọi
    (công thức khai ở indicator.py, hằng số ở cụm ``warmup``); mức của module là kết quả, rồi kiểm vừa số nến nguồn giữ. Module KHÔNG khai số nến nào: gọi chỉ báo chính là khai báo."""
    try:
        with measure_warmup(warmup.need) as measured:
            function(_sample_candles(), **params)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"de_config.yaml: '{path}': {exc}") from exc
    return warmup.check(path, measured.bars)


def _trends(config: dict[str, Any], warmup: Warmup) -> dict[str, TrendFactor]:
    """Đọc ``trends``: mỗi yếu tố là tên -> {type, tham số}; ``type`` là hàm ``bias_<type>`` trong de_module/trend.py."""
    raw = require(config, "trends", "trends")
    if not isinstance(raw, dict) or not raw:
        raise TypeError("de_config.yaml: 'trends' must map trend name -> {type, parameters}")
    trends: dict[str, TrendFactor] = {}
    for raw_name, block in raw.items():
        name = _name(raw_name, "trends")
        path = f"trends.{name}"
        if not isinstance(block, dict):
            raise TypeError(f"de_config.yaml: '{path}' must be a mapping of type and parameters")
        kind = str(require(block, "type", f"{path}.type")).strip().lower()
        function = getattr(trend_module, f"{BIAS_PREFIX}{kind}", None)
        if function is None:
            raise ValueError(f"de_config.yaml: '{path}.type' names '{kind}', but de_module/trend.py has no function {BIAS_PREFIX}{kind}")
        params = _bind_params(function, {key: value for key, value in block.items() if key != "type"}, path)
        trends[name] = TrendFactor(function, params, _module_warmup(function, path, warmup, params))
    return trends


def _validity_seconds(block: dict[str, Any], path: str, trigger_length: pd.Timedelta) -> int:
    """Hạn hiệu lực của tín hiệu, đổi ra GIÂY, tính từ giờ đóng của nến phát. Khai ĐÚNG MỘT trong hai cách: ``validity_seconds`` là số giây cố định (vd MA Cross 600); ``validity_bars`` là số NẾN của khung trigger
    (vd Combo 3 nến: khung M30 là 90 phút, khung H1 là 3 giờ), nên đổi khung trigger thì hạn tự đổi theo."""
    has_seconds, has_bars = "validity_seconds" in block, "validity_bars" in block
    if not has_seconds and not has_bars:
        raise KeyError(f"de_config.yaml thiếu '{path}.validity_seconds' hoặc '{path}.validity_bars' (khai đúng một trong hai)")
    if has_seconds and has_bars:
        raise ValueError(f"de_config.yaml: '{path}' declares both validity_seconds and validity_bars: use exactly one")
    if has_seconds:
        return _int(block, "validity_seconds", path, 1)
    return _int(block, "validity_bars", path, 1) * int(trigger_length.total_seconds())


def _profile_blocks(block: dict[str, Any], path: str) -> list[tuple[str, str, dict[str, Any]]]:
    """Các profile của một chiến lược, mỗi cái là (tên profile, đường dẫn để báo lỗi, khối đã ghép đủ trường). Chiến lược không khai ``profiles:`` có đúng một profile tên ``default`` là chính khối của nó (cách khai cũ).
    Có ``profiles:`` thì các trường profile khai ở mức chiến lược là giá trị CHUNG, mỗi profile ghi đè từng trường theo ý (hiệu lực khai bằng ``validity_seconds`` hoặc ``validity_bars``: profile khai cách nào thì cách kia
    của phần chung bị bỏ). ``file`` và ``params`` chỉ khai ở mức chiến lược vì runner chạy một hàm với một bộ tham số cho mọi profile. Khoá lạ bị từ chối để gõ sai tên một trường ghi đè không âm thầm dùng giá trị chung."""
    raw = require(block, "profiles", f"{path}.profiles")
    if not isinstance(raw, dict) or not raw:
        raise TypeError(f"de_config.yaml: '{path}.profiles' must map profile name -> its settings (at least one profile)")
    shared = {key: value for key, value in block.items() if key not in ("profiles", *_STRATEGY_KEYS)}
    unknown = sorted(str(key) for key in shared if key not in _PROFILE_KEYS)
    if unknown:
        raise ValueError(f"de_config.yaml: '{path}' has unknown keys: {', '.join(unknown)} (a strategy with profiles has: {', '.join((*_STRATEGY_KEYS, 'profiles', *_PROFILE_KEYS))})")
    blocks: list[tuple[str, str, dict[str, Any]]] = []
    for raw_name, profile in raw.items():
        name = _name(raw_name, f"{path}.profiles")
        profile_path = f"{path}.profiles.{name}"
        if not isinstance(profile, dict):
            raise TypeError(f"de_config.yaml: '{profile_path}' must be a mapping")
        for key in _STRATEGY_KEYS:
            if key in profile:
                raise ValueError(f"de_config.yaml: '{profile_path}.{key}': '{key}' is shared by every profile of the strategy, so declare it once at '{path}.{key}'")
        unknown = sorted(str(key) for key in profile if key not in _PROFILE_KEYS)
        if unknown:
            raise ValueError(f"de_config.yaml: '{profile_path}' has unknown keys: {', '.join(unknown)} (a profile has: {', '.join(_PROFILE_KEYS)})")
        merged = {**shared, **profile}
        if any(key in profile for key in _VALIDITY_KEYS):
            merged = {key: value for key, value in merged.items() if key not in _VALIDITY_KEYS or key in profile}
        blocks.append((name, profile_path, merged))
    return blocks


def _profile(
    name: str, label: str, block: dict[str, Any], path: str, trends: dict[str, TrendFactor], allowed: tuple[str, ...], operating: tuple[str, ...], warmup: Warmup, order_types: tuple[str, ...]
) -> Profile:
    """Đọc và kiểm MỘT profile đã ghép đủ trường (``block``, đường dẫn ``path``): khung trigger, symbol, số nến dời, atr, hiệu lực, hạn chờ nến trend, loại lệnh và các yếu tố trend tham chiếu. ``label`` là tên dùng trong thông báo lỗi
    (tên chiến lược, kèm tên profile nếu chiến lược có nhiều profile)."""
    trigger = str(require(block, "trigger", f"{path}.trigger")).strip().upper()
    trigger_length = timeframe_duration(trigger)
    if trigger not in allowed:
        raise ValueError(f"de_config.yaml: '{path}.trigger' is {trigger}, which is not in redis.candles.timeframes ({', '.join(allowed)})")
    symbols = _symbols(block, path, operating)
    shift = _int(block, "max_shift_bars", path, 0)
    if shift >= warmup.snapshot_bars:
        raise ValueError(f"de_config.yaml: '{path}.max_shift_bars' ({shift}) must be smaller than redis.candles.snapshot_bars ({warmup.snapshot_bars})")
    atr_period = _int(block, "atr_period", path, 1)
    with measure_warmup(warmup.need) as atr_measured:  # ATR gắn vào tín hiệu cuối: publisher tính nó trên nến khung trigger
        atr(_sample_candles(), atr_period)
    atr_bars = warmup.check(f"{path}.atr_period", atr_measured.bars)
    order_type = str(require(block, "order_type", f"{path}.order_type")).strip().upper()
    if order_type not in order_types:
        raise ValueError(f"de_config.yaml: '{path}.order_type' must be one of redis.output.order_types ({', '.join(order_types)}), got '{order_type}'")
    references = require(block, "trend", f"{path}.trend")
    if not isinstance(references, dict) or not references:
        raise TypeError(f"de_config.yaml: '{path}.trend' must map trend name -> timeframe (at least one)")
    refs: list[tuple[str, str]] = []
    for raw_ref, raw_frame in references.items():
        ref_name, frame = str(raw_ref).strip(), str(raw_frame).strip().upper()
        if ref_name not in trends:
            raise ValueError(f"de_config.yaml: '{path}.trend' references '{ref_name}', which is not declared in trends (declared: {', '.join(trends)})")
        if frame not in allowed:  # mọi khung trong redis.candles.timeframes đã qua timeframe_duration ở parse_plan
            raise ValueError(f"de_config.yaml: '{path}.trend.{ref_name}' is {frame}, which is not in redis.candles.timeframes ({', '.join(allowed)})")
        refs.append((ref_name, frame))
    register(label, ("-",), trigger, trigger_length, [TrendRef(ref_name, frame, timeframe_duration(frame)) for ref_name, frame in refs])  # luật khung: yếu tố >= khung trigger
    validity = _validity_seconds(block, path, trigger_length)
    trend_wait = _int(block, "trend_wait_seconds", path, 1)
    if trend_wait >= validity:
        raise ValueError(f"de_config.yaml: '{path}.trend_wait_seconds' ({trend_wait}) must be shorter than the signal validity ({validity} s): a wait that long never ends before the signal expires")
    return Profile(name, trigger, symbols, atr_period, shift, validity, trend_wait, order_type, tuple(refs), atr_bars)


def _strategies(
    config: dict[str, Any], trends: dict[str, TrendFactor], allowed: tuple[str, ...], operating: tuple[str, ...], warmup: Warmup, order_types: tuple[str, ...], output_names: tuple[str, str, str]
) -> dict[str, Strategy]:
    """Đọc ``strategies``: mỗi chiến lược là tên -> {file, params, và một hay nhiều profile}. Mỗi profile (``profiles:``, bắt buộc) khai đủ {trigger, symbols,
    atr_period, max_shift_bars, validity_seconds hoặc validity_bars, trend_wait_seconds, order_type, trend} hoặc khai (hoặc kế thừa từ phần chung ở mức chiến lược) đủ chừng ấy trường. Mỗi (symbol, khung trigger)
    chỉ được một profile trong mọi chiến lược, mỗi yếu tố khai ở ``trends`` phải có profile tham chiếu, và tên chiến lược/yếu tố không được trùng nhau (kể cả sau khi bỏ gạch dưới và viết hoa làm tên key)."""
    raw = require(config, "strategies", "strategies")
    if not isinstance(raw, dict) or not raw:
        raise TypeError("de_config.yaml: 'strategies' must map strategy name -> its settings")
    strategies: dict[str, Strategy] = {}
    owner: dict[tuple[str, str, str], str] = {}  # (token chiến lược, symbol, khung trigger) -> nhãn profile: ba thứ đó là tên key tín hiệu cuối nên mỗi bộ chỉ một profile
    for raw_name, block in raw.items():
        name = _name(raw_name, "strategies")
        path = f"strategies.{name}"
        if not isinstance(block, dict):
            raise TypeError(f"de_config.yaml: '{path}' must be a mapping")
        file = str(require(block, "file", f"{path}.file")).strip()
        if not re.fullmatch(r"[a-z0-9_]+", file):
            raise ValueError(f"de_config.yaml: '{path}.file' must be a file name in de_module/ (lowercase letters, digits, underscores)")
        try:
            module = importlib.import_module(f"{STRATEGY_PACKAGE}.{file}")
        except ModuleNotFoundError as exc:
            raise ValueError(f"de_config.yaml: '{path}.file' names '{file}', but there is no de_module/{file}.py") from exc
        detect_function = getattr(module, "detect", None)
        if detect_function is None:
            raise ValueError(f"de_config.yaml: de_module/{file}.py has no function detect (named by '{path}.file')")
        params = _bind_params(detect_function, require(block, "params", f"{path}.params"), f"{path}.params")
        bars = _module_warmup(detect_function, f"{path}.params", warmup, params)
        profiles: list[Profile] = []
        for profile_name, profile_path, merged in _profile_blocks(block, path):
            label = f"{name}.{profile_name}"
            profile = _profile(profile_name, label, merged, profile_path, trends, allowed, operating, warmup, order_types)
            for symbol in profile.symbols:
                slot = (module_token(name), symbol, profile.trigger)
                if slot in owner:
                    raise ValueError(
                        f"de_config.yaml: profiles '{owner[slot]}' and '{label}' both run {symbol} on {profile.trigger}: each (strategy, symbol, trigger timeframe) needs exactly one profile "
                        f"(the final signal key {output_names[2]}_{slot[0]}_{symbol}_{profile.trigger} has no profile name)"
                    )
                owner[slot] = label
            profiles.append(profile)
        strategies[name] = Strategy(detect_function, params, bars, tuple(profiles))
    tokens: dict[str, str] = {}
    for name in (*strategies, *trends):
        if module_token(name) in tokens:
            raise ValueError(f"de_config.yaml: '{name}' and '{tokens[module_token(name)]}' give the same result name {module_token(name)}: strategy and trend names must stay different")
        tokens[module_token(name)] = name
    unused = [name for name in trends if not any(name == ref for each in strategies.values() for profile in each.profiles for ref, _ in profile.trends)]
    if unused:
        raise ValueError(f"de_config.yaml: trends declared but referenced by no strategy: {', '.join(unused)}")
    return strategies


def _price_decimals(live: dict[str, Any], operating: tuple[str, ...]) -> dict[str, int]:
    """Đọc ``live.price_decimals`` (tuỳ chọn): symbol -> số lẻ làm tròn entry/atr của tín hiệu (forex cần 5 hoặc 3; symbol không khai dùng 2). Symbol không thuộc DE hoặc số lẻ ngoài 0..8 thì ValueError,
    để gõ sai tên symbol không âm thầm làm tròn forex về 2 số lẻ."""
    raw = require(live, "price_decimals", "live.price_decimals")
    if not isinstance(raw, dict):
        raise TypeError("de_config.yaml: 'live.price_decimals' must map symbol -> number of decimals")
    decimals: dict[str, int] = {}
    for raw_symbol, digits in raw.items():
        symbol = str(raw_symbol).strip().upper()
        if symbol not in operating:
            raise ValueError(f"de_config.yaml: 'live.price_decimals.{raw_symbol}' is not an operating symbol")
        if symbol in decimals:
            raise ValueError(f"de_config.yaml: 'live.price_decimals' lists symbol {symbol} twice")
        if isinstance(digits, bool) or not isinstance(digits, int) or not 0 <= digits <= 8:
            raise ValueError(f"de_config.yaml: 'live.price_decimals.{raw_symbol}' must be an integer between 0 and 8")
        decimals[symbol] = digits
    return decimals


def parse_plan(config: dict[str, Any], servers: dict[str, dict[str, Any]]) -> Plan:
    """Đọc và kiểm TOÀN BỘ config (phần được nạp lên Redis) cùng địa chỉ các Redis. Sai thì KeyError/TypeError/ValueError nêu đúng đường dẫn."""
    redis_cfg = require(config, "redis", "redis")
    top = {**_REDIS_DEFAULTS, **redis_cfg}
    candles_cfg = require(redis_cfg, "candles", "redis.candles")
    timeframes = _names(require(candles_cfg, "timeframes", "redis.candles.timeframes"), "redis.candles.timeframes")
    for timeframe in timeframes:
        timeframe_duration(timeframe)
    snapshot_bars = _int(candles_cfg, "snapshot_bars", "redis.candles", 1)
    source_max_bars = int(candles_cfg.get("source_max_bars", _SOURCE_MAX_BARS))
    if snapshot_bars > source_max_bars:
        raise ValueError(f"redis.candles.snapshot_bars ({snapshot_bars}) exceeds the candles a source keeps ({source_max_bars})")
    warmup = _warmup(config, snapshot_bars, source_max_bars)
    on_startup = require(candles_cfg, "process_on_startup", "redis.candles.process_on_startup")
    if not isinstance(on_startup, bool):
        raise TypeError("redis.candles.process_on_startup must be true or false")
    source = _source(candles_cfg, servers)
    operating = source.symbols
    output = _output(redis_cfg, servers)

    trends = _trends(config, warmup)
    strategies = _strategies(config, trends, timeframes, operating, warmup, output["order_types"], (output["strategy_prefix"], output["trend_prefix"], output["signal_prefix"]))

    live = require(config, "live", "live")
    log_level = str(require(live, "log_level", "live.log_level")).upper()
    if log_level not in logging.getLevelNamesMapping():
        raise ValueError(f"de_config.yaml: 'live.log_level' is not a logging level: {log_level}")
    return Plan(
        log_level=log_level,
        reconnect_delay=float(top["reconnect_delay_seconds"]),
        timeouts={
            "socket_timeout": float(top["socket_timeout_seconds"]),
            "connect_timeout": float(top["socket_connect_timeout_seconds"]),
            "healthcheck_interval": int(top["healthcheck_interval_seconds"]),
        },
        snapshot_bars=snapshot_bars,
        warmup=warmup,
        process_on_startup=on_startup,
        source=source,
        output=output,
        strategies=strategies,
        trends=trends,
        price_decimals=_price_decimals(live, operating),
        trading_hours=_trading_hours(config, servers),
    )


# -- việc của từng tiến trình ---------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModuleJob:
    """Việc của một tiến trình runner: chạy MỘT chiến lược hoặc MỘT yếu tố trend (``kind`` là strategy hoặc trend, ``function`` là hàm đã đăng ký) trên nến của MỘT nguồn. ``source`` là tham số ``DataEngine`` (nến), ``sink`` là tham số ``ModuleWriter``, ``store`` là nơi cất config (để nghe phiên bản mới)."""

    module: str
    kind: str
    function: Callable[..., Any]
    pairs: tuple[Pair, ...]
    params: dict[str, Any]
    lengths: dict[str, pd.Timedelta]
    retention: dict[str, int]
    warmup_bars: int
    process_on_startup: bool
    reconnect_delay_seconds: float
    source: dict[str, Any]
    sink: dict[str, Any]
    store: dict[str, Any]


@dataclass(frozen=True)
class DecisionJob:
    """Việc của một tiến trình publisher: ra quyết định cho các symbol của MỘT nguồn nến. ``candle_source`` là tham số ``DataEngine`` đọc nến khung trigger, ``strategy_source`` và ``trend_source`` là tham số ``DataEngine`` đọc kết quả chiến lược
    và kết quả các yếu tố trend ở db0 của DE (hai tiền tố khác nhau), ``sink`` là tham số ``SignalWriter``. ``routes`` đổi cặp vừa bị ghi thành các ô cần đánh giá lại."""

    registrations: tuple[Registration, ...]
    routes: dict[Pair, tuple[Registration, ...]]
    strategies: dict[str, Strategy]
    process_on_startup: bool
    reconnect_delay_seconds: float
    candle_source: dict[str, Any]
    candle_pairs: tuple[Pair, ...]
    strategy_source: dict[str, Any]
    strategy_pairs: tuple[Pair, ...]
    trend_source: dict[str, Any]
    trend_pairs: tuple[Pair, ...]
    sink: dict[str, Any]
    store: dict[str, Any]
    schedule_source: dict[str, Any]
    hour_rule: Rule


def result_retention_seconds(snapshot_bars: int, length: pd.Timedelta) -> int:
    """Hạn lưu (giây) của MỖI HASH kết quả module ở khung có độ dài ``length``: 2 x ``snapshot_bars`` x độ dài khung, cộng ``_RESULT_TTL_GAP_SECONDS`` (từ 2026-11-26)."""
    return int(2 * snapshot_bars * length.total_seconds()) + _RESULT_TTL_GAP_SECONDS


def build_module_job(plan: Plan, local: dict[str, Any], module: str) -> ModuleJob:
    """Dựng và kiểm việc của một tiến trình runner TRƯỚC khi chạm Redis: ``module`` là tên một chiến lược hoặc một yếu tố trend đã đăng ký; để
    chia việc. Chiến lược chạy ở khung trigger của MỖI profile của nó, cho symbol của profile đó; yếu tố trend chạy ở mọi khung mà các profile tham chiếu nó khai, cho symbol của các profile đó. Chỉ chạy các (symbol, khung) mà nguồn nuôi."""
    if module in plan.strategies:
        strategy = plan.strategies[module]
        kind, function, params, warmup_bars = "strategy", strategy.detect, strategy.params, strategy.warmup_bars
        wanted_pairs = [(symbol, profile.trigger) for profile in strategy.profiles for symbol in profile.symbols]
    elif module in plan.trends:
        factor = plan.trends[module]
        kind, function, params, warmup_bars = "trend", factor.function, factor.params, factor.warmup_bars
        wanted_pairs = [(symbol, frame) for each in plan.strategies.values() for profile in each.profiles for ref, frame in profile.trends if ref == module for symbol in profile.symbols]
    else:
        raise ValueError(f"module '{module}' is not a registered strategy or trend (registered: {', '.join([*plan.strategies, *plan.trends])})")
    source = plan.source
    pairs = tuple(dict.fromkeys(Pair(symbol, frame) for symbol, frame in wanted_pairs))  # config đã buộc mọi symbol thuộc nguồn và mọi yếu tố có profile dùng
    lengths = {pair.timeframe: timeframe_duration(pair.timeframe) for pair in pairs}
    output = plan.output
    return ModuleJob(
        module=module,
        kind=kind,
        function=function,
        pairs=pairs,
        params=params,
        lengths=lengths,
        retention={timeframe: result_retention_seconds(plan.snapshot_bars, length) for timeframe, length in lengths.items()},
        warmup_bars=warmup_bars,
        process_on_startup=plan.process_on_startup,
        reconnect_delay_seconds=plan.reconnect_delay,
        source={**source.endpoint, "db": source.db, "key_prefix": source.key_prefix, "snapshot_bars": plan.snapshot_bars + warmup_bars, **plan.timeouts},
        sink={
            **{key: output[key] for key in ("host", "port", "password", "db")},
            "key_prefix": output["strategy_prefix" if kind == "strategy" else "trend_prefix"], "retention_max_entries": plan.snapshot_bars, **plan.timeouts,
        },
        store=local["store"],
    )


def build_decision_job(plan: Plan, local: dict[str, Any]) -> DecisionJob:
    """Dựng và kiểm việc của một tiến trình publisher TRƯỚC khi chạm Redis: với mỗi profile của mỗi chiến lược đã đăng ký, các symbol của profile ở khung trigger của profile,
    mỗi ô tham chiếu các yếu tố trend của profile đó (sổ đăng ký của decision_engine)."""
    source = plan.source
    book: list[Registration] = []
    for name, strategy in plan.strategies.items():
        for profile in strategy.profiles:
            refs = [TrendRef(ref, frame, timeframe_duration(frame)) for ref, frame in profile.trends]
            book.extend(register(name, profile.symbols, profile.trigger, timeframe_duration(profile.trigger), refs))
    routes: dict[Pair, list[Registration]] = {}
    for registration in book:
        for pair in (
            Pair(registration.symbol, registration.trigger_tf, module_token(registration.strategy)),
            *(Pair(registration.symbol, ref.timeframe, module_token(ref.name)) for ref in registration.refs),
            Pair(registration.symbol, registration.trigger_tf),
        ):
            routes.setdefault(pair, []).append(registration)
    strategy_tokens = {module_token(registration.strategy) for registration in book}
    trend_tokens = {module_token(ref.name) for registration in book for ref in registration.refs}
    output = plan.output
    window = plan.snapshot_bars + max(plan.strategies[registration.strategy].profile_for(registration.symbol, registration.trigger_tf).atr_warmup_bars for registration in book)  # nến khung trigger: cửa sổ quyết định cộng warm-up của ATR
    return DecisionJob(
        registrations=tuple(book),
        routes={pair: tuple(items) for pair, items in routes.items()},
        strategies=plan.strategies,
        process_on_startup=plan.process_on_startup,
        reconnect_delay_seconds=plan.reconnect_delay,
        candle_source={**source.endpoint, "db": source.db, "key_prefix": source.key_prefix, "snapshot_bars": window, **plan.timeouts},
        candle_pairs=tuple(sorted({pair for pair in routes if not pair.module})),
        strategy_source={
            **{key: output[key] for key in ("host", "port", "password", "db")},
            "key_prefix": output["strategy_prefix"], "snapshot_bars": plan.snapshot_bars, "modules": True, **plan.timeouts,
        },
        strategy_pairs=tuple(sorted({pair for pair in routes if pair.module in strategy_tokens})),
        trend_source={
            **{key: output[key] for key in ("host", "port", "password", "db")},
            "key_prefix": output["trend_prefix"], "snapshot_bars": plan.snapshot_bars, "modules": True, **plan.timeouts,
        },
        trend_pairs=tuple(sorted({pair for pair in routes if pair.module in trend_tokens})),
        sink={
            **{key: output[key] for key in ("host", "port", "password", "db", "side_codes", "order_types", "retention_seconds", "retention_max_entries")},
            "key_prefix": output["signal_prefix"], "price_decimals": plan.price_decimals, "default_price_decimals": output["default_price_decimals"], **plan.timeouts,
        },
        store=local["store"],
        schedule_source={**plan.trading_hours.source, **plan.timeouts},
        hour_rule=plan.trading_hours.rule,
    )


# -- xử lý một việc -------------------------------------------------------------------------------------------------------------------------------------


def process_module(job: ModuleJob, engine: Any, writer: Any, pair: Pair) -> int:
    """Một cặp nến vừa đổi: đọc cửa sổ nến (warm-up cộng cửa sổ ghi), chạy hàm đã đăng ký (``detect`` của chiến lược, hoặc ``bias_<type>`` của yếu tố trend), ghi các dòng của cửa sổ ghi (nến sau warm-up) vào db0
    rồi bỏ các mốc cũ hơn cửa sổ đó. Chiến lược chỉ có dòng ở nến có tín hiệu, yếu tố trend có dòng ở mọi nến. Trả về số mốc ghi mới. Cặp có không quá ``warmup_bars`` nến thì không ghi (chỉ báo chưa ấm), ghi cảnh báo."""
    frame = engine.snapshot(pair)
    if frame is None:
        return 0
    if len(frame) <= job.warmup_bars:
        LOGGER.warning("event=warmup_incomplete module=%s symbol=%s timeframe=%s candles=%d warmup_bars=%d", job.module, pair.symbol, pair.timeframe, len(frame), job.warmup_bars)
        return 0
    if job.kind == "strategy":
        computed = job.function(frame, **job.params)
        build = signal_rows
    else:
        computed = frame.assign(trend_bias=job.function(frame, **job.params))
        build = bias_rows
    window = computed.iloc[job.warmup_bars :]
    return writer.write(
        module=job.module,
        symbol=pair.symbol,
        timeframe=pair.timeframe,
        rows=build(window, job.lengths[pair.timeframe]),
        retention_seconds=job.retention[pair.timeframe],
        keep_from=window["bartime"].iloc[0].strftime(STAMP_FORMAT),
    )


def _lookback_bars(profile: Profile, trigger_length: pd.Timedelta) -> int:
    """Số nến (kể từ nến tín hiệu) mà publisher còn phải xét lại một tín hiệu: số nến dời cộng số nến còn hiệu lực sau nến phát. Nến phát ở F có hiệu lực tới giờ đóng của nó cộng ``validity_seconds``, nên nến mới nhất còn có thể
    tới sau đó tối đa ``ceil(validity_seconds / độ dài khung) - 1`` nến. MA Cross (dời 3, hiệu lực không quá 1 nến) thành 3; Combo (không dời, hiệu lực 3 nến) thành 2: tín hiệu Combo mà publisher bỏ lỡ lúc nến đóng vẫn được phát nếu còn hiệu lực."""
    after_fire = max(0, math.ceil(profile.validity_seconds / trigger_length.total_seconds()) - 1)
    return profile.max_shift_bars + after_fire


_CONFIRM_EVENTS = {OK: "epoch_confirmed", TIME_DIFFERS: "epoch_confirmed_time_differs", UNKNOWN: "epoch_unconfirmed", MISMATCH: "epoch_mismatch"}  # kết quả gộp -> event ghi log


def _confirm_epoch(registration: Registration, claims: Sequence[Claim], candle_engine: Any) -> None:
    """Đối chiếu kết luận epoch của engine (``claims``, mỗi nến một lần) với ``closing`` và ``closingtime`` Core ghi trên nến trigger, trên nến trend đã dùng và trên nến trend kế tiếp đã về (``decision_engine.confirm_epoch``),
    rồi ghi log: ``epoch_confirmed`` (INFO, mọi phép kiểm khớp), ``epoch_confirmed_time_differs`` (INFO, Core ghi giờ đóng nến trend khác giờ engine tin nhưng nến đã dùng vẫn đúng, vd nến cắt ngắn lúc nghỉ phiên),
    ``epoch_unconfirmed`` (INFO, Core không cho đủ dữ liệu: trường thiếu) hoặc ``epoch_mismatch`` (WARNING, có phép lệch). Chỉ xác nhận: chạy SAU khi tín hiệu đã ghi và mọi lỗi (kể cả đọc Core)
    chỉ thành ``event=epoch_confirmation_failed``, không bao giờ làm mất hay đổi một tín hiệu."""
    if not claims:
        return
    try:
        symbol, trigger_frame = registration.symbol, registration.trigger_tf
        trigger = candle_engine.candle_close(symbol, trigger_frame, [stamp.strftime(STAMP_FORMAT) for stamp in sorted({claim.bartime for claim in claims})])
        opens: dict[str, set[str]] = {}
        for claim in claims:
            for stamp in (claim.used_open, claim.next_open):
                if stamp is not None:
                    opens.setdefault(claim.frame, set()).add(stamp.strftime(STAMP_FORMAT))
        trend_closes = {(frame, stamp): value for frame, stamps in opens.items() for stamp, value in candle_engine.candle_close(symbol, frame, sorted(stamps)).items()}

        def closingtime_of(frame: str, stamp: pd.Timestamp | None) -> pd.Timestamp | None:
            value = None if stamp is None else trend_closes.get((frame, stamp.strftime(STAMP_FORMAT)))
            return None if value is None else value.closingtime

        for claim in claims:
            on_trigger = trigger.get(claim.bartime.strftime(STAMP_FORMAT), CandleClose(None, None))
            checks = confirm_epoch(
                claim, trigger_frame=trigger_frame, trigger_closing=on_trigger.closing, trigger_closingtime=on_trigger.closingtime,
                used_closingtime=closingtime_of(claim.frame, claim.used_open), next_closingtime=closingtime_of(claim.frame, claim.next_open),
            )
            result = confirmation_result(checks)
            closes = "unknown" if on_trigger.closing is None else "yes" if claim.frame.upper() in on_trigger.closing else "no"
            text = ",".join(f"{check.name}:{check.result}" for check in checks)
            details = "; ".join(f"{check.name} {check.detail}" for check in checks if check.detail and check.result != OK)
            LOGGER.log(
                logging.WARNING if result == MISMATCH else logging.INFO,
                "event=%s strategy=%s symbol=%s timeframe=%s bartime=%s trend=%s@%s engine=%s core_closes=%s checks=%s details=%s",
                _CONFIRM_EVENTS[result],
                registration.strategy, symbol, trigger_frame, claim.bartime.strftime(STAMP_FORMAT), claim.trend, claim.frame, claim.state, closes, text, details or "-",
            )
    except Exception as error:  # noqa: BLE001 -- xác nhận chỉ là phụ: không được làm hỏng việc quyết định đã xong
        LOGGER.warning(
            "event=epoch_confirmation_failed strategy=%s symbol=%s timeframe=%s error=%s detail=%s", registration.strategy, registration.symbol, registration.trigger_tf, type(error).__name__, str(error)[:200]
        )


_HOUR_BOOK_LIMIT = 5000  # số phán quyết giờ giao dịch giữ trong bộ nhớ trước khi bỏ các phán quyết cũ hơn hai ngày


def _utc_datetime(value: Any) -> datetime:
    return datetime.fromtimestamp(as_utc(value).timestamp(), tz=timezone.utc)


class HourGate:
    """Cổng giờ giao dịch của publisher. Mỗi tín hiệu cuối còn hạn được phán MỘT lần theo lịch OE ghi (trading_hour.py), tại giờ ĐÓNG nến phát (lúc vào lệnh sớm nhất). ``rule.enforce`` bật: ngoài cửa sổ thì không ghi tín hiệu (bỏ hẳn,
    không hoãn; tín hiệu thô và quyết định của engine không đổi), ``event=signal_blocked_trading_hour``; tắt: vẫn ghi, ``event=trading_hour_outside``. Không biết (chưa có lịch dùng được, hoặc đọc lỗi): ghi như thường và cảnh báo
    ``event=trading_hour_unknown`` một lần mỗi symbol; khi symbol có lịch thì ghi ``event=trading_hour_calendar`` một lần. Sổ phán quyết chỉ ở bộ nhớ, sống qua lần nối lại Redis; ``reader`` là bộ đọc lịch của lần nối hiện tại."""

    def __init__(self, rule: Rule) -> None:
        self.rule = rule
        self.reader: Any = None
        self._verdicts: dict[tuple[str, str, str, pd.Timestamp], str] = {}
        self._known: dict[str, bool] = {}  # symbol -> đã báo là có lịch (True) hay không biết (False)

    def holds(self, registration: Registration, row: pd.Series, validity_seconds: int, now: pd.Timestamp) -> bool:
        """True khi tín hiệu ở dòng ``row`` KHÔNG được ghi. Tín hiệu đã quá hạn thì không phán (SignalWriter xử lý như cũ)."""
        opened = pd.Timestamp(row["bartime"])
        entry, expires = signal_window(registration.trigger_length, opened, validity_seconds)
        if as_utc(now) >= expires:
            return False
        key = (registration.strategy, registration.symbol, registration.trigger_tf, opened)
        state = self._verdicts.get(key)
        if state is None:
            if len(self._verdicts) >= _HOUR_BOOK_LIMIT:
                self._verdicts = {kept: value for kept, value in self._verdicts.items() if kept[3] >= opened - pd.Timedelta(days=2)}
            state = self._verdicts[key] = self._judge(registration, opened, entry, now)
        return self.rule.enforce and state == OUTSIDE

    def _judge(self, registration: Registration, opened: pd.Timestamp, entry: pd.Timestamp, now: pd.Timestamp) -> str:
        symbol = registration.symbol
        try:
            calendars = read_calendars(self.reader.read(symbol), now=_utc_datetime(now), max_age=self.rule.max_age)
            verdict = calendars.judge(_utc_datetime(entry), self.rule)
        except Exception as exc:  # noqa: BLE001 -- lịch không bao giờ được làm mất tín hiệu hay làm chết publisher
            self._announce(symbol, False, f"read_failed:{type(exc).__name__}", ())
            return HOURS_UNKNOWN
        if verdict.state == HOURS_UNKNOWN:
            self._announce(symbol, False, "no_usable_calendar" if verdict.ignored else "no_calendar", verdict.ignored)
            return HOURS_UNKNOWN
        self._announce(symbol, True, str(verdict.judged), verdict.ignored)
        if verdict.state == OUTSIDE:
            LOGGER.info(
                "event=%s strategy=%s symbol=%s timeframe=%s bartime=%s entry=%s judged=%d blocking=%s",
                "signal_blocked_trading_hour" if self.rule.enforce else "trading_hour_outside", registration.strategy, symbol, registration.trigger_tf, opened.strftime(STAMP_FORMAT),
                _utc_datetime(entry).strftime(STAMP_FORMAT), verdict.judged, ";".join(verdict.blocking).replace(" ", "_"),
            )
        return verdict.state

    def _announce(self, symbol: str, known: bool, detail: str, ignored: tuple[str, ...]) -> None:
        if self._known.get(symbol) == known:
            return
        self._known[symbol] = known
        skipped = ";".join(ignored).replace(" ", "_") or "-"
        if known:
            LOGGER.info("event=trading_hour_calendar symbol=%s accounts=%s ignored=%s enforce=%s", symbol, detail, skipped, self.rule.enforce)
        else:
            LOGGER.warning("event=trading_hour_unknown symbol=%s reason=%s ignored=%s enforce=%s", symbol, detail, skipped, self.rule.enforce)


def process_decision(
    job: DecisionJob, strategy_engine: Any, trend_engine: Any, candle_engine: Any, writer: Any, registration: Registration, now: pd.Timestamp, waits: TrendWaits, *, hours: HourGate | None = None
) -> int:
    """Một ô quyết định cần đánh giá lại (kết quả chiến lược, một yếu tố trend hoặc nến khung trigger của nó vừa đổi): đọc kết quả chiến lược, nến khung trigger và kết quả của từng yếu tố tham chiếu, để
    decision_engine.TrendWaits.decide ra các tín hiệu cuối đang đến lúc phát, rồi ghi từng tín hiệu (``now`` chỉ để kiểm hạn hiệu lực; ``waits`` là sổ cửa sổ chờ của tiến trình publisher, có đồng hồ thật riêng). Mỗi tín hiệu
    thô chờ TỐI ĐA ``trend_wait_seconds`` của profile rồi mới được quyết (nến mà mọi yếu tố đã PRESENT được quyết ngay); hết cửa sổ mà nến trend ở điểm epoch chưa về thì tín hiệu thô bị bỏ hẳn và ghi ``event=signal_skipped reason=trend_late`` đúng một lần; nến trend đóng
    cùng giờ về SAU khi đã quyết bằng nến cũ hơn thì ghi ``event=trend_arrived_after_decision`` (cảnh báo, một lần). Sau khi ghi tín hiệu, mỗi nến VỪA được quyết lần đầu được đối chiếu với ``closing`` và ``closingtime`` của
    Core (``_confirm_epoch``: ``epoch_confirmed`` / ``epoch_confirmed_time_differs`` / ``epoch_unconfirmed`` / ``epoch_mismatch``); chỉ để xác nhận, không đổi tín hiệu nào. Thiếu kết quả chiến lược hoặc nến thì chưa có gì để quyết. Trả về số tín hiệu ghi mới."""
    profile = job.strategies[registration.strategy].profile_for(registration.symbol, registration.trigger_tf)
    signals = strategy_engine.snapshot(Pair(registration.symbol, registration.trigger_tf, module_token(registration.strategy)))
    candles = candle_engine.snapshot(Pair(registration.symbol, registration.trigger_tf))
    if signals is None or candles is None:
        return 0
    trends = {ref.name: trend_engine.snapshot(Pair(registration.symbol, ref.timeframe, module_token(ref.name))) for ref in registration.refs}
    decision = waits.decide(
        signals, candles, trends, registration, wait_limit=float(profile.trend_wait_seconds), max_shift_bars=profile.max_shift_bars,
        lookback_bars=_lookback_bars(profile, registration.trigger_length), atr_period=profile.atr_period, stop_entry=profile.order_type == "STOP",
    )
    for stamp, waited in decision.skipped:
        LOGGER.info(
            "event=signal_skipped reason=trend_late strategy=%s symbol=%s timeframe=%s bartime=%s waited_s=%.1f limit_s=%d",
            registration.strategy, registration.symbol, registration.trigger_tf, stamp.strftime(STAMP_FORMAT), waited, profile.trend_wait_seconds,
        )
    frames = {ref.name: ref.timeframe for ref in registration.refs}
    for item in decision.late:
        LOGGER.warning(
            "event=trend_arrived_after_decision strategy=%s symbol=%s timeframe=%s bartime=%s trend=%s@%s used_close=%s late_s=%.1f limit_s=%d",
            registration.strategy, registration.symbol, registration.trigger_tf, item.bartime.strftime(STAMP_FORMAT), item.trend, frames[item.trend],
            "none" if item.used_close is None else item.used_close.strftime(STAMP_FORMAT), item.late_seconds, profile.trend_wait_seconds,
        )
    published = 0
    for row in decision.fires:
        if hours is not None and hours.holds(registration, row, profile.validity_seconds, now):
            continue
        outcome = writer.publish(
            strategy=registration.strategy, timeframe=registration.trigger_tf, symbol=registration.symbol, row=row,
            length=registration.trigger_length, validity_seconds=profile.validity_seconds, order_type=profile.order_type, now=now,
        )
        published += outcome.published
    _confirm_epoch(registration, decision.claims, candle_engine)
    return published


# -- vòng lặp sự kiện -----------------------------------------------------------------------------------------------------------------------------------


class _Reload(Exception):
    """Config trên Redis có phiên bản mới: dựng lại việc từ phiên bản đó (không restart tiến trình)."""


def _describe(key: Any) -> str:
    """Nhãn của một việc cho dòng log lỗi: cặp (symbol, khung) của runner hoặc ô quyết định (symbol, khung trigger, khung trend) của publisher."""
    if isinstance(key, Registration):
        return f"strategy={key.strategy} symbol={key.symbol} timeframe={key.trigger_tf}"
    return f"symbol={key.symbol} timeframe={key.timeframe}"  # còn lại là Pair (runner)


def _guarded(step: Callable[[], Any], key: Any) -> Any:
    """Chạy một bước của một việc, cô lập lỗi riêng của việc đó (ghi log, trả 0) nhưng để redis.RedisError nổi lên cho vòng nối lại."""
    try:
        return step()
    except redis.RedisError:
        raise
    except Exception:
        LOGGER.exception("event=process_failed %s", _describe(key))
        return 0


def _run_loop(
    *,
    engines: Sequence[Any],
    keys: Sequence[Any],
    route: Callable[[Any], Sequence[Any]],
    step: Callable[[Any], int],
    changed: Callable[[], bool],
    process_on_startup: bool,
    wait_seconds: float,
    clock: Callable[[], float] = time.monotonic,
    should_stop: Callable[[], bool] = lambda: False,
    due: Callable[[], Iterable[Any]] | None = None,
    wake: Callable[[], float | None] | None = None,
) -> None:
    """Vòng lặp sự kiện chung của mọi loại tiến trình. Sự kiện keyspace chỉ đánh dấu việc "bẩn"; vòng lặp lấy từng việc bẩn và chạy ``step`` trên dữ liệu mới nhất, nên nhiều sự kiện của cùng một việc
    (đợt ghi bù) gộp thành một lần xử lý. Giữa hai việc luôn hút tiếp event đang chờ. Lúc khởi động quét toàn bộ việc MỘT lần (``process_on_startup``) để bù những gì đã tới lúc tiến trình tắt; không có nhịp
    quét định kỳ. ``route`` đổi cặp của sự kiện thành CÁC khoá việc. ``changed`` báo config trên Redis có phiên bản mới: vòng lặp raise ``_Reload``. ``due`` (tuỳ chọn) trả các khoá việc vừa tới hạn
    chờ (publisher: ``TrendWaits.due_cells``) hoặc cặp nến cần đọc lại vì event tới trước LIST của Core (``DataEngine.due_pairs``, cả runner lẫn publisher): chúng bị đánh dấu "bẩn" như có sự kiện, vì không có sự kiện nào đánh thức việc đúng lúc đó.
    ``wake`` (tuỳ chọn) trả số giây tới lần đọc lại gần nhất, hoặc None nếu không có việc nào đang hẹn: khi không còn việc bẩn, vòng lặp chỉ chờ tối đa chừng đó thay vì trọn ``wait_seconds``. Chạy mãi; test dừng bằng ``should_stop``."""
    dirty: dict[Any, None] = {}
    pending: set[Any] = set()
    started = clock()
    total = published = 0
    if process_on_startup:
        LOGGER.info("event=reconcile_start keys=%d", len(keys))
        pending, total = set(keys), len(keys)
        for key in keys:
            dirty.setdefault(key)
    while not should_stop():
        if changed():
            raise _Reload
        timeout = 0.0 if dirty else wait_seconds
        if wake is not None and not dirty:
            soon = wake()
            if soon is not None:
                timeout = min(timeout, soon)
        for engine in engines:
            for pair in engine.poll_events(timeout / len(engines)):
                for key in route(pair):
                    dirty.setdefault(key)
        if due is not None:
            for key in due():
                dirty.setdefault(key)
        if not dirty:
            continue
        key = next(iter(dirty))
        del dirty[key]
        written = step(key)
        if pending:
            pending.discard(key)
            published += written
            if not pending:
                LOGGER.info("event=reconcile_end keys=%d written=%d duration_s=%.1f", total, published, clock() - started)


def _watcher_parts(store: dict[str, Any], register_part: Callable[[Any], Any]) -> KeyspaceListener:
    """Kết nối nghe phiên bản config mới (HASH ``{key_prefix}:{phiên bản}`` vừa được ghi) ở Redis cất config. Phải bật lớp 'K' + 'h' của notify-keyspace-events."""
    watcher = register_part(KeyspaceListener(host=store["host"], port=store["port"], password=store["password"], db=store["db"]))
    watcher.ping()
    watcher.check_flags()
    watcher.subscribe([f"__keyspace@{store['db']}__:{store['key_prefix']}:*"])
    return watcher


def run_module_lane(
    job: ModuleJob, engine: Any, writer: Any, watcher: Any, *, clock: Callable[[], float] = time.monotonic, should_stop: Callable[[], bool] = lambda: False
) -> None:
    """Vòng lặp sự kiện của một tiến trình runner (xem ``_run_loop``): mỗi cặp nến bẩn chạy ``process_module``; quét khởi động theo thứ tự khung lớn trước."""
    keys = tuple(sorted(job.pairs, key=lambda pair: (-job.lengths[pair.timeframe], pair.symbol)))
    _run_loop(
        engines=[engine], keys=keys, route=lambda pair: (pair,), step=lambda pair: _guarded(lambda: process_module(job, engine, writer, pair), pair),
        changed=lambda: bool(watcher.poll(0.0)), process_on_startup=job.process_on_startup, wait_seconds=_IDLE_WAIT_SECONDS, clock=clock, should_stop=should_stop,
        due=engine.due_pairs, wake=engine.retry_in,  # cặp nến mà event tới trước LIST của Core: đọc lại đúng lúc, không đợi nến kế
    )


def run_decision_lane(
    job: DecisionJob,
    strategy_engine: Any,
    trend_engine: Any,
    candle_engine: Any,
    writer: Any,
    watcher: Any,
    *,
    waits: TrendWaits,
    hours: HourGate | None = None,
    now: Callable[[], pd.Timestamp] = lambda: pd.Timestamp.now(tz="UTC"),
    clock: Callable[[], float] = time.monotonic,
    should_stop: Callable[[], bool] = lambda: False,
) -> None:
    """Vòng lặp sự kiện của một tiến trình publisher (xem ``_run_loop``): mỗi ô bẩn chạy ``process_decision``; sự kiện của kết quả chiến lược, của một yếu tố trend hoặc của nến khung trigger đều đánh dấu ô đó.
    ``waits`` là sổ cửa sổ chờ nến trend của tiến trình (do người gọi giữ để sống qua lần nối lại Redis); ô nào vừa hết cửa sổ chờ (``waits.due_cells``) được đánh giá lại dù không có sự kiện; ô có nến khung trigger đang chờ LIST của Core bắt kịp event (``candle_engine.due_pairs``) cũng vậy."""
    cells = {(registration.strategy, registration.symbol, registration.trigger_tf): registration for registration in job.registrations}
    _run_loop(
        engines=[strategy_engine, trend_engine, candle_engine],
        keys=job.registrations,
        route=lambda pair: job.routes.get(pair, ()),
        step=lambda registration: _guarded(lambda: process_decision(job, strategy_engine, trend_engine, candle_engine, writer, registration, now(), waits, hours=hours), registration),
        changed=lambda: bool(watcher.poll(0.0)),
        process_on_startup=job.process_on_startup,
        wait_seconds=_DECISION_WAIT_SECONDS,
        clock=clock,
        should_stop=should_stop,
        due=lambda: [cells[cell] for cell in waits.due_cells() if cell in cells] + [key for pair in candle_engine.due_pairs() for key in job.routes.get(pair, ())],
        wake=candle_engine.retry_in,
    )


def _run_module_forever(job: ModuleJob) -> None:
    """Nối Redis, đăng ký nghe đúng các cặp nến và phiên bản config, rồi chạy vòng lặp mãi mãi. Việc nối và nối lại khi mất Redis do ``redis_connector.keep_connected`` làm."""

    def connect(register_part: Callable[[Any], Any]) -> tuple[Any, Any, Any]:
        engine = register_part(DataEngine(**job.source, pairs=job.pairs))
        writer = register_part(ModuleWriter(**job.sink))
        engine.ping()
        writer.ping()
        LOGGER.info("event=redis_connected input_db=%s output_db=%s", job.source["db"], job.sink["db"])
        flags = engine.check_keyspace_flags()
        subscribed = engine.subscribe()
        LOGGER.info("event=subscribed db=%s key_prefix=%s notify_flags=%s patterns=%d pairs=%d", job.source["db"], job.source["key_prefix"], flags, subscribed, len(job.pairs))
        return engine, writer, _watcher_parts(job.store, register_part)

    keep_connected(connect, lambda parts: run_module_lane(job, *parts), retry_delay_seconds=job.reconnect_delay_seconds)


def _run_decision_forever(job: DecisionJob) -> None:
    """Như ``_run_module_forever`` cho publisher: nối nến của nguồn, kết quả chiến lược, kết quả các yếu tố trend (hai bộ đọc, hai tiền tố) và đầu ra ở db0 của DE, nghe các cặp của mọi ô, chạy vòng lặp mãi mãi.
    Redis đầu ra phải bật lớp 'K' + 'h' của notify-keyspace-events (thiếu thì ``check_keyspace_flags`` báo RuntimeError rõ ràng ngay lúc khởi động). Sổ cửa sổ chờ nến trend ``waits`` được tạo MỘT lần ở đây (đồng hồ thật ``time.monotonic``) nên sống qua các lần
    nối lại Redis (mất khi tiến trình khởi động lại hoặc nạp lại config). Cổng giờ giao dịch ``hours`` cũng được tạo một lần; mỗi lần nối nó nhận bộ đọc lịch mới."""
    waits = TrendWaits(time.monotonic)
    hours = HourGate(job.hour_rule)

    def connect(register_part: Callable[[Any], Any]) -> tuple[Any, Any, Any, Any, Any]:
        candle_engine = register_part(DataEngine(**job.candle_source, pairs=job.candle_pairs))
        strategy_engine = register_part(DataEngine(**job.strategy_source, pairs=job.strategy_pairs))
        trend_engine = register_part(DataEngine(**job.trend_source, pairs=job.trend_pairs))
        writer = register_part(SignalWriter(**job.sink))
        hours.reader = register_part(ScheduleReader(**job.schedule_source))
        candle_engine.ping()
        strategy_engine.ping()
        trend_engine.ping()
        writer.ping()
        hours.reader.ping()
        LOGGER.info("event=redis_connected candle_db=%s output_db=%s schedule_db=%s", job.candle_source["db"], job.sink["db"], job.schedule_source["db"])
        candle_flags, output_flags = candle_engine.check_keyspace_flags(), strategy_engine.check_keyspace_flags()
        trend_engine.check_keyspace_flags()
        subscribed = candle_engine.subscribe() + strategy_engine.subscribe() + trend_engine.subscribe()
        LOGGER.info("event=subscribed candle_flags=%s output_flags=%s patterns=%d registrations=%d", candle_flags, output_flags, subscribed, len(job.registrations))
        return strategy_engine, trend_engine, candle_engine, writer, _watcher_parts(job.store, register_part)

    keep_connected(connect, lambda parts: run_decision_lane(job, *parts, waits=waits, hours=hours), retry_delay_seconds=job.reconnect_delay_seconds)


# -- lối vào của main.py --------------------------------------------------------------------------------------------------------------------------------


def _lane_name(role: str, part: str = "") -> str:
    """Tên tiến trình trong log (cũng là tên file log ``de_run_<tên>.log``): vai trò, rồi module (runner). Chỉ chữ thường, số và gạch dưới."""
    return "_".join(name for name in (role, part) if name)


def _serve(name: str, make_job: Callable[[Plan, dict[str, Any]], Any], forever: Callable[[Any], None]) -> int:
    """Khung chạy chung của runner và publisher: ghi log, nạp de_config.yaml lên Redis (khởi tạo), đọc config từ Redis, dựng việc rồi chạy. Có phiên bản config mới thì dựng lại việc và chạy tiếp, không restart.
    Mất Redis lúc đọc config thì đợi rồi thử lại. Trả về mã thoát: 0 khi dừng êm, 1 khi cấu hình sai (đã ghi event=config_error)."""
    from de.src.log import configure_logging, set_log_level

    configure_logging("INFO", name)
    try:
        local = load_bootstrap()
        uploaded = False
        while True:
            try:
                if not uploaded:
                    version, created = upload_config()
                    uploaded = True
                    LOGGER.info("event=config_uploaded version=%d new_version=%s", version, created)
                version, plan = fetch_plan(local)
                set_log_level(plan.log_level)
                job = make_job(plan, local)
                LOGGER.info("event=startup lane=%s config_version=%d log_level=%s", name, version, plan.log_level)
                forever(job)
            except _Reload:
                LOGGER.info("event=config_reload lane=%s", name)
            except redis.RedisError as exc:
                LOGGER.error("event=redis_connection_lost error=%s retry_in_s=%s", exc, _REDIS_DEFAULTS["reconnect_delay_seconds"])
                time.sleep(_REDIS_DEFAULTS["reconnect_delay_seconds"])
    except (KeyboardInterrupt, SystemExit):
        LOGGER.info("event=stopped")
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
        LOGGER.critical("event=config_error error=%s", exc)
        return 1
    return 0


def run_runner(lane: str) -> int:
    """Chạy một tiến trình runner (gọi từ main.py): module ``lane`` (tên một chiến lược hoặc một yếu tố trend đã đăng ký, vd ``ma_cross``, ``macd``). File log ``de_run_runner_<module>.log``."""
    return _serve(_lane_name("runner", lane), lambda plan, local: build_module_job(plan, local, lane), _run_module_forever)


def run_publisher() -> int:
    """Chạy tiến trình publisher (gọi từ main.py). File log ``de_run_publisher.log``."""
    return _serve(_lane_name("publisher"), build_decision_job, _run_decision_forever)


def run_load_config() -> int:
    """Nạp de_config.yaml lên Redis rồi thoát (gọi từ ``main --load-config``): các tiến trình đang chạy thấy phiên bản mới và dùng ngay. Mã thoát 0 khi xong, 1 khi cấu hình sai."""
    from de.src.log import configure_logging

    configure_logging("INFO", "load_config")
    try:
        version, created = upload_config()
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, redis.RedisError) as exc:
        LOGGER.critical("event=config_error error=%s", exc)
        return 1
    LOGGER.info("event=config_uploaded version=%d new_version=%s", version, created)
    return 0
