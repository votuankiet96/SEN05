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

import hashlib
import importlib
import inspect
import json
import logging
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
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
    """Phần của de_config.yaml được nạp lên Redis: mọi thứ trừ ``redis`` (``redis.servers`` có mật khẩu và ``redis.store`` là chỗ cất config); còn lại là các cụm ``global``, ``triggers``, ``modules``, ``deploys``."""
    require(file_config, "redis", "redis")
    return {key: value for key, value in file_config.items() if key != "redis"}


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
    """Một yếu tố trend của MỘT cặp (symbol, khung) (cụm ``MODULE:<TÊN>_<SYMBOL>_<KHUNG>``): hàm ``bias_<type>`` của de_module/trend.py, tham số của cụm đó (khoá viết thường) và số nến warm-up nó cần (đo bằng ``measure_warmup``, hằng số ở cụm ``GLOBAL:WARMUP``)."""

    function: Callable[..., Any]
    params: dict[str, Any]
    warmup_bars: int


@dataclass(frozen=True)
class Profile:
    """Một lần triển khai chiến lược (cụm ``DEPLOY:<CHIẾN LƯỢC>_<SYMBOL>_<KHUNG>``) = MỘT cặp (symbol, khung trigger): tham số quyết định (atr, số nến dời, hiệu lực, hạn chờ nến trend), loại lệnh, các yếu tố trend tham chiếu
    (``trends`` là các cặp (tên yếu tố, khung của yếu tố)) và THAM SỐ + warm-up của chính cặp này (cụm ``TRIGGER`` cùng id). ``symbols`` luôn có đúng một symbol; ``name`` là id cụm viết thường."""

    name: str
    trigger: str
    symbols: tuple[str, ...]
    atr_period: int
    max_shift_bars: int
    validity_seconds: int  # hiệu lực tính bằng GIÂY; cụm khai ``validity_seconds`` hoặc ``validity_bars`` (số nến của khung trigger, đổi ra giây ở ``_validity_seconds``)
    trend_wait_seconds: int  # cửa sổ chờ TỐI ĐA (timeout) sau mỗi tín hiệu thô, GIÂY: nến mà mọi yếu tố đã có nến đóng đúng giờ (PRESENT) quyết ngay, nến còn lại chờ tối đa cửa sổ rồi mới quyết; điểm epoch mà nến trend chưa về khi hết cửa sổ thì bỏ hẳn tín hiệu thô (decision_engine.TrendWaits); luôn ngắn hơn ``validity_seconds``
    order_type: str
    trends: tuple[tuple[str, str], ...]
    atr_warmup_bars: int  # số nến warm-up của ATR gắn vào tín hiệu cuối (publisher đọc nến khung trigger với chừng này nến thêm); ATR được làm tròn và dùng tính volume nên cần chính xác tới số lẻ cuối
    params: dict[str, Any]  # tham số của hàm ``detect`` cho cặp này
    warmup_bars: int  # số nến warm-up chạy ``detect`` với các tham số trên


@dataclass(frozen=True)
class Strategy:
    """Một chiến lược đã đăng ký (tên ``type`` của các cụm ``TRIGGER``): hàm ``detect`` của file chiến lược, cùng các lần triển khai (``profiles``, mỗi cặp (symbol, khung trigger) một cái, mỗi cái có tham số riêng)."""

    detect: Callable[..., pd.DataFrame]
    profiles: tuple[Profile, ...]

    def profile_for(self, symbol: str, trigger: str) -> Profile:
        """Lần triển khai chạy (symbol, khung trigger) này; không có thì KeyError."""
        for profile in self.profiles:
            if profile.trigger == trigger and symbol in profile.symbols:
                return profile
        raise KeyError(f"no deploy runs {symbol} on {trigger}")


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
    modules: dict[tuple[str, str, str], TrendFactor]  # (tên yếu tố, symbol, khung) -> yếu tố trend của cặp đó
    price_decimals: dict[str, int]
    trading_hours: TradingHours
    cfgs: dict[Pair, str] = field(default_factory=dict)  # dấu vân tay ``cfg`` của từng cụm đang chạy: Pair(symbol, khung, TOKEN) -> 16 hex (``fingerprint``); runner ghi nó vào hàng, mọi bộ đọc lọc theo nó

    def trend(self, name: str, symbol: str, frame: str) -> TrendFactor:
        """Yếu tố trend ``name`` của cặp (symbol, khung); không có cụm ``MODULE`` thì KeyError."""
        return self.modules[(name, symbol, frame)]

    def cfg_of(self, symbol: str, frame: str, name: str) -> str:
        """Dấu vân tay ``cfg`` mong đợi của kết quả chiến lược hoặc yếu tố ``name`` ở (symbol, khung): bộ đọc phải truyền nó để bỏ hàng của cấu hình khác. Cặp không chạy thì KeyError."""
        return self.cfgs[Pair(symbol, frame, module_token(name))]

    def trend_names(self) -> tuple[str, ...]:
        """Tên các yếu tố trend có ít nhất một cụm ``MODULE``, theo thứ tự khai."""
        return tuple(dict.fromkeys(name for name, _, _ in self.modules))


@dataclass(frozen=True)
class TradingHours:
    """``trading_hours`` đã kiểm: ``source`` là nơi OE ghi lịch giao dịch (host, port, password, db, key_prefix) và ``rule`` là quy chuẩn áp (trading_hour.Rule)."""

    source: dict[str, Any]
    rule: Rule


