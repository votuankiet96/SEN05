"""THÔNG SỐ — đọc oe_config.yaml, thay biến môi trường, kiểm tra, trả về 1 Config dùng chung toàn hệ thống.
Không làm: điều phối luồng chạy (khởi động, vòng chính, nối lại, chế độ chạy tay, báo cáo định kỳ: `main.py`), tự quyết định giao dịch, ghép tên kênh của DE (việc của `engine/de_signal.channel_name`).

Cấu trúc v2 (2026-10-22) — CÙNG cấu trúc BacktestBot (BO20): mỗi account chạy NHIỀU kênh = (chiến lược × symbol × khung) trên 1 tài khoản sàn (cTrader hoặc MT5).
  * `channels`: danh sách kênh. Mỗi kênh có tối đa 1 NHÓM lệnh mở cùng lúc; kênh của chiến lược/khung khác nhau hoàn toàn độc lập.
  * `risk.total_percent` (T) = tổng rủi ro mỗi nhóm của mọi kênh nếu cùng mở và cùng chạm SL. Chia đều ⌊T/N⌋ (làm tròn xuống `risk_decimals` chữ số), hoặc
    khai `risk_percent` riêng từng kênh (tổng <= T). Mỗi nhóm chia đều cho các chân (1 chân = risk của kênh / số chân).
  * `protection`: kSL và kTP từng chân DÙNG CHUNG cho cả account — chính là KslLevel / KtpLevel / Leg2Ktp / Leg3Ktp / LegCount của BacktestBot, nên chỉ nhận
    các bậc Fibonacci cBot có. Không còn bảng ksl_ktp.csv.
  * mỗi kênh khai `broker_symbol` (tên mã trên broker): không còn bảng `symbols:` top-level.
  * `strategies` (top-level): các chiến lược OE chạy, dạng `tên: loại lệnh` (STOP | MARKET) — NƠI DUY NHẤT khai tên chiến lược. `main.py` nạp file này, `Config.strategy_specs` đưa cho mọi file khác.
  * `config_source` / `config_redis` (2026-11-20): mặc định "yaml" = khối accounts.<acc> nằm trong file; "redis" = khối của acc nằm ở thẻ OE_CFG_<ACC> trên Redis (dashboard ghi, supervisor chạy lại khi đổi),
    YAML chỉ còn phần chung + bí mật. Không có bản lưu cục bộ: Redis cấu hình không đọc được lúc khởi động thì OE thoát (CONFIGURATION_ERROR). Hàm `load_config` là chỗ DUY NHẤT biết hai nguồn này; mọi nơi khác chỉ thấy một Config.
  * `platform` (top-level, cộng `accounts.<acc>.platform` ghi đè từng khoá): thông số nối sàn — lõi KHÔNG đọc ruột nó, chỉ thay biến môi trường rồi đưa nguyên cho `Gateway.open(**platform)`; khoá nào hợp lệ do nền tảng
    (connector.py của nhánh đang chạy) quyết định. `accounts.<acc>.account_id` = số tài khoản trên sàn (cTrader: ctidTraderAccountId, MT5: số đăng nhập).
"""

import json
import math
import os
import re
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from engine.record.log import safe_error
from engine.redis_connector import ConfigConnection, RedisConnectorError

_ENV_PATTERN = re.compile(r"^\$\{([A-Z0-9_]+)\}$")
_STRATEGY_NAME = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")  # tên chiến lược: chữ thường + số, nối bằng "_" (vd macd_break)


class ConfigurationError(ValueError):
    """Sai cấu hình/điều kiện chạy mà thử lại vô ích (vd account không phải HEDGED). main.run() bắt riêng lớp này:
    KHÔNG nằm trong vòng reconnect (khác ConnectionError) — dừng hẳn, log CRITICAL + báo Discord rồi thoát với mã của `configuration_error_exit_code`."""


def log_dir_for(account: str) -> str:
    """Thư mục log của account — quy ước CHUNG của load_config và main.py: khi oe_config.yaml không nạp được, main.py vẫn phải ghi được lỗi."""
    return f"./logs/{account}/"


