"""Mọi thứ dạng pmt5api -> dữ liệu thuần.

Việc duy nhất: là NƠI DUY NHẤT dịch dữ liệu của pmt5api (gói nối broker MetaTrader 5 qua mtapi.one) sang dataclass của data_types.py — vị thế, lệnh chờ, lệnh trong lịch sử, deal, quy cách mã, giá, tài khoản,
phiên, lệnh sắp gửi (`SentOrder`) và mã/mô tả lỗi của mọi ngoại lệ pmt5api. Cũng giữ hộp thư `Events`: MT5 KHÔNG đẩy tin vòng đời lệnh cho OE (mtapi có sự kiện đẩy nhưng KHÔNG phát bù khi offline — đã đo), nên
`Events` SUY RA chúng bằng cách hỏi lại vị thế, lệnh chờ và lịch sử deal của broker rồi trả từng thay đổi ở dạng dữ liệu thuần, cùng khuôn với tin thực thi của bản cTrader.
Cũng định nghĩa MỘT chỗ quy ước ĐỊNH DANH của OE trên MT5 (MT5 không cho khách đặt id hay nhãn riêng cho lệnh — chỉ có `magic` (số nguyên) và `comment` (<= 29 ký tự, server có thể sửa)): `magic` = mã chiến lược × 100000 +
phút của khung × 10 + chân (`make_magic`, order_preparation dùng) mang đủ chiến lược + khung + chân để sau restart dựng lại sổ chỉ từ danh sách lệnh/vị thế của sàn; `identity_from_magic` đọc lại (dùng ở MỌI nơi dịch vị thế/lệnh),
là thứ DUY NHẤT nhận ra "lệnh của OE". `comment` ("combo_H1_L2.a1b2c3", `leg_comment`) chỉ để người đọc và để nối phiếu đang gửi dở với lệnh còn sống sau restart (dấu `tag`).
Không làm: xử lý tin (cập nhật sổ, báo Discord — việc của event_listener.py), gửi yêu cầu hay chờ phản hồi (connector.py).

Bằng chứng về mtapi (đo trên tài khoản demo FxPro, research_notes/mtapi.one SDK MT4 MT5/):
- lõi >= 3.1.1 mới có đủ: deal vào/ra mang đúng `price` (giá khớp) và `open_price` (giá mở vị thế); lệnh chờ bị huỷ/hết hạn/bị server xoá có trong lịch sử.
- Lệnh chờ đã KHỚP chỉ còn trong lịch sử dưới dạng lệnh Buy/Sell với giá KHÁC (giá khớp, không phải giá kích hoạt): nhờ vậy `triggers` (giá kích hoạt của mọi lệnh chờ mà tiến trình đã thấy còn sống) mới cho tính được trượt giá.
- `state` của mtapi không đáng tin (nằm ở Started lâu): lệnh có trong orders() mà chưa khớp thì là chờ; lệnh Buy/Sell trong lịch sử là đã khớp.
- Lý do đóng deal không có trường riêng: suy từ comment deal do broker ghi ("[sl ...]", "[tp ...]" đã đo; "[so ...]" theo quy ước MT5, CHƯA đo) — chỉ phục vụ chữ hiển thị.
"""

import hashlib
import logging
import re
import time
import zlib
from collections import deque
from dataclasses import replace
from typing import Dict, Optional, Tuple

from engine.platform_interaction.data_types import (
    BUY, SELL, AccountSnapshot, BrokerClock, CloseDetail, Deal, ExecutionEvent, OrderData, OrderHistory, PositionData, Quote, SentOrder,
    SessionInfo, SymbolSpec, TraderInfo,
)
from engine.record.log import log_event

_LOGGER = logging.getLogger(__name__)

# --------------------------------------------------------------------------------------------------
# Lỗi của nền tảng — ném ra bởi connector, bắt ở các file nghiệp vụ trong nhóm
# --------------------------------------------------------------------------------------------------

class SdkError(ConnectionError):
    """Lời gọi SDK hỏng ở tầng nối (chưa nối/đã mất phiên tới broker). Là ConnectionError nên main.run xử lý như mọi lỗi kết nối: dựng lại toàn bộ chuỗi khởi động + đối soát."""


class SdkWedged(RuntimeError):
    """Lời gọi SDK vượt hạn chót: luồng gọi có thể kẹt vĩnh viễn bên trong SDK (lõi .NET đóng, không kiểm soát được) nên KHÔNG thể tiếp tục an toàn trong process này. Cố ý KHÔNG là ConnectionError/TimeoutError để không
    rơi vào vòng reconnect — main.run bắt riêng, báo Discord rồi thoát mã khác 0 để Scheduled Task dựng process mới."""


class LoginRejected(Exception):
    """Broker hoặc dịch vụ license từ chối đăng nhập vì lý do thử lại vô ích (sai mật khẩu, key hết hạn/bị thu hồi, login không được phép...), hoặc tài khoản không được phép giao dịch. Cố ý KHÔNG là ConnectionError:
    đăng nhập sai nhiều lần có thể bị broker khoá — configuration chuyển nó thành lỗi cấu hình (dừng, không thử lại)."""


class SdkUnavailable(Exception):
    """Gói pmt5api chưa cài / thiếu .NET 8 / lõi quá cũ: thử lại vô ích — configuration chuyển nó thành lỗi cấu hình."""