def _name(raw: object, path: str) -> str:
    """Tên một chiến lược hoặc yếu tố trend (khoá config): chữ thường, số và gạch dưới, vì nó là một phần tên tiến trình runner (``de-runner@<tên>``) và (bỏ gạch dưới, viết hoa) là tên trong key kết quả."""
    name = str(raw).strip()
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError(f"de_config.yaml: '{path}.{raw}': a name uses lowercase letters, digits and underscores only")
    return name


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


def _module_warmup(function: Callable[..., Any], path: str, warmup: Warmup, params: dict[str, Any]) -> int:
    """Số nến warm-up của một module (``detect`` của chiến lược hoặc ``bias_<type>`` của yếu tố trend): chạy thử nó trên nến giả trong ``measure_warmup``, mọi chỉ báo nó gọi tự ghi lại mức cần của lời gọi
    (công thức khai ở indicator.py, hằng số ở cụm ``warmup``); mức của module là kết quả, rồi kiểm vừa số nến nguồn giữ. Module KHÔNG khai số nến nào: gọi chỉ báo chính là khai báo."""
    try:
        with measure_warmup(warmup.need) as measured:
            function(_sample_candles(), **params)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"de_config.yaml: '{path}': {exc}") from exc
    return warmup.check(path, measured.bars)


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


# -- cụm config (clusters): mỗi cụm là MỘT bảng ``trường = giá trị`` phẳng, không lồng, không kế thừa ---------------------------------------------------------
# Hình dạng của tài liệu config (yaml và JSON trên Redis ở 2a; mỗi cụm một HASH ở 2c)::
#   global:   {candles, output, warmup, live, trading_hours}   -> GLOBAL:CANDLES, GLOBAL:OUTPUT, GLOBAL:WARMUP, GLOBAL:LIVE, GLOBAL:TRADING_HOURS
#   triggers: {<TOKEN>_<SYMBOL>_<KHUNG>: {...}}                  -> TRIGGER: chiến lược sinh tín hiệu thô, KÈM tham số của nó cho cặp đó
#   modules:  {<TOKEN>_<SYMBOL>_<KHUNG>: {...}}                  -> MODULE: yếu tố trend, KÈM tham số của nó cho cặp đó
#   deploys:  {<TOKEN>_<SYMBOL>_<KHUNG>: {...}}                  -> DEPLOY: chạy MỘT trigger với các module trend nó tham chiếu
# symbol và khung trigger KHÔNG khai thành trường: chúng nằm ở id cụm, nên không thể lệch id.

_CLUSTER_ID = re.compile(r"[A-Z0-9]+_[A-Z0-9]+_[A-Z0-9]+")


def _fields(block: Any, label: str, required: Sequence[str], optional: Sequence[str] = (), prefixes: Sequence[str] = ()) -> dict[str, Any]:
    """Kiểm MỘT cụm phẳng: là bảng, có đủ trường bắt buộc, không trường lạ (trường bắt đầu bằng ``_`` là của hệ thống, ``prefixes`` là tiền tố trường tuỳ chọn). Lỗi nêu đúng ``label.trường``."""
    if not isinstance(block, dict):
        raise TypeError(f"de_config.yaml: cluster '{label}' must be a mapping of field = value")
    for key in required:
        require(block, key, f"{label}.{key}")
    known = {*required, *optional}
    unknown = sorted(str(key) for key in block if key not in known and not str(key).startswith("_") and not any(str(key).startswith(prefix) for prefix in prefixes))
    if unknown:
        raise ValueError(f"de_config.yaml: cluster '{label}' has unknown fields: {', '.join(unknown)} (known: {', '.join(sorted(known))})")
    return block