DEFAULT_MAX_LOSS_DISCREPANCY_PERCENT = 5.0  # nền tảng đo lỗ bằng nhiều cách độc lập (MT5): lệch nhau quá ngưỡng này (%) thì KHÔNG đặt lệnh (chưa có số liệu thật để nới lỏng nên mặc định thận trọng)
MAX_CONFIG_LEGS = 3  # số chân tối đa cấu hình được = BacktestBot.MaxLegs (backtest không chạy được 4 chân)
ORDER_TYPES = ("STOP", "MARKET")  # loại lệnh DE gửi kèm mỗi tín hiệu (field `orderType`): STOP = lệnh chờ có giá đặt trước; MARKET = khớp ngay, không có giá đặt trước
RISK_BASES = ("balance", "floating_equity")
DEFAULT_RISK_DECIMALS = 4  # cùng mặc định `backtest.portfolio.risk_decimals` của BO20
MAX_RISK_DECIMALS = 8
CHANNEL_KEYS = ("strategy", "symbol", "timeframe", "source", "broker_symbol", "risk_percent")  # khoá được phép của 1 kênh trong accounts.<acc>.channels: khoá khác (thường là gõ sai, vd `sorce`) bị từ chối thay vì lặng lẽ bỏ qua
RISK_KEYS = ("total_percent", "risk_basis", "risk_decimals", "max_concurrent_trades", "max_loss_discrepancy_percent")  # khoá được phép của accounts.<acc>.risk
PROTECTION_KEYS = ("ksl", "legs_ktp")  # khoá được phép của accounts.<acc>.protection
# Khoá được phép của các mục còn lại: khoá lạ (gõ sai, hay của bố cục cũ) bị từ chối nêu tên khoá, không bỏ qua lặng lẽ.
TOP_LEVEL_KEYS = ("platform", "de_redis", "state_redis", "discord", "strategies", "accounts", "config_redis", "config_source")
ACCOUNT_KEYS = ("account_id", "discord_thread_id", "tag", "platform", "state_backend", "risk", "protection", "channels", "config_source")  # state_backend: chỉ còn giá trị "redis" (thẻ trên Redis và form dashboard vẫn mang khoá này)
STATE_REDIS_KEYS = ("host", "port", "password", "db", "scan_depth", "socket_timeout_seconds", "health_check_interval_seconds", "ping_interval_seconds")
# Nguồn cấu hình của account (config_source, top-level làm mặc định chung, accounts.<acc>.config_source ghi đè): "yaml" = khối accounts.<acc> trong file (mặc định, cách cũ);
# "redis" = khối acc nằm ở thẻ OE_CFG_<ACC> trên Redis (config_redis:), YAML chỉ còn phần chung + BÍ MẬT (platform.password...) và có thể không có khối của acc.
CONFIG_SOURCES = ("yaml", "redis")
CONFIG_REDIS_KEYS = ("host", "port", "password", "db", "username")
CONFIG_KEY_PREFIX = "OE_CFG_"
CONFIG_SUFFIX_ENV = "OE_CFG_SUFFIX"  # chỉ dashboard đặt (vd ":STAGED") để kiểm một bản chờ bằng chính bộ nạp này
SECRET_PLATFORM_KEYS = ("password", "client_secret", "api_key", "access_token", "refresh_token", "webhook_url")  # không bao giờ lấy từ Redis: bí mật chỉ nằm ở file
REDIS_KEYS = ("host", "port", "password", "db", "channel_prefix")
DISCORD_KEYS = ("enabled", "webhook_url", "alert_repeat_minutes", "alert_recovery_stable_seconds")
SOURCES = ("raw", "knn", "breakout", "zigzag", "tstat", "cloud")  # nguồn tín hiệu của DE (từ 2026-10-26; tstat có trên Redis DE từ 2026-10-28; cloud có trên db2 của DE, LIST L_DE_CLOUD_..., 2026-11-11): raw = không lọc xu hướng; 5 nguồn còn lại đã qua bộ lọc xu hướng khác nhau

# Bậc kSL / kTP của BacktestBot (enum SlFibLevel / TpFibLevel — luỹ thừa φ^(n/2), KHÔNG làm tròn thành số đẹp). Cấu hình ngoài các bậc này
# không backtest được nên bị từ chối ngay lúc nạp, tránh gõ nhầm (2.62 thay vì 2.618) mà vẫn chạy.
SL_LEVELS = (0.618, 0.786, 1.0, 1.272, 1.618, 2.058, 2.618, 3.330, 4.236, 5.388)
TP_LEVELS = (1.0, 1.272, 1.618, 2.058, 2.618, 3.330, 4.236, 5.388, 6.854, 8.719)


@dataclass(frozen=True)
class Protection:
    """SL = giá vào ∓ ksl × ATR; chân i có TP = giá vào ± legs_ktp[i] × ATR. Số chân = len(legs_ktp)."""
    ksl: float
    legs_ktp: Tuple[float, ...]

    @property
    def leg_count(self) -> int:
        return len(self.legs_ktp)


def strategy_token(name: str) -> str:
    """Token của chiến lược trong TÊN kênh Pub/Sub của DE và tên sổ phiếu: viết liền, hoa, không "_" (macd_break -> MACDBREAK). Quy tắc DUY NHẤT: tên kênh (de_signal) và tên sổ phiếu (state_redis) đều gọi hàm này."""
    return name.upper().replace("_", "")


@dataclass(frozen=True)
class Strategy:
    """Một chiến lược OE chạy, khai ở mục `strategies:` của oe_config.yaml. `name` = field `strategy` của DE = nhãn lệnh gốc gửi lên cTrader; `order_type` = loại lệnh DE gửi kèm (ORDER_TYPES)."""
    name: str
    order_type: str

    @property
    def key_token(self) -> str:
        return strategy_token(self.name)


@dataclass(frozen=True)
class Channel:
    """1 kênh = (chiến lược, symbol DE, khung) + tên broker + rủi ro của NHÓM lệnh của kênh (đã chia sẵn) + nguồn tín hiệu DE mà kênh nghe (khai rõ ở từng kênh)."""
    strategy: str
    symbol: str
    timeframe: str
    broker_symbol: str
    risk_percent: float
    source: str  # SOURCES: kênh nghe tín hiệu raw hay knn / breakout / zigzag / tstat / cloud; mỗi (chiến lược, symbol, khung) chỉ MỘT nguồn trong một account


@dataclass
class RiskConfig:
    total_percent: float  # T khai báo (chế độ chia đều) hoặc tổng đang dùng (chế độ tự nhập không khai T)
    risk_basis: str
    max_concurrent_trades: Optional[int]  # trần số NHÓM mở cùng lúc; None = không giới hạn (như BacktestBot)
    max_loss_discrepancy_percent: float = DEFAULT_MAX_LOSS_DISCREPANCY_PERCENT  # ngưỡng lệch giữa các phép đo lỗ độc lập của nền tảng (xem position_sizing)