class RequestRejected(RuntimeError):
    """pmt5api từ chối yêu cầu TRƯỚC khi gửi bất cứ gì (mã lạ, khối lượng/giá sai, chưa có giá) — chưa có gì tới server."""

    def __init__(self, request_name: str, error_code: str, error_description: str):
        super().__init__(f"{request_name} failed: {error_code} {error_description}")
        self.request_name = request_name
        self.error_code = error_code
        self.error_description = error_description


# --------------------------------------------------------------------------------------------------
# Bảng tên của pmt5api -> chữ/số của OE
# --------------------------------------------------------------------------------------------------

# loại lệnh của pmt5api -> (loại của OE, chiều). "Buy"/"Sell" là vị thế đang mở hoặc lệnh thị trường; OE chỉ đặt STOP và MARKET, loại khác (Limit, StopLimit) là của người khác.
_ORDER_KIND = {
    "Buy": ("MARKET", BUY), "Sell": ("MARKET", SELL), "BuyStop": ("STOP", BUY), "SellStop": ("STOP", SELL),
    "BuyLimit": ("OTHER", BUY), "SellLimit": ("OTHER", SELL), "BuyStopLimit": ("OTHER", BUY), "SellStopLimit": ("OTHER", SELL),
}
_TRADE_MODE = {"Disabled": "DISABLED", "LongOnly": "LONGONLY", "ShortOnly": "SHORTONLY", "CloseOnly": "CLOSEONLY", "FullAccess": "FULL"}
_GTC_MODE = {"Cancelled": "GTC", "TodayIncludeSL_TP": "DAILY", "TodayExcludeSL_TP": "DAILY_NO_STOPS"}
_DEAL_SIDE = {"DealBuy": BUY, "DealSell": SELL}  # mọi loại deal khác (nạp/rút/điều chỉnh/hoa hồng riêng lẻ...) không phải giao dịch
_ENTRY_IN = ("In",)
_ENTRY_OUT = ("Out", "OutBy")  # "InOut" (đảo vị thế) chỉ có trên tài khoản netting — OE không chạy ở đó

# Mã trả về của máy chủ cho một yêu cầu giao dịch (số theo quy ước MT5; ServerError.code_value của pmt5api mang đúng các số này).
RETCODE_REQUOTE = 10004
RETCODE_PLACED = 10008
RETCODE_DONE = 10009
RETCODE_TIMEOUT = 10012
RETCODE_TRADE_DISABLED = 10017
RETCODE_PRICE_CHANGED = 10020
RETCODE_PRICE_OFF = 10021
RETCODE_INVALID_FILL = 10030
RETCODE_INVALID_ORDER = 10035
RETCODE_POSITION_CLOSED = 10036
_RETCODE_NAMES = {  # tên = hằng TRADE_RETCODE_* bỏ tiền tố; đối chiếu từng dòng với bảng mã trả về của máy chủ trên mql5.com (2026-12-01); 10005 và 10037 không có trong bảng
    10004: "REQUOTE", 10006: "REJECT", 10007: "CANCEL", 10008: "PLACED", 10009: "DONE", 10010: "DONE_PARTIAL", 10011: "ERROR", 10012: "TIMEOUT", 10013: "INVALID",
    10014: "INVALID_VOLUME", 10015: "INVALID_PRICE", 10016: "INVALID_STOPS", 10017: "TRADE_DISABLED", 10018: "MARKET_CLOSED", 10019: "NO_MONEY", 10020: "PRICE_CHANGED",
    10021: "PRICE_OFF", 10022: "INVALID_EXPIRATION", 10023: "ORDER_CHANGED", 10024: "TOO_MANY_REQUESTS", 10025: "NO_CHANGES", 10026: "SERVER_DISABLES_AT", 10027: "CLIENT_DISABLES_AT",
    10028: "LOCKED", 10029: "FROZEN", 10030: "INVALID_FILL", 10031: "CONNECTION", 10032: "ONLY_REAL", 10033: "LIMIT_ORDERS", 10034: "LIMIT_VOLUME", 10035: "INVALID_ORDER",
    10036: "POSITION_CLOSED", 10038: "INVALID_CLOSE_VOLUME", 10039: "CLOSE_ORDER_EXIST", 10040: "LIMIT_POSITIONS", 10041: "REJECT_CANCEL", 10042: "LONG_ONLY", 10043: "SHORT_ONLY",
    10044: "CLOSE_ONLY", 10045: "FIFO_CLOSE", 10046: "HEDGE_PROHIBITED",
}