def _scalar_text(value: Any) -> str:
    """Chữ chuẩn của một giá trị trường, giống nhau dù giá trị đến từ yaml (kiểu số) hay từ HASH Redis (chuỗi): ``13`` và ``"13"`` cùng là ``13``; ``true`` / ``false`` viết thường; danh sách là JSON gọn."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return str(value)


def fingerprint(fields: dict[str, Any], warmup_rules: dict[str, dict[str, int]], snapshot_bars: int) -> str:
    """Dấu vân tay ``cfg`` của MỘT cụm TRIGGER hoặc MODULE: 16 ký tự hex đầu của SHA-256 trên các dòng ``trường=giá trị`` đã sắp xếp của cụm (kể cả ``rev``, bỏ trường bắt đầu bằng ``_``), cộng cụm ``GLOBAL:WARMUP``
    (``<chỉ báo>_factor`` / ``_extra``) và ``snapshot_bars``. Mã tính toán KHÔNG nằm trong đó: sửa mã thì tăng ``rev`` (danh sách kiểm D3). Đây là hàm DUY NHẤT tính nó: runner (ghi), publisher, chart, stats, audit (lọc) và việc dọn đều nhận kết quả từ ``Plan.cfgs``."""
    lines = [f"{key}={_scalar_text(value)}" for key, value in fields.items() if not str(key).startswith("_")]
    lines += [f"warmup.{name}_{part}={rule[part]}" for name, rule in warmup_rules.items() for part in ("factor", "extra")]
    lines.append(f"snapshot_bars={int(snapshot_bars)}")
    return hashlib.sha256("\n".join(sorted(lines)).encode("utf-8")).hexdigest()[:16]


def _flag(block: dict[str, Any], key: str, label: str) -> bool:
    value = require(block, key, f"{label}.{key}")
    if not isinstance(value, bool):
        raise TypeError(f"de_config.yaml: '{label}.{key}' must be true or false")
    return value


def _split_id(raw: object, label: str, symbols: tuple[str, ...], timeframes: tuple[str, ...]) -> tuple[str, str, str]:
    """Id của cụm TRIGGER, MODULE hoặc DEPLOY là ``<TOKEN>_<SYMBOL>_<KHUNG>`` (symbol và khung không có gạch dưới): trả ``(token, symbol, khung)``; symbol phải do nguồn nến nuôi và khung nằm ở ``timeframes``."""
    cluster_id = str(raw)
    if not _CLUSTER_ID.fullmatch(cluster_id):
        raise ValueError(f"de_config.yaml: cluster id '{label}' must look like <NAME>_<SYMBOL>_<TIMEFRAME> in capital letters and digits")
    token, symbol, frame = cluster_id.rsplit("_", 2)
    if symbol not in symbols:
        raise ValueError(f"de_config.yaml: cluster id '{label}': symbol {symbol} is not fed by redis.candles (GLOBAL:CANDLES.symbols: {', '.join(symbols)})")
    if frame not in timeframes:
        raise ValueError(f"de_config.yaml: cluster id '{label}': time frame {frame} is not in GLOBAL:CANDLES.timeframes ({', '.join(timeframes)})")
    return token, symbol, frame


def _source(block: dict[str, Any], servers: dict[str, dict[str, Any]]) -> Source:
    """Nguồn nến DUY NHẤT (cụm ``GLOBAL:CANDLES``): ``server`` (tên ở ``redis.servers``), ``db``, ``key_prefix`` và ``symbols`` (symbol nguồn nuôi)."""
    return Source(
        _endpoint(servers, block["server"], "GLOBAL:CANDLES.server"), _int(block, "db", "GLOBAL:CANDLES", 0), str(block["key_prefix"]), _names(block["symbols"], "GLOBAL:CANDLES.symbols"),
    )


def _warmup(block: Any, snapshot_bars: int, source_max_bars: int) -> Warmup:
    """Cụm ``GLOBAL:WARMUP``: với MỖI chỉ báo ở ``indicator.WARMUP_NAMES`` hai trường ``<tên>_factor`` và ``<tên>_extra`` (số nguyên >= 0); thiếu hay thừa trường là lỗi (gõ sai tên không bị bỏ qua)."""
    names = [f"{name}_{part}" for name in WARMUP_NAMES for part in ("factor", "extra")]
    block = _fields(block, "GLOBAL:WARMUP", names)
    rules = {name: {"factor": _int(block, f"{name}_factor", "GLOBAL:WARMUP", 0), "extra": _int(block, f"{name}_extra", "GLOBAL:WARMUP", 0)} for name in WARMUP_NAMES}
    return Warmup(rules, snapshot_bars, source_max_bars)


def _output(block: Any, servers: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Cụm ``GLOBAL:OUTPUT``: Redis đầu ra và MỘT db cho mọi đầu ra. ``key_trend`` / ``key_raw`` / ``key_final`` là tên (tiền tố) ba loại key (yếu tố trend, tín hiệu thô, tín hiệu cuối cho OE); ``side_BUY`` và ``side_SELL`` là hai số
    nguyên dương khác nhau (``tradeSide`` của tín hiệu cuối); ``order_types`` chọn trong ``util.SUPPORTED_ORDER_TYPES``; ``default_price_decimals`` là số lẻ của symbol không khai ``price_decimals_<SYMBOL>`` ở ``GLOBAL:LIVE``."""
    label = "GLOBAL:OUTPUT"
    cfg = _fields(block, label, ("server", "db", "key_trend", "key_raw", "key_final", "side_BUY", "side_SELL", "order_types", "default_price_decimals", "retention_seconds", "retention_max_entries"))
    roles = {"key_trend": "trend_result", "key_raw": "strategy_signal", "key_final": "final_signal"}
    names = {role: str(cfg[role]).strip() for role in roles}
    for role, name in names.items():
        if not name or not re.fullmatch(r"[A-Za-z0-9]+(_[A-Za-z0-9]+)*", name):
            raise ValueError(f"de_config.yaml: '{label}.{role}' must be letters, digits and single underscores (e.g. SIGNAL_NAME), got '{cfg[role]}'")
    for first, second in ((a, b) for a in roles for b in roles if a != b):
        if names[first] == names[second] or names[second].startswith(f"{names[first]}_"):
            raise ValueError(
                f"de_config.yaml: '{label}.{first}' ({names[first]}) and '{label}.{second}' ({names[second]}) must differ and neither may be the other followed by '_...' "
                "(they name different keys in the same db and a pattern for one would match the other)"
            )
    side_codes: dict[str, int] = {}
    for side in SIDES:
        code = cfg[f"side_{side}"]
        if isinstance(code, bool) or not isinstance(code, int) or code <= 0:
            raise ValueError(f"de_config.yaml: '{label}.side_{side}' must be a positive integer, got {code!r}")
        side_codes[side] = code
    if len(set(side_codes.values())) != len(side_codes):
        raise ValueError(f"de_config.yaml: '{label}.side_BUY' and 'side_SELL' must be different numbers")
    types_cfg = cfg["order_types"]
    if not isinstance(types_cfg, list) or not types_cfg or not all(isinstance(item, str) for item in types_cfg):
        raise TypeError(f"de_config.yaml: '{label}.order_types' must be a list of order types (at least one)")
    order_types = tuple(item.strip().upper() for item in types_cfg)
    unsupported = [item for item in order_types if item not in SUPPORTED_ORDER_TYPES]
    if unsupported or len(set(order_types)) != len(order_types):
        raise ValueError(f"de_config.yaml: '{label}.order_types' may list each of {', '.join(SUPPORTED_ORDER_TYPES)} once; got {', '.join(order_types)}")
    default_decimals = cfg["default_price_decimals"]
    if isinstance(default_decimals, bool) or not isinstance(default_decimals, int) or not 0 <= default_decimals <= 8:
        raise ValueError(f"de_config.yaml: '{label}.default_price_decimals' must be an integer between 0 and 8, got {default_decimals!r}")
    retention = _int(cfg, "retention_seconds", label, 1)
    if retention > _MAX_SIGNAL_TTL_SECONDS:
        raise ValueError(f"{label}.retention_seconds ({retention}) exceeds the 7-day maximum a signal may live ({_MAX_SIGNAL_TTL_SECONDS} seconds)")
    return {
        **_endpoint(servers, cfg["server"], f"{label}.server"),
        "db": _int(cfg, "db", label, 0),
        "strategy_prefix": names["key_raw"],
        "trend_prefix": names["key_trend"],
        "signal_prefix": names["key_final"],
        "side_codes": side_codes,
        "order_types": order_types,
        "default_price_decimals": default_decimals,
        "retention_seconds": retention,
        "retention_max_entries": _int(cfg, "retention_max_entries", label, 1),
    }


