"""Nơi DUY NHẤT trong OE biết DE phát tín hiệu như thế nào (hợp đồng DE: tên kênh, tên danh sách, dạng tin). Mọi việc nói chuyện với máy chủ Redis đi qua
engine/redis_connector.py — file này không import redis. Một account chạy NHIỀU chiến lược (combo, ma_cross, macd_break) × nhiều symbol × nhiều khung
trên 1 tài khoản — cùng cấu trúc "kênh" của BacktestBot (BO20): kênh = (chiến lược, symbol, khung).

Chặng 2 · Nhận (vòng lặp) và chặng 3 · Cho vào (tuần tự).
Việc duy nhất: nhận tín hiệu từ DE và đưa vào — hợp đồng DE, nghe các kênh account đã đăng ký, đọc tin thành tín hiệu rồi giao TradeSignal cho position_management.handle_signal.
Không làm: ghi gì lên Redis của DE, tính khối lượng, quyết định vào lệnh, gửi lệnh; không đọc kSL/kTP/trần nhóm để chuyền xuống (các chặng sau tự lấy từ config).
Không kiểm lại dữ liệu của DE: DE luôn gửi đủ và đúng khuôn, tin tới đúng một lần qua kênh, theo sự kiện. Không có cửa kiểm, không chống trùng, không kiểm hạn hiệu lực, không mốc chuyển nguồn, không quét bù.
Một việc kiểm duy nhất, vì chính hợp đồng buộc: tin phải đúng dạng mốc.

HỢP ĐỒNG DE (bản 2026-11-20 03:53:37Z, DE báo; trước đó 2026-11-18, đọc từ CLAUDE.md của DE và đối chiếu Redis thật; thay bản 2026-10-05 có message JSON đầy đủ):
- Mỗi tổ hợp (strategy, symbol, timeframe) có 1 KÊNH Pub/Sub RIÊNG `L_CHANNEL_{STRATEGY}_{SYMBOL}_{TF}` (vd L_CHANNEL_COMBO_US30_M30; ma_cross viết MACROSS, macd_break viết
  MACDBREAK, không có "_"). OE chạy kênh nào thì SUBSCRIBE đúng kênh đó — MỘT pubsub cho mọi kênh của mọi chiến lược. Pub/Sub dùng chung cả máy chủ (không phân theo db).
- Message trên kênh CHỈ là mốc "YYYY-MM-DD HH:MM:SS" (UTC, giờ MỞ nến) của tín hiệu vừa ghi. Dữ liệu tín hiệu nằm ở HASH `L_DE_{STRATEGY}_{SYMBOL}_{TF}:{mốc}` trong db của `de_redis` (db0 của
  Redis 6380) — cùng token chiến lược với tên kênh (từ 2026-11-20; trước đó key không có chiến lược và OE phải kiểm field `strategy`): OE đọc đúng thẻ đó bằng một lệnh HGETALL
  (SignalConnection.hash_all). Cùng (symbol, khung) mà khác chiến lược (vd ma_cross và combo cùng M30) là hai kênh, hai LIST, hai thẻ khác nhau.
  DE ghi thẻ + LIST rồi mới PUBLISH trong một lần (Lua) nên tin tới thì thẻ đã có. Thẻ sống tối đa 7 ngày.
- Pub/Sub chỉ giao tối đa 1 lần. DE còn lưu LIST `L_DE_{STRATEGY}_{SYMBOL}_{TF}` (mới nhất Ở CUỐI, tối đa 500) và khuyên bên nhận tự quét lại định kỳ; OE CHƯA làm việc đó — tin phát lúc OE tắt hay mất kết nối
  thì bỏ. Khoá nhật ký của một tín hiệu = tên kênh + giờ mở nến trong thẻ (`bartime`), vd L_CHANNEL_COMBO_US30_M30:2026-11-18T07:30:00Z.
- Trong thẻ `strategy` vẫn là "combo" | "ma_cross" | "macd_break" và clientOrderId là "{strategy}:{TF}:{SYMBOL}:{YYYYMMDDTHHMMSSZ}"; chỉ TÊN
  key/kênh dùng token MACROSS / MACDBREAK. DE KHÔNG gửi stopLoss/takeProfit/ksl/ktp: SL/TP do OE tính từ `protection` (kSL/kTP chung của account).
- `symbol` trong cấu hình PHẢI đúng tên mã mà DE phát (vd GER40, JP225).

Luồng một tín hiệu (process_signal): ghi nhật ký -> đọc tin thành tín hiệu -> position_management.handle_signal (luật vào lệnh theo KÊNH -> sizing -> đặt nhóm chân).
Lớp chặn gửi trùng duy nhất còn lại nằm ở sổ phiếu: clientOrderId của một chân chỉ được ghi một lần (ghi lần hai thì báo lỗi TRƯỚC khi gửi).

Tên chiến lược KHÔNG khai ở đây: mục `strategies:` của oe_config.yaml là nơi duy nhất (tên -> loại lệnh STOP | MARKET); file này nhận chúng từ Config.strategy_specs. Thêm chiến lược mới = thêm 1 dòng ở đó.

Dạng HASH MARKET thật (DE, 2026-10-04 / macd_break 2026-10-21): orderType=MARKET, KHÔNG có stopPrice; valid_from = bartime + độ dài nến; expirationTimestamp
(epoch giây) = cửa sổ hiệu lực để gửi lệnh MARKET (600 s sau khi nến đóng).
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from configuration import SOURCES, Config, Strategy
from engine.platform_interaction.data_types import BUY, SELL
from engine.record.log import log_event
from engine.position_management import TradeSignal, handle_signal
from engine.record import journal
from engine.redis_connector import Message, SignalConnection, Subscription

_LOGGER = logging.getLogger(__name__)

_TRADE_SIDE_MAP = {
    "BUY": BUY,
    "SELL": SELL,
}
_SIGNAL_KEY_PREFIX = "L_DE"  # tiền tố tên LIST/HASH tín hiệu cuối của DE (redis.output.signal_prefix bên DE)
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")  # mốc giờ MỞ nến, UTC — nội dung duy nhất của message kênh


@dataclass
class DeSignal:
    """Số liệu của tín hiệu. Mã và khung KHÔNG nằm ở đây: chúng thuộc về KÊNH nhận tin (DE luôn gửi đủ, kênh là chuẩn)."""
    trade_side: int
    stop_price: Optional[float]  # giá kích hoạt lệnh STOP; None với lệnh MARKET (không có giá đặt trước)
    atr: float
    valid_from_epoch: float
    expiration_epoch: float
    client_order_id: str
    comment: str


@dataclass
class SignalFeed:
    """Nguồn tín hiệu của 1 lượt chạy (1 lần kết nối Redis): pubsub đã subscribe + bảng tên kênh + kết nối để đọc thẻ."""
    subscription: Subscription  # đang nghe hộp thư của mọi kênh (engine/redis_connector.py)
    channels: Dict[str, Tuple[str, str]]  # tên kênh Pub/Sub -> (SYMBOL, TIMEFRAME) của kênh
    specs: Dict[str, Strategy] = field(default_factory=dict)  # tên kênh -> chiến lược của kênh
    sources: Dict[str, str] = field(default_factory=dict)  # tên kênh -> nguồn tín hiệu DE của kênh (raw | knn | breakout | zigzag | tstat | cloud)
    signals: Optional[SignalConnection] = None  # kết nối chỉ-đọc tới Redis của DE, dùng để đọc thẻ của tín hiệu; do main.run mở và đóng (feed.close KHÔNG đóng nó)

    def close(self) -> None:
        self.subscription.close()


def connect_signals(config: Config) -> SignalConnection:
    """Kết nối CHỈ-ĐỌC tới máy chủ Redis của DE (nguồn tín hiệu của account). Chính sách kết nối (timeout, kiểm tra sống, số lần thử lại) và lý do của nó nằm ở engine/redis_connector.py."""
    return SignalConnection.connect(config.redis.host, config.redis.port, config.redis.db, config.redis.password)


# --------------------------------------------------------------------------------------------------
# Tên key / kênh
# --------------------------------------------------------------------------------------------------

def channel_name(config: Config, spec: Strategy, symbol: str, timeframe: str, source: str = "raw") -> str:
    """Tên KÊNH Pub/Sub của một tổ hợp (nguồn, chiến lược, symbol, khung): vd L_CHANNEL_COMBO_US30_H4 (nguồn raw), L_CHANNEL_KNN_COMBO_US30_H4 (nguồn knn).
    Cách DE đặt tên (từ 2026-10-26): nguồn raw dùng đúng `de_redis.channel_prefix`; nguồn lọc thêm tên nguồn viết hoa ngay sau tiền tố. Nguồn không có trong SOURCES thì báo lỗi."""
    if source not in SOURCES:
        raise ValueError(f"nguồn tín hiệu {source!r} không có — chỉ có: {', '.join(SOURCES)}")
    prefix = config.redis.channel_prefix if source == "raw" else f"{config.redis.channel_prefix}_{source.upper()}"
    return f"{prefix}_{spec.key_token}_{symbol.upper()}_{timeframe.upper()}"


def _selected(config: Config, spec: Optional[Strategy]):
    return [channel for channel in config.channels if spec is None or channel.strategy == spec.name]


def channels_for(config: Config, spec: Optional[Strategy] = None) -> Dict[str, Tuple[str, str]]:
    """{kênh: (SYMBOL, TIMEFRAME)} cho mọi kênh account đăng ký (hoặc chỉ của chiến lược `spec`)."""
    return {
        channel_name(config, config.strategy_specs[channel.strategy], channel.symbol, channel.timeframe, channel.source): (channel.symbol, channel.timeframe)
        for channel in _selected(config, spec)
    }


def card_key(spec: Strategy, symbol: str, timeframe: str, stamp: str, source: str = "raw") -> str:
    """Tên HASH tín hiệu cuối của DE: `L_DE_{STRATEGY}_{SYMBOL}_{TF}:{mốc}` (từ 2026-11-20; STRATEGY là cùng token với tên kênh: COMBO, MACROSS...).
    Quy tắc của DE: tên kênh `L_CHANNEL_...` đổi tiền tố thành `L_DE_...`, nên nguồn lọc (không phải raw) có tên nguồn ngay sau tiền tố như ở tên kênh (L_DE_CLOUD_COMBO_BTCUSD_H2)."""
    prefix = _SIGNAL_KEY_PREFIX if source == "raw" else f"{_SIGNAL_KEY_PREFIX}_{source.upper()}"
    return f"{prefix}_{spec.key_token}_{symbol.upper()}_{timeframe.upper()}:{stamp}"


def new_feed(subscription, config: Config, spec: Optional[Strategy] = None, signals=None) -> "SignalFeed":
    """SignalFeed cho mọi kênh account đăng ký (hoặc chỉ của `spec`): kênh -> (symbol, tf), kênh -> chiến lược, kênh -> nguồn. `signals`: kết nối đọc thẻ (xem SignalFeed)."""
    channels: Dict[str, Tuple[str, str]] = {}
    specs: Dict[str, Strategy] = {}
    sources: Dict[str, str] = {}
    for channel in _selected(config, spec):
        strategy = config.strategy_specs[channel.strategy]
        name = channel_name(config, strategy, channel.symbol, channel.timeframe, channel.source)
        channels[name] = (channel.symbol, channel.timeframe)
        specs[name] = strategy
        sources[name] = channel.source
    return SignalFeed(subscription=subscription, channels=channels, specs=specs, sources=sources, signals=signals)


# --------------------------------------------------------------------------------------------------
# Subscribe + vòng lặp
# --------------------------------------------------------------------------------------------------

def subscribe(signals: SignalConnection, config: Config) -> SignalFeed:
    """Subscribe ĐÚNG các kênh account đăng ký (mọi chiến lược, MỘT pubsub) — gọi 1 lần lúc khởi động. Tin phát trước lúc subscribe (hoặc lúc mất kết nối) không được lấy lại."""
    channels = channels_for(config)
    if not channels:
        raise ValueError("account không đăng ký kênh (chiến lược, symbol, khung) nào — không có kênh nào để subscribe")
    feed = new_feed(signals.subscribe(list(channels)), config, signals=signals)
    groups: Dict[Tuple[str, str], list] = {}
    for name, spec in feed.specs.items():
        groups.setdefault((spec.name, feed.sources[name]), []).append(name)
    for (strategy, source), names in groups.items():
        log_event(_LOGGER, "INFO", "SIGNAL_CHANNELS_SUBSCRIBED", "NONE", component="adapter", strategy=strategy, source=source,
                  channel_count=len(names), first_channel=names[0], redis_host=config.redis.host)
    return feed


def poll_once(
    feed: SignalFeed,
    *,
    config: Config,
    gateway,
    converter,
    book,
    state,
) -> None:
    """Gọi 1 lần mỗi vòng lặp chính của main.py — không block quá 1 giây (get_message timeout=1, như DE tự làm cho chính họ:
    og_signal/redis_listener.py). Xử lý tối đa 1 message kênh."""
    message = feed.subscription.next_message(1.0)
    if message is not None:
        _on_channel_message(feed, message, config=config, gateway=gateway, converter=converter, book=book, state=state)


def decode_stamp(raw_data) -> Optional[str]:
    """Message kênh -> mốc "YYYY-MM-DD HH:MM:SS"; None nếu không đúng dạng đó."""
    if isinstance(raw_data, bytes):
        raw_data = raw_data.decode("utf-8", "replace")
    if not isinstance(raw_data, str):
        return None
    text = raw_data.strip()
    return text if _STAMP.fullmatch(text) else None


def _on_channel_message(feed: SignalFeed, message: Message, **ctx) -> None:
    channel = message.channel
    expected = feed.channels.get(channel)
    spec = feed.specs.get(channel)
    if expected is None or spec is None:
        # Chỉ subscribe kênh đã đăng ký nên không nên xảy ra — nhưng message lạ thì bỏ qua, không đoán.
        log_event(_LOGGER, "WARNING", "SIGNAL_MESSAGE_UNEXPECTED_CHANNEL", "LOW", component="adapter", channel=str(channel))
        return
    stamp = decode_stamp(message.data)
    if stamp is None:
        # Im lặng ở đây nghĩa là DE đổi định dạng mà OE cứ thế ngừng vào lệnh, không ai biết — để lại dấu vết trong log.
        log_event(_LOGGER, "WARNING", "SIGNAL_MESSAGE_UNREADABLE", "LOW", component="adapter", channel=channel,
                  raw=str(message.data)[:200])
        return
    key = card_key(spec, expected[0], expected[1], stamp, feed.sources[channel])
    payload = feed.signals.hash_all(key)  # lỗi Redis nổi lên thành RedisConnectorError: main.run nối lại, không bao giờ coi là "không có thẻ"
    if not payload:
        log_event(_LOGGER, "WARNING", "SIGNAL_CARD_MISSING", "LOW", component="adapter", channel=channel, key=key)
        return
    log_event(_LOGGER, "INFO", "SIGNAL_MESSAGE_RECEIVED", "NONE", component="adapter", channel=channel, source=feed.sources[channel],
              client_order_id=payload.get("clientOrderId"))
    signal_key = f"{channel}:{payload['bartime']}"  # khoá nhật ký của tín hiệu: tên kênh + giờ mở nến (kênh đã gồm nguồn nên raw và knn không trùng nhau)
    process_signal(spec, payload, signal_key=signal_key, expected=expected, **ctx)


# --------------------------------------------------------------------------------------------------
# Xử lý 1 tín hiệu
# --------------------------------------------------------------------------------------------------

def process_signal(
    spec: Strategy,
    raw: dict,
    *,
    signal_key: str,
    expected: Tuple[str, str],  # (SYMBOL, TIMEFRAME) của kênh nhận được tín hiệu
    config: Config,
    gateway,
    converter,
    book,
    state,
) -> None:
    """Đưa 1 tín hiệu (dict đúng các field của HASH DE) của chiến lược `spec` vào đường đặt lệnh: ghi nhật ký, đọc tin thành tín hiệu, giao cho position_management.handle_signal.

    OE tin dữ liệu của DE (DE luôn gửi đủ và đúng khuôn) nên không kiểm lại: không chống trùng, không kiểm hạn hiệu lực, không mốc chuyển nguồn, không đối chiếu kênh. Dữ liệu hỏng thì ném lỗi thường;
    main._loop ghi log + báo Discord rồi chạy tiếp. Lỗi kết nối (cTrader/Redis) cũng ném lên để main.run nối lại."""
    channel = config.channel_for(spec.name, expected[0], expected[1])  # luôn có: feed dựng từ chính cấu hình kênh. Mã và khung của tín hiệu LÀ của kênh này.
    journal.signal_received(signal_key, raw, strategy=spec.name, symbol=expected[0], timeframe=expected[1], risk_percent=channel.risk_percent, source=channel.source)
    signal = parse_signal(spec, raw)
    trade_signal = TradeSignal(
        group_id=signal.client_order_id,
        broker_symbol=channel.broker_symbol,
        timeframe=channel.timeframe,
        trade_side=signal.trade_side,
        entry_price=signal.stop_price,
        atr=signal.atr,
        valid_from_epoch=signal.valid_from_epoch,
        expiration_epoch=signal.expiration_epoch,
        comment=signal.comment,
        order_type=spec.order_type,
        strategy=spec.name,
    )
    handle_signal(
        trade_signal,
        gateway=gateway,
        converter=converter,
        book=book,
        state=state,
        config=config,
        risk_percent=channel.risk_percent,
    )


def _epoch_seconds(iso_text: str) -> float:
    """valid_from của DE luôn có múi giờ (hậu tố Z; đo 598/598 thẻ ngày 2026-11-27). Thiếu múi giờ thì BÁO LỖI, không đoán: `.timestamp()` trên chuỗi không múi giờ
    sẽ hiểu là giờ ĐỊA PHƯƠNG của VM, còn đoán UTC thì sai lặng lẽ nếu DE đổi sang giờ địa phương."""
    parsed = datetime.fromisoformat(iso_text)
    if parsed.tzinfo is None:
        raise ValueError(f"valid_from {iso_text!r} không có múi giờ")
    return parsed.timestamp()


def parse_signal(spec: Strategy, raw: dict) -> DeSignal:
    """Đọc tin của DE thành tín hiệu. DE luôn gửi đủ trường đúng khuôn nên không kiểm lại: thiếu hoặc sai kiểu thì ném lỗi thường (KeyError, ValueError...).
    Chiến lược, loại lệnh, mã và khung lấy từ KÊNH (mục `strategies:` và cấu hình kênh), không từ trường trong tin."""
    return DeSignal(
        trade_side=_TRADE_SIDE_MAP[raw["tradeSide"]],
        stop_price=float(raw["stopPrice"]) if spec.order_type == "STOP" else None,
        atr=float(raw["atr"]),
        valid_from_epoch=_epoch_seconds(raw["valid_from"]),
        expiration_epoch=float(raw["expirationTimestamp"]),
        client_order_id=str(raw["clientOrderId"]),
        comment=str(raw["comment"]),
    )