# Phân loại ngoại lệ của pmt5api theo TÊN lớp (và lớp cha) — không import pmt5api ở đây để test chạy được khi chưa cài gói.
LINK_ERRORS = frozenset({"NotConnectedError", "ConnectionLostError", "ConnectError", "ProxyError"})  # không có phiên tới broker
NOT_FOUND_ERRORS = frozenset({"InvalidRequestError", "NoQuoteError"})  # từ chối TRƯỚC khi gửi bất cứ gì / không có giá
AUTH_LICENSE_REASONS = frozenset({"NoKey", "Invalid", "Expired", "Revoked", "LoginNotAllowed", "AccountLimitReached"})  # đăng nhập/license bị từ chối vì lý do thử lại vô ích
FATAL_CONFIG_ERRORS = frozenset({"CoreNotFoundError", "RuntimeNotFoundError"})
# Dạng broker từ chối đăng nhập mà lõi KHÔNG đặt tên: ConnectError "the server reply did not carry the login programs". Đo 2026-11-29 trên FxPro: mật khẩu SAI -> đúng lỗi này ở cả 8 host, mật khẩu ĐÚNG -> nối được
# (cùng host, cùng lõi); hai account cũ (IC/FxPro) lặp đúng lỗi này hàng nghìn lần. Chỉ 1 phép đo có đối chứng nên connector KHÔNG dừng ở lần đầu mà ở lần thứ 2 từ một host KHÁC (xem Connection._connect_with_retries).
CREDENTIAL_REJECTION_TEXT = "did not carry the login programs"


def is_credential_rejection(exc: BaseException) -> bool:
    """Lỗi nối là dạng broker từ chối login/mật khẩu (xem CREDENTIAL_REJECTION_TEXT)? Thử lại cùng thông tin không bao giờ khác đi, nên không phải lỗi mạng."""
    return "ConnectError" in exception_names(exc) and CREDENTIAL_REJECTION_TEXT in str(exc)


def exception_names(exc: BaseException) -> frozenset:
    return frozenset(cls.__name__ for cls in type(exc).__mro__)


def is_pmt5api_error(exc: BaseException) -> bool:
    """Lỗi của chính pmt5api (lớp gốc WmtError). Lỗi khác là lỗi lập trình: để nổi lên."""
    return "WmtError" in exception_names(exc)


def error_of(exc: BaseException) -> Tuple[str, str]:
    """(mã lỗi, mô tả) của một ngoại lệ pmt5api — chỗ DUY NHẤT đọc mã/mô tả lỗi từ dạng dây. ServerError mang mã của broker (code_value: 10019 NO_MONEY, 10030 INVALID_FILL...) -> tên mã;
    lỗi khác -> tên lớp ngoại lệ."""
    names = exception_names(exc)
    if "ServerError" in names:
        code = getattr(exc, "code_value", None)
        if isinstance(code, int) and code > 0:
            return _RETCODE_NAMES.get(code, str(code)), str(exc)
    return type(exc).__name__, str(exc)


def server_code_of(exc: BaseException) -> Optional[int]:
    """Mã broker trả lời rõ ràng (ServerError.code_value > 0), hoặc None nếu broker không đưa phán quyết nào."""
    if "ServerError" in exception_names(exc):
        code = getattr(exc, "code_value", None)
        if isinstance(code, int) and code > 0:
            return code
    return None


def retcode_name(code: int) -> str:
    return _RETCODE_NAMES.get(code, str(code))


# --------------------------------------------------------------------------------------------------
# Quy ước định danh: (chiến lược, khung, chân) <-> magic; comment của lệnh
# --------------------------------------------------------------------------------------------------

MAGIC_SPAN = 100_000  # mỗi chiến lược chiếm [mã × MAGIC_SPAN, (mã + 1) × MAGIC_SPAN) — dư cho mọi khung (tối đa 1440×10 + 9)
STRATEGY_CODE_SPACE = 20_000  # mã chiến lược 1..20000 -> magic lớn nhất ≈ 2,0 tỷ < 2^31
MAX_LEG_NUMBER = 9  # chân là 1 chữ số cuối của magic
MAX_COMMENT_LENGTH = 29  # giới hạn của lớp Python của pmt5api (đo trên gói 5.0.6231): dài hơn là bị từ chối trước khi gửi
_TIMEFRAME = re.compile(r"^([MHD])(\d+)$")
_MINUTES_PER_UNIT = {"M": 1, "H": 60, "D": 1440}


def strategy_code(name: str) -> int:
    """Mã số cố định (1..20000) của một chiến lược, suy từ TÊN (không phụ thuộc thứ tự khai trong cấu hình): đổi thứ tự dòng trong `strategies:` không làm lạc magic của lệnh đang mở."""
    return zlib.crc32(name.encode("utf-8")) % STRATEGY_CODE_SPACE + 1


def timeframe_minutes(timeframe: str) -> int:
    """"H4" -> 240, "M45" -> 45, "D1" -> 1440. ValueError với dạng không nhận ra."""
    match = _TIMEFRAME.match(str(timeframe).upper())
    if not match or int(match.group(2)) <= 0:
        raise ValueError(f"timeframe không nhận ra: {timeframe!r} (dạng hợp lệ: M<số>, H<số>, D<số>)")
    return _MINUTES_PER_UNIT[match.group(1)] * int(match.group(2))


def timeframe_name(minutes: int) -> str:
    if minutes % 1440 == 0:
        return f"D{minutes // 1440}"
    if minutes % 60 == 0:
        return f"H{minutes // 60}"
    return f"M{minutes}"


def canonical_timeframe(timeframe: str) -> str:
    """Dạng chuẩn của khung: magic chỉ mang số phút nên "M60" đọc ngược lại ra "H1" — cấu hình phải dùng ngay dạng chuẩn (H1), nếu không kênh và lệnh của nó không khớp nhau."""
    return timeframe_name(timeframe_minutes(timeframe))