def _price_decimals(block: dict[str, Any], operating: tuple[str, ...]) -> dict[str, int]:
    """Các trường ``price_decimals_<SYMBOL>`` của ``GLOBAL:LIVE``: số lẻ làm tròn entry/atr của tín hiệu (forex cần 5 hoặc 3; symbol không khai dùng ``default_price_decimals``). Symbol không thuộc DE hoặc số lẻ ngoài 0..8 thì ValueError."""
    decimals: dict[str, int] = {}
    for key, digits in block.items():
        if not str(key).startswith("price_decimals_"):
            continue
        symbol = str(key).removeprefix("price_decimals_").upper()
        if symbol not in operating:
            raise ValueError(f"de_config.yaml: 'GLOBAL:LIVE.{key}' is not an operating symbol")
        if isinstance(digits, bool) or not isinstance(digits, int) or not 0 <= digits <= 8:
            raise ValueError(f"de_config.yaml: 'GLOBAL:LIVE.{key}' must be an integer between 0 and 8")
        decimals[symbol] = digits
    return decimals


def _trading_hours(block: Any, servers: dict[str, dict[str, Any]]) -> TradingHours:
    """Cụm ``GLOBAL:TRADING_HOURS`` (bắt buộc, đủ bảy trường, Pha 3 sẽ thay): ``server``, ``db``, ``key_prefix`` của nơi OE ghi lịch; ``open_margin_seconds``, ``close_margin_seconds`` (>= 0), ``max_age_seconds`` (>= 1) và ``enforce`` (true/false)."""
    label = "GLOBAL:TRADING_HOURS"
    cfg = _fields(block, label, ("server", "db", "key_prefix", "open_margin_seconds", "close_margin_seconds", "max_age_seconds", "enforce"))
    prefix = str(cfg["key_prefix"]).strip()
    if not prefix:
        raise ValueError(f"de_config.yaml: '{label}.key_prefix' must be configured")
    rule = Rule(
        open_margin=timedelta(seconds=_int(cfg, "open_margin_seconds", label, 0)), close_margin=timedelta(seconds=_int(cfg, "close_margin_seconds", label, 0)),
        max_age=timedelta(seconds=_int(cfg, "max_age_seconds", label, 1)), enforce=_flag(cfg, "enforce", label),
    )
    return TradingHours({**_endpoint(servers, cfg["server"], f"{label}.server"), "db": _int(cfg, "db", label, 0), "key_prefix": prefix}, rule)


@dataclass(frozen=True)
class _TriggerCluster:
    name: str
    detect: Callable[..., pd.DataFrame]
    params: dict[str, Any]
    warmup_bars: int
    symbol: str
    frame: str
    cfg: str


@dataclass(frozen=True)
class _ModuleCluster:
    name: str
    factor: TrendFactor
    symbol: str
    frame: str
    cfg: str