@dataclass
class RedisConfig:
    """Redis nơi DE phát tín hiệu: địa chỉ kết nối + phần đầu cố định của tên kênh. Ghép tên kênh đầy đủ (thêm nguồn, chiến lược, symbol, khung) là việc của engine/de_signal.channel_name."""
    host: str
    port: int
    password: str
    db: int
    channel_prefix: str = "L_CHANNEL"  # phần đầu của mọi tên kênh Pub/Sub của DE (vd L_CHANNEL_COMBO_US30_H4)


@dataclass
class StateRedisConfig:
    """Redis (cổng 6380) giữ sổ lệnh của account; máy chủ theo khối `state_redis:` top-level (dùng chung mọi account).
    Tên key cố định theo account: mỗi (chiến lược, symbol, khung) một LIST theo `orders_pattern` (L_OE_<ACC>_{STRATEGY}_{SYMBOL}_{TF}), mỗi tín hiệu
    một thẻ HASH `{tên LIST}:{giờ mở nến}`, thẻ kiểm tra `meta_key` (L_OE_<ACC>_META). Cấu trúc và lý do: engine/state_redis.py."""
    host: str
    port: int
    password: str
    db: int
    orders_pattern: str  # mẫu tên LIST "mục lục" đã thay phần account; còn các chỗ trống {STRATEGY} {SYMBOL} {TF} (và bản chữ thường) — mỗi mục của LIST là giờ mở nến của 1 tín hiệu
    meta_key: str  # HASH "thẻ kiểm tra": schema + account_id của account (chặn cấu hình nhầm tiền tố / Redis bị xoá)
    scan_depth: int = 50  # mỗi lần tra (theo mã của sàn, khởi động, báo cáo) chỉ đọc chừng này mục MỚI NHẤT của mỗi LIST; dữ liệu cũ hơn vẫn ở lại Redis (không xoá gì)
    # Ngắn có chủ ý: mỗi lệnh Redis nằm trên đường đặt lệnh và chặn vòng chính (kể cả heartbeat cTrader). Client này KHÔNG tự retry (xem state_redis.connect).
    socket_timeout_seconds: float = 2.0
    health_check_interval_seconds: float = 15.0
    # Vòng chính hỏi sổ "còn sống không" (PING) mỗi chừng này giây khi không có việc: 6380 chết lúc vắng tín hiệu thì báo Discord SỚM, không đợi tới tín hiệu kế tiếp.
    ping_interval_seconds: float = 30.0

    @property
    def orders_prefix(self) -> str:
        """Phần đầu cố định của tên các LIST sổ lệnh ("L_OE_MC1_") — chỉ để hiển thị trên Discord/log, không phải tên key."""
        return self.orders_pattern.split("{", 1)[0]


@dataclass
class DiscordConfig:
    webhook_url: str  # rỗng nếu `discord.enabled` trong oe_config.yaml là false — engine.record.discord.notify() tự no-op khi rỗng
    thread_id: str  # thread có sẵn trong kênh của webhook — mỗi account 1 thread riêng
    # Báo SỰ CỐ kéo dài (mất kết nối, Redis sổ lệnh hỏng) không bão tin: tin đầu báo ngay, nhắc lại mỗi `alert_repeat_minutes` phút nếu còn hỏng, và 1 tin khi
    # hết lỗi sau khi đã ổn định `alert_recovery_stable_seconds` giây — xem engine/record/alerts.py.
    alert_repeat_minutes: float = 30.0
    alert_recovery_stable_seconds: float = 120.0


@dataclass
class Config:
    account_id: int  # số định danh tài khoản trên sàn (cTrader: ctidTraderAccountId; MT5: số đăng nhập) — khoá sổ lệnh Redis và nhật ký, không bao giờ để trống/0
    platform: Dict[str, Any]  # thông số nối sàn đã gộp (top-level + ghi đè của account) và đã thay biến môi trường: đưa nguyên cho Gateway.open(**platform); lõi không đọc ruột. Chứa bí mật — KHÔNG in
    redis: RedisConfig
    channels: List[Channel]
    risk: RiskConfig
    protection: Protection
    discord: DiscordConfig
    state_redis: StateRedisConfig  # sổ lệnh của account trên Redis 6380 (khối `state_redis:` top-level + tên key suy theo account)
    journal_db_path: str  # sổ nhật ký giao dịch để phân tích (engine/record/journal.py)
    log_dir: str
    account_tag: str  # nhãn ngắn hiển thị Discord (vd "6CH") — rỗng nếu oe_config.yaml không khai báo "tag"
    strategy_specs: Dict[str, Strategy] = field(default_factory=dict)  # mục `strategies:` top-level của oe_config.yaml: tên chiến lược -> Strategy. NƠI DUY NHẤT khai tên chiến lược; mọi file khác lấy từ đây
    config_source: str = "yaml"  # "yaml" | "redis": khối của acc được nạp từ đâu (xem CONFIG_SOURCES)
    config_version: Optional[int] = None  # số phiên bản của thẻ OE_CFG_<ACC> đã nạp (chỉ khi config_source == "redis"; bản lưu cục bộ giữ số của lần nạp thành công trước)

    @property
    def strategies(self) -> Tuple[str, ...]:
        """Các chiến lược account chạy, theo thứ tự xuất hiện đầu tiên trong `channels`."""
        return tuple(dict.fromkeys(channel.strategy for channel in self.channels))

    def channel_for(self, strategy: str, symbol: str, timeframe: str) -> Optional[Channel]:
        """Kênh đã đăng ký của (chiến lược, symbol DE, khung); None nếu account không chạy tổ hợp đó (tra không phân biệt hoa thường)."""
        key = (strategy.lower(), symbol.upper(), timeframe.upper())
        return next((c for c in self.channels if (c.strategy, c.symbol, c.timeframe) == key), None)

    @property
    def timeframes(self) -> Tuple[str, ...]:
        """Các khung của account (không trùng, theo thứ tự xuất hiện): nền tảng kiểm khung có dùng được không (vd định danh MT5 chỉ mang số phút)."""
        return tuple(dict.fromkeys(channel.timeframe for channel in self.channels))

    def symbol_names(self) -> List[str]:
        """Danh sách broker_symbol duy nhất — converter.load() cần đúng tên THẬT trên broker."""
        return list(dict.fromkeys(channel.broker_symbol for channel in self.channels))

    def broker_to_symbol_map(self) -> dict:
        """{tên broker: tên DE}. Tên DE chỉ để HIỂN THỊ cho người vận hành (Discord, log); mọi tra cứu và lệnh thật dùng tên broker."""
        return {channel.broker_symbol: channel.symbol for channel in self.channels}

    def display_name(self, broker_symbol: str) -> str:
        """Tên hiển thị của mã (tên DE, vd "US30") để các chặng đưa vào tin Discord; mã không có trong kênh nào thì giữ nguyên tên broker."""
        return self.broker_to_symbol_map().get(broker_symbol, broker_symbol)