def make_magic(strategy: str, timeframe: str, leg: int) -> int:
    if not 1 <= leg <= MAX_LEG_NUMBER:
        raise ValueError(f"leg phải từ 1 đến {MAX_LEG_NUMBER}, đang là {leg}")
    offset = timeframe_minutes(timeframe) * 10 + leg
    if offset >= MAGIC_SPAN:
        raise ValueError(f"timeframe {timeframe} quá lớn để mã hoá vào magic")
    return strategy_code(strategy) * MAGIC_SPAN + offset


def identity_from_magic(magic: int, strategies) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """(chiến lược, khung, chân) của một magic thuộc một trong các chiến lược `strategies`; (None, None, None) nếu magic không phải của OE (lệnh tay có magic 0, EA khác). Đây là hàm DUY NHẤT trả lời
    "có phải lệnh của mình không"."""
    code, offset = divmod(int(magic), MAGIC_SPAN)
    minutes, leg = divmod(offset, 10)
    if minutes <= 0 or not 1 <= leg <= MAX_LEG_NUMBER:
        return None, None, None
    for name in strategies:
        if strategy_code(name) == code:
            return name, timeframe_name(minutes), leg
    return None, None, None


def leg_comment(strategy: str, timeframe: str, leg: int, client_order_id: str) -> str:
    """Comment gửi lên sàn: nhãn chân + 6 ký tự băm của mã lệnh khách ("combo_H1_L2.a1b2c3"). Chỉ để người đọc và nối phiếu dở dang với lệnh còn sống (dấu `tag`); server có thể sửa phần cuối nên KHÔNG BAO GIỜ dùng để nhận
    ra lệnh của OE (đó là magic)."""
    return f"{strategy}_{timeframe}_L{leg}.{hashlib.sha1(client_order_id.encode('utf-8')).hexdigest()[:6]}"


def check_strategies_and_timeframes(strategies, timeframes) -> None:
    """Kiểm cấu hình định danh MỘT lần lúc dựng cổng (ValueError nếu sai): hai chiến lược không được trùng mã trong magic; khung phải viết đúng dạng chuẩn; comment của chân dài nhất không vượt giới hạn của MT5."""
    codes = {}
    for name in strategies:
        code = strategy_code(name)
        if code in codes:
            raise ValueError(f"strategies: {name!r} và {codes[code]!r} cùng mã chiến lược {code} trong magic của lệnh — không phân biệt được lệnh của hai chiến lược; đổi tên một trong hai")
        codes[code] = name
    for timeframe in timeframes:
        if canonical_timeframe(timeframe) != timeframe:
            raise ValueError(f"timeframe {timeframe!r}: khung phải viết đúng dạng chuẩn {canonical_timeframe(timeframe)} (magic của lệnh chỉ mang số phút)")
        for name in strategies:
            if len(leg_comment(name, timeframe, MAX_LEG_NUMBER, "x")) > MAX_COMMENT_LENGTH:
                raise ValueError(f"tên chiến lược {name!r} quá dài: comment của lệnh vượt {MAX_COMMENT_LENGTH} ký tự với khung {timeframe}")


# --------------------------------------------------------------------------------------------------
# Dịch từng đối tượng
# --------------------------------------------------------------------------------------------------

def _level(value) -> Optional[float]:
    """Mức giá SL/TP: pmt5api dùng 0 cho "không đặt"."""
    number = float(value or 0.0)
    return number if number > 0 else None


def _is_position(order) -> bool:
    return order.order_type in ("Buy", "Sell")


def position_from_wire(order, clock: BrokerClock, strategies) -> PositionData:
    """Vị thế đang mở. position_id = ticket (đã đo: ticket vị thế = ticket lệnh mở nó và không đổi khi đóng một phần; deal ra mang position_ticket đó). Định danh đọc từ magic theo `strategies`."""
    strategy, timeframe, leg = identity_from_magic(order.magic, strategies)
    return PositionData(
        position_id=int(order.ticket), status="POSITION_STATUS_OPEN", symbol=str(order.symbol), trade_side=BUY if order.order_type == "Buy" else SELL,
        volume=float(order.lots), price=float(order.open_price), stop_loss=_level(order.stop_loss), take_profit=_level(order.take_profit),
        magic=int(order.magic), comment=str(order.comment or ""), open_timestamp=clock.to_utc_epoch(order.open_time), strategy=strategy, timeframe=timeframe, leg=leg,
    )


def pending_from_wire(order, clock: BrokerClock, strategies) -> OrderData:
    """Lệnh chờ đang sống."""
    kind, side = _ORDER_KIND.get(order.order_type, ("OTHER", BUY))
    strategy, timeframe, leg = identity_from_magic(order.magic, strategies)
    return OrderData(
        order_id=int(order.ticket), order_type=kind, symbol=str(order.symbol), trade_side=side, volume=float(order.lots), stop_price=float(order.open_price),
        stop_loss=_level(order.stop_loss), take_profit=_level(order.take_profit), magic=int(order.magic), comment=str(order.comment or ""), position_id=None,
        expiration_timestamp=clock.to_utc_epoch(order.expiration_time), strategy=strategy, timeframe=timeframe, leg=leg,
    )