def _triggers(raw: Any, symbols: tuple[str, ...], timeframes: tuple[str, ...], warmup: Warmup) -> dict[str, _TriggerCluster]:
    """Các cụm ``TRIGGER:<TOKEN>_<SYMBOL>_<KHUNG>``: ``type`` là tên chiến lược (chữ thường, số, gạch dưới; ``<TOKEN>`` của id là tên đó bỏ gạch dưới và viết hoa), ``file`` là file chiến lược trong de_module/ có hàm
    ``detect``, ``rev`` (số >= 1: tăng nó khi mã tính toán đổi để kết quả cũ bị tính lại) và MỌI trường còn lại là tham số của ``detect`` cho cặp này. Tham số được kiểm theo chữ ký hàm và bằng một lần chạy thử trên nến giả."""
    if not isinstance(raw, dict) or not raw:
        raise TypeError("de_config.yaml: 'triggers' must map cluster id -> cluster (at least one)")
    found: dict[str, _TriggerCluster] = {}
    for raw_id, block in raw.items():
        label = f"TRIGGER:{raw_id}"
        token, symbol, frame = _split_id(raw_id, label, symbols, timeframes)
        cfg = _fields(block, label, ("type", "file", "rev"), prefixes=("",))
        name = _name(cfg["type"], label)
        if module_token(name) != token:
            raise ValueError(f"de_config.yaml: '{label}.type' is '{name}', whose id token is {module_token(name)}, not {token}")
        _int(cfg, "rev", label, 1)
        file = str(cfg["file"]).strip()
        if not re.fullmatch(r"[a-z0-9_]+", file):
            raise ValueError(f"de_config.yaml: '{label}.file' must be a file name in de_module/ (lowercase letters, digits, underscores)")
        try:
            module = importlib.import_module(f"{STRATEGY_PACKAGE}.{file}")
        except ModuleNotFoundError as exc:
            raise ValueError(f"de_config.yaml: '{label}.file' names '{file}', but there is no de_module/{file}.py") from exc
        detect_function = getattr(module, "detect", None)
        if detect_function is None:
            raise ValueError(f"de_config.yaml: de_module/{file}.py has no function detect (named by '{label}.file')")
        params = _bind_params(detect_function, {key: value for key, value in cfg.items() if key not in ("type", "file", "rev") and not str(key).startswith("_")}, label)
        found[str(raw_id)] = _TriggerCluster(name, detect_function, params, _module_warmup(detect_function, label, warmup, params), symbol, frame, fingerprint(cfg, warmup.rules, warmup.snapshot_bars))
    return found


def _modules(raw: Any, symbols: tuple[str, ...], timeframes: tuple[str, ...], warmup: Warmup) -> dict[str, _ModuleCluster]:
    """Các cụm ``MODULE:<TOKEN>_<SYMBOL>_<KHUNG>``: ``name`` là tên yếu tố trend, ``type`` chọn hàm ``bias_<type>`` của de_module/trend.py, ``rev`` (như ở TRIGGER) và MỌI trường còn lại là tham số của hàm đó cho cặp này."""
    if not isinstance(raw, dict) or not raw:
        raise TypeError("de_config.yaml: 'modules' must map cluster id -> cluster (at least one)")
    found: dict[str, _ModuleCluster] = {}
    for raw_id, block in raw.items():
        label = f"MODULE:{raw_id}"
        token, symbol, frame = _split_id(raw_id, label, symbols, timeframes)
        cfg = _fields(block, label, ("name", "type", "rev"), prefixes=("",))
        name = _name(cfg["name"], label)
        if module_token(name) != token:
            raise ValueError(f"de_config.yaml: '{label}.name' is '{name}', whose id token is {module_token(name)}, not {token}")
        _int(cfg, "rev", label, 1)
        kind = str(cfg["type"]).strip().lower()
        function = getattr(trend_module, f"{BIAS_PREFIX}{kind}", None)
        if function is None:
            raise ValueError(f"de_config.yaml: '{label}.type' names '{kind}', but de_module/trend.py has no function {BIAS_PREFIX}{kind}")
        params = _bind_params(function, {key: value for key, value in cfg.items() if key not in ("name", "type", "rev") and not str(key).startswith("_")}, label)
        found[str(raw_id)] = _ModuleCluster(name, TrendFactor(function, params, _module_warmup(function, label, warmup, params)), symbol, frame, fingerprint(cfg, warmup.rules, warmup.snapshot_bars))
    return found


def _deploy(
    cluster_id: str, block: dict[str, Any], trigger: _TriggerCluster, modules: dict[str, _ModuleCluster], timeframes: tuple[str, ...], warmup: Warmup, order_types: tuple[str, ...],
) -> Profile:
    """Kiểm và dựng MỘT lần triển khai (cụm ``DEPLOY``): atr, số nến dời, hiệu lực, hạn chờ nến trend, loại lệnh và các module trend tham chiếu (``trends``: danh sách ``MODULE:<id>``, mỗi yếu tố một khung, cùng symbol với deploy)."""
    label = f"DEPLOY:{cluster_id}"
    length = timeframe_duration(trigger.frame)
    shift = _int(block, "max_shift_bars", label, 0)
    if shift >= warmup.snapshot_bars:
        raise ValueError(f"de_config.yaml: '{label}.max_shift_bars' ({shift}) must be smaller than GLOBAL:CANDLES.snapshot_bars ({warmup.snapshot_bars})")
    atr_period = _int(block, "atr_period", label, 1)
    with measure_warmup(warmup.need) as atr_measured:  # ATR gắn vào tín hiệu cuối: publisher tính nó trên nến khung trigger
        atr(_sample_candles(), atr_period)
    atr_bars = warmup.check(f"{label}.atr_period", atr_measured.bars)
    order_type = str(require(block, "order_type", f"{label}.order_type")).strip().upper()
    if order_type not in order_types:
        raise ValueError(f"de_config.yaml: '{label}.order_type' must be one of GLOBAL:OUTPUT.order_types ({', '.join(order_types)}), got '{order_type}'")
    references = require(block, "trends", f"{label}.trends")
    if not isinstance(references, list) or not references or not all(isinstance(item, str) for item in references):
        raise TypeError(f"de_config.yaml: '{label}.trends' must be a list of MODULE:<id> references (at least one)")
    refs: list[tuple[str, str]] = []
    for reference in references:
        prefix, _, module_id = reference.partition(":")
        if prefix != "MODULE" or module_id not in modules:
            raise ValueError(f"de_config.yaml: '{label}.trends' references '{reference}', which is not a declared MODULE cluster (declared: {', '.join(modules)})")
        module = modules[module_id]
        if module.symbol != trigger.symbol:
            raise ValueError(f"de_config.yaml: '{label}.trends' references '{reference}' of symbol {module.symbol}, but the deploy runs {trigger.symbol}")
        if module.frame not in timeframes:  # đã qua _split_id; giữ để chắc chắn
            raise ValueError(f"de_config.yaml: '{label}.trends' references '{reference}' with time frame {module.frame}, which is not in GLOBAL:CANDLES.timeframes")
        if module.name in [name for name, _ in refs]:
            raise ValueError(f"de_config.yaml: '{label}.trends' references the trend '{module.name}' twice (a deploy uses one time frame per trend)")
        refs.append((module.name, module.frame))
    register(f"{trigger.name}.{cluster_id.lower()}", ("-",), trigger.frame, length, [TrendRef(name, frame, timeframe_duration(frame)) for name, frame in refs])  # luật khung: yếu tố >= khung trigger
    validity = _validity_seconds(block, label, length)
    trend_wait = _int(block, "trend_wait_seconds", label, 1)
    if trend_wait >= validity:
        raise ValueError(f"de_config.yaml: '{label}.trend_wait_seconds' ({trend_wait}) must be shorter than the signal validity ({validity} s): a wait that long never ends before the signal expires")
    return Profile(cluster_id.lower(), trigger.frame, (trigger.symbol,), atr_period, shift, validity, trend_wait, order_type, tuple(refs), atr_bars, trigger.params, trigger.warmup_bars)