def _substitute_env(value: str) -> str:
    """Giá trị `${TÊN}` (TÊN gồm chữ HOA, số, "_") -> lấy từ biến môi trường TÊN, thiếu thì báo lỗi; chuỗi khác giữ nguyên. Giá trị không phải chuỗi (vd `password: 12345` không dấu nháy,
    hoặc để trống) bị từ chối và chỉ nêu kiểu — KHÔNG in giá trị, vì các khối gọi hàm này chứa mật khẩu."""
    if not isinstance(value, str):
        kind = "để trống" if value is None else f"kiểu {type(value).__name__}"
        raise ValueError(f"giá trị phải là chuỗi — đặt trong dấu nháy, đang {kind}")
    match = _ENV_PATTERN.match(value.strip())
    if not match:
        return value
    env_name = match.group(1)
    env_value = os.environ.get(env_name)
    if env_value is None:
        raise ValueError(f"Thiếu biến môi trường bắt buộc: {env_name}")
    return env_value


def _refuse_unknown_keys(block: dict, allowed: Tuple[str, ...], label: str) -> None:
    """Khoá không có trong `allowed` (thường là gõ sai) -> báo lỗi nêu TÊN khoá (không in giá trị — có khối chứa mật khẩu), không lặng lẽ bỏ qua rồi chạy với giá trị mặc định."""
    unknown = sorted(str(key) for key in set(block) - set(allowed))
    if unknown:
        raise ValueError(f"{label} chỉ được có {', '.join(allowed)}; khoá không hợp lệ: {', '.join(unknown)}")


def _load_state_redis(raw: Optional[dict], account: str) -> StateRedisConfig:
    """Mục top-level `state_redis:` (Redis giữ sổ lệnh, dùng chung mọi account). Tên key cố định, suy từ tên account: LIST `L_OE_<ACC>_{STRATEGY}_{SYMBOL}_{TF}` cho từng (chiến lược, symbol, khung)
    và thẻ kiểm tra `L_OE_<ACC>_META` — tên account nằm trong key nên hai account không bao giờ dùng chung sổ. Khoá lạ bị từ chối nêu tên."""
    if not isinstance(raw, dict):
        raise ValueError("oe_config.yaml thiếu mục top-level `state_redis:` {host, port, password, db} (Redis giữ sổ lệnh)")
    _refuse_unknown_keys(raw, STATE_REDIS_KEYS, "state_redis")
    missing = [name for name in ("host", "port", "password") if name not in raw]
    if missing:
        raise ValueError(f"state_redis thiếu: {', '.join(missing)}")
    # Mặc định lấy từ chính StateRedisConfig: các con số này chỉ có MỘT bản (oe_config.yaml thật không khai, nên chạy thật dùng đúng chúng).
    scan_depth = int(raw.get("scan_depth", StateRedisConfig.scan_depth))
    timeout = float(raw.get("socket_timeout_seconds", StateRedisConfig.socket_timeout_seconds))
    health = float(raw.get("health_check_interval_seconds", StateRedisConfig.health_check_interval_seconds))
    ping = float(raw.get("ping_interval_seconds", StateRedisConfig.ping_interval_seconds))
    if not 5 <= ping <= 600:
        raise ValueError("state_redis.ping_interval_seconds phải trong 5..600")
    if not 5 <= scan_depth <= 1000:
        raise ValueError("state_redis.scan_depth phải trong 5..1000")
    if not 0.2 <= timeout <= 30:
        raise ValueError("state_redis.socket_timeout_seconds phải trong 0.2..30 (mỗi lệnh Redis chặn vòng chính, kể cả heartbeat cTrader)")
    if not 1 <= health <= 300:
        raise ValueError("state_redis.health_check_interval_seconds phải trong 1..300")
    return StateRedisConfig(
        host=str(raw["host"]),
        port=int(raw["port"]),
        password=_substitute_env(str(raw["password"])),
        db=int(raw.get("db", 0)),
        orders_pattern=f"L_OE_{account.upper()}_{{STRATEGY}}_{{SYMBOL}}_{{TF}}",
        meta_key=f"L_OE_{account.upper()}_META",
        scan_depth=scan_depth,
        socket_timeout_seconds=timeout,
        health_check_interval_seconds=health,
        ping_interval_seconds=ping,
    )