def spec_from_wire(spec, *, tick_value_ask: float, tick_value_bid: float) -> SymbolSpec:
    """Đặc tả symbol. tick_value của mtapi là giá trị của 1 ĐƠN VỊ GIÁ trên 1 lot theo tiền tài khoản (đã đo khớp contract size) -> nhân tick size ra giá trị 1 tick. Tick size thô của lõi bằng 0 với một số
    symbol (Forex: đã đo EURUSD) -> dùng point. Không có trong mtapi: volume_limit (0 = không giới hạn)."""
    point = float(spec.point)
    tick_size = float(spec.raw_tick_size) if float(spec.raw_tick_size) > 0 else point
    return SymbolSpec(
        name=str(spec.name), digits=int(spec.digits), point=point, tick_size=tick_size, tick_value=tick_value_ask * tick_size, tick_value_loss=tick_value_bid * tick_size,
        contract_size=float(spec.contract_size), min_volume=float(spec.min_lots), max_volume=float(spec.max_lots), step_volume=float(spec.lots_step), volume_limit=0.0,
        stops_level=int(spec.min_stop_distance), trading_mode=_TRADE_MODE.get(spec.trade_mode, "UNKNOWN"), gtc_mode=_GTC_MODE.get(spec.gtc_mode, "UNKNOWN"),
    )


def quote_from_wire(quote, clock: BrokerClock) -> Quote:
    return Quote(bid=float(quote.bid), ask=float(quote.ask), time_utc=clock.to_utc_epoch(quote.time) or 0.0)


def trader_from_wire(account, client) -> TraderInfo:
    return TraderInfo(
        login=int(account.login), balance=float(account.balance), equity=float(account.equity), currency=str(account.currency), leverage=int(account.leverage),
        account_type="HEDGED" if client.account_method == "Hedging" else "NETTED",
    )


def session_from_wire(client) -> SessionInfo:
    offset = client.server_utc_offset
    return SessionInfo(
        connected=bool(client.connected), can_trade=bool(client.can_trade), is_investor=bool(client.is_investor),
        trading_disabled_by_server=bool(client.trading_disabled_by_server), is_confirmed=bool(client.is_confirmed),
        utc_offset_seconds=None if offset is None else int(offset.total_seconds()),
    )


def _deal_reason(comment: str) -> Optional[str]:
    """Lý do đóng suy từ comment deal do broker ghi ("[sl ...]", "[tp ...]" đã đo; "[so ...]" theo quy ước MT5, CHƯA đo); không có dấu hiệu nào (đóng tay, EA, OE đảo chiều) -> None."""
    text = (comment or "").lstrip().lower()
    if text.startswith("[sl"):
        return "stop_loss"
    if text.startswith("[tp"):
        return "take_profit"
    if text.startswith("[so"):
        return "stop_out"
    return None


def deal_from_wire(deal, clock: BrokerClock) -> Optional[Deal]:
    """Deal giao dịch -> Deal (deal đóng vị thế thì có `close`). None với deal không phải mua/bán (nạp/rút/điều chỉnh/hoa hồng riêng lẻ) và với deal vào-ra (netting)."""
    side = _DEAL_SIDE.get(deal.type)
    if side is None:
        return None
    close = None
    if deal.direction in _ENTRY_OUT:
        close = CloseDetail(entry_price=float(deal.open_price), gross_profit=float(deal.profit), swap=float(deal.swap), commission=float(deal.commission), fee=0.0)
    elif deal.direction not in _ENTRY_IN:
        return None
    magic = int(deal.magic)
    return Deal(
        deal_id=int(deal.ticket), position_id=int(deal.position_ticket), order_id=int(deal.order_ticket), symbol=str(deal.symbol or ""), trade_side=side, volume=float(deal.lots),
        execution_price=float(deal.price), execution_timestamp=clock.to_utc_epoch(deal.time) or 0.0, magic=magic, comment=str(deal.comment or ""),
        reason=_deal_reason(deal.comment), commission=float(deal.commission), swap=float(deal.swap), profit=float(deal.profit), close=close,
    )


def history_order_from_wire(order, triggers: Dict[int, float], clock: BrokerClock, strategies) -> Tuple[OrderData, str]:
    """Lệnh trong lịch sử -> (OrderData, trạng thái). Lệnh Buy/Sell = lệnh đã tạo deal (vị thế): FILLED, giá kích hoạt lấy từ `triggers` nếu tiến trình đã từng thấy lệnh chờ đó còn sống. Lệnh chờ không khớp:
    Cancelled/Expired/Rejected theo mtapi; server tự xoá lệnh ("deleted [no money]", đã đo) là REJECTED — đúng nghĩa "bị từ chối lúc kích hoạt"."""
    ticket = int(order.ticket)
    comment = str(order.comment or "")
    kind, side = _ORDER_KIND.get(order.order_type, ("OTHER", BUY))
    strategy, timeframe, leg = identity_from_magic(order.magic, strategies)
    if _is_position(order):
        trigger = triggers.get(ticket)
        data = OrderData(
            order_id=ticket, order_type="STOP" if trigger is not None else "MARKET", symbol=str(order.symbol), trade_side=side, volume=float(order.lots), stop_price=trigger,
            stop_loss=_level(order.stop_loss), take_profit=_level(order.take_profit), magic=int(order.magic), comment=comment, position_id=ticket, expiration_timestamp=None,
            strategy=strategy, timeframe=timeframe, leg=leg,
        )
        return data, "ORDER_STATUS_FILLED"
    if order.state == "Cancelled" and comment.startswith("deleted ["):
        status = "ORDER_STATUS_REJECTED"
    else:
        status = {"Cancelled": "ORDER_STATUS_CANCELLED", "Expired": "ORDER_STATUS_EXPIRED", "Rejected": "ORDER_STATUS_REJECTED", "Filled": "ORDER_STATUS_FILLED"}.get(order.state, "ORDER_STATUS_PENDING")
    data = OrderData(
        order_id=ticket, order_type=kind, symbol=str(order.symbol), trade_side=side, volume=float(order.lots), stop_price=float(order.open_price), stop_loss=_level(order.stop_loss),
        take_profit=_level(order.take_profit), magic=int(order.magic), comment=comment, position_id=None, expiration_timestamp=clock.to_utc_epoch(order.expiration_time),
        strategy=strategy, timeframe=timeframe, leg=leg,
    )
    return data, status