def parse_plan(config: dict[str, Any], servers: dict[str, dict[str, Any]]) -> Plan:
    """Đọc và kiểm TOÀN BỘ config (phần được nạp lên Redis: mọi thứ trừ ``redis``) cùng địa chỉ các Redis. Sai thì KeyError/TypeError/ValueError nêu đúng cụm và trường."""
    known = {"global", "triggers", "modules", "deploys"}
    unknown = sorted(str(key) for key in config if key not in known)
    if unknown:
        raise ValueError(f"de_config.yaml: unknown top-level sections: {', '.join(unknown)} (known: {', '.join(sorted(known))}, and redis for the servers and the store)")
    glob = require(config, "global", "global")
    if not isinstance(glob, dict):
        raise TypeError("de_config.yaml: 'global' must map cluster name -> cluster")
    extra = sorted(str(key) for key in glob if key not in ("candles", "output", "warmup", "live", "trading_hours"))
    if extra:
        raise ValueError(f"de_config.yaml: 'global' has unknown clusters: {', '.join(extra)} (known: candles, output, warmup, live, trading_hours)")
    candles = _fields(
        require(glob, "candles", "global.candles"), "GLOBAL:CANDLES", ("server", "db", "key_prefix", "symbols", "timeframes", "snapshot_bars", "process_on_startup"), ("source_max_bars",)
    )
    timeframes = _names(candles["timeframes"], "GLOBAL:CANDLES.timeframes")
    for timeframe in timeframes:
        timeframe_duration(timeframe)
    snapshot_bars = _int(candles, "snapshot_bars", "GLOBAL:CANDLES", 1)
    source_max_bars = int(candles.get("source_max_bars", _SOURCE_MAX_BARS))
    if snapshot_bars > source_max_bars:
        raise ValueError(f"GLOBAL:CANDLES.snapshot_bars ({snapshot_bars}) exceeds the candles a source keeps ({source_max_bars})")
    warmup = _warmup(require(glob, "warmup", "global.warmup"), snapshot_bars, source_max_bars)
    on_startup = _flag(candles, "process_on_startup", "GLOBAL:CANDLES")
    source = _source(candles, servers)
    operating = source.symbols
    output = _output(require(glob, "output", "global.output"), servers)
    live = _fields(require(glob, "live", "global.live"), "GLOBAL:LIVE", ("log_level",), tuple(_REDIS_DEFAULTS), ("price_decimals_",))
    log_level = str(live["log_level"]).upper()
    if log_level not in logging.getLevelNamesMapping():
        raise ValueError(f"de_config.yaml: 'GLOBAL:LIVE.log_level' is not a logging level: {log_level}")
    top = {**_REDIS_DEFAULTS, **{key: live[key] for key in _REDIS_DEFAULTS if key in live}}

    triggers = _triggers(require(config, "triggers", "triggers"), operating, timeframes, warmup)
    modules = _modules(require(config, "modules", "modules"), operating, timeframes, warmup)
    deploys = require(config, "deploys", "deploys")
    if not isinstance(deploys, dict) or not deploys:
        raise TypeError("de_config.yaml: 'deploys' must map cluster id -> cluster (at least one)")
    for cluster_id in deploys:
        _split_id(cluster_id, f"DEPLOY:{cluster_id}", operating, timeframes)
    for cluster_id in triggers:
        if cluster_id not in deploys:
            raise ValueError(f"de_config.yaml: cluster 'TRIGGER:{cluster_id}' has no DEPLOY:{cluster_id}")
    profiles: dict[str, list[Profile]] = {}
    used_modules: set[str] = set()

    def position(cluster_id: str) -> tuple[pd.Timedelta, int, str]:
        """Thứ tự cố định của một cụm, KHÔNG phụ thuộc thứ tự khoá trong tài liệu (HASH Redis và JSON sắp khoá không giữ thứ tự): theo thứ tự symbol của GLOBAL:CANDLES.symbols, rồi id; chiến lược sắp theo tên."""
        _, symbol, frame = _split_id(cluster_id, f"DEPLOY:{cluster_id}", operating, timeframes)
        return timeframe_duration(frame), operating.index(symbol), cluster_id

    for cluster_id in sorted(deploys, key=position):
        raw_block = deploys[cluster_id]
        label = f"DEPLOY:{cluster_id}"
        block = _fields(raw_block, label, ("enabled", "trigger", "trends", "order_type", "atr_period", "max_shift_bars", "trend_wait_seconds"), ("validity_seconds", "validity_bars"))
        if cluster_id not in triggers:
            raise ValueError(f"de_config.yaml: cluster '{label}' has no TRIGGER:{cluster_id}")
        if block["trigger"] != f"TRIGGER:{cluster_id}":
            raise ValueError(f"de_config.yaml: '{label}.trigger' must be TRIGGER:{cluster_id} (a deploy runs the trigger of its own id), got '{block['trigger']}'")
        profile = _deploy(cluster_id, block, triggers[cluster_id], modules, timeframes, warmup, output["order_types"])
        used_modules.update(str(item).partition(":")[2] for item in block["trends"])
        if _flag(block, "enabled", label):
            profiles.setdefault(triggers[cluster_id].name, []).append(profile)
    unused = [cluster_id for cluster_id in modules if cluster_id not in used_modules]
    if unused:
        raise ValueError(f"de_config.yaml: MODULE clusters declared but referenced by no DEPLOY: {', '.join(unused)}")
    strategies: dict[str, Strategy] = {}
    for cluster_id in sorted(triggers, key=position):
        trigger = triggers[cluster_id]
        if trigger.name in profiles and trigger.name not in strategies:
            strategies[trigger.name] = Strategy(trigger.detect, tuple(profiles[trigger.name]))
    strategies = {name: strategies[name] for name in sorted(strategies)}
    tokens: dict[str, str] = {}
    for name in (*strategies, *(module.name for module in modules.values())):
        if module_token(name) in tokens and tokens[module_token(name)] != name:
            raise ValueError(f"de_config.yaml: '{name}' and '{tokens[module_token(name)]}' give the same result name {module_token(name)}: strategy and trend names must stay different")
        tokens[module_token(name)] = name
    for strategy_name in strategies:
        if strategy_name in {module.name for module in modules.values()}:
            raise ValueError(f"de_config.yaml: '{strategy_name}' is both a strategy (TRIGGER) and a trend (MODULE) name")
    wanted = {(name, profile.symbols[0], frame) for each in strategies.values() for profile in each.profiles for name, frame in profile.trends}
    running = {(module.name, module.symbol, module.frame): module.factor for module in sorted(modules.values(), key=lambda each: (each.name, timeframe_duration(each.frame), operating.index(each.symbol))) if (module.name, module.symbol, module.frame) in wanted}
    cfgs = {Pair(item.symbol, item.frame, module_token(item.name)): item.cfg for item in modules.values() if (item.name, item.symbol, item.frame) in wanted}
    for cluster_id, trigger in triggers.items():
        if any(cluster_id == profile.name.upper() for each in strategies.values() for profile in each.profiles) and trigger.name in strategies:
            cfgs[Pair(trigger.symbol, trigger.frame, module_token(trigger.name))] = trigger.cfg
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
        modules=running,
        price_decimals=_price_decimals(live, operating),
        trading_hours=_trading_hours(require(glob, "trading_hours", "global.trading_hours"), servers),
        cfgs=cfgs,
    )