def _level(value, levels, name: str) -> float:
    """`value` phải trùng 1 bậc Fibonacci của BacktestBot (so sai số 1e-9); trả đúng giá trị chuẩn của bậc đó."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} phải là số, đang là {value!r}") from None
    for level in levels:
        if math.isclose(number, level, rel_tol=0, abs_tol=1e-9):
            return level
    raise ValueError(f"{name}={value!r} không thuộc các bậc của BacktestBot: {', '.join(f'{x:g}' for x in levels)}")


def _load_protection(raw) -> Protection:
    if not isinstance(raw, dict) or "ksl" not in raw or "legs_ktp" not in raw:
        raise ValueError("account thiếu mục `protection: {ksl, legs_ktp}` (kSL và kTP từng chân, dùng chung cho cả account)")
    _refuse_unknown_keys(raw, PROTECTION_KEYS, "protection")
    legs = raw["legs_ktp"]
    if not isinstance(legs, (list, tuple)) or not 1 <= len(legs) <= MAX_CONFIG_LEGS:
        raise ValueError(f"protection.legs_ktp phải là danh sách từ 1 đến {MAX_CONFIG_LEGS} phần tử (kTP từng chân), đang là {legs!r}")
    return Protection(
        ksl=_level(raw["ksl"], SL_LEVELS, "protection.ksl"),
        legs_ktp=tuple(_level(value, TP_LEVELS, f"protection.legs_ktp[{index}]") for index, value in enumerate(legs)),
    )


def _load_strategies(raw) -> Dict[str, Strategy]:
    """Mục `strategies:` top-level: tên chiến lược (field `strategy` của DE, cũng là nhãn lệnh gốc) -> loại lệnh (STOP | MARKET). Đây là NƠI DUY NHẤT khai tên chiến lược; tên kênh, sổ phiếu và kiểm kênh của account đều lấy từ kết quả này."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError("oe_config.yaml thiếu mục top-level `strategies:` — khai các chiến lược OE chạy dạng `tên: loại_lệnh` (loại lệnh: " + " | ".join(ORDER_TYPES) + ")")
    specs: Dict[str, Strategy] = {}
    owners: Dict[str, str] = {}
    for key, value in raw.items():
        name = str(key).strip()
        if not _STRATEGY_NAME.fullmatch(name):
            raise ValueError(f"strategies: tên chiến lược {key!r} phải viết thường, gồm chữ và số, nối bằng '_' (vd macd_break)")
        order_type = str(value).strip().upper()
        if order_type not in ORDER_TYPES:
            raise ValueError(f"strategies.{name}: loại lệnh phải là một trong {', '.join(ORDER_TYPES)}, đang là {value!r}")
        token = strategy_token(name)
        if token in owners:
            raise ValueError(f"strategies: {name!r} và {owners[token]!r} cùng token {token} trong tên kênh — không phân biệt được")
        specs[name] = Strategy(name=name, order_type=order_type)
        owners[token] = name
    return specs


# Chia rủi ro cho các kênh — chạy MỘT lần lúc nạp config; `position_sizing` nhận `risk_percent` của kênh đã chia sẵn, không chia gì.
# CÙNG chuẩn với BacktestBot (BO20: bo_workflow/core_engine/risk_allocation.py). Kênh = (chiến lược, symbol, khung). Mỗi kênh có tối đa 1 NHÓM lệnh mở cùng lúc (cùng chiều thì bỏ qua,
# ngược chiều thì đóng nhóm cũ trước), nên hạn mức tổng T = tổng `risk_percent` của mọi kênh = tổng rủi ro nếu mọi kênh cùng có 1 nhóm mở và cùng chạm SL.
# Chia đều: mỗi kênh = T / N, làm tròn XUỐNG `decimals` chữ số để tổng không bao giờ vượt T (vd 3 / 9 = 0.3333, 3 / 7 = 0.4285).
# Tự nhập: `validate_manual_risks` chỉ kiểm từng giá trị > 0 và tổng <= T.
# Dùng `Decimal` (qua `str`) để 3/6 ra đúng 0.5 và 0.1 + 0.2 ra đúng 0.3, không dính sai số số thực.