def sent_order(*, order_type: str, volume: float, stop_price: Optional[float] = None, stop_loss: Optional[float] = None, take_profit: Optional[float] = None,
               stop_loss_distance: Optional[float] = None, take_profit_distance: Optional[float] = None, expiration_timestamp: Optional[float] = None) -> SentOrder:
    """Lệnh sắp gửi -> SentOrder: nội dung ĐÚNG như lên dây (giá đã làm tròn), để nhật ký ghi lại trước khi gửi."""
    return SentOrder(
        order_type=order_type, volume=volume, stop_price=stop_price, stop_loss=stop_loss, take_profit=take_profit, stop_loss_distance=stop_loss_distance,
        take_profit_distance=take_profit_distance, time_in_force="GOOD_TILL_DATE" if expiration_timestamp is not None else None, expiration_timestamp=expiration_timestamp,
    )


# --------------------------------------------------------------------------------------------------
# Hộp thư thông báo
# --------------------------------------------------------------------------------------------------

_POLL_INTERVAL_SECONDS = 0.5  # hỏi lại broker nhiều nhất chừng này giây một lần (lịch sử còn được lưu tạm và chỉ tải lại khi có sự kiện đẩy hoặc quá 30 giây — xem connector.history)
_WAIT_FOR_HISTORY_SECONDS = 3600.0  # lệnh chờ biến mất mà lịch sử chưa có bản ghi: chờ tới chừng này giây rồi bỏ (lần khởi động sau, resolve_pending chốt nó theo lịch sử)
_OVERLAP_SECONDS = 3600.0  # cửa sổ lịch sử lùi lại quanh mốc cuối cho chắc; deal đã xử lý bị loại theo ticket nên không sợ trùng