# -- việc của từng tiến trình ---------------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModuleJob:
    """Việc của một tiến trình runner: chạy MỘT chiến lược hoặc MỘT yếu tố trend (``kind`` là strategy hoặc trend, ``function`` là hàm đã đăng ký) trên nến của MỘT nguồn. ``source`` là tham số ``DataEngine`` (nến), ``sink`` là tham số ``ModuleWriter``, ``store`` là nơi cất config (để nghe phiên bản mới)."""

    module: str
    kind: str
    function: Callable[..., Any]
    pairs: tuple[Pair, ...]
    params: dict[Pair, dict[str, Any]]  # tham số của hàm cho từng cặp (cụm TRIGGER hoặc MODULE của cặp đó)
    warmups: dict[Pair, int]  # số nến warm-up của từng cặp
    snapshot_bars: int  # cửa sổ ghi (nến sau warm-up) của mỗi cặp
    lengths: dict[str, pd.Timedelta]
    retention: dict[str, int]
    warmup_bars: int
    process_on_startup: bool
    reconnect_delay_seconds: float
    source: dict[str, Any]
    sink: dict[str, Any]
    store: dict[str, Any]
    cfgs: dict[Pair, str]  # dấu vân tay cfg của từng cặp (Plan.cfgs): runner ghi nó vào hàng và dọn hàng khác nó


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
        kind, function = "strategy", plan.strategies[module].detect
        found = {Pair(symbol, profile.trigger): (profile.params, profile.warmup_bars) for profile in plan.strategies[module].profiles for symbol in profile.symbols}
    elif module in plan.trend_names():
        kind = "trend"
        found = {Pair(symbol, frame): (factor.params, factor.warmup_bars) for (name, symbol, frame), factor in plan.modules.items() if name == module}
        function = next(factor.function for (name, _, _), factor in plan.modules.items() if name == module)
    else:
        raise ValueError(f"module '{module}' is not a registered strategy or trend (registered: {', '.join([*plan.strategies, *plan.trend_names()])})")
    warmup_bars = max(warmup for _, warmup in found.values())
    source = plan.source
    pairs = tuple(found)  # config đã buộc mọi symbol thuộc nguồn và mọi yếu tố có lần triển khai dùng
    lengths = {pair.timeframe: timeframe_duration(pair.timeframe) for pair in pairs}
    output = plan.output
    return ModuleJob(
        module=module,
        kind=kind,
        function=function,
        pairs=pairs,
        params={pair: values[0] for pair, values in found.items()},
        warmups={pair: values[1] for pair, values in found.items()},
        snapshot_bars=plan.snapshot_bars,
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
        cfgs={pair: plan.cfgs[Pair(pair.symbol, pair.timeframe, module_token(module))] for pair in pairs},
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
            "key_prefix": output["strategy_prefix"], "snapshot_bars": plan.snapshot_bars, "modules": True, "cfg": {pair: plan.cfgs[pair] for pair in routes if pair.module in strategy_tokens}, **plan.timeouts,
        },
        strategy_pairs=tuple(sorted({pair for pair in routes if pair.module in strategy_tokens})),
        trend_source={
            **{key: output[key] for key in ("host", "port", "password", "db")},
            "key_prefix": output["trend_prefix"], "snapshot_bars": plan.snapshot_bars, "modules": True, "cfg": {pair: plan.cfgs[pair] for pair in routes if pair.module in trend_tokens}, **plan.timeouts,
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
    warmup, params = job.warmups[pair], job.params[pair]
    frame = frame.tail(job.snapshot_bars + warmup).reset_index(drop=True)  # cửa sổ của chính cặp này (nguồn đọc theo warm-up lớn nhất của runner)
    if len(frame) <= warmup:
        LOGGER.warning("event=warmup_incomplete module=%s symbol=%s timeframe=%s candles=%d warmup_bars=%d", job.module, pair.symbol, pair.timeframe, len(frame), warmup)
        return 0
    if job.kind == "strategy":
        computed = job.function(frame, **params)
        build = signal_rows
    else:
        computed = frame.assign(trend_bias=job.function(frame, **params))
        build = bias_rows
    window = computed.iloc[warmup:]
    return writer.write(
        module=job.module,
        symbol=pair.symbol,
        timeframe=pair.timeframe,
        rows=build(window, job.lengths[pair.timeframe]),
        retention_seconds=job.retention[pair.timeframe],
        keep_from=window["bartime"].iloc[0].strftime(STAMP_FORMAT),
        cfg=job.cfgs[pair],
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


def cluster_ids(registration: Registration) -> tuple[str, ...]:
    """Id các cụm mà một ô quyết định phụ thuộc: cụm TRIGGER/DEPLOY của chiến lược (cùng một id) và cụm MODULE của từng yếu tố tham chiếu, dạng ``<TOKEN>_<SYMBOL>_<KHUNG>`` (cùng khoá với CHANGED)."""
    ids = [f"{module_token(registration.strategy)}_{registration.symbol}_{registration.trigger_tf}"]
    ids += [f"{module_token(ref.name)}_{registration.symbol}_{ref.timeframe}" for ref in registration.refs]
    return tuple(ids)


def changed_since(registration: Registration, changed_at: Mapping[str, pd.Timestamp] | None) -> pd.Timestamp | None:
    """Mốc ``_changed_at`` MUỘN NHẤT trong các cụm mà ô phụ thuộc (None nếu chưa cụm nào có mốc). Quy tắc D1(a): chỉ phát tín hiệu của nến ĐÓNG tại hoặc sau mốc này."""
    if not changed_at:
        return None
    stamps = [as_utc(changed_at[cluster]) for cluster in cluster_ids(registration) if cluster in changed_at]
    return max(stamps) if stamps else None


def process_decision(
    job: DecisionJob, strategy_engine: Any, trend_engine: Any, candle_engine: Any, writer: Any, registration: Registration, now: pd.Timestamp, waits: TrendWaits, *, hours: HourGate | None = None,
    changed_at: Mapping[str, pd.Timestamp] | None = None,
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
    since = changed_since(registration, changed_at)
    for row in decision.fires:
        if since is not None and signal_window(registration.trigger_length, pd.Timestamp(row["bartime"]), profile.validity_seconds)[0] < since:
            LOGGER.info("event=signal_skipped reason=before_change strategy=%s symbol=%s timeframe=%s bartime=%s changed_at=%s", registration.strategy, registration.symbol, registration.trigger_tf, pd.Timestamp(row["bartime"]).strftime(STAMP_FORMAT), since.strftime(STAMP_FORMAT))
            continue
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
    for pair in job.pairs:  # hàng của cfg khác phải đi TRƯỚC khi ghi: ``write`` bỏ qua mốc đã có HASH, nên hàng cũ cùng mốc sẽ chặn hàng mới
        writer.purge_stale(module=job.module, symbol=pair.symbol, timeframe=pair.timeframe, cfg=job.cfgs[pair])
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