def _positive_decimal(value: Any, name: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not a boolean")
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a finite number > 0, got {value!r}") from None
    if not number.is_finite() or number <= 0:
        raise ValueError(f"{name} must be a finite number > 0, got {value!r}")
    return number


def validated_total_percent(value: Any) -> float:
    """Hạn mức tổng hợp lệ (số hữu hạn > 0) dưới dạng float."""
    return float(_positive_decimal(value, "total_percent"))


def validated_decimals(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_RISK_DECIMALS:
        raise ValueError(f"risk_decimals must be an integer between 0 and {MAX_RISK_DECIMALS}, got {value!r}")
    return value


def allocate_equal_risk(total_percent: Any, channel_count: int, *, decimals: int = DEFAULT_RISK_DECIMALS) -> float:
    """`risk_percent` mỗi kênh khi chia đều `total_percent` cho `channel_count` kênh, làm tròn xuống `decimals` chữ số."""
    total = _positive_decimal(total_percent, "total_percent")
    if isinstance(channel_count, bool) or not isinstance(channel_count, int) or channel_count < 1:
        raise ValueError(f"channel_count must be an integer >= 1, got {channel_count!r}")
    places = validated_decimals(decimals)
    each = (total / channel_count).quantize(Decimal(1).scaleb(-places), rounding=ROUND_DOWN)
    if each <= 0:
        raise ValueError(
            f"total_percent {total_percent!r} is too small to split across {channel_count} channels "
            f"with {places} decimals; raise the limit or reduce the number of channels"
        )
    return float(each)


def validate_manual_risks(risks: Iterable[Any], total_percent: Any) -> float:
    """Kiểm từng `risk_percent` tự nhập (> 0) và tổng <= `total_percent`; trả tổng đang dùng."""
    limit = _positive_decimal(total_percent, "total_percent")
    values = [_positive_decimal(risk, f"channels[{index}].risk_percent") for index, risk in enumerate(risks)]
    if not values:
        raise ValueError("risks must contain at least one channel")
    used = sum(values, Decimal(0))
    if used > limit:
        raise ValueError(f"manual risks add up to {used}%, above the total limit of {limit}%")
    return float(used)


def _load_channels(account: str, account_raw: dict, risk_raw: dict, strategies: Dict[str, Strategy]) -> Tuple[List[Channel], RiskConfig]:
    channels_raw = account_raw.get("channels")
    if not isinstance(channels_raw, list) or not channels_raw:
        raise ValueError(f"accounts.{account}.channels phải là danh sách ít nhất 1 kênh {{strategy, symbol, timeframe}}")
    _refuse_unknown_keys(risk_raw, RISK_KEYS, f"accounts.{account}.risk")
    decimals = validated_decimals(risk_raw.get("risk_decimals", DEFAULT_RISK_DECIMALS))
    manual = [item.get("risk_percent") if isinstance(item, dict) else None for item in channels_raw]
    if any(value is not None for value in manual) and any(value is None for value in manual):
        raise ValueError("risk_percent riêng từng kênh: hoặc MỌI kênh đều khai, hoặc không kênh nào khai (khi đó chia đều từ risk.total_percent)")
    total_raw = risk_raw.get("total_percent")
    if all(value is None for value in manual):
        if total_raw is None:
            raise ValueError("risk.total_percent là bắt buộc (hạn mức tổng T chia đều cho các kênh)")
        total = validated_total_percent(total_raw)
        risks = [allocate_equal_risk(total, len(channels_raw), decimals=decimals)] * len(channels_raw)
    else:
        used = validate_manual_risks(manual, total_raw if total_raw is not None else sum(float(v) for v in manual))
        total = validated_total_percent(total_raw) if total_raw is not None else used
        risks = [float(value) for value in manual]
    channels: List[Channel] = []
    seen = set()
    for index, item in enumerate(channels_raw):
        if not isinstance(item, dict) or not {"strategy", "symbol", "timeframe", "source", "broker_symbol"} <= set(item):
            raise ValueError(f"accounts.{account}.channels[{index}] phải có strategy, symbol, timeframe, source (khai rõ nguồn tín hiệu), broker_symbol (tên mã trên broker): {item!r}")
        _refuse_unknown_keys(item, CHANNEL_KEYS, f"accounts.{account}.channels[{index}]")
        strategy = str(item["strategy"]).strip().lower()
        if strategy not in strategies:
            raise ValueError(f"accounts.{account}.channels[{index}].strategy phải là một trong {', '.join(strategies)} (mục `strategies:` của oe_config.yaml), đang là {strategy!r}")
        symbol, timeframe = str(item["symbol"]).strip().upper(), str(item["timeframe"]).strip().upper()
        source = str(item["source"]).strip().lower()
        if source not in SOURCES:
            raise ValueError(f"accounts.{account}.channels[{index}].source phải là một trong {', '.join(SOURCES)} (raw = không lọc xu hướng), đang là {source!r}")
        if not symbol or not timeframe:
            raise ValueError(f"accounts.{account}.channels[{index}]: thiếu symbol/timeframe")
        broker = str(item["broker_symbol"]).strip()
        if not broker:
            raise ValueError(f"accounts.{account}.channels[{index}]: broker_symbol rỗng")
        key = (strategy, symbol, timeframe)
        if key in seen:
            raise ValueError(f"accounts.{account}.channels[{index}]: trùng kênh {key} — mỗi kênh (chiến lược, symbol, khung) chỉ được nghe MỘT nguồn trong một account")
        seen.add(key)
        channels.append(Channel(strategy=strategy, symbol=symbol, timeframe=timeframe, broker_symbol=broker, risk_percent=risks[index], source=source))
    cap = risk_raw.get("max_concurrent_trades")
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or cap < 1):
        raise ValueError(f"risk.max_concurrent_trades phải là số nguyên >= 1 (hoặc bỏ trống = không giới hạn), đang là {cap!r}")
    basis = str(risk_raw.get("risk_basis", "balance")).strip()
    if basis not in RISK_BASES:
        raise ValueError(f"risk.risk_basis phải là một trong {', '.join(RISK_BASES)}, đang là {basis!r}")
    discrepancy = risk_raw.get("max_loss_discrepancy_percent", DEFAULT_MAX_LOSS_DISCREPANCY_PERCENT)
    if isinstance(discrepancy, bool) or not isinstance(discrepancy, (int, float)) or not 0 < discrepancy <= 100:
        raise ValueError(f"risk.max_loss_discrepancy_percent phải là số trong (0, 100], đang là {discrepancy!r}")
    return channels, RiskConfig(total_percent=total, risk_basis=basis, max_concurrent_trades=cap, max_loss_discrepancy_percent=float(discrepancy))


def _substitute_env_deep(value):
    """`${TÊN}` trong mọi chuỗi của khối `platform:` (kể cả chuỗi trong danh sách) lấy từ biến môi trường; giá trị không phải chuỗi (số, bật/tắt) giữ nguyên — lõi không biết khoá nào là bí mật nên thay hết."""
    if isinstance(value, str):
        return _substitute_env(value)
    if isinstance(value, (list, tuple)):
        return [_substitute_env_deep(item) for item in value]
    return value


def config_key(account: str, suffix: str = "") -> str:
    """Tên thẻ cấu hình của account trên Redis: `OE_CFG_<ACC>` (suffix ":STAGED" = bản chờ kiểm, ":HIST" = lịch sử). Dashboard (ghi) và OE (đọc) dùng chung hàm này."""
    return f"{CONFIG_KEY_PREFIX}{account}{suffix}"


def _config_redis_settings(raw: dict) -> dict:
    block = raw.get("config_redis")
    if not isinstance(block, dict):
        raise ValueError("config_source: redis cần mục top-level `config_redis:` {host, port, password, db} (Redis giữ thẻ cấu hình OE_CFG_<ACC>)")
    _refuse_unknown_keys(block, CONFIG_REDIS_KEYS, "config_redis")
    missing = [name for name in ("host", "port", "password", "db") if name not in block]
    if missing:
        raise ValueError(f"config_redis thiếu: {', '.join(missing)}")
    return {"host": str(block["host"]), "port": int(block["port"]), "db": int(block["db"]), "password": _substitute_env(str(block["password"])),
            "username": _substitute_env(str(block["username"])) if block.get("username") else None}


def _fetch_redis_block(raw: dict, account: str) -> Tuple[dict, int]:
    """(khối acc không bí mật, số phiên bản) đọc từ thẻ OE_CFG_<ACC> trên Redis. Redis không đọc được thì báo lỗi (không có bản lưu cục bộ).
    Biến môi trường OE_CFG_SUFFIX (chỉ dashboard đặt) đọc thẻ khác (":STAGED"): bản chờ chỉ để kiểm, không bao giờ được OE dùng thật."""
    settings = _config_redis_settings(raw)
    key = config_key(account, os.environ.get(CONFIG_SUFFIX_ENV, ""))
    where = f"{settings['host']}:{settings['port']}/db{settings['db']}"
    try:
        connection = ConfigConnection.connect(settings["host"], settings["port"], settings["db"], settings["password"], username=settings["username"])
        try:
            card = connection.hash_all(key)
        finally:
            connection.close()
    except RedisConnectorError as exc:
        raise ValueError(f"Không đọc được cấu hình {key} từ Redis {where} ({safe_error(exc)})") from exc
    if not card:
        raise ValueError(f"Account '{account}' không có cấu hình trên Redis ({key} ở {where}) — thêm bằng dashboard hoặc đặt accounts.{account}.config_source: yaml")
    try:
        block, version = json.loads(card["block"]), int(card["version"])
        if not isinstance(block, dict):
            raise TypeError("block không phải một mục các khoá")
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Thẻ cấu hình {key} trên Redis hỏng (cần field `block` là JSON của một mục các khoá và `version` là số nguyên): {exc}") from exc
    return block, version


def _merge_account_block(yaml_block: dict, redis_block: dict) -> dict:
    """Khối acc hiệu lực khi config_source = redis: phần trong YAML (khởi động + BÍ MẬT) làm nền, khoá không bí mật của thẻ Redis đè lên. Bí mật (SECRET_PLATFORM_KEYS) có trong
    `platform` của thẻ Redis thì bị bỏ qua — không bao giờ lấy từ đó, kể cả khi ai đó lỡ ghi vào."""
    merged = dict(yaml_block)
    for key, value in redis_block.items():
        if key == "platform" and isinstance(value, dict):
            platform = dict(yaml_block.get("platform") or {})
            platform.update({name: item for name, item in value.items() if name not in SECRET_PLATFORM_KEYS})
            merged["platform"] = platform
        else:
            merged[key] = value
    return merged


def load_config(path: str = "oe_config.yaml", account: str = None) -> Config:
    """`account` chọn 1 trong các khối `accounts:` của oe_config.yaml (biến môi trường OE_ACCOUNT, xem main.py). TOP-LEVEL, dùng chung mọi account: platform, de_redis, state_redis,
    strategies, discord. RIÊNG từng account trong accounts[account]: account_id, discord_thread_id, tag, risk, protection, channels, state_backend (chỉ còn giá trị redis).
    `config_source: redis` (top-level hoặc ghi đè ở accounts.<acc>): khối RIÊNG của acc lấy từ Redis (thẻ OE_CFG_<ACC>, xem `config_redis:`) đè lên phần cùng khoá trong YAML.
    Account được ghi đè phần chung: `platform:` từng khoá (vd chuỗi token riêng, máy chủ khác, mật khẩu). Khoá không có trong danh sách của mục nào (thường là gõ sai) -> báo lỗi nêu tên khoá.
    journal_db_path/log_dir không đọc từ YAML — suy theo quy ước từ account để không bao giờ 2 account vô tình trỏ chung 1 nơi lưu trữ."""
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    accounts_raw = raw.get("accounts")
    yaml_block = accounts_raw.get(account) if (isinstance(accounts_raw, dict) and account) else None
    config_source = str((yaml_block.get("config_source") if isinstance(yaml_block, dict) else None) or raw.get("config_source") or "yaml").strip().lower()
    if config_source not in CONFIG_SOURCES:
        raise ValueError(f"config_source phải là một trong {', '.join(CONFIG_SOURCES)}, đang là {config_source!r}")
    config_version = None
    if config_source == "yaml":
        if not accounts_raw:
            raise ValueError("oe_config.yaml thiếu mục 'accounts' — cần ít nhất 1 account (xem mô hình đa-account).")
        if not account:
            raise ValueError(
                f"Thiếu account (biến môi trường OE_ACCOUNT) — các account có sẵn trong oe_config.yaml: "
                f"{', '.join(sorted(accounts_raw))}"
            )
        if account not in accounts_raw:
            raise ValueError(
                f"Account '{account}' không có trong oe_config.yaml — các account có sẵn: {', '.join(sorted(accounts_raw))}"
            )
        account_raw = accounts_raw[account]
    else:
        if not account:
            raise ValueError("Thiếu account (biến môi trường OE_ACCOUNT)")
        if yaml_block is not None and not isinstance(yaml_block, dict):
            raise ValueError(f"accounts.{account} phải là một mục các khoá, đang là kiểu {type(yaml_block).__name__}")
        redis_block, config_version = _fetch_redis_block(raw, account)
        account_raw = _merge_account_block(yaml_block or {}, redis_block)
    _refuse_unknown_keys(raw, TOP_LEVEL_KEYS, "oe_config.yaml (top-level)")
    _refuse_unknown_keys(account_raw, ACCOUNT_KEYS, f"accounts.{account}")

    if "account_id" not in account_raw:
        raise ValueError(f"accounts.{account}.account_id là bắt buộc (số tài khoản trên sàn: cTrader ctidTraderAccountId, MT5 số đăng nhập)")
    account_id = int(account_raw["account_id"])
    if account_id == 0:
        raise ValueError(
            f"accounts.{account}.account_id chưa được điền trong oe_config.yaml (đang là 0 - giá trị placeholder)."
        )

    # Thông số nối sàn: mặc định CHUNG (mục `platform:` top-level) cộng phần account ghi đè từng khoá (vd cùng nhà môi giới nhưng chuỗi token/máy chủ/mật khẩu riêng). Lõi chỉ gộp và thay biến môi
    # trường; khoá hợp lệ, kiểu giá trị và giá trị mặc định là việc của `Gateway.open` của nền tảng.
    platform_raw, account_platform = raw.get("platform"), account_raw.get("platform") or {}
    if not isinstance(platform_raw, dict):
        raise ValueError("oe_config.yaml thiếu mục top-level `platform:` (thông số nối sàn, khoá do nền tảng quy định)")
    if not isinstance(account_platform, dict):
        raise ValueError(f"accounts.{account}.platform phải là một mục các khoá ghi đè, đang là kiểu {type(account_platform).__name__}")
    platform = {key: _substitute_env_deep(value) for key, value in {**platform_raw, **account_platform}.items()}

    risk_raw = account_raw.get("risk")
    if not isinstance(risk_raw, dict):
        raise ValueError(f"accounts.{account}.risk phải là một mục {{total_percent, risk_basis, ...}}")
    strategy_specs = _load_strategies(raw.get("strategies"))
    channels, risk = _load_channels(account, account_raw, risk_raw, strategy_specs)
    protection = _load_protection(account_raw.get("protection"))

    if str(account_raw.get("state_backend", "redis")).strip().lower() != "redis":
        raise ValueError(f"accounts.{account}.state_backend chỉ còn nhận redis (sổ lệnh SQLite đã bỏ), đang là {account_raw['state_backend']!r}")
    state_redis = _load_state_redis(raw.get("state_redis"), account)

    _refuse_unknown_keys(raw["de_redis"], REDIS_KEYS, "de_redis")
    redis_raw = dict(raw["de_redis"])
    channel_prefix = str(redis_raw.get("channel_prefix", RedisConfig.channel_prefix)).strip()
    if not channel_prefix:
        raise ValueError("de_redis.channel_prefix không được rỗng")
    redis_config = RedisConfig(
        host=redis_raw["host"],
        port=int(redis_raw["port"]),
        password=_substitute_env(redis_raw["password"]),
        db=int(redis_raw["db"]),
        channel_prefix=channel_prefix,
    )

    # Mục "discord" là OPTIONAL — thiếu hẳn trong oe_config.yaml = coi như tắt, không lỗi. Chỉ đòi hỏi
    # biến môi trường khi thật sự bật, để không bắt phải set webhook/thread giả lúc chưa cần dùng.
    discord_raw = raw.get("discord", {})
    _refuse_unknown_keys(discord_raw, DISCORD_KEYS, "discord")
    discord_enabled = bool(discord_raw.get("enabled", False))
    alert_repeat_minutes = float(discord_raw.get("alert_repeat_minutes", DiscordConfig.alert_repeat_minutes))
    alert_recovery_stable_seconds = float(discord_raw.get("alert_recovery_stable_seconds", DiscordConfig.alert_recovery_stable_seconds))
    if alert_repeat_minutes < 1 or alert_recovery_stable_seconds < 10:
        raise ValueError("discord.alert_repeat_minutes phải >= 1 và discord.alert_recovery_stable_seconds phải >= 10")
    discord = DiscordConfig(
        webhook_url=_substitute_env(discord_raw["webhook_url"]) if discord_enabled else "",
        thread_id=_substitute_env(str(account_raw["discord_thread_id"])) if discord_enabled else "",
        alert_repeat_minutes=alert_repeat_minutes,
        alert_recovery_stable_seconds=alert_recovery_stable_seconds,
    )

    return Config(
        account_id=account_id,
        platform=platform,
        redis=redis_config,
        channels=channels,
        risk=risk,
        protection=protection,
        discord=discord,
        journal_db_path=f"./state/{account}/journal.sqlite",
        log_dir=log_dir_for(account),
        account_tag=str(account_raw.get("tag", "")),
        state_redis=state_redis,
        strategy_specs=strategy_specs,
        config_source=config_source,
        config_version=config_version,
    )