class Events:
    """Hộp thư thông báo của MỘT phiên MT5. `next()` trả tin kế tiếp ở dạng dữ liệu thuần (ExecutionEvent hoặc OrderErrorEvent), hoặc None nếu chưa có.

    MT5 không đẩy tin cho OE, nên tin được SUY RA mỗi khi hộp thư cạn (nhiều nhất mỗi _POLL_INTERVAL_SECONDS), từ hai nguồn:
    1. DEAL MỚI (nguồn chính): deal có ticket lớn hơn mốc đã xử lý. Deal vào = lệnh vừa khớp thành vị thế (ORDER_FILLED, không có `deal.close`); deal ra = vị thế đóng (hết hoặc một phần) kèm lãi/lỗ
       (ORDER_FILLED có `deal.close`), `position.volume` = khối lượng CÒN LẠI sau deal.
    2. LỆNH CHỜ BIẾN MẤT khỏi danh sách lệnh đang sống mà không có deal (hết hạn / bị huỷ / bị server từ chối lúc kích hoạt): tra lịch sử lệnh để biết số phận thật. Lệnh đã KHỚP thì để deal lo. Lệnh chờ
       do CHÍNH OE vừa huỷ (Orders.cancel_order ghi vào `link.own_cancels`) thì không sinh tin — giống bản cTrader, nơi tin xác nhận huỷ do chính yêu cầu huỷ nhận lấy.
    Mốc deal chỉ nằm trong bộ nhớ: deal phát sinh lúc OE tắt/mất kết nối không đi qua đây mà do event_listener.resolve_pending chốt theo lịch sử, đúng như bản cTrader."""

    def __init__(self, link, strategies, *, monotonic=time.monotonic):
        self._link = link
        self._strategies = tuple(strategies)
        self._monotonic = monotonic
        self._queue: deque = deque()
        self._cursor: Optional[int] = None  # ticket của deal cuối đã xử lý; None = chưa start()
        self._last_poll = float("-inf")
        self._positions: Dict[int, PositionData] = {}  # vị thế đang mở theo lần hỏi gần nhất — để biết magic/giá mở của vị thế khi deal đóng tới
        self._pending: Dict[int, OrderData] = {}  # lệnh chờ đang sống theo lần hỏi gần nhất
        self._waiting: Dict[int, Tuple[OrderData, float]] = {}  # lệnh chờ đã biến mất, đang chờ lịch sử có bản ghi: ticket -> (lệnh, lúc phát hiện)

    def start(self) -> None:
        """Đặt mốc ở deal mới nhất hiện có (chỉ deal TỪ ĐÂY TRỞ ĐI là tin) và ghi nhớ vị thế + lệnh chờ đang sống. Gọi 1 lần sau khi đăng nhập; vị thế/lệnh chờ đã có được dựng vào sổ từ ảnh chụp tài khoản."""
        clock = self._link.clock
        _, deals = self._link.history()
        self._cursor = max((int(deal.ticket) for deal in deals), default=0)
        self._positions = {int(o.ticket): position_from_wire(o, clock, self._strategies) for o in self._link.positions()}
        self._pending = {int(o.ticket): pending_from_wire(o, clock, self._strategies) for o in self._link.orders()}
        for ticket, order in self._pending.items():
            self._link.triggers[ticket] = order.stop_price  # lệnh chờ đã có từ trước khi OE chạy: có giá kích hoạt thì lúc khớp mới tính được trượt giá
        self._waiting = {}
        self._queue.clear()
        log_event(_LOGGER, "INFO", "EVENTS_STARTED", "NONE", component="events", last_deal_ticket=self._cursor, positions=len(self._positions), pending_orders=len(self._pending))

    def next(self):
        if self._cursor is None:
            self.start()
        if not self._queue and self._monotonic() - self._last_poll >= _POLL_INTERVAL_SECONDS:
            self._last_poll = self._monotonic()
            self._poll()
        return self._queue.popleft() if self._queue else None

    # --- suy tin từ broker ---------------------------------------------------------------------

    def _poll(self) -> None:
        link = self._link
        clock = link.clock
        # Vị thế + lệnh chờ hỏi TRƯỚC lịch sử: deal chen vào giữa hai lần hỏi thì lần sau vẫn thấy (deal có ticket lớn hơn mốc), còn ngược lại thì vị thế vừa mở sẽ bị coi là "chưa có".
        live_positions = {int(o.ticket): position_from_wire(o, clock, self._strategies) for o in link.positions()}
        live_pending = {int(o.ticket): pending_from_wire(o, clock, self._strategies) for o in link.orders()}
        for ticket, order in live_pending.items():
            link.triggers[ticket] = order.stop_price
        orders, deals = link.history(want_order=next(iter(self._waiting), None))
        history = {int(o.ticket): o for o in orders}
        new_deals = sorted((d for d in deals if int(d.ticket) > self._cursor), key=lambda d: int(d.ticket))

        filled_orders = set()
        touched_positions = set()
        for wire_deal in new_deals:
            self._cursor = max(self._cursor, int(wire_deal.ticket))
            deal = deal_from_wire(wire_deal, clock)
            if deal is None:
                continue
            touched_positions.add(deal.position_id)
            if deal.close is None:
                filled_orders.add(deal.order_id)
                self._queue.append(self._entry_event(deal, wire_deal, live_positions, history))
            else:
                self._queue.append(self._exit_event(deal, live_positions))

        # Lệnh chờ biến mất: lần hỏi trước còn, lần này không còn, và không có deal vào nào của nó.
        for ticket, order in self._pending.items():
            if ticket not in live_pending and ticket not in filled_orders:
                if ticket in self._link.own_cancels:
                    self._link.own_cancels.discard(ticket)
                else:
                    self._waiting[ticket] = (order, self._monotonic())
        for ticket in list(self._waiting):
            order, since = self._waiting[ticket]
            record = history.get(ticket)
            if ticket in live_pending or ticket in filled_orders or (record is not None and _is_position(record)):
                del self._waiting[ticket]  # còn sống, hoặc đã KHỚP (deal vào lo, có thể chưa kịp hiện trong lịch sử — deal sẽ tới ở vòng sau)
            elif record is None:
                if self._monotonic() - since > _WAIT_FOR_HISTORY_SECONDS:
                    log_event(_LOGGER, "WARNING", "EVENTS_ORDER_GONE_WITHOUT_HISTORY", "LOW", component="events", order_id=ticket)
                    del self._waiting[ticket]
            else:
                event = self._dropped_event(order, record, clock)
                if event is not None:
                    self._queue.append(event)
                    del self._waiting[ticket]  # còn lại (chờ/khớp một phần trong lịch sử): hỏi lại vòng sau

        # The positions snapshot precedes the history request. Deals processed
        # after that snapshot must remain the baseline for the next poll.
        self._positions = {**live_positions, **{ticket: self._positions[ticket] for ticket in touched_positions}}
        self._pending = live_pending

    def _entry_event(self, deal: Deal, wire_deal, live_positions: Dict[int, PositionData], history) -> ExecutionEvent:
        """Lệnh chờ (hoặc lệnh thị trường) của OE vừa khớp: lệnh + vị thế sau khi khớp."""
        trigger = self._link.triggers.get(deal.order_id)
        strategy, timeframe, leg = identity_from_magic(deal.magic, self._strategies)
        order = OrderData(
            order_id=deal.order_id, order_type="STOP" if trigger is not None else "MARKET", symbol=deal.symbol, trade_side=deal.trade_side, volume=deal.volume, stop_price=trigger,
            stop_loss=_level(wire_deal.stop_loss), take_profit=_level(wire_deal.take_profit), magic=deal.magic, comment=deal.comment, position_id=deal.position_id, expiration_timestamp=None,
            strategy=strategy, timeframe=timeframe, leg=leg,
        )
        position = live_positions.get(deal.position_id) or PositionData(
            position_id=deal.position_id, status="POSITION_STATUS_OPEN", symbol=deal.symbol, trade_side=deal.trade_side, volume=deal.volume, price=deal.execution_price,
            stop_loss=order.stop_loss, take_profit=order.take_profit, magic=deal.magic, comment=deal.comment, open_timestamp=deal.execution_timestamp,
            strategy=strategy, timeframe=timeframe, leg=leg,
        )
        # The live snapshot can already include later deals from this poll. Advance
        # the remembered position one deal at a time so every event is accurate.
        remembered = self._positions.get(deal.position_id)
        position = replace(position, volume=(remembered.volume if remembered else 0.0) + deal.volume)
        self._positions[deal.position_id] = position
        return ExecutionEvent(execution_type="ORDER_FILLED", error_code="", order=order, position=position, deal=deal)

    def _exit_event(self, deal: Deal, live_positions: Dict[int, PositionData]) -> ExecutionEvent:
        """Vị thế của OE vừa đóng (hết hoặc một phần). magic/giá mở lấy từ vị thế đã nhớ (deal đóng do SL/TP có thể mang magic khác — chỉ tin sổ, magic của deal là căn cứ phụ)."""
        side = SELL if deal.trade_side == BUY else BUY  # deal đóng luôn ngược chiều vị thế
        remembered = self._positions.get(deal.position_id)
        live = live_positions.get(deal.position_id)
        remaining = max(0.0, remembered.volume - deal.volume) if remembered is not None else (live.volume if live is not None else 0.0)
        magic = remembered.magic if remembered else deal.magic
        strategy, timeframe, leg = identity_from_magic(magic, self._strategies)
        position = PositionData(
            position_id=deal.position_id, status="POSITION_STATUS_OPEN" if remaining > 0 else "POSITION_STATUS_CLOSED", symbol=deal.symbol, trade_side=side, volume=remaining,
            price=deal.close.entry_price, stop_loss=remembered.stop_loss if remembered else None, take_profit=remembered.take_profit if remembered else None,
            magic=magic, comment=remembered.comment if remembered else deal.comment,
            open_timestamp=remembered.open_timestamp if remembered else None, strategy=strategy, timeframe=timeframe, leg=leg,
        )
        order = OrderData(
            order_id=deal.order_id, order_type="MARKET", symbol=deal.symbol, trade_side=deal.trade_side, volume=deal.volume, stop_price=None, stop_loss=None, take_profit=None,
            magic=deal.magic, comment=deal.comment, position_id=deal.position_id, expiration_timestamp=None, strategy=strategy, timeframe=timeframe, leg=leg,
        )
        self._positions[deal.position_id] = position
        return ExecutionEvent(execution_type="ORDER_FILLED", error_code="", order=order, position=position, deal=deal)

    @staticmethod
    def _dropped_event(order: OrderData, record, clock: BrokerClock) -> Optional[ExecutionEvent]:
        """Số phận của một lệnh chờ đã biến mất theo bản ghi lịch sử của nó; None nếu chưa kết luận được (khớp/khớp một phần: để deal lo — việc lệnh biến mất chưa đủ để kết luận gì)."""
        data, status = history_order_from_wire(record, {}, clock, ())  # chỉ cần trạng thái của lệnh; định danh đã có trên `order` đã nhớ
        kind = {"ORDER_STATUS_CANCELLED": "ORDER_CANCELLED", "ORDER_STATUS_EXPIRED": "ORDER_EXPIRED", "ORDER_STATUS_REJECTED": "ORDER_REJECTED"}.get(status)
        if kind is None:
            return None
        return ExecutionEvent(execution_type=kind, error_code="REJECTED_AT_ACTIVATION" if kind == "ORDER_REJECTED" else "", order=order, position=None, deal=None)


def snapshot_from_wire(positions, orders, clock: BrokerClock, strategies) -> AccountSnapshot:
    """Vị thế đang mở + lệnh chờ -> AccountSnapshot."""
    return AccountSnapshot(
        positions=tuple(position_from_wire(p, clock, strategies) for p in positions), orders=tuple(pending_from_wire(o, clock, strategies) for o in orders),
    )


def order_history_from_wire(ticket: int, record, open_position, deals_of_order, triggers: Dict[int, float], clock: BrokerClock) -> OrderHistory:
    """Trạng thái của một lệnh theo bản ghi lịch sử của nó (hoặc theo vị thế đang mở mang cùng ticket); `deals_of_order` = các deal vào của lệnh để biết nó đã mở vị thế nào. Không có gì -> UNKNOWN."""
    position_ids = frozenset(int(d.position_ticket) for d in deals_of_order if int(d.position_ticket))
    if record is None and open_position is not None:
        return OrderHistory(status="ORDER_STATUS_FILLED", position_ids=frozenset({int(open_position.ticket)}), order_type="MARKET", is_stop_out=False)
    if record is None:
        return OrderHistory(status="ORDER_STATUS_UNKNOWN", position_ids=position_ids, order_type="UNKNOWN", is_stop_out=False)
    data, status = history_order_from_wire(record, triggers, clock, ())  # chỉ cần trạng thái và loại lệnh
    if status == "ORDER_STATUS_FILLED" and not position_ids:
        position_ids = frozenset({ticket})
    return OrderHistory(status=status, position_ids=position_ids, order_type=data.order_type, is_stop_out=False)
